"""A gift's receipt PDF, opened from the CRM — for staff on the account page, and for the donor
on their public Giving page (donor_portal.py).

Every receipt PDF lives in a private shared drive: AF USA receipts in the US receipts archive,
AF India 80G receipts in the Finance drive (india_80g_receipts.py). A gift points at its PDF
with `donations.receipt_link`, a Drive URL. Most staff can't open the Finance drive, and the
PDFs must never be shared publicly, so the CRM streams the file itself with its own Drive
credentials, behind its own check:

  /gift-receipt/<donation_id>          any signed-in CRM user (the account page's Receipt link)
  /donor/<token>/receipt/<donation_id> the donor, only for a gift on the token's own account
                                       (donor_portal.py)

The PDF is passed through untouched. Nothing on it is read or stored here — an 80G receipt
carries the donor's PAN and address, and those stay inside the PDF.
"""
from __future__ import annotations

import re
import traceback

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

ENTITIES = ("AF USA", "AF India")
_DRIVE_ID = (re.compile(r"/d/([A-Za-z0-9_-]{20,})"), re.compile(r"[?&]id=([A-Za-z0-9_-]{20,})"))


def file_id(d: dict) -> str:
    """The Drive file id of a gift's receipt, or "" when it has none we can stream."""
    link = (d or {}).get("receipt_link") or ""
    if "drive.google" not in link:
        return ""
    for pat in _DRIVE_ID:
        m = pat.search(link)
        if m:
            return m.group(1)
    return ""


def has_receipt(d: dict) -> bool:
    return bool(file_id(d))


def filename(d: dict) -> str:
    if (d.get("entity") or "") == "AF India":
        no = re.sub(r"[^A-Za-z0-9-]+", "-", d.get("receipt_no") or "").strip("-")
        return f"avanti-fellows-80g-receipt{'-' + no if no else ''}.pdf"
    return "avanti-fellows-usa-receipt.pdf"


def pdf_response(d: dict):
    """Stream the gift's receipt PDF from Drive. 404 when it has none; 502, logged with the
    trace, when Drive can't hand it over (never a silent empty file)."""
    import server
    from fastapi.responses import JSONResponse, Response
    fid = file_id(d)
    if not fid:
        return JSONResponse({"error": "no receipt on file"}, status_code=404)
    try:
        data = bytes(server._drive_svc().files().get_media(fileId=fid, supportsAllDrives=True).execute())
    except Exception as e:  # noqa: BLE001 — the request fails loudly, the app keeps serving
        print(f"[gift-receipt] Drive fetch failed for {d.get('donation_id')} ({fid}): {e}")
        traceback.print_exc()
        return JSONResponse({"error": "receipt unavailable — try again shortly"}, status_code=502)
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename(d)}"',
                             "Cache-Control": "private, no-store"})


def _router():
    from fastapi.responses import JSONResponse
    r = APIRouter()

    @r.get("/gift-receipt/{did}")
    def gift_receipt(did: str, req: Request):   # sync: FastAPI runs it off the event loop
        """A gift's receipt PDF, for a signed-in CRM user (the account page's Receipt link)."""
        import server
        import webdb
        if not server._user(req):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        d = webdb.one("donations", "donation_id", did)
        if not d:
            return JSONResponse({"error": "not found"}, status_code=404)
        return pdf_response(d)

    return r


router = _router()
