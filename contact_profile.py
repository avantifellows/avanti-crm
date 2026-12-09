"""A contact's LinkedIn profile, kept in the CRM: the photo, the "Save to PDF" export, and the
education and recent roles read out of it.

WHY. Every event meant opening the same LinkedIn profiles again to find a face, a college and the
last few jobs (Oct 2026: thirty NYC guests, by hand, the day before the event). Kept here once, the
guest book, the contact page and the in-app assistant can all read it.

WHERE THINGS LIVE.
  - Files: the CRM's private bucket, gs://<bucket>/contact-assets/<contact_id>/{photo.jpg,linkedin.pdf}.
    Served only to a signed-in user by /contact-asset/<contact_id>/<file> (the router below).
  - On the contact row: `photo` and `profile_pdf` (the /contact-asset URLs, with ?v= so a new
    upload is not hidden by the browser cache), `education` and `work_history` (plain text, one
    item per line), `profile_summary` (who they are, a few sentences) and `talking_point` (what
    to open with at an event). All four are editable on the contact form; the summary is drafted
    from the PDF when blank, the talking point is always a person's call.

HOW FILES GET IN. `python contact_profile.py push C-xxxx --photo p.jpg --pdf Profile.pdf` from a
laptop with gcloud access to the bucket, then `ingestContactProfile` (RPC, editor) reads the bucket
for that contact, links the files and fills education / work_history from the PDF. Blanks only:
anything a person typed stays.

A PHOTO ALONE is set from the contact page or the connector by contact_photo.py (setContactPhoto /
agentSetContactPhoto), which writes the same photo.jpg key and only contacts.photo.
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import io
import json
import logging
import re

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

import webdb

FILES = {"photo.jpg": "image/jpeg", "linkedin.pdf": "application/pdf"}
_CID = re.compile(r"^[A-Za-z0-9_-]{3,60}$")


def _key(cid: str, name: str) -> str:
    return f"contact-assets/{cid}/{name}"


def _check(cid: str, name: str = "photo.jpg") -> None:
    if not _CID.match(str(cid or "")) or name not in FILES:
        raise ValueError("bad contact id or file name")


# ------------------------------------------------------------------ reading the PDF
def pdf_text(data: bytes) -> str:
    """Text of a LinkedIn 'Save to PDF' export (pdfplumber; already a dependency)."""
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


def _fmt_item(x) -> str:
    """One education / role line. The model is asked for strings but sometimes answers with
    objects ({'Title': ..., 'Organisation': ...}); str() of one is what showed on the contact
    page on 15 Oct 2026. Title or institution first, then the organisation, the rest in brackets."""
    if not isinstance(x, dict):
        return str(x).strip()
    v = {str(k).lower().replace("_", "-"): str(val).strip() for k, val in x.items() if str(val or "").strip()}
    head = [v.pop(k) for k in ("title", "role", "position", "institution", "school") if k in v]
    org = [v.pop(k) for k in ("organisation", "organization", "company", "employer") if k in v]
    s, rest = ", ".join(head + org), ", ".join(v.values())
    return f"{s} ({rest})" if s and rest else (s or rest)


_MAX_CHARS = 30000
_EDU_HEAD = re.compile(r"^Education$", re.M)


def _clip(text: str, limit: int = _MAX_CHARS) -> str:
    """The profile text the model sees, at most `limit` chars, with the Education section kept.

    LinkedIn's export puts Education LAST, after every role. A plain head-cut (text[:12000], until
    15 Oct 2026) dropped it for anyone with a long Experience section - three NYC guests had
    education at chars 13.5k-15.8k and got none, while their roles and summary came through. When
    the text is too long, cut the middle (the oldest roles) and keep the Education tail."""
    if len(text) <= limit:
        return text
    heads = list(_EDU_HEAD.finditer(text))
    if not heads:
        return text[:limit]
    tail = text[heads[-1].start():][: limit // 3]
    return text[: limit - len(tail) - 5] + "\n...\n" + tail


def parse_profile(text: str, name: str = "") -> dict:
    """{'education', 'work_history', 'summary'} from a profile export, via the model.

    LinkedIn's PDF is two columns flattened into one stream, so the section text interleaves with
    the sidebar; a model reads it reliably where a regex does not. Fail closed: {} on any error."""
    import llm_utils
    prompt = (
        f"Below is the text of a LinkedIn profile PDF for {name or 'a person'}. Return their "
        "education and their most recent roles, as written in the profile - do not infer or add.\n"
        "education: up to 4 items, each 'Institution (degree, field, years)' - leave out anything "
        "not stated, and leave out high schools.\n"
        "work_history: the 4 most recent roles, newest first, each 'Title, Organisation (start-end)'.\n"
        "Every list item is ONE plain string, never an object.\n"
        "summary: 2-3 plain sentences on who they are now, the arc of their career and where they "
        "studied - only what the profile says, no praise, no guesses. Refer to the person by first "
        "name only: no he, she, him, her, his, hers or they, because the profile does not say which "
        "the person uses and a wrong guess misgenders them.\n\n"
        f"{_clip(text)}\n\n"
        'Reply ONLY with JSON: {"education": ["..."], "work_history": ["..."], "summary": "..."}')
    try:
        raw = llm_utils.llm_complete("You read LinkedIn profile exports. JSON only.", prompt, max_tokens=900)
        m = re.search(r"\{.*\}", raw or "", re.S)
        d = json.loads(m.group(0)) if m else {}
    except Exception as e:  # noqa: BLE001
        logging.warning("[contact_profile] parse failed for %s: %s", name, str(e)[:160])
        return {}
    out = {}
    for k in ("education", "work_history"):
        items = [_fmt_item(x) for x in (d.get(k) or []) if _fmt_item(x)]
        if items:
            out[k] = "\n".join(items[:4])
    if str(d.get("summary") or "").strip():
        out["summary"] = " ".join(str(d["summary"]).split())
    return out


# ------------------------------------------------------------------ RPCs
def ingestContactProfile(user, contact_id):
    """Link whatever is in the bucket for this contact and fill blank education / work_history
    from its PDF. Returns {"contact_id", "photo", "profile_pdf", "filled": [fields]}."""
    import gcs_sync
    cid = str(contact_id or "").strip()
    _check(cid)
    with webdb._conn() as c:
        row = c.execute("SELECT * FROM contacts WHERE contact_id = ?", (cid,)).fetchone()
    if row is None:
        raise ValueError(f"no contact {cid}")
    row = dict(row)
    stamp = webdb.now_iso().replace(":", "").replace("-", "").replace(" ", "T")[:15]
    sets, changes = {}, []
    got = {name: gcs_sync.pull_bytes(_key(cid, name)) for name in FILES}
    for name, col in (("photo.jpg", "photo"), ("linkedin.pdf", "profile_pdf")):
        if got[name]:
            url = f"/contact-asset/{cid}/{name}?v={stamp}"
            sets[col] = url
            changes.append({"field": col, "old": row.get(col) or "", "new": url})
    filled = []
    if got["linkedin.pdf"]:
        parsed = parse_profile(pdf_text(got["linkedin.pdf"]), row.get("full_name") or "")
        for col, key in (("education", "education"), ("work_history", "work_history"),
                         ("profile_summary", "summary")):
            if parsed.get(key) and not str(row.get(col) or "").strip():
                sets[col] = parsed[key]
                changes.append({"field": col, "old": "", "new": parsed[key]})
                filled.append(col)
    if sets:
        webdb.update_fields("contacts", "contact_id", cid, sets)
        webdb.log_change("contacts", cid, "edit", user, changes)
    return {"contact_id": cid, "photo": sets.get("photo", row.get("photo") or ""),
            "profile_pdf": sets.get("profile_pdf", row.get("profile_pdf") or ""), "filled": filled}


# ------------------------------------------------------------------ repairs (run at startup)
_PLACE = re.compile(r"United States|United Kingdom|Metropolitan Area|Bay Area|North America|India|Germany|"
                    r"Singapore|, [A-Z]{2}\b|^(New York|London|Chicago|Miami)\b|^(On-site|Hybrid|Remote)$")


def clean_title(t: str) -> str:
    """The role out of a job_title that holds a whole LinkedIn experience line, e.g.
    'Engineer — Acme Capital · Full-time — Apr 2026 - Present · 6 mos — New York ...' -> 'Engineer'.
    A LinkedIn lead scrape stored 77 of these, in several shapes ('Acme Capital — Full-time · 6 yrs —
    ... — Head of EqVol QD'). A part is skipped when it carries '·', a date or duration, a place,
    or is the employer (the part right before 'Full-time', 'Internship' or a bare duration like
    '9 yrs 9 mos'). Anything else is returned
    unchanged; '' when no part survives."""
    t = str(t or "")
    if " — " not in t or "·" not in t:
        return t
    parts = [p.strip() for p in t.split(" — ")]
    for i, p in enumerate(parts):
        nxt = parts[i + 1] if i + 1 < len(parts) else ""
        if ("·" in p or re.search(r"\b(19|20)\d{2}\b|\b\d+ (yrs?|mos?)\b", p) or _PLACE.search(p)
                or re.match(r"(Full-time|Part-time|Internship|Contract|\d+ (yrs?|mos?))\b", nxt)):
            continue
        return p
    return ""


def _fix_lines(text: str) -> str:
    out = []
    for ln in str(text or "").split("\n"):
        s = ln.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                s = _fmt_item(ast.literal_eval(s))
            except (ValueError, SyntaxError):
                pass
        out.append(s)
    return "\n".join(out)


def repair(apply: bool = True, user: str = "profile-repair") -> list:
    """Fix rows the display bugs above left behind: education / work_history lines stored as
    "{'Title': ...}" and LinkedIn-line job titles. Idempotent; returns [(contact_id, field, old,
    new)] and writes them only when `apply`."""
    fixes = []
    for c in webdb.rows("contacts"):
        for col, fn in (("education", _fix_lines), ("work_history", _fix_lines), ("job_title", clean_title)):
            old = str(c.get(col) or "")
            new = fn(old)
            if new != old:
                fixes.append((c["contact_id"], col, old, new))
    if apply:
        for cid, col, old, new in fixes:
            webdb.update_fields("contacts", "contact_id", cid, {col: new})
            webdb.log_change("contacts", cid, "edit", user, [{"field": col, "old": old, "new": new}])
    return fixes


# ------------------------------------------------------------------ serving the files
def _router():
    from fastapi.responses import JSONResponse, Response
    r = APIRouter()

    @r.get("/contact-asset/{cid}/{name}")
    async def contact_asset(cid: str, name: str, req: Request):
        """A contact's stored photo or LinkedIn PDF, to a signed-in user only."""
        import gcs_sync
        import server
        if not server._user(req):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        try:
            _check(cid, name)
        except ValueError:
            return JSONResponse({"error": "bad request"}, status_code=400)
        data = await asyncio.to_thread(gcs_sync.pull_bytes, _key(cid, name))   # off the event loop
        if not data:
            return JSONResponse({"error": "not found"}, status_code=404)
        return Response(content=data, media_type=FILES[name],
                        headers={"Cache-Control": "private, max-age=31536000, immutable",
                                 "Content-Disposition": f'inline; filename="{cid}-{name}"'})
    return r


router = _router()


# ------------------------------------------------------------------ laptop upload
def push(cid: str, photo: str | None = None, pdf: str | None = None) -> list[str]:
    """Upload local files to the bucket for one contact (needs AVANTI_GCS_BUCKET + gcloud ADC)."""
    import gcs_sync
    _check(cid)
    done = []
    for path, name in ((photo, "photo.jpg"), (pdf, "linkedin.pdf")):
        if path:
            with open(path, "rb") as f:
                if not gcs_sync.push_bytes(_key(cid, name), f.read(), FILES[name]):
                    raise RuntimeError("bucket not writable here: set AVANTI_GCS_BUCKET and gcloud ADC")
            done.append(name)
    return done


def main():
    ap = argparse.ArgumentParser(description="Upload a contact's LinkedIn photo / PDF to the CRM bucket.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("push")
    p.add_argument("contact_id")
    p.add_argument("--photo")
    p.add_argument("--pdf")
    a = ap.parse_args()
    print(a.contact_id, push(a.contact_id, a.photo, a.pdf))


if __name__ == "__main__":
    main()
