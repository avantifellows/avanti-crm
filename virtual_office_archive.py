"""Auto-archive My Tax Filer / MyStartupCFO (now Numera) check & document attachments to Drive.

AF USA's outsourced finance ops (My Tax Filer — mytaxfiler.com — and MyStartupCFO's
virtual-office team, now Numera — numerafinance.com; see SENDERS) email scanned donor
CHECKS and supporting DOCUMENTS (grant letters, payout notices, W-9s, donor
guidelines) to the AF USA leads. This module sweeps every authorised inbox for
that correspondence, pulls each attachment ONCE, files it into

    "11 - Virtual Office" (AF USA shared drive)
        ├── Checks/       <- scanned/photographed checks
        └── Documents/    <- letters, payout summaries, forms, guidelines
        └── virtual_office_attachments.csv   <- index (chain link + gdrive link + body)

and maintains the CSV index. Runs 12-hourly as one idempotent step of
vm/cron/refresh_checks.sh (which then OCRs + enriches the checks).

IDEMPOTENCY — the whole point.
  Each uploaded file carries its attachment's sha256 in Drive `appProperties`.
  Every run lists what's already in Checks/ + Documents/, collects those hashes,
  and skips any attachment it has seen. So re-running never duplicates, and a new
  check emailed today lands tonight. (No local state — cron is stateless.)

CLASSIFICATION is best-effort and honest about it. My Tax Filer names files well
("… Check #199372 amount $18,000", "Summary of payouts", "W-9"), so the filename
keyword rule carries most cases; a PDF-content probe is the fallback only when the
name is uninformative ("noname", "image001", "scan"). Every row records HOW it was
classified so a human can spot-check the CSV. Manual corrections live in the small
OVERRIDE_DOCS / DROP_SHAS maps below (each sha commented with what it is).

Auth: Gmail = per-user OAuth tokens (email_common.discover_user_tokens, synced from
GCS in cron). Drive = the runner service account (write access to the AF USA shared
drive). Read-only on Gmail; writes only to the one Drive folder.

CLI:
    python virtual_office_archive.py            # dry run (no upload), prints plan
    python virtual_office_archive.py --upload    # file new attachments + update CSV
    python virtual_office_archive.py --upload --only-user name@example.org
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import html
import io
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from email.utils import getaddresses, parsedate_to_datetime, parseaddr

import drive_config
import email_common
import gmail_pull

# Addresses, or whole domains (Gmail's from:/to: match a bare domain). Whole domains, so a
# cheque from any of the team's addresses is caught, not only the shared inbox: My Tax Filer
# (Ronalen and colleagues) and Numera, MyStartupCFO's name since Oct 2026, whose
# virtualofficeservices@ moved to numerafinance.com.
SENDERS = ["mytaxfiler.com", "virtualofficeservices@mystartupcfo.com", "numerafinance.com"]
# Thread-based: any thread with a message FROM or TO either party — captures the
# whole exchange (AF's replies carry attachments too).
_ADDR_OR = " OR ".join(f"from:{s} OR to:{s}" for s in SENDERS)
QUERY = f"({_ADDR_OR})"
TARGET_FOLDER = drive_config.VIRTUAL_OFFICE
CSV_NAME = "virtual_office_attachments.csv"
# Google API calls retry transient network errors (googleapiclient retries SSL / connection
# errors and 5xx only when asked): one dropped connection used to kill the whole sweep
# (ssl.SSLEOFError, 31 Oct 2026), so nothing new was filed.
RETRIES = 3
CSV_FIELDS = ["File name", "Category", "Email date", "From", "To", "Subject",
              "Mailbox", "Also in mailboxes", "Classified by",
              "Email chain link", "GDrive link", "Email body"]

# --- classification signals ------------------------------------------------
_DOC_KW = ["letter", "guideline", "agreement", "w-9", "w9", "form", "statement",
           "acknowledg", "receipt", "report", "minutes", "resolution", "invoice",
           "guidance", "policy", "990", "tax", "donor", "payout", "summary",
           "notice", "gik", "gift-in-kind"]
_CHK_KW = ["check", "cheque"]
_UNINFORMATIVE = re.compile(r"^(noname|image\d+|scan|attachment|document|img[-_]?\d+|untitled)$", re.I)

# Manual corrections (rare). Keyed by attachment sha256; each line says what it is.
OVERRIDE_DOCS = {
    "d9a07b3bda9ae2c3696cd3fa9168c1c03d7ffd52fcb137c9c5ca2c46a863c207",  # Renaissance grant-letter notice
    "62baaeff8feca24cad0f09303b6367ee519b999d18b87994e35f789d0a36cda7",  # Our Change Foundation payout notice
    "0f4213c8e97cdaa27f23ca3ddced68f6cb2c71199d860b3b8086e6f3edf517ab",  # Our Change Foundation payout notice
}
OVERRIDE_CHECKS: set[str] = set()
# Junk that slips the inline-image filter (sender footer logos etc). Never upload.
DROP_SHAS = {
    "ef5cbf099981386011d90ead8ea29bff074d92cd6aac93af704c3e79d5255704",  # My Tax Filer footer logo (noname.png)
}


# --- Gmail helpers ---------------------------------------------------------
def _hdr(headers, name):
    for h in headers:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _walk(part):
    if part.get("parts"):
        for p in part["parts"]:
            yield from _walk(p)
    else:
        yield part


def _b64(data):
    return base64.urlsafe_b64decode(data + "===")


def _body_text(payload):
    plain, htmlbody = "", ""
    for p in _walk(payload):
        mt = p.get("mimeType", "")
        data = p.get("body", {}).get("data")
        if not data:
            continue
        if mt == "text/plain" and not plain:
            plain = _b64(data).decode("utf-8", "replace")
        elif mt == "text/html" and not htmlbody:
            htmlbody = _b64(data).decode("utf-8", "replace")
    if plain.strip():
        return plain.strip()
    if htmlbody:
        t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", htmlbody, flags=re.S | re.I)
        t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
        t = re.sub(r"</p>", "\n", t, flags=re.I)
        t = re.sub(r"<[^>]+>", "", t)
        return html.unescape(t).strip()
    return ""


def _is_attachment(part):
    """A real file attachment — not an inline signature image or tiny logo."""
    fn = part.get("filename") or ""
    body = part.get("body", {})
    if not fn or not body.get("attachmentId"):
        return False
    hdrs = {h["name"].lower(): h["value"].lower() for h in part.get("headers", [])}
    disp = hdrs.get("content-disposition", "")
    inline = disp.startswith("inline") or ("content-id" in hdrs and not disp.startswith("attachment"))
    mt = part.get("mimeType", "")
    size = body.get("size", 0) or 0
    if inline and mt.startswith("image/"):
        return False
    if mt.startswith("image/") and size < 15000:   # footer logo / icon
        return False
    return True


def _classify(fn, mime, subject, local_path, sha):
    """→ (category, how). Manual overrides win; then filename keywords; then, only
    for an uninformative filename, a PDF-content probe; else the subject."""
    if sha in OVERRIDE_DOCS:
        return "Document", "override"
    if sha in OVERRIDE_CHECKS:
        return "Check", "override"
    name = fn.lower()
    stem = os.path.splitext(name)[0]
    if any(k in name for k in _CHK_KW) and not any(k in name for k in _DOC_KW):
        return "Check", "filename"
    if any(k in name for k in _DOC_KW):
        return "Document", "filename"
    if _UNINFORMATIVE.match(stem) and mime == "application/pdf" and local_path and os.path.exists(local_path):
        try:
            txt = subprocess.run(["pdftotext", "-l", "2", local_path, "-"],
                                 capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
            low = txt.lower()
            if any(k in low for k in ["pay to the order", "void after", "routing", "endorse"]):
                return "Check", "content"
            if len(txt.strip()) < 60:      # image-only scan → check photo
                return "Check", "content"
            return "Document", "content"
        except (OSError, subprocess.SubprocessError):
            pass
    if mime.startswith("image/"):
        return "Check", "image"
    return ("Check", "subject") if any(k in subject.lower() for k in _CHK_KW) else ("Document", "subject")


def _sanitize(s):
    s = re.sub(r"[\r\n\t]+", " ", s or "")
    s = re.sub(r"[\\/:*?\"<>|]+", "-", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" .-")
    return s[:80]


# --- Drive helpers ---------------------------------------------------------
def _drive():
    """Runner SA Drive client. GOOGLE_SERVICE_ACCOUNT_JSON (cron/VM) or the local
    service_account.json (dev). Loud if neither is present."""
    import json
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    scopes = ["https://www.googleapis.com/auth/drive"]
    sa_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if sa_json:
        creds = service_account.Credentials.from_service_account_info(json.loads(sa_json), scopes=scopes)
    elif os.path.exists("service_account.json"):
        creds = service_account.Credentials.from_service_account_file("service_account.json", scopes=scopes)
    else:
        raise RuntimeError("no Drive credentials: set GOOGLE_SERVICE_ACCOUNT_JSON or provide service_account.json")
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _ensure_folder(drive, name, parent):
    q = (f"'{parent}' in parents and name='{name}' and "
         f"mimeType='application/vnd.google-apps.folder' and trashed=false")
    ex = drive.files().list(q=q, fields="files(id)", supportsAllDrives=True,
                            includeItemsFromAllDrives=True).execute(num_retries=RETRIES).get("files", [])
    if ex:
        return ex[0]["id"]
    return drive.files().create(
        body={"name": name, "mimeType": "application/vnd.google-apps.folder", "parents": [parent]},
        fields="id", supportsAllDrives=True).execute(num_retries=RETRIES)["id"]


def _filed(drive, folders: dict) -> list[dict]:
    """Every file in Checks/ + Documents/ that carries an attachment sha256 in its
    appProperties: {sha, id, name, link, category, ours}. `ours` = uploaded by this module
    (src=virtual-office-archive). Files predating the module lack the property; a one-time
    backfill sets them (see backfill_appproperties.py) so cron dedups cleanly."""
    out = []
    for cat, fid in folders.items():
        page = None
        while True:
            r = drive.files().list(
                q=f"'{fid}' in parents and trashed=false",
                fields="nextPageToken, files(id,name,appProperties,webViewLink)", pageSize=200,
                pageToken=page, supportsAllDrives=True, includeItemsFromAllDrives=True).execute(num_retries=RETRIES)
            for f in r.get("files", []):
                props = f.get("appProperties") or {}
                if props.get("sha256"):
                    out.append({"sha": props["sha256"], "id": f["id"], "name": f.get("name", ""),
                                "link": f.get("webViewLink", ""), "category": cat,
                                "ours": props.get("src") == "virtual-office-archive"})
            page = r.get("nextPageToken")
            if not page:
                break
    return out


def _missing_from_index(filed: list[dict], csv_rows: list[dict]) -> list[dict]:
    """Index rows for files this module filed that the CSV doesn't list. A run that died after
    uploading but before writing the CSV (31 Oct 2026, ssl.SSLEOFError) left such files: every
    later run saw their sha as filed and skipped them, so the cheque reader, which works from
    the CSV, never read them."""
    indexed = " ".join(r.get("GDrive link", "") for r in csv_rows)
    return [{"File name": f["name"], "Category": f["category"], "GDrive link": f["link"],
             "Classified by": "re-indexed: filed but missing from the index"}
            for f in filed if f["ours"] and f["id"] not in indexed]


def _load_csv(drive):
    """Existing CSV rows keyed by File name (for append-only update in place)."""
    ex = drive.files().list(
        q=f"'{TARGET_FOLDER}' in parents and name='{CSV_NAME}' and trashed=false",
        fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute(num_retries=RETRIES).get("files", [])
    if not ex:
        return None, []
    fid = ex[0]["id"]
    data = drive.files().get_media(fileId=fid, supportsAllDrives=True).execute(num_retries=RETRIES)
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
    rows = list(csv.DictReader(io.StringIO(text)))
    return fid, rows


def _write_csv(drive, csv_id, rows):
    from googleapiclient.http import MediaFileUpload
    rows = sorted(rows, key=lambda r: (r.get("Category", ""), r.get("Email date", "")))
    fd, tmp = tempfile.mkstemp(suffix=".csv")
    os.close(fd)
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in CSV_FIELDS})
    media = MediaFileUpload(tmp, mimetype="text/csv", resumable=False)
    if csv_id:
        f = drive.files().update(fileId=csv_id, media_body=media,
                                 fields="id,webViewLink", supportsAllDrives=True).execute(num_retries=RETRIES)
    else:
        f = drive.files().create(body={"name": CSV_NAME, "parents": [TARGET_FOLDER]},
                                 media_body=media, fields="id,webViewLink",
                                 supportsAllDrives=True).execute(num_retries=RETRIES)
    os.remove(tmp)
    return f.get("webViewLink")


# --- main entry ------------------------------------------------------------
def _sweep_mailbox(svc, email, known, seen_run, new_rows, stats, tmpdir, since_days=None):
    """One mailbox: every attachment on a thread to/from SENDERS that isn't filed yet
    becomes a new row (appended to new_rows). Raises on a failure the retries didn't
    absorb; run() records it for that mailbox and goes on to the next. `since_days` limits
    the sweep to threads with mail that recent (the routine runs); None reads every thread."""
    q = QUERY + (f" newer_than:{int(since_days)}d" if since_days else "")
    thread_ids, page = [], None
    while True:
        r = svc.users().threads().list(userId="me", q=q, maxResults=100, pageToken=page).execute(num_retries=RETRIES)
        thread_ids += [t["id"] for t in r.get("threads", [])]
        page = r.get("nextPageToken")
        if not page:
            break

    for tid in thread_ids:
        t = svc.users().threads().get(userId="me", id=tid, format="full").execute(num_retries=RETRIES)
        for m in t.get("messages", []):
            payload = m.get("payload", {})
            heads = payload.get("headers", [])
            atts = [p for p in _walk(payload) if _is_attachment(p)]
            if not atts:
                continue
            subject = _hdr(heads, "Subject")
            frm = parseaddr(_hdr(heads, "From"))[1].lower()
            to = ", ".join(e for _, e in getaddresses([_hdr(heads, "To")]) if e)
            try:
                dt = parsedate_to_datetime(_hdr(heads, "Date")).astimezone(timezone.utc)
            except Exception:  # noqa: BLE001
                dt = datetime.fromtimestamp(int(m.get("internalDate", "0")) / 1000, timezone.utc)
            date_s = dt.strftime("%Y-%m-%d")
            body = _body_text(payload)
            chain = f"https://mail.google.com/mail/u/0/#all/{tid}"

            for p in atts:
                fn = p["filename"]
                mime = p.get("mimeType", "application/octet-stream")
                a = svc.users().messages().attachments().get(
                    userId="me", messageId=m["id"], id=p["body"]["attachmentId"]).execute(num_retries=RETRIES)
                data = _b64(a["data"])
                sha = hashlib.sha256(data).hexdigest()
                if sha in DROP_SHAS:
                    stats["dropped"] += 1
                    continue
                if sha in known:
                    stats["skipped_known"] += 1
                    continue
                if sha in seen_run:
                    if email not in seen_run[sha]["_also"]:
                        seen_run[sha]["_also"].append(email)
                    continue
                ext = os.path.splitext(fn)[1] or {"image/jpeg": ".jpg", "image/png": ".png",
                                                   "application/pdf": ".pdf"}.get(mime, "")
                local = os.path.join(tmpdir, sha + ext)
                with open(local, "wb") as fh:
                    fh.write(data)
                cat, how = _classify(fn, mime, subject, local, sha)
                name = _sanitize(f"{date_s} - {subject} - {os.path.splitext(fn)[0]}") + ext
                row = {"File name": name, "Category": cat, "Email date": date_s,
                       "From": frm, "To": to, "Subject": subject, "Mailbox": email,
                       "Also in mailboxes": "", "Classified by": how,
                       "Email chain link": chain, "GDrive link": "", "Email body": body,
                       "_sha": sha, "_ext": ext, "_local": local, "_also": []}
                seen_run[sha] = row
                new_rows.append(row)
                stats["new"] += 1


# Every run used to read every thread these senders ever sent and download every attachment to
# hash it — 17 minutes, twice a day, for 0 new files (job_runs, 22 Nov 2026). Routine runs now
# read the last ROUTINE_DAYS; a full sweep (Sundays, or since_days=None) still catches anything
# that slipped through, such as a mailbox whose token was down for longer than that.
ROUTINE_DAYS = 14


def run(upload=False, only_user=None, since_days=None):
    """Sweep inboxes → file new check/document attachments → update the CSV index.
    Returns a summary dict. Reads Gmail (per-user OAuth); writes only the one Drive
    folder. Idempotent: dedups on attachment sha256 stored in Drive appProperties.
    since_days: only threads with mail in the last N days (None = all of them)."""
    email_common.sync_tokens_from_gcs("token")   # no-op without AVANTI_GCS_BUCKET

    drive = _drive()
    folders = {"Check": _ensure_folder(drive, "Checks", TARGET_FOLDER),
               "Document": _ensure_folder(drive, "Documents", TARGET_FOLDER)}
    filed = _filed(drive, folders) if upload else []
    known = {f["sha"] for f in filed}
    csv_id, csv_rows = _load_csv(drive)
    have_names = {r["File name"] for r in csv_rows}

    tokens = email_common.discover_user_tokens("token")
    if only_user:
        tokens = [(p, l) for p, l in tokens if only_user in l]

    seen_run = {}          # sha -> row, within this run (identical bytes across boxes)
    new_rows = []
    errors = []
    stats = {"mailboxes": 0, "new": 0, "skipped_known": 0, "dropped": 0}
    tmpdir = tempfile.mkdtemp(prefix="voa_")

    for token_path, label in tokens:
        try:
            svc = gmail_pull.connect(token_path)
            email = svc.users().getProfile(userId="me").execute(num_retries=RETRIES).get("emailAddress", label)
        except Exception as e:  # noqa: BLE001 — a dead token must not kill the sweep
            errors.append({"mailbox": label, "error": f"{type(e).__name__}: {str(e)[:150]}"})
            continue
        stats["mailboxes"] += 1
        try:
            _sweep_mailbox(svc, email, known, seen_run, new_rows, stats, tmpdir, since_days)
        except Exception as e:  # noqa: BLE001 — recorded + logged; the other mailboxes still run
            import traceback
            traceback.print_exc()
            errors.append({"mailbox": label, "error": f"{type(e).__name__}: {str(e)[:150]}"})

    # collapse collisions in the NEW batch, and against names already in the CSV
    used = dict.fromkeys(have_names, 1)
    for r in new_rows:
        n = r["File name"]
        if n in used:
            used[n] += 1
            base, ext = os.path.splitext(n)
            r["File name"] = f"{base} ({used[n]}){ext}"
        else:
            used[n] = 1

    if upload:
        from googleapiclient.http import MediaFileUpload
        for r in new_rows:
            r["Also in mailboxes"] = "; ".join(r["_also"])
            media = MediaFileUpload(r["_local"], resumable=False)
            try:
                f = drive.files().create(
                    body={"name": r["File name"], "parents": [folders[r["Category"]]],
                          "appProperties": {"sha256": r["_sha"], "src": "virtual-office-archive"}},
                    media_body=media, fields="id,webViewLink", supportsAllDrives=True).execute(num_retries=RETRIES)
                r["GDrive link"] = f["webViewLink"]
            except Exception as e:  # noqa: BLE001 — logged + reported; the rest still upload and index
                import traceback
                traceback.print_exc()
                errors.append({"file": r["File name"], "error": f"{type(e).__name__}: {str(e)[:150]}"})
        # Index what uploaded, plus anything an earlier, interrupted run filed but never indexed.
        add = [{k: r.get(k, "") for k in CSV_FIELDS} for r in new_rows if r.get("GDrive link")]
        healed = _missing_from_index(filed, csv_rows)
        stats["reindexed"] = len(healed)
        if add or healed:
            merged = csv_rows + [{k: h.get(k, "") for k in CSV_FIELDS} for h in healed] + add
            stats["csv"] = _write_csv(drive, csv_id, merged)

    stats["window"] = f"last {since_days}d" if since_days else "all mail"
    stats["errors"] = errors
    stats["new_files"] = [(r["Category"], r["File name"], r["Classified by"]) for r in new_rows]
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--upload", action="store_true", help="actually file + update CSV (default: dry run)")
    ap.add_argument("--only-user", default=None, help="restrict to one token slug/email substring")
    args = ap.parse_args()
    res = run(upload=args.upload, only_user=args.only_user)
    print(f"\n=== virtual-office-archive: {res['new']} new "
          f"({res['skipped_known']} already archived, {res['dropped']} junk dropped) "
          f"across {res['mailboxes']} mailbox(es) ===")
    for cat, name, how in res["new_files"]:
        print(f"  [{cat:8}] {name}   (by {how})")
    for e in res["errors"]:
        print(f"  ! {e['mailbox']}: {e['error']}")
    if res.get("csv"):
        print(f"CSV → {res['csv']}")


if __name__ == "__main__":
    main()
