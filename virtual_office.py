"""Enrich remote-deposit receipts from the Virtual Office check archive.

A Chase "REMOTE ONLINE DEPOSIT" tells us a check arrived but not who wrote it — the
payer/drawer (e.g. "Vanguard Charitable", the DAF recommender, the check number) lives
only on the scanned check. The tax filer (mystartupcfo) files those scans in the
Virtual Office Drive folder (drive_config.VIRTUAL_OFFICE) with a
`virtual_office_attachments.csv` index.

This module: pulls that index, OCRs each check scan ONCE via Gemini (llm_utils.
gemini_read_pdf, cached in webdb.vo_checks), matches each to a gift by amount + date,
and sets the gift's `receipt_method` ("Check #<no> — <payer>") + `check_scan_link`.

Idempotent + reviewable: plan() returns the proposed enrichments; run(apply=True)
writes them (receipt_method only when not already set, so a manual ✎ override wins).
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from datetime import date

import webdb

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_NAME = "virtual_office_attachments.csv"
RETRIES = 3   # Google API calls retry transient network errors (see virtual_office_archive)
MATCH_WINDOW_DAYS = 60

_OCR_PROMPT = (
    "Scanned donation check (and maybe a cover letter) to Avanti Fellows USA. Return "
    "STRICT JSON only: {\"payer\":\"the paying org/fund on the check face\","
    "\"recommender\":\"the individual donor/advisor named in a DAF cover letter, else \\\"\\\"\","
    "\"amount\":number,\"check_no\":\"the check number digits\",\"date\":\"YYYY-MM-DD\","
    "\"memo\":\"purpose/memo if any\"}. amount = a number only (no $ or commas)."
)


def _drive():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    creds = service_account.Credentials.from_service_account_file(
        os.path.join(HERE, "service_account.json"),
        scopes=["https://www.googleapis.com/auth/drive.readonly"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _dnum(s):
    try:
        y, m, d = str(s)[:10].split("-")
        return date(int(y), int(m), int(d)).toordinal()
    except Exception:
        return None


def _file_id(link: str) -> str:
    m = re.search(r"/d/([A-Za-z0-9_-]+)", link or "") or re.search(r"[?&]id=([A-Za-z0-9_-]+)", link or "")
    return m.group(1) if m else ""


def _pull_index(svc) -> list[dict]:
    """Check rows from virtual_office_attachments.csv, each with its scan file_id."""
    import drive_config
    q = (f"'{drive_config.VIRTUAL_OFFICE}' in parents and name='{CSV_NAME}' and trashed=false")
    r = svc.files().list(q=q, supportsAllDrives=True, includeItemsFromAllDrives=True,
                         fields="files(id)").execute(num_retries=RETRIES).get("files", [])
    if not r:
        return []
    data = svc.files().get_media(fileId=r[0]["id"], supportsAllDrives=True).execute(num_retries=RETRIES)
    txt = data.decode("utf-8", "ignore") if isinstance(data, bytes) else data
    out = []
    for row in csv.DictReader(io.StringIO(txt)):
        if (row.get("Category") or "").strip().lower() != "check":
            continue
        fid = _file_id(row.get("GDrive link", ""))
        if fid:
            out.append({"file_id": fid, "vo_date": row.get("Email date", "")})
    return out


def _ocr_check(svc, file_id: str) -> dict | None:
    """OCR one check scan (cached in vo_checks by file_id). None if Gemini unavailable."""
    cached = webdb.one("vo_checks", "file_id", file_id)
    if cached and cached.get("check_no"):
        return cached
    import llm_utils
    if not llm_utils.gemini_available():
        return None
    try:
        pdf = svc.files().get_media(fileId=file_id, supportsAllDrives=True).execute(num_retries=RETRIES)
        raw = llm_utils.strip_fences(llm_utils.gemini_read_pdf(pdf, _OCR_PROMPT, max_tokens=400))
        d = json.loads(raw)
    except Exception as e:  # noqa: BLE001 — a bad scan shouldn't abort the batch
        print(f"[virtual_office] OCR failed for {file_id}: {type(e).__name__}: {e}")
        return None
    rec = {"file_id": file_id, "payer": (d.get("payer") or "").strip(),
           "recommender": (d.get("recommender") or "").strip(),
           "amount": float(d.get("amount") or 0), "check_no": str(d.get("check_no") or "").strip(),
           "check_date": (d.get("date") or "").strip(), "memo": (d.get("memo") or "").strip(),
           "scan_link": f"https://drive.google.com/file/d/{file_id}/view",
           "matched_donation_id": "", "ocr_at": webdb.now_iso()}
    if cached:
        webdb.update_fields("vo_checks", "file_id", file_id, rec)
    else:
        webdb.insert("vo_checks", rec)
    return rec


def _donor_name(check: dict) -> str:
    """The name to address the receipt to = the name on the cheque. For a DAF check
    that's the recommender named in the cover letter; for a personal check it's the
    drawer (payer). Strips a leading 'The '."""
    name = (check.get("recommender") or "").strip() or (check.get("payer") or "").strip()
    return re.sub(r"^[Tt]he\s+", "", name)


def _method_line(check: dict) -> str:
    no = (check.get("check_no") or "").lstrip("0") or (check.get("check_no") or "")
    payer = check.get("payer") or ""
    return f"Check #{no} — {payer}".rstrip(" —") if (no or payer) else "Check"


PENDING_SRC = "vo-pending"   # source prefix for synthetic undeposited-check rows


def _pending_id(c) -> str:
    """Stable donation_id for a check's pending row (one per check_no+amount)."""
    cn = re.sub(r"[^0-9A-Za-z]", "", str(c.get("check_no") or "")) or "x"
    return "VOP-%s-%s" % (cn, int(round(float(c.get("amount") or 0))))


def _upsert_pending(c) -> None:
    """Insert/refresh a taggable **pending** donation row for an undeposited check, so it
    shows in Bank Recon and can be attributed BEFORE the bank deposit lands. Preserves a
    manual account tag set on a prior run (never clobbers what a human attributed)."""
    pid = _pending_id(c)
    prev = webdb.one("donations", "donation_id", pid)
    now = webdb.now_iso()
    row = {
        "donation_id": pid, "platform": "Check",
        "source": f"{PENDING_SRC}:{c.get('file_id') or ''}",
        "entity": "AF USA", "date": c.get("check_date") or "",
        "year": (c.get("check_date") or "")[:4], "currency": "USD",
        "amount": float(c.get("amount") or 0),
        "donor_name": _donor_name(c) or c.get("payer") or "",
        "account_name": (prev.get("account_name") if prev else "") or "",
        "account_id": (prev.get("account_id") if prev else "") or "",
        "tag_type": (prev.get("tag_type") if prev else "") or "",
        "tag_source": (prev.get("tag_source") if prev else "") or "",
        "bank_deposit_id": "", "receipt_method": _method_line(c),
        "receipt_donor": _donor_name(c) or "", "check_scan_link": c.get("scan_link") or "",
        "notes": "Pending check — awaiting bank deposit", "ingested_at": now,
    }
    if prev:
        webdb.update_fields("donations", "donation_id", pid,
                            {k: v for k, v in row.items() if k != "donation_id"})
    else:
        webdb.insert("donations", row)


def _wrongly_flipped(d: dict, rows: list) -> bool:
    """A Chase deposit marked Bank-Deposit (a platform lump) with no gift filed under it and no
    platform name in its bank reference: the mark an older reconcile left on a cheque's own
    deposit when it paired the pending cheque under it (fixed: constants.PENDING_SOURCES). Such
    a deposit is a cheque deposit again, so the matcher may claim it and restore its tag."""
    if d.get("platform") != "Chase" or d.get("tag_type") != "Bank-Deposit":
        return False
    from constants import BANK_DEPOSIT_KEYWORDS
    ref = (d.get("bank_ref") or "").lower()
    if any(k in ref for k in BANK_DEPOSIT_KEYWORDS):
        return False
    did = d.get("donation_id")
    return not any(r.get("bank_deposit_id") == did for r in rows)


def run(apply: bool = False, max_new_ocr: int = 8) -> dict:
    """OCR + match every Virtual Office check; propose (or apply) receipt_method +
    check_scan_link on the matched gift. Returns a summary + per-check plan.

    OCR is the slow part (a Gemini call per uncached scan). To stay well under the
    ~100s gateway timeout, at most `max_new_ocr` NEW scans are OCR'd per call — cached
    scans are free. `stats.ocr_remaining` > 0 means "run again to read the rest"; once
    it's 0 every check is considered. Each scan OCRs once (cached in vo_checks)."""
    webdb.ensure_schema()
    svc = _drive()
    index = _pull_index(svc)
    # OCR (cached) + dedupe by check number (letter page + check page share a number)
    checks = {}
    new_ocr = 0
    remaining = 0
    for it in index:
        if webdb.one("vo_checks", "file_id", it["file_id"]):
            c = _ocr_check(svc, it["file_id"])          # cache hit — free
        elif new_ocr < max_new_ocr:
            c = _ocr_check(svc, it["file_id"]); new_ocr += 1 if c else 0
        else:
            remaining += 1; continue                     # defer to a later call
        if not c:
            continue
        key = (c["check_no"].lstrip("0") or c["check_no"], round(c["amount"], 2))
        if key not in checks or (c.get("recommender") and not checks[key].get("recommender")):
            checks[key] = c
    # match candidates: AF USA gifts, not noise
    NOISE = {"Bank-Deposit", "Reconciliation", "Reimbursement", "Revenue",
             "Platform-Payout", "Udhyam-Pass-Through"}
    # Exclude our own synthetic pending rows from the match pool, or a check would
    # "match" its own pending row instead of the real (deposited) Chase gift.
    rows = webdb.rows("donations", "entity=?", ("AF USA",))
    dons = [d for d in rows
            if ((d.get("tag_type") or "") not in NOISE or _wrongly_flipped(d, rows))
            and not (d.get("source") or "").startswith(PENDING_SRC)]
    from collections import defaultdict
    by_amt = defaultdict(list)
    for d in dons:
        by_amt[round(float(d.get("amount") or 0), 2)].append(d)

    plan, used = [], set()
    stats = {"checks": len(checks), "matched": 0, "applied": 0, "unmatched": 0,
             "pending": 0, "pending_cleared": 0, "ocr_remaining": remaining}
    for key, c in sorted(checks.items(), key=lambda kv: str(kv[1].get("check_date"))):
        cd = _dnum(c.get("check_date"))
        best, bd = None, None
        for g in by_amt.get(round(c["amount"], 2), []):
            if g["donation_id"] in used:
                continue
            gd = _dnum(g.get("date"))
            if gd is None or cd is None:
                continue
            dd = abs(gd - cd)
            if dd <= MATCH_WINDOW_DAYS and (bd is None or dd < bd):
                best, bd = g, dd
        entry = {"check_no": c["check_no"], "payer": c["payer"], "recommender": c["recommender"],
                 "amount": c["amount"], "check_date": c["check_date"], "scan_link": c["scan_link"],
                 "method": _method_line(c), "receipt_donor": _donor_name(c),
                 "donation_id": best["donation_id"] if best else "",
                 "gift_donor": (best.get("donor_name") or best.get("account_name")) if best else "",
                 "days": bd}
        if not best:
            # No deposited gift yet — surface a taggable PENDING row so the team can
            # attribute the gift before the bank deposit lands.
            stats["unmatched"] += 1
            entry["pending"] = True
            if apply:
                _upsert_pending(c)
                stats["pending"] += 1
            plan.append(entry)
            continue
        stats["matched"] += 1
        used.add(best["donation_id"])
        if apply:
            fields = {"check_scan_link": c["scan_link"]}
            if not (best.get("receipt_method") or "").strip():   # never clobber a manual ✎ override
                fields["receipt_method"] = entry["method"]
            nm = _donor_name(c)   # address the receipt to the name on the cheque
            if nm and not (best.get("receipt_donor") or "").strip():
                fields["receipt_donor"] = nm
            # Dedup: if a pending row was created while this check was undeposited, carry
            # its manual tag onto the now-deposited gift and drop it (never double-count).
            pend = webdb.one("donations", "donation_id", _pending_id(c))
            if pend:
                if (pend.get("account_id") or "") and not (best.get("account_id") or ""):
                    fields["account_id"] = pend["account_id"]
                    fields["account_name"] = pend.get("account_name") or ""
                    fields["tag_source"] = "vo_pending_carryover"
                    if best.get("tag_type") == "Bank-Deposit":
                        fields["tag_type"] = pend.get("tag_type") or "Institution"
                webdb.delete("donations", "donation_id", pend["donation_id"])
                stats["pending_cleared"] += 1
            if best.get("tag_type") == "Bank-Deposit" and "tag_type" not in fields:
                fields["tag_type"] = "Institution"     # a cheque's own deposit, not a lump
            webdb.update_fields("donations", "donation_id", best["donation_id"], fields)
            webdb.update_fields("vo_checks", "file_id", c["file_id"],
                                {"matched_donation_id": best["donation_id"]})
            stats["applied"] += 1
        plan.append(entry)
    return {"stats": stats, "plan": plan}
