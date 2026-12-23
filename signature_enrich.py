"""Fill a contact's blank title, organisation, LinkedIn, phone and location from their email signature.

WHY. Contacts made from email (promoteDiscoveries) or from calendar meetings arrive with a name and
an address and nothing else: one contact sat for three weeks as a bare name although every
email she sent said "Corporate Philanthropy Manager, <her firm>" under it. 3,745 of 4,294 live contacts
had no job title in Oct 2026.

HOW. Only emails the CRM already keeps are read: the `emails` rows the nightly pull stored and matched to
an account (Dec 2026; before that this searched every inbox with `from:`). For each contact: take the
newest such email they sent, open that one message by its id in the inbox it was stored from, cut the
quoted history, keep only the last lines (the signature), and ask the model for the fields in it. The
message has to be opened because the CRM stores Gmail's preview, not the body. Several signatures go to
the model per call.

PRIVACY. The body is read in memory for that moment only. Nothing of it is stored: only the fields the
model returns, on the contact, plus a row in `signature_checks` recording that the address was looked
at and when. A phone goes to `contact_phones` (admin-only), never onto the shared contact row.

NEVER OVERWRITES. Only blank fields are filled; anything a person typed stays. Every write is logged to
the change log as user `signature`.

Runs nightly (vm/cron/tasks/signature_enrich.sh): contacts created in the last few days first, then a
capped slice of the backlog, newest correspondents first. An address is re-checked only after
RECHECK_DAYS, so the backlog drains rather than repeating.

    python signature_enrich.py --dry-run --limit 20     # print what it would fill
    python signature_enrich.py --limit 60               # write
"""
from __future__ import annotations

import argparse
import base64
import html
import logging
import re
from datetime import datetime, timedelta, timezone

import webdb

USER = "signature"
RECHECK_DAYS = 120
SIG_LINES = 14            # a signature lives in the last lines of the new text
SIG_CHARS = 900
FIELDS = ("full_name", "job_title", "organisation", "linkedin", "phone", "location_note")

DDL = ("CREATE TABLE IF NOT EXISTS signature_checks ("
       "email TEXT PRIMARY KEY, checked_at TEXT, found TEXT, fields TEXT)")

# Where the reply ends and the quoted thread begins.
_QUOTE_START = re.compile(
    r"^(On .{5,200} wrote:\s*$|-{2,} ?Original Message ?-{2,}|_{10,}\s*$|From: .+@.+|"
    r"Sent from my (iPhone|iPad|Android|phone)|Get Outlook for )", re.I)
_LINKEDIN = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[A-Za-z0-9_%\-]+/?", re.I)


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


# ---------------------------------------------------------------- reading one message
def _plain_text(payload: dict) -> str:
    """The message's text/plain part, else its text/html part with tags stripped."""
    plain, htm = [], []

    def walk(p):
        mt = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if data and mt in ("text/plain", "text/html"):
            txt = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            (plain if mt == "text/plain" else htm).append(txt)
        for sp in p.get("parts") or []:
            walk(sp)

    walk(payload or {})
    if plain:
        return plain[0]
    if htm:
        t = re.sub(r"(?is)<(script|style).*?</\1>", " ", htm[0])
        t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", t)
        return html.unescape(re.sub(r"<[^>]+>", " ", t))
    return ""


def signature_block(body: str) -> str:
    """The last lines of the sender's own text: quoted history and '>' lines removed."""
    keep = []
    for line in (body or "").replace("\r", "").split("\n"):
        if _QUOTE_START.match(line.strip()):
            break
        if re.match(r"^\s*wrote:\s*$", line) and keep and keep[-1].lstrip().startswith("On "):
            keep.pop()                     # "On <date>, <name> <addr>" wrapped onto two lines
            break
        if line.lstrip().startswith(">"):
            continue
        keep.append(line.rstrip())
    lines = [l for l in keep if l.strip()]
    return "\n".join(lines[-SIG_LINES:])[-SIG_CHARS:]


COPIES = 3               # stored emails to try per person: the newest may be a one-line phone reply


def find_signature(service, stored: list[tuple[str, str]], email: str) -> str:
    """The signature from the newest stored email `email` sent ("" if none). `stored` is
    [(mailbox, message id)], newest first; `service(mailbox)` is that inbox, or None."""
    for box, mid in stored[:COPIES]:
        svc = service(box)
        if svc is None:
            continue
        try:
            m = svc.users().messages().get(userId="me", id=mid, format="full").execute()
            sig = signature_block(_plain_text(m.get("payload") or {}))
            if sig:
                return sig
        except Exception as e:  # noqa: BLE001 — one message (deleted since, say) must not stop the others
            logging.warning("[signature] %s: %s", email, str(e)[:160])
    return ""


# ---------------------------------------------------------------- the model
def parse_signatures(batch: list[dict]) -> dict:
    """[{email, name, signature}] -> {email: {field: value}} for the fields actually in the text."""
    import llm_utils
    listing = "\n\n".join(
        f'### {b["email"]} (name: {b.get("name") or "?"})\n{b["signature"]}' for b in batch)
    prompt = (
        "Below are the last lines of emails people sent us, one block per sender. For each sender, "
        "read ONLY that sender's own signature and return what it states about them: name (their "
        "full name as they sign it), job_title, "
        "organisation, linkedin (a linkedin.com/in/ URL), phone, location (city, and country if "
        "given). Ignore anyone else's details that appear (a colleague, a quoted reply, an Avanti "
        "Fellows staff signature). If a field is not written in the signature, return an empty "
        "string - never guess, never infer an organisation from the email domain.\n\n"
        f"{listing}\n\n"
        'Reply ONLY with a JSON array: [{"email":"...","name":"","job_title":"","organisation":"",'
        '"linkedin":"","phone":"","location":""}]')
    try:
        text = llm_utils.llm_complete("You extract contact details from email signatures. JSON only.",
                                      prompt, max_tokens=3000)
    except Exception as e:  # noqa: BLE001
        logging.warning("[signature] model call failed: %s", str(e)[:200])
        return {}
    out = {}
    for it in llm_utils.parse_json_list(text, tag="signature"):
        if not isinstance(it, dict):
            continue
        em = str(it.get("email") or "").strip().lower()
        vals = {"full_name": it.get("name"), "job_title": it.get("job_title"), "organisation": it.get("organisation"),
                "linkedin": it.get("linkedin"), "phone": it.get("phone"),
                "location_note": it.get("location")}
        vals = {k: str(v).strip()[:160] for k, v in vals.items() if v and str(v).strip()}
        li = _LINKEDIN.search(vals.get("linkedin", ""))
        if "linkedin" in vals and not li:
            vals.pop("linkedin")                     # only a real profile URL
        elif li:
            u = li.group(0)
            vals["linkedin"] = u if u.lower().startswith("http") else "https://" + u
        if em:
            out[em] = vals
    return out


# ---------------------------------------------------------------- writing
def apply(cid: str, found: dict, dry_run: bool = False) -> dict:
    """Fill the contact's BLANK fields from `found`; returns {field: value} actually written."""
    import contact_phones
    import server
    with webdb._conn() as c:
        row = c.execute("SELECT * FROM contacts WHERE contact_id = ?", (cid,)).fetchone()
    if row is None:
        return {}
    row = dict(row)
    todo = {k: v for k, v in found.items()
            if k not in ("phone", "full_name") and v and not str(row.get(k) or "").strip()}
    # A name only replaces one that is blank or is just the email address ("avery@example..."),
    # and only with something that looks like a name - never a person's typed name.
    cur = str(row.get("full_name") or "").strip()
    new = str(found.get("full_name") or "").strip()
    if new and "@" not in new and len(new.split()) >= 2 and (not cur or "@" in cur
                                                              or cur.lower() == str(row.get("primary_email") or "").lower()):
        todo["full_name"] = new
    phone = found.get("phone", "")
    if phone:
        contact_phones.ensure_table()
        with webdb._conn() as c:
            have = c.execute("SELECT phone FROM contact_phones WHERE contact_id = ?", (cid,)).fetchone()
        if have and (have[0] or "").strip():
            phone = ""                                   # a number is already on file - keep it
    if dry_run or not (todo or phone):
        return {**todo, **({"phone": "(set)"} if phone else {})}
    if todo:
        # Through saveRecord, the path the form uses: full record from getFormConfig, blanks filled.
        cfg = server.getFormConfig(USER, "Contacts", cid)
        vals = {f["name"]: (f.get("value") if f.get("value") is not None else "")
                for f in cfg["fields"] if not f.get("auto")}
        if vals.get("full_name") != row.get("full_name"):
            raise RuntimeError(f"form for {cid} does not match the contact row")
        for k in ("full_name", "job_title", "linkedin", "location_note"):
            if k in todo:
                vals[k] = todo[k]
        server.saveRecord(USER, {"table": "Contacts", "values": vals, "rowNum": cid})
        if "organisation" in todo:   # organisation is not a form field; it is inline-editable
            server.setInlineField(USER, "contact", cid, "organisation", todo["organisation"])
    if phone:
        contact_phones.store(cid, phone, USER)
    return {**todo, **({"phone": "(set)"} if phone else {})}


# ---------------------------------------------------------------- the nightly run
def _due(limit: int, recent_days: int) -> list[dict]:
    """Contacts with a stored donor email from them: new ones first, then backlog by latest email; skips
    addresses checked within RECHECK_DAYS and ones with every field already filled."""
    ensure_table()
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=recent_days)).strftime("%Y-%m-%d")
    recheck = (now - timedelta(days=RECHECK_DAYS)).strftime("%Y-%m-%d")
    with webdb._conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT c.contact_id, c.full_name, lower(c.primary_email) AS email, c.created_at "
            "FROM contacts c LEFT JOIN signature_checks s ON s.email = lower(c.primary_email) "
            "WHERE IFNULL(c.archived,'') = '' AND IFNULL(c.primary_email,'') LIKE '%@%' "
            "  AND (IFNULL(c.job_title,'') = '' OR IFNULL(c.organisation,'') = '' OR IFNULL(c.linkedin,'') = '' "
            "       OR IFNULL(c.full_name,'') = '' OR c.full_name LIKE '%@%') "
            "  AND (s.email IS NULL OR s.checked_at < ?)", (recheck,))]
        stored: dict[str, list] = {}
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='emails'").fetchone():
            for r in c.execute("SELECT lower(sender), ts, viewing_user, message_id FROM emails "
                               "WHERE IFNULL(is_sent,0) = 0 AND IFNULL(matched_account_ids,'') <> '' ORDER BY ts DESC"):
                stored.setdefault(r[0], []).append((r[1], r[2], r[3]))
    rows = [{**r, "stored": [(box, mid) for _, box, mid in stored[r["email"]]], "last": str(stored[r["email"]][0][0])}
            for r in rows if r["email"] in stored
            and not r["email"].endswith(("@avantifellows.org", "@avantifellowsusa.org"))]
    new = sorted([r for r in rows if str(r.get("created_at") or "") >= since],
                 key=lambda r: str(r.get("created_at") or ""), reverse=True)
    old = sorted([r for r in rows if str(r.get("created_at") or "") < since], key=lambda r: r["last"], reverse=True)
    return (new + old)[:limit]


def run(limit: int = 60, recent_days: int = 3, dry_run: bool = False, batch: int = 8) -> dict:
    import email_common
    import gmail_pull
    paths = {label: path for path, label in email_common.discover_user_tokens("token")}
    opened: dict = {}

    def service(box):
        if box not in opened:
            opened[box] = None
            try:
                if box in paths:
                    opened[box] = gmail_pull.service_from_user_token(paths[box])
            except Exception as e:  # noqa: BLE001
                logging.warning("[signature] token %s unusable: %s", box, str(e)[:120])
        return opened[box]

    due = _due(limit, recent_days)
    stats = {"looked": 0, "signature": 0, "filled": 0, "fields": 0, "errors": 0, "examples": []}
    for i in range(0, len(due), batch):
        chunk, sigs = due[i:i + batch], []
        for r in chunk:
            stats["looked"] += 1
            sig = find_signature(service, r["stored"], r["email"])
            if sig:
                sigs.append({"email": r["email"], "name": r["full_name"], "signature": sig, "cid": r["contact_id"]})
        parsed = parse_signatures(sigs) if sigs else {}
        stats["signature"] += len(sigs)
        now = webdb.now_iso()
        for r in chunk:
            got = parsed.get(r["email"], {})
            try:
                wrote = apply(r["contact_id"], got, dry_run=dry_run) if got else {}
            except Exception:  # noqa: BLE001 — logged with its trace and counted; one bad
                # contact must not stop the nightly chain (a failed step aborts the steps after it)
                logging.exception("[signature] writing %s failed", r["contact_id"])
                stats["errors"] += 1
                continue
            if wrote:
                stats["filled"] += 1
                stats["fields"] += len(wrote)
                if len(stats["examples"]) < 15:
                    stats["examples"].append(f'{r["full_name"]} <{r["email"]}>: {wrote}')
            if not dry_run:
                with webdb._conn() as c:
                    c.execute("INSERT OR REPLACE INTO signature_checks (email, checked_at, found, fields) "
                              "VALUES (?,?,?,?)", (r["email"], now, "1" if got else "",
                                                   ",".join(sorted(wrote))))
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--recent-days", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    print("[signature]", run(limit=a.limit, recent_days=a.recent_days, dry_run=a.dry_run))


if __name__ == "__main__":
    main()
