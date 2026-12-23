"""Who sent this money? A suggested donor, with its evidence, for an untagged AF USA bank credit.

A Chase credit arrives as a bank memo ("ONLINE DEPOSIT", "FEDWIRE CREDIT VIA: HSBC BANK USA",
"ORIG CO NAME:IMPACTASSETS INC") and nothing in it names the donor. Someone on the team then
works out who it was from: the accountant's weekly report, the cheque scan, or a donor's
"I just sent…" email. This module reads the first two:

  1. **The weekly donation report.** Numera (MyStartupCFO before Oct 2026) emails a
     "Weekly Grant / Donation receipt report" every Monday to the AF USA team, one staff AF USA
     mailbox among them (and, since 4 Dec 2026, forwarded into that person's org mailbox). Its HTML
     table lists each credit: date, bank ref name, donor name, amount. The accountant fills
     "donor name" from the cheque or DAF letter, so for a DAF cheque it names the person.
  2. **The Virtual Office cheque scans**, already OCR'd into `vo_checks` by virtual_office.py
     (payer, DAF recommender, amount, cheque date). virtual_office.py puts the name on the
     gift's receipt; it never proposed an account.

Not read: the rest of that mailbox. Measured on the year of credits to 3 Dec 2026, a search for
each credit's amount in the month before it found 1,336 messages for 50 credits; the true
donor took part in 6 of them, mostly by coincidence (board papers, budget threads), and a
"unique correspondent" rule named the wrong donor 3 times and the right one never. The
weekly report already carries what those "I just sent…" emails would have said.

A clue is matched to a credit on the exact amount and a date window, and its name is resolved
to a CRM account with the same normalisation the importers use (donations_ingest._norm), plus
two cautious extras: the same words in another order, and an individual's name inside a longer
one ("Meera Shah and Kiran Velu Family" → Kiran Velu, when Kiran Velu is an account). Names that
are a DAF sponsor or giving platform (receipt_registry) are never a donor and are skipped.

**Suggestions only.** The result lands in `donations.tag_hint` (JSON: the account, the name
the evidence gave, which source, a link to the report email or the scan). Bank Recon shows
it on the untagged row as "Likely: <name>"; clicking it opens the usual Tag dialog with
that account picked and the evidence in the reason, and a person presses Tag (mapDonation). Nothing here
writes account_id, tag_type, or an alias.

CLI:  python donor_hints.py            # dry run: print what each untagged credit would get
      python donor_hints.py --apply    # write tag_hint on untagged credits
      python donor_hints.py --no-gmail # skip the weekly report (cheque scans only)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from html.parser import HTMLParser

import webdb

# Mailboxes the weekly report is read from: labels of tokens/token_<label>.json (synced from
# GCS) → how the hint names them, e.g. {"asha_avantifellowsusa": "AF USA mailbox",
# "asha": "org mailbox"}. The labels name staff, so the map is private org config
# (`donor_hints_mailboxes`, org_config.py); empty → no report is read. The AF USA one has every
# report; the org one only forwards from 4 Dec 2026, and a row found in both is kept once.
def _mailbox_labels() -> dict:
    import org_config
    return dict(org_config.get("donor_hints_mailboxes", {}) or {})

REPORT_QUERY = ('subject:("Donation receipt report") '
                '(from:numerafinance.com OR from:mystartupcfo.com)')
LOOKBACK_DAYS = 120          # credits (and reports) considered on a normal run
REPORT_WINDOW = 5            # report date vs credit date, days either way
CHECK_WINDOW = (-5, 60)      # credit date minus cheque date: deposited up to 60 days later
SOURCE_RANK = {"weekly_report": 0, "check_scan": 1}
SOURCE_LABEL = {"weekly_report": "Weekly donation report", "check_scan": "Cheque scan"}

# Words that carry no identity when comparing names word by word.
_STOP = {"and", "the", "family", "fund", "foundation", "inc", "llc", "mr", "mrs", "dr", "ms",
         "of", "charitable", "trust", "giving", "donor", "advised", "co", "ltd", "jr", "sr"}
# What an organisation's name may add to the account's own words and still be that account
# ("Acme Capital Asset Management LLC" → "Acme capital").
_ORG_SUFFIX = {"asset", "assets", "management", "llc", "inc", "corp", "corporation", "company",
               "group", "partners", "holdings", "investments", "lp", "ltd", "llp"}


# ---------------------------------------------------------------- names → accounts
def _norm(s: str) -> str:
    from donations_ingest import _norm as n
    return n(s)


def _norm_donor(s: str) -> str:
    from donations_ingest import _norm_donor as n
    return n(s)


def _tokens(s: str) -> frozenset:
    return frozenset(t for t in re.findall(r"[a-z]+", (s or "").lower())
                     if t not in _STOP and len(t) > 1)


# ---------------------------------------------------------------- never-a-donor names
# Names the team has said are never a donor: a DAF sponsor or community foundation missing
# from receipt_registry, a bank, a payroll provider. Kept in app_config so it is edited from
# the app (Bank Recon's "Likely" chip ✕, or Settings & cleanup → Never-a-donor names), not in
# code. Separate from receipt_registry.DAF_SPONSORS on purpose: that list also decides how a
# receipt is worded, and adding a name here must not change any receipt.
NEVER_KEY = "donor_hint_never"
# Seeded until the list is first edited: the report's bank name for a DAF gift, which
# resolved to a same-named account (the one wrong suggestion in the Dec 2026 measurement).
NEVER_DEFAULT = ["New Hampshire Charitable Foundation"]


def _plain(s: str) -> str:
    """Lowercase words separated by single spaces, for whole-word matching."""
    return " ".join(re.findall(r"[a-z0-9]+", (s or "").lower()))


def never_names() -> list[str]:
    """The never-a-donor list as stored (display spelling), or the seed if never edited."""
    raw = webdb.config_get(NEVER_KEY)
    if raw is None:
        return list(NEVER_DEFAULT)
    names = json.loads(raw)            # written only by save_never_names; corrupt = a loud error
    if not isinstance(names, list):
        raise ValueError(f"app_config {NEVER_KEY} is not a JSON list")
    return [str(n) for n in names]


def save_never_names(names: list[str], user: str) -> list[str]:
    """Store the list (trimmed, de-duplicated on its plain form, sorted) and return it."""
    seen, out = set(), []
    for n in names:
        n = re.sub(r"\s+", " ", str(n or "")).strip()
        if len(_plain(n)) < 3 or _plain(n) in seen:
            continue
        seen.add(_plain(n))
        out.append(n)
    out.sort(key=str.lower)
    webdb.config_set(NEVER_KEY, json.dumps(out), user)
    return out


def is_intermediary(name: str, never=()) -> bool:
    """A DAF sponsor, giving platform or bank descriptor: the channel, never the donor.
    `never` is the team's own list (plain forms, from never_names), matched on whole words."""
    import receipt_registry
    from constants import is_generic_descriptor
    low = (name or "").lower().strip()
    if not low:
        return True
    if never:
        plain = f" {_plain(low)} "
        if any(f" {n} " in plain for n in never):
            return True
    if any(kw in low for kw, _ in receipt_registry._DAF_KEYS):
        return True
    if any(kw in low for kw in receipt_registry._AGG_KEYS):
        return True
    return is_generic_descriptor(low) or low in {"stripe", "zelle", "ach", "wire"}


def build_index(accounts: list[dict], aliases: list[dict], contacts: list[dict],
                never: list[str] = ()) -> dict:
    """Lookup tables for resolve_name, from live rows. `never`: the never-a-donor names."""
    never = tuple(p for p in (_plain(n) for n in never) if p)
    live = {a["account_id"]: a for a in accounts
            if a.get("account_id") and (a.get("archived") or "") != "1"}
    by_name: dict = {}
    for aid, a in live.items():
        for k in {_norm(a.get("account_name")), _norm_donor(a.get("account_name"))}:
            if k:
                by_name.setdefault(k, aid)
    by_alias: dict = {}
    words: list = [(aid, _tokens(a.get("account_name"))) for aid, a in live.items()]
    for al in aliases:
        aid = al.get("account_id") or ""
        if aid not in live or is_intermediary(al.get("alias") or "", never):
            continue      # an alias like "PayPal" or "Remote Online Deposit" names nobody
        for k in {_norm(al.get("alias")), _norm_donor(al.get("alias"))}:
            if k:
                by_alias.setdefault(k, aid)
        words.append((aid, _tokens(al.get("alias"))))
    name_to_id = {_norm(a.get("account_name")): aid for aid, a in live.items()}
    by_contact: dict = {}
    for c in contacts:
        aid = name_to_id.get(_norm(c.get("account") or ""))
        if not aid:
            continue
        # A contact's name stands for their account only when that account is the person
        # themself: an employee giving from their own DAF is not their employer's gift.
        if (live[aid].get("type") or "") == "Individual":
            for k in {_norm(c.get("full_name")), _norm_donor(c.get("full_name"))}:
                if k:
                    by_contact.setdefault(k, aid)
    return {"live": live, "by_name": by_name, "by_alias": by_alias, "by_contact": by_contact,
            "words": words, "never": never}


def load_index() -> dict:
    return build_index(webdb.rows("accounts"), webdb.rows("donation_aliases"),
                       webdb.rows("contacts"), never_names())


def resolve_name(name: str, idx: dict) -> tuple[str, str]:
    """(account_id, how) for a donor name from a report or cheque, or ("", "")."""
    name = re.sub(r"^\s*the\s+", "", name or "", flags=re.I).strip()
    if not name or is_intermediary(name, idx.get("never", ())):
        return "", ""
    for how, table in (("alias", idx["by_alias"]), ("name", idx["by_name"]),
                       ("contact", idx["by_contact"])):
        for k in (_norm(name), _norm_donor(name)):
            if k and k in table:
                return table[k], how
    clue = _tokens(name)
    if len(clue) < 2:
        return "", ""
    for fuzzy in (False, True):
        same = {aid for aid, w in idx["words"] if _covers(clue, w, fuzzy) and _covers(w, clue, fuzzy)}
        if len(same) == 1:
            return same.pop(), "same words" + (", spelling differs" if fuzzy else "")
        inside = set()
        for aid, w in idx["words"]:
            if len(w) < 2 or not _covers(clue, w, fuzzy):
                continue
            # A person's name inside a longer one is that person; an organisation only when the
            # rest is a corporate suffix ("Lakeview Partners - Dev Iyer" is not Lakeview Partners).
            extra = {t for t in clue if not any(_same_word(t, u, fuzzy) for u in w)}
            if (idx["live"][aid].get("type") or "") == "Individual" or extra <= _ORG_SUFFIX:
                inside.add(aid)
        if len(inside) == 1:
            return inside.pop(), "name inside" + (", spelling differs" if fuzzy else "")
        if same or inside:
            return "", ""          # several accounts fit: no answer, and no looser second try
    return "", ""


def _same_word(a: str, b: str, fuzzy: bool) -> bool:
    """Equal, or (fuzzy) a near spelling of a long word: Mohammad/Mohammed, Srinivas/Shrinivas."""
    if a == b:
        return True
    if not fuzzy or min(len(a), len(b)) < 5:
        return False
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio() >= 0.8


def _covers(clue: frozenset, words: frozenset, fuzzy: bool) -> bool:
    """Every word of `words` appears in `clue`."""
    return bool(words) and all(any(_same_word(t, u, fuzzy) for t in clue) for u in words)


# ---------------------------------------------------------------- the weekly report
class _Tables(HTMLParser):
    """Every <table> in an HTML body as a list of rows of cell text."""

    def __init__(self):
        super().__init__()
        self.tables: list = []
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self.tables:
            if any(self._row):
                self.tables[-1].append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _us_date(s: str) -> str:
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$", s or "")
    if not m:
        return ""
    try:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
    except ValueError:
        return ""


def _money(s: str):
    s = (s or "").replace("$", "").replace(",", "").strip()
    try:
        return round(float(s), 2) if s else None
    except ValueError:
        return None


def parse_report(html: str) -> list[dict]:
    """[{date, amount, bank_name, donor_name}] from every table in a weekly report email,
    quoted earlier weeks included (the caller de-duplicates). Columns are found by their
    header ("Date of Transfer", "Bank Ref Name", "Donor name", "Amount"); the report has
    gained and lost columns (Year, Gross, Fee, Payment Method) over time. With Gross/Fee
    columns the last "Amount" is the net that reached the bank."""
    p = _Tables()
    p.feed(html or "")
    out = []
    for t in p.tables:
        hi = next((i for i, r in enumerate(t) if any("date" in c.lower() for c in r)
                   and any("amount" in c.lower() for c in r)), None)
        if hi is None:
            continue
        hdr = [c.lower() for c in t[hi]]

        def col(pred):
            return next((i for i, c in enumerate(hdr) if pred(c)), None)
        c_date = col(lambda c: "date" in c)
        c_bank = col(lambda c: "bank" in c)
        c_donor = col(lambda c: "donor" in c)
        amts = [i for i, c in enumerate(hdr) if c.startswith("amount")]
        c_amt = amts[-1] if amts else None
        for r in t[hi + 1:]:
            if c_date is None or c_date >= len(r):
                continue
            d = _us_date(r[c_date])
            if not d:
                continue
            amt = _money(r[c_amt]) if c_amt is not None and c_amt < len(r) else None
            if amt is None:
                nums = [x for x in (_money(c) for c in r[c_date + 1:]) if x is not None]
                amt = nums[-1] if nums else None
            if not amt:
                continue

            def cell(i):
                return (r[i] if i is not None and i < len(r) else "").strip()
            out.append({"date": d, "amount": amt, "bank_name": cell(c_bank),
                        "donor_name": cell(c_donor)})
    return out


def gmail_link(msg_id: str) -> str:
    """Opens the message in whichever Google account the browser has signed in; the hint also
    says which mailbox holds it."""
    return f"https://mail.google.com/mail/#all/{msg_id}"


def _html_body(payload: dict) -> str:
    import base64
    stack = [payload]
    while stack:
        p = stack.pop()
        if not p:
            continue
        if p.get("mimeType") == "text/html" and (p.get("body") or {}).get("data"):
            return base64.urlsafe_b64decode(p["body"]["data"]).decode("utf-8", "replace")
        stack.extend(q for q in (p.get("parts") or []) if q)
    return ""


def report_clues(svc, mailbox: str, days: int = LOOKBACK_DAYS) -> list[dict]:
    """One clue per report row, from every weekly report in the last `days`. A row quoted in
    later replies is kept once, from the earliest message that carries it (preferring a copy
    that names the donor)."""
    ids, page = [], None
    while True:
        res = svc.users().messages().list(userId="me", q=f"{REPORT_QUERY} newer_than:{days}d",
                                          pageToken=page, maxResults=100).execute(num_retries=3)
        ids += [m["id"] for m in res.get("messages", [])]
        page = res.get("nextPageToken")
        if not page:
            break
    seen: dict = {}
    for mid in ids:
        m = svc.users().messages().get(userId="me", id=mid, format="full").execute(num_retries=3)
        sent = int(m.get("internalDate") or 0)
        for e in parse_report(_html_body(m.get("payload") or {})):
            key = (e["date"], e["amount"], _norm(e["bank_name"]))
            old = seen.get(key)
            if old and (old["names"][0] or not e["donor_name"]) and old["_t"] <= sent:
                continue
            seen[key] = {"source": "weekly_report", "date": e["date"], "amount": e["amount"],
                         "names": [e["donor_name"], e["bank_name"]],
                         "label": f"{SOURCE_LABEL['weekly_report']} ({_mailbox_labels().get(mailbox, mailbox)}): "
                                  f"{e['bank_name']}{' / ' + e['donor_name'] if e['donor_name'] else ''}",
                         "link": gmail_link(mid), "_t": sent}
    return list(seen.values())


# ---------------------------------------------------------------- cheque scans
def check_clues() -> list[dict]:
    """One clue per OCR'd Virtual Office cheque (vo_checks), recommender before payer. A cheque
    is often scanned twice (cheque + DAF cover letter) under one number; once either scan is
    matched to a gift, both belong to that gift."""
    rows = webdb.rows("vo_checks")
    matched = {}
    for c in rows:
        if c.get("matched_donation_id"):
            matched[((c.get("check_no") or "").lstrip("0"), round(float(c.get("amount") or 0), 2))] = \
                c["matched_donation_id"]
    out = []
    for c in rows:
        amt = round(float(c.get("amount") or 0), 2)
        if not amt or not c.get("check_date"):
            continue
        no = (c.get("check_no") or "").lstrip("0")
        out.append({"source": "check_scan", "date": c["check_date"][:10], "amount": amt,
                    "names": [c.get("recommender") or "", c.get("payer") or ""],
                    "label": f"{SOURCE_LABEL['check_scan']}: cheque #{no} from "
                             f"{c.get('payer') or '?'}"
                             f"{' for ' + c['recommender'] if c.get('recommender') else ''}",
                    "link": c.get("scan_link") or "",
                    "matched_donation_id": c.get("matched_donation_id")
                    or matched.get((no, amt), "")})
    return out


# ---------------------------------------------------------------- matching
def _days(a: str, b: str) -> int:
    return date.fromisoformat(str(a)[:10]).toordinal() - date.fromisoformat(str(b)[:10]).toordinal()


def clues_for(credit: dict, clues: list[dict]) -> list[dict]:
    """The clues that fit this credit: same amount to the cent, inside each source's window.
    A cheque virtual_office.py already matched to another gift is that gift's, not this one's."""
    amt = round(float(credit.get("amount") or 0), 2)
    fits: dict = {}
    for c in clues:
        if c["amount"] != amt:
            continue
        gap = _days(credit["date"], c["date"])
        if c["source"] == "weekly_report" and abs(gap) <= REPORT_WINDOW:
            fits.setdefault(c["source"], []).append((abs(gap), c))
        elif c["source"] == "check_scan" and CHECK_WINDOW[0] <= gap <= CHECK_WINDOW[1]:
            if c.get("matched_donation_id") == credit.get("donation_id"):
                fits.setdefault(c["source"], []).append((-1, c))     # virtual_office's own pairing
            elif not c.get("matched_donation_id"):
                fits.setdefault(c["source"], []).append((abs(gap), c))
    # Per source, only the nearest date counts: three $500 Zelle gifts in one week are three
    # report rows, and each credit wants its own. Two different names at the nearest date is
    # no answer from that source.
    out = []
    for cands in fits.values():
        best = min(g for g, _ in cands)
        near = [c for g, c in cands if g == best]
        if len({_norm(" ".join(c["names"])) for c in near}) == 1:
            out.append(near[0])
    return out


def hint_for(clues: list[dict], idx: dict) -> dict | None:
    """The best suggestion from one credit's clues, or None. A resolved account beats a bare
    name; the weekly report beats a cheque. A source naming a different account is
    kept in `others`, so the person confirming sees the disagreement."""
    resolved, bare = [], []
    for c in sorted(clues, key=lambda c: SOURCE_RANK[c["source"]]):
        aid, how, name = "", "", ""
        for n in c.get("names") or []:
            aid, how = resolve_name(n, idx)
            if aid:
                name = n
                break
        if aid:
            resolved.append(dict(c, account_id=aid, how=how, name=name))
        else:
            n = next((n for n in c.get("names") or [] if n and not is_intermediary(n, idx.get("never", ()))), "")
            if n:
                bare.append(dict(c, name=n))
    if resolved:
        top = resolved[0]
        acct = idx["live"][top["account_id"]]
        others = sorted({idx["live"][r["account_id"]].get("account_name") or r["account_id"]
                         for r in resolved[1:] if r["account_id"] != top["account_id"]})
        return {"account_id": top["account_id"], "account_name": acct.get("account_name") or "",
                "account_type": acct.get("type") or "",
                "name": top.get("name") or acct.get("account_name") or "",
                "source": top["source"], "how": top["how"], "label": top["label"],
                "link": top["link"], "others": others}
    if bare:
        top = bare[0]
        return {"account_id": "", "account_name": "", "account_type": "", "name": top["name"],
                "source": top["source"], "how": "no account yet", "label": top["label"],
                "link": top["link"], "others": []}
    return None


def untagged_credits(days: int = LOOKBACK_DAYS) -> list[dict]:
    """AF USA bank credits with no donor and no non-donation status, from the last `days`."""
    from constants import NON_DONATION_TAGS
    since = (date.today() - timedelta(days=days)).isoformat()
    return [d for d in webdb.rows("donations", "entity=? AND platform=? AND date>=?",
                                  ("AF USA", "Chase", since))
            if float(d.get("amount") or 0) > 0 and not (d.get("account_id") or "")
            and (d.get("tag_type") or "") not in NON_DONATION_TAGS]


def _mailboxes() -> list[tuple[object, str]]:
    """[(gmail service, mailbox label)] for each configured mailbox with a stored token."""
    import email_common
    import gmail_pull
    wanted = _mailbox_labels()
    return [(gmail_pull.connect(path), label)
            for path, label in email_common.discover_user_tokens("token") if label in wanted]


def _from_report(credit: dict) -> bool:
    return bool(credit.get("tag_hint")) and json.loads(credit["tag_hint"]).get("source") == "weekly_report"


def run(apply: bool = False, days: int = LOOKBACK_DAYS, use_gmail: bool = True) -> dict:
    """Suggest a donor for each untagged AF USA credit of the last `days`; with apply, store
    it in tag_hint. Returns {stats, plan}."""
    webdb.ensure_schema()
    credits = untagged_credits(days)
    stats = {"untagged": len(credits), "hinted": 0, "with_account": 0, "name_only": 0,
             "by_source": {}, "mailboxes": 0, "report_rows": 0, "cleared": 0}
    if not credits:
        return {"stats": stats, "plan": []}
    idx = load_index()
    boxes = _mailboxes() if use_gmail else []
    stats["mailboxes"] = len(boxes)
    clues = check_clues()
    for svc, label in boxes:
        rows = report_clues(svc, label, days + 14)
        stats["report_rows"] += len(rows)
        clues += rows
    plan = []
    for cr in credits:
        if not use_gmail and _from_report(cr):
            continue                                     # this run can't see the report: leave its answer
        hint = hint_for(clues_for(cr, clues), idx)
        if hint is None:
            if apply and (cr.get("tag_hint") or ""):     # the evidence moved on: drop a stale hint
                webdb.update_fields("donations", "donation_id", cr["donation_id"], {"tag_hint": ""})
                stats["cleared"] += 1
            continue
        stats["hinted"] += 1
        stats["with_account" if hint["account_id"] else "name_only"] += 1
        stats["by_source"][hint["source"]] = stats["by_source"].get(hint["source"], 0) + 1
        hint["at"] = webdb.now_iso()
        plan.append({"donation_id": cr["donation_id"], "date": cr["date"],
                     "amount": cr["amount"], "bank_ref": cr.get("bank_ref") or "", **hint})
        if apply:
            webdb.update_fields("donations", "donation_id", cr["donation_id"],
                                {"tag_hint": json.dumps(hint)})
    return {"stats": stats, "plan": plan}


# ---------------------------------------------------------------- RPCs (editors)
def getDonorHintNever(user):
    """The never-a-donor names, for the editor (Settings & cleanup, Bank Recon chip ✕)."""
    _require_editor(user)
    return {"names": never_names(), "seeded": webdb.config_get(NEVER_KEY) is None}


def setDonorHintNever(user, names):
    """Replace the never-a-donor list. Hints already shown that rest on a name now on the list
    are dropped at once, so the chip goes; the next run (twice a day) looks again."""
    _require_editor(user)
    if not isinstance(names, list):
        raise ValueError("names must be a list")
    saved = save_never_names(names, user)
    never = tuple(_plain(n) for n in saved)
    cleared = 0
    for d in webdb.rows("donations", "IFNULL(tag_hint,'')<>''"):
        if (d.get("account_id") or ""):
            continue
        h = json.loads(d["tag_hint"])
        if any(is_intermediary(n, never) for n in (h.get("name"), h.get("account_name")) if n):
            webdb.update_fields("donations", "donation_id", d["donation_id"], {"tag_hint": ""})
            cleared += 1
    return {"names": saved, "cleared": cleared}


def _require_editor(user) -> None:
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can change the never-a-donor names")


if __name__ == "__main__":
    res = run(apply="--apply" in sys.argv, use_gmail="--no-gmail" not in sys.argv)
    for p in res["plan"]:
        print(f"  {p['date']} {float(p['amount']):>12,.2f}  {p['bank_ref'][:34]:<34} → "
              f"{p['account_name'] or '(' + p['name'] + ')'}  [{p['source']}, {p['how']}]")
    print("→", res["stats"])
