"""Fidelity Charitable grant reports → donations, straight from the AF USA mailbox.

Fidelity emails a Grant Details Report for every batch of DAF grants it pays us
(from fcgf@fmr.com, subject "FIDELITYSECURE: 273567586(<report no>) Fidelity Charitable Grant
Details Report"). The report is a CSV, the same file the Bank Recon upload takes
(fidelity_csv_import), but it arrives inside a Microsoft Purview Message Encryption envelope
(message_v4.rpmsg). Gmail only shows a "Read the message" stub. Until someone opened it,
downloaded the CSV and uploaded it, the Chase credit ("ORIG CO NAME:FIDELITY INVESTM…")
sat under Gifts missing.

So this module opens each new report the way a person would, over plain HTTP:
  1. follow the stub's outlook.office365.com/Encryption/retrieve.ashx link (session cookies +
     the message's itemID / anchor mailbox / sender);
  2. ask Microsoft for a one-time passcode (POST otp/Send), which it emails to the same mailbox;
  3. read the passcode with the CRM's own Gmail token for that mailbox, and verify it
     (POST otp/verify);
  4. fetch the decrypted message (GET mail/<itemID>) and download its CSV attachment.
These are the calls the portal's own page makes (its JS bundle). Microsoft doesn't document them,
so any change fails loudly here: the report is listed under "errors", the cron step exits 1, and
the Pull latest toast names it.

Each grant becomes a DAF gift, insert-only. The donation_id is DON-FID-<Grant Id>, the same id the
upload path writes, so a grant that was already uploaded by hand is skipped, never duplicated.
Before this import the team tagged each Fidelity credit to its donor by hand as a direct gift
(23 Oct and 28 Oct 2026). The reconcile never moves a donor-tagged credit under a platform, so a
gift added beside it would count twice. When the report names the same donor, the grant adopts the
credit instead: the gift keeps the team's account and the credit's receipt, and the credit becomes
an ordinary Fidelity deposit (adopted). Otherwise the credit is left as tagged and reported
(on_tagged_credit).
source = fidelity_email:<report no>. The CSV as decrypted is kept in GCS
(imports/fidelity/<report no>__<file>). A report that has been read is recorded in the changelog
(action "fidelity-report"), so it is decrypted once. Each decrypt costs one passcode email in the
inbox; re-reading it every run would cost one per run.

Linking to the Chase credit is the reconcile's job (reconcile_only.run, which ends with
stripe_api_import.settle_links()): it runs next in the money chain and in Pull latest. The gift's
period_end is its effective date, so it lands on the first Fidelity credit on or after that date.

Staging never runs it (GCS is read-only there and it would send passcode emails to a real inbox).

Run:  python fidelity_email_import.py [--days N] [--reconcile]
"""
from __future__ import annotations

import base64
import re
import sys
import time
import traceback
from urllib.parse import parse_qs, urlsplit

import org_config
import webdb

REPORT_QUERY = 'from:fcgf@fmr.com subject:"Grant Details Report"'
PASSCODE_QUERY = 'from:MicrosoftOffice365@messaging.microsoft.com subject:"one-time passcode"'
OME = "https://outlook.office365.com/encryption"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130 Safari/537.36")
DONE_ACTION = "fidelity-report"
# Reports older than this are left alone on a normal run: earlier grants were uploaded by hand, and
# each look costs a passcode email. A backfill passes --days.
LOOKBACK_DAYS = 45
PASSCODE_WAIT_S = 90


# ------------------------------------------------------------------ mailbox
def _gmail():
    """Gmail client for the AF USA mailbox, through the CRM's stored token (synced from GCS)."""
    import email_common
    import gmail_pull
    mailbox = org_config.get("fidelity_mailbox", "")   # token label: tokens/token_<label>.json
    for path, label in email_common.discover_user_tokens("token"):
        if mailbox and label == mailbox:
            return gmail_pull.connect(path)
    raise RuntimeError(f"No Gmail token for {mailbox!r} (org config fidelity_mailbox, "
                       f"tokens/token_{mailbox}.json): sign in to the CRM as that AF USA "
                       "mailbox's owner to authorise it")


def _texts(part: dict, mime: str):
    """Decoded bodies of every `mime` part under a Gmail message payload."""
    b = part.get("body", {})
    if part.get("mimeType") == mime and b.get("data"):
        yield base64.urlsafe_b64decode(b["data"]).decode("utf-8", "replace")
    for p in part.get("parts", []) or []:
        yield from _texts(p, mime)


def find_reports(svc, days: int = LOOKBACK_DAYS) -> list[dict]:
    """[{msg_id, report_no, date}] for each Grant Details Report email in the last `days`."""
    out, page = [], None
    while True:
        res = svc.users().messages().list(userId="me", q=f"{REPORT_QUERY} newer_than:{days}d",
                                          pageToken=page, maxResults=100).execute(num_retries=3)
        for m in res.get("messages", []):
            g = svc.users().messages().get(userId="me", id=m["id"], format="metadata",
                                           metadataHeaders=["Subject", "Date"]).execute(num_retries=3)
            h = {x["name"].lower(): x["value"] for x in g["payload"].get("headers", [])}
            no = re.search(r"\((\d+)\)", h.get("subject", ""))
            if no:
                out.append({"msg_id": m["id"], "report_no": no.group(1), "date": h.get("date", "")})
        page = res.get("nextPageToken")
        if not page:
            return out


def _portal_link(svc, msg_id: str) -> str:
    """The stub's "Read the message" link (retrieve.ashx)."""
    m = svc.users().messages().get(userId="me", id=msg_id, format="full").execute(num_retries=3)
    for html in _texts(m["payload"], "text/html"):
        for href in re.findall(r'href="([^"]+)"', html):
            if "retrieve.ashx" in href:
                return href.replace("&amp;", "&")
    raise RuntimeError(f"message {msg_id}: no encrypted-message link (not a Purview stub?)")


def _passcode(svc, since: float, used: set) -> str:
    """The passcode Microsoft emailed after `since` (epoch s). `used` holds passcode emails
    already spent this run, so back-to-back reports never reuse one."""
    deadline = time.time() + PASSCODE_WAIT_S
    while time.time() < deadline:
        time.sleep(5)
        res = svc.users().messages().list(userId="me", q=f"{PASSCODE_QUERY} after:{int(since) - 60}",
                                          maxResults=5).execute(num_retries=3)
        for m in res.get("messages", []):
            if m["id"] in used:
                continue
            full = svc.users().messages().get(userId="me", id=m["id"], format="full").execute(num_retries=3)
            if int(full.get("internalDate", 0)) < (since - 5) * 1000:
                continue
            body = " ".join(_texts(full["payload"], "text/plain")) or re.sub(
                r"<[^>]+>", " ", " ".join(_texts(full["payload"], "text/html")))
            code = re.search(r"passcode\D{0,200}?\b(\d{6,8})\b", body, re.S | re.I)
            if code:
                used.add(m["id"])
                return code.group(1)
    raise TimeoutError(f"no Microsoft passcode email within {PASSCODE_WAIT_S}s")


# ------------------------------------------------------------------ Purview portal
def decrypt(svc, link: str, used: set) -> list[tuple[str, bytes]]:
    """[(file name, bytes)] of the CSV attachments inside one encrypted message."""
    import requests
    s = requests.Session()
    s.headers["User-Agent"] = UA
    r = s.get(link, timeout=30)
    r.raise_for_status()
    q = {k: v[0] for k, v in parse_qs(urlsplit(r.url).query).items()}
    if "itemID" not in q:
        raise RuntimeError(f"portal login page had no itemID (landed on {urlsplit(r.url).path})")
    item, sender = q["itemID"], q.get("senderemailaddress", "")
    hdr = {"x-anchormailbox": q.get("anchorMailbox", "")}
    sent_at = time.time()
    s.post(f"{OME}/otp/Send/{item}/{sender}", headers=hdr, timeout=30).raise_for_status()
    code = _passcode(svc, sent_at, used)
    s.post(f"{OME}/otp/verify/{item}", timeout=30,
           headers={**hdr, "x-ms-e4e-otp-enteredpasscode": code,
                    "x-ms-e4e-otp-staysignedin": "false"}).raise_for_status()
    r = s.get(f"{OME}/mail/{item}", headers=hdr, timeout=60)
    r.raise_for_status()
    files = []
    for a in r.json().get("attachments") or []:
        if not (a.get("name") or "").lower().endswith(".csv"):
            continue
        f = s.get(f"{OME}/Attachment/{a['id']}?IsDownload=true", headers=hdr, timeout=60)
        f.raise_for_status()
        files.append((a["name"], f.content))
    if not files:
        raise RuntimeError("decrypted message has no CSV attachment")
    return files


# ------------------------------------------------------------------ donations
def done_reports() -> set:
    """Report numbers already read (changelog rows written by import_report)."""
    with webdb._conn() as c:
        return {r[0].removeprefix("fidelity-report:") for r in c.execute(
            "SELECT row_id FROM changelog WHERE action = ?", (DONE_ACTION,))}


RECEIPT_FIELDS = ("receipt_link", "receipt_no", "receipt_type", "receipt_sent_at",
                  "receipt_verified", "receipt_method", "receipt_donor")


def _tagged_credit(c, date: str, amount: float):
    """The Fidelity Chase credit (a dict) for `amount`, dated from 3 days before to 10 after the
    grants' effective date, that is already tagged to a donor as a direct gift; else None."""
    from datetime import date as _date, timedelta
    try:
        d = _date.fromisoformat(date[:10])
    except ValueError:
        return None
    r = c.execute(
        "SELECT d.*, IFNULL(a.account_name,'') AS tagged_name FROM donations d "
        "LEFT JOIN accounts a ON a.account_id = d.account_id WHERE d.platform = 'Chase' "
        "AND UPPER(IFNULL(d.bank_ref,'')) LIKE '%FIDELITY%' AND ABS(d.amount - ?) < 0.01 "
        "AND d.date BETWEEN ? AND ? AND IFNULL(d.account_id,'') <> '' "
        "AND d.tag_type IN ('Individual','Institution','Workplace-Match') ORDER BY d.date LIMIT 1",
        (amount, (d - timedelta(days=3)).isoformat(), (d + timedelta(days=10)).isoformat())).fetchone()
    if not r:
        return None
    cols = [x[0] for x in c.execute("SELECT * FROM donations LIMIT 0").description] + ["tagged_name"]
    return dict(zip(cols, r))


def _names_donor(tagged_name: str, row: dict) -> bool:
    """Whether the account the team tagged is the donor the report names: every word of the
    account's name appears in the report's donor (addressee) or fund name."""
    words = [w for w in re.findall(r"[a-z]+", tagged_name.lower()) if len(w) > 1]
    said = set(re.findall(r"[a-z]+", f"{row['donor_name']} {row['legal_entity']}".lower()))
    return bool(words) and all(w in said for w in words)


def import_report(text: str, report_no: str, filename: str) -> dict:
    """Insert each grant in one decrypted report as a DAF gift. Skipped: a grant already held
    (uploaded by hand, or an earlier report). A credit the team already tagged to the donor as
    a direct gift is adopted when the report names the same donor; otherwise it is only
    reported (on_tagged_credit). Records the report as read."""
    import fidelity_csv_import as F
    import gcs_sync
    from donations_ingest import build_match_indexes, match_donation
    rows = F.parse_csv(text)
    header = text.strip().splitlines()[0] if text.strip() else ""
    if "Grant Id" not in header:
        raise ValueError(f"{filename}: not a Fidelity grant CSV (no Grant Id column)")
    src = f"fidelity_email:{report_no}"
    now = webdb.now_iso()
    raw_blob = f"imports/fidelity/{report_no}__{re.sub(r'[^A-Za-z0-9._-]', '_', filename)}"
    raw_saved = gcs_sync.push_text(raw_blob, text)
    idx = build_match_indexes()
    inserted, held, on_credit, adopted = [], [], [], []
    with webdb._conn() as c:
        # Held already: under its own id (DON-FID-<id>, from either path) or as a legacy sheet row
        # whose notes name the grant ("Fidelity grant_id=<id>").
        have = {did.removeprefix("DON-FID-") for (did,) in c.execute(
            "SELECT donation_id FROM donations WHERE donation_id LIKE 'DON-FID-%'")}
        for (notes,) in c.execute("SELECT IFNULL(notes,'') FROM donations WHERE platform = 'Fidelity'"):
            have.update(re.findall(r"grant(?:_id)?=([^\s·]+)", notes))
        new = [(i, r) for i, r in enumerate(rows, start=2) if r["grant_id"] not in have]
        held = [f"DON-FID-{r['grant_id']}" for r in rows if r["grant_id"] in have]
        # One ACH group = one Chase credit.
        groups: dict[str, list] = {}
        for i, r in new:
            groups.setdefault(r["ach_group_id"] or r["date"], []).append((i, r))
        for grp in groups.values():
            built = []
            for i, r in grp:
                row = F.build_row(r, i, src, f"Fidelity report {report_no}", now)
                match_donation(row, idx)
                built.append(row)
            # Until this import the team tagged a Fidelity credit to its donor by hand, as a direct
            # gift (receipted on the credit). The reconcile never moves a donor-tagged credit under
            # a platform, so a gift added beside it would count the money twice. Adopt it instead:
            # the grant becomes the gift, keeping the team's account and the credit's receipt, and
            # the credit becomes an ordinary Fidelity deposit. Only for one grant naming the
            # tagged donor; anything else is left as tagged and reported.
            credit = _tagged_credit(c, grp[0][1]["date"], sum(r["amount"] for _, r in grp))
            if credit:
                if len(built) != 1 or not _names_donor(credit["tagged_name"], built[0]):
                    on_credit.append({"credit": credit["donation_id"], "account_id": credit["account_id"],
                                      "grants": [b["donation_id"] for b in built]})
                    continue
                row = built[0]
                row["account_id"] = credit["account_id"]
                row["contact_id"] = credit.get("contact_id") or row.get("contact_id") or ""
                for f in RECEIPT_FIELDS:
                    row[f] = credit.get(f) or ""
                if credit.get("tag_type") == "Workplace-Match":    # still the employer's match
                    for f in ("tag_type", "company", "employer_account_id"):
                        row[f] = credit.get(f) or ""
                blank = ", ".join(f"{f} = ''" for f in RECEIPT_FIELDS)
                c.execute(f"UPDATE donations SET account_id = '', contact_id = '', "
                          f"tag_type = 'Bank-Deposit', {blank} WHERE donation_id = ?",
                          (credit["donation_id"],))
                adopted.append({"credit": credit["donation_id"], "gift": row["donation_id"],
                                "account_id": credit["account_id"],
                                "moved": {f: credit.get(f) or "" for f in RECEIPT_FIELDS if credit.get(f)},
                                "was_tag": credit.get("tag_type") or ""})
            for row in built:
                cols = ",".join(row.keys())
                c.execute(f"INSERT INTO donations ({cols}) VALUES ({','.join('?' * len(row))})",
                          tuple(row.values()))
                inserted.append(row["donation_id"])
    for a in adopted:   # logged after the write commits (log_change opens its own connection)
        webdb.log_change("donations", a["credit"], "fidelity-adopted", "system",
                         [{"field": "account_id", "old": a["account_id"], "new": ""},
                          {"field": "tag_type", "old": a["was_tag"], "new": "Bank-Deposit"}]
                         + [{"field": f, "old": v, "new": ""} for f, v in a["moved"].items()])
        webdb.log("donations", a["gift"], "fidelity-adopted",
                  f"gift for {a['credit']}, which was tagged to {a['account_id']} by hand; "
                  f"took over its receipt {a['moved'].get('receipt_no') or '(none)'}", "system")
    if inserted:
        webdb.backfill_contact_ids(source_like=src)
    total = sum(r["amount"] for r in rows)
    webdb.log("donations", f"fidelity-report:{report_no}", DONE_ACTION,
              f"{filename}: {len(rows)} grant(s), ${total:,.2f}; inserted {len(inserted)}, "
              f"already held {len(held)}, adopted {', '.join(a['credit'] for a in adopted) or 'none'}, "
              f"left on a donor-tagged credit {', '.join(x['credit'] for x in on_credit) or 'none'}",
              "system")
    return {"report_no": report_no, "file": filename, "grants": len(rows), "amount": total,
            "inserted": inserted, "already_held": held, "adopted": adopted,
            "on_tagged_credit": on_credit, "raw_file": raw_blob if raw_saved else ""}


def run(days: int = LOOKBACK_DAYS, reconcile: bool = False) -> dict:
    """Read the oldest new Grant Details Report in the last `days` → DAF gifts. Returns
    {reports, inserted, already_read, waiting, imported: [...], errors: [...]} and, when the
    report failed, error (a one-line summary for the Pull latest toast). With reconcile=True,
    finishes with reconcile_only.run.

    One report per run: on 6 Nov 2026 the second passcode of a run never arrived, so the second
    report failed (and would have failed the money chain) while nothing was wrong. The others
    wait for the next run (`waiting`), six hours later or the next ⟳ Pull latest."""
    import gcs_sync
    if gcs_sync._read_only():
        return {"skipped": "staging: never sends passcode emails or writes imports"}
    svc = _gmail()
    done = done_reports()
    reports = find_reports(svc, days)
    todo = [r for r in reports if r["report_no"] not in done]
    todo.sort(key=lambda r: r["report_no"])
    used: set = set()
    imported, errors = [], []
    for rep in todo[:1]:
        try:
            for name, data in decrypt(svc, _portal_link(svc, rep["msg_id"]), used):
                imported.append(import_report(data.decode("utf-8-sig", "replace"),
                                              rep["report_no"], name))
        except Exception as e:  # noqa: BLE001 — reported in the result; the cron step exits 1
            traceback.print_exc()
            errors.append({"report_no": rep["report_no"], "date": rep["date"],
                           "error": f"{type(e).__name__}: {e}"})
    out = {"reports": len(reports), "already_read": len(reports) - len(todo),
           "waiting": len(todo[1:]),
           "inserted": sum(len(x["inserted"]) for x in imported),
           "imported": imported, "errors": errors}
    if errors:
        out["error"] = (f"{len(errors)} Fidelity report(s) could not be read: "
                        + "; ".join(f"{e['report_no']} ({e['error'][:80]})" for e in errors))
    if reconcile and out["inserted"]:
        import reconcile_only
        out["reconcile"] = reconcile_only.run()
    return out


if __name__ == "__main__":
    import json
    args = sys.argv[1:]
    n = int(args[args.index("--days") + 1]) if "--days" in args else LOOKBACK_DAYS
    res = run(days=n, reconcile="--reconcile" in args)
    print("fidelity_email_import:", json.dumps(
        {k: v for k, v in res.items() if k != "reconcile"}, default=str))
    sys.exit(1 if res.get("errors") else 0)
