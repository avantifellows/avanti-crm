"""Link a receipt to a gift: pick a scanned receipt already filed, or upload one (grant redesign PR 6).

Akshay, Dec 2026: "Link a gift" means linking an existing scanned receipt or uploading one. A
gift points at its receipt PDF with `donations.receipt_link`, a Drive URL (gift_receipts.py
streams it to staff and donors). Until now only the nightly jobs set it: the 80G match for
AF India (india_80g_receipts.py) and receipt generation for AF USA (server._file_receipt_pdf).

  receiptCandidates(donation_id)   scanned receipts in the gift's entity archive that no gift
                                   links to yet, those naming the same account or amount first
  attachReceipt(donation_id, file_id)
                                   point the gift at one of those candidates
  uploadReceipt(donation_id, fileData, filename)
                                   file a PDF or photo in the archive's folder for the gift's
                                   year, then point the gift at it

WHERE SCANNED RECEIPTS ARE: RECEIPT_SOURCES below, the one list. It names the archives the
receipt code already files into and matches from (drive_config.RECEIPTS): the AF India 80G
receipts in the Finance drive, one folder per Indian financial year with an "Unmatched"
subfolder (india_80g_receipts.file_pdf), and the AF USA receipts archive in the AF USA drive,
one folder per calendar year (server._file_receipt_pdf). Receipts the team keeps only in donor
folders are not in it. OPEN QUESTION for Akshay: confirm these are the folders that count.

A file counts as "not linked" when no gift's receipt_link or ack_receipt_link points at it.
An AF India 80G receipt the nightly job matched is already its own gift row with the link set,
so it is not offered again: that receipt is that gift's.

Writes are editor-only and logged (changelog, one row per link). A gift that already has a
receipt is refused unless `replace` is passed, so nothing is overwritten by accident. On
staging uploads are refused: the archives are prod's, as india_80g_receipts already rules.
Nothing here reads inside a PDF: an 80G receipt carries the donor's PAN and address.
"""
from __future__ import annotations

import base64
import os
import re
from datetime import date

import webdb

# The receipt archives that count as "scanned receipts", per entity. Root folder and drive come
# from drive_config.RECEIPTS (one place for Drive ids); this says how each archive is laid out.
RECEIPT_SOURCES = {
    "AF India": {
        "key": "india_80g",
        "label": "AF India 80G receipts (Finance drive, 05. 80G Receipts)",
        "filed_by": "india_80g_receipts.py",
        "subfolders": ("Unmatched",),        # india_80g_receipts.UNMATCHED
    },
    "AF USA": {
        "key": "usa_archive",
        "label": "AF USA receipts archive (AF USA drive, Donation Receipts)",
        "filed_by": "server._file_receipt_pdf, receipt_queue.py",
        "subfolders": (),
    },
}

MAX_BYTES = 15 * 1024 * 1024
_TYPES = ((b"%PDF", "application/pdf", ".pdf"), (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
          (b"\x89PNG", "image/png", ".png"))
_FOLDER = "application/vnd.google-apps.folder"
_NUM = re.compile(r"(?<![\d.])\d[\d,]*(?:\.\d+)?")


class UserError(ValueError):
    """A bad input the caller can fix: shown to them as is."""


def _editor(user) -> None:
    import server  # late: server imports this module
    if not server._is_editor(user):
        raise PermissionError("Only an editor can link a receipt to a gift")


def _gift(donation_id) -> dict:
    d = webdb.one("donations", "donation_id", str(donation_id or "").strip())
    if not d:
        raise UserError(f"gift {donation_id!r} not found")
    return d


def _source(d: dict) -> tuple[dict, str, str]:
    import drive_config
    ent = d.get("entity") or ""
    src = RECEIPT_SOURCES.get(ent)
    target = drive_config.receipts_target(ent)
    if not src or not target:
        raise UserError(f"no receipt archive for entity {ent or '(none)'}")
    return src, target[0], target[1]


def year_folders(d: dict) -> list[str]:
    """The archive's folder names for the gift's year and the year after (a receipt can be
    issued after the money came in): AF India "FY 2026-27" (india_80g_receipts.file_pdf),
    AF USA "2026" (server._file_receipt_pdf)."""
    try:
        dt = date.fromisoformat(str(d.get("date") or "")[:10])
    except ValueError:
        dt = date.today()
    if (d.get("entity") or "") == "AF India":
        fy = dt.year + (1 if dt.month >= 4 else 0)          # the end year, as fyNN columns use
        return [f"FY {y - 1}-{y % 100:02d}" for y in (fy, fy + 1)]
    return [str(dt.year), str(dt.year + 1)]


def _list(svc, parent: str, drive_id: str) -> list[dict]:
    out, token = [], None
    while True:
        r = svc.files().list(q=f"'{parent}' in parents and trashed = false", corpora="drive", driveId=drive_id,
                             includeItemsFromAllDrives=True, supportsAllDrives=True, pageSize=500,
                             fields="nextPageToken, files(id, name, mimeType, webViewLink, modifiedTime)",
                             **({"pageToken": token} if token else {})).execute()
        out += r.get("files", [])
        token = r.get("nextPageToken")
        if not token:
            return out


def _link(f: dict) -> str:
    return f.get("webViewLink") or f"https://drive.google.com/file/d/{f['id']}/view"


def linked_file_ids() -> set:
    """Drive file ids some gift already points at, as its receipt or its acknowledgment."""
    import gift_receipts
    ids = set()
    for d in webdb.rows("donations"):
        for col in ("receipt_link", "ack_receipt_link"):
            fid = gift_receipts.file_id({"receipt_link": d.get(col) or ""})
            if fid:
                ids.add(fid)
    return ids


def _archive_files(d: dict) -> list[dict]:
    """The files in the gift's year folders (and their subfolders) of its entity's archive."""
    import server
    src, drive_id, root = _source(d)
    svc = server._drive_svc()
    want = year_folders(d)
    folders = [(f["id"], f["name"]) for f in _list(svc, root, drive_id)
               if f.get("mimeType") == _FOLDER and f.get("name") in want]
    files = []
    for fid, name in folders:
        for f in _list(svc, fid, drive_id):
            if f.get("mimeType") == _FOLDER:
                if f.get("name") in src["subfolders"]:
                    files += [dict(x, folder=f"{name} › {f['name']}") for x in _list(svc, f["id"], drive_id)
                              if x.get("mimeType") != _FOLDER]
            else:
                files.append(dict(f, folder=name))
    return files


def _matches(f: dict, d: dict, by_receipt_no: dict) -> list[str]:
    """Why this file looks like the gift's receipt: 'amount', 'account', 'date'."""
    name = f.get("name") or ""
    amt = float(d.get("amount") or 0)
    why = []
    m = re.match(r"(AF[- ]?(?:RP)?\d+) (20\d\d)-(\d\d)\.", name, re.I)
    known = by_receipt_no.get(f"{m.group(1).upper()}/{m.group(2)[2:]}-{m.group(3)}") if m else None
    nums = [float(n.replace(",", "")) for n in _NUM.findall(re.sub(r"^\d{4}-\d{2}-\d{2}", "", name))]
    if known and amt and abs(float(known.get("amount") or 0) - amt) <= amt * 0.005:
        why.append("amount")
    elif amt and any(abs(n - amt) <= amt * 0.005 for n in nums if n >= 100):
        why.append("amount")
    acct = (d.get("account_name") or "").lower()
    if (known and known.get("account_id") and known.get("account_id") == d.get("account_id")) or \
            any(w in name.lower() for w in re.findall(r"[a-z]{4,}", acct)):
        why.append("account")
    if name[:10] == str(d.get("date") or "")[:10]:
        why.append("date")
    return why


def candidates(d: dict) -> list[dict]:
    linked = linked_file_ids()
    by_no = {r.get("receipt_no"): r for r in webdb.rows("donations", "IFNULL(receipt_no,'')<>''")}
    out = []
    for f in _archive_files(d):
        if f["id"] in linked:
            continue
        why = _matches(f, d, by_no)
        out.append({"file_id": f["id"], "name": f.get("name") or "", "folder": f.get("folder") or "",
                    "link": _link(f), "modified": str(f.get("modifiedTime") or "")[:10], "matches": why,
                    "strong": "amount" in why or "account" in why})
    return sorted(out, key=lambda c: (-len(c["matches"]), c["name"]))


def receiptCandidates(user, donation_id):
    """Scanned receipts not yet linked to any gift, from the gift's entity archive
    (RECEIPT_SOURCES) for the gift's year: [{file_id, name, folder, link, matches, strong}],
    those naming the same amount or account first. Editors only (the archives are finance's)."""
    _editor(user)
    d = _gift(donation_id)
    src, _, _ = _source(d)
    return {"donation_id": d["donation_id"], "source": src["label"], "folders": year_folders(d),
            "has_receipt": bool(d.get("receipt_link")), "candidates": candidates(d)}


def _set_link(user, d: dict, link: str, replace) -> dict:
    old = d.get("receipt_link") or ""
    if old and not replace:
        raise UserError("this gift already has a receipt; pass replace to change it")
    if old != link:
        webdb.update_fields("donations", "donation_id", d["donation_id"], {"receipt_link": link})
        webdb.log_change("donations", d["donation_id"], "edit", user,
                         [{"field": "receipt_link", "old": old, "new": link}])
    return {"ok": True, "donation_id": d["donation_id"], "receipt_link": link}


def attachReceipt(user, donation_id, file_id, replace=False):
    """Point a gift at a scanned receipt from receiptCandidates: it must be in the gift's archive
    for its year and linked to no other gift. Sets donations.receipt_link."""
    _editor(user)
    d = _gift(donation_id)
    fid = str(file_id or "").strip()
    pick = next((c for c in candidates(d) if c["file_id"] == fid), None)
    if not pick:
        raise UserError("that receipt is not one of this gift's candidates "
                        "(another gift has it, or it is not in the archive for this gift's year)")
    return _set_link(user, d, pick["link"], replace)


def _decode(fileData) -> tuple[bytes, str, str]:
    raw = str(fileData or "").strip()
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    try:
        data = base64.b64decode(raw, validate=True)
    except ValueError:
        raise UserError("could not read the upload") from None
    if not data:
        raise UserError("the file is empty")
    if len(data) > MAX_BYTES:
        raise UserError("the file is over 15 MB")
    for magic, mime, ext in _TYPES:
        if data.startswith(magic):
            return data, mime, ext
    raise UserError("a receipt must be a PDF, JPEG or PNG")


def upload_name(d: dict, ext: str) -> str:
    """AF India with a receipt number: the name equant uses ("AF027 2026-27.pdf"). Otherwise
    the AF USA archive's pattern: "<date>_<account>_<amount><ext>"."""
    no = d.get("receipt_no") or ""
    if (d.get("entity") or "") == "AF India" and re.match(r"^AF-?(RP)?\d+/\d\d-\d\d$", no):
        import india_80g_receipts
        return india_80g_receipts.canonical_filename(no)[:-4] + ext
    who = re.sub(r"[^A-Za-z0-9]+", "-", d.get("account_name") or "gift").strip("-")[:60] or "gift"
    amt = float(d.get("amount") or 0)
    return f"{str(d.get('date') or '')[:10]}_{who}_{(d.get('currency') or '').upper()}{amt:.0f}{ext}"


def uploadReceipt(user, donation_id, fileData, filename="", replace=False):
    """File an uploaded receipt (PDF, JPEG or PNG, base64 or a data: URL) in the gift's entity
    archive, in the folder for the gift's year, and point the gift at it. Refused on staging:
    the archives are prod's."""
    _editor(user)
    d = _gift(donation_id)
    if d.get("receipt_link") and not replace:
        raise UserError("this gift already has a receipt; pass replace to change it")
    if os.environ.get("AVANTI_ENV") == "staging":
        raise UserError("uploads are off on staging: the receipt archives are prod's")
    src, drive_id, root = _source(d)
    data, mime, ext = _decode(fileData)
    import io

    from googleapiclient.http import MediaIoBaseUpload

    import server
    svc = server._drive_rw_svc()
    folder = server._rw_folder(svc, year_folders(d)[0], root, {}, drive_id=drive_id)
    f = svc.files().create(
        body={"name": upload_name(d, ext), "parents": [folder],
              "appProperties": {"crm_receipt_upload": d["donation_id"]},
              "description": f"Uploaded in the CRM for gift {d['donation_id']}"
                             + (f" ({os.path.basename(str(filename))})" if filename else "")},
        media_body=MediaIoBaseUpload(io.BytesIO(data), mimetype=mime, resumable=False),
        supportsAllDrives=True, fields="id, webViewLink").execute()
    return _set_link(user, d, _link(f), replace)
