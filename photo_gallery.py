"""/photos?ids=a,b,c — a page of field photos, for a person the Avanti connector found them for.

Why it exists (Nov 2026). In claude.ai a photo the connector's get_field_photo returns reaches
Claude but not the person: the image sits inside a collapsed tool step, and Claude cannot copy a
photo into its reply. Asked "show them here", it could only list one CRM link per photo. Now it
hands over one link to this page, which shows every photo it picked with its caption, centre,
date and a warning when a student's face is recognisable. Each tile opens the full-size original.

Only photos in the `media` library are shown (the same rule as getFieldPhoto), the page is behind
the CRM login like /comms-img, and it never caches: these are photos of minors.
"""
from __future__ import annotations

import html
import json
import re

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

MAX_PHOTOS = 60
_ID = re.compile(r"^[A-Za-z0-9_-]{10,}$")   # a Drive file id or dc-<Discord attachment id>


def parse_ids(raw: str) -> list[str]:
    """Photo ids from the query string, in order, without repeats or anything malformed."""
    out: list[str] = []
    for p in re.split(r"[,\s]+", raw or ""):
        if _ID.match(p) and p not in out:
            out.append(p)
    return out[:MAX_PHOTOS]


def rows_for(ids: list[str]) -> list[dict]:
    """The `media` rows for `ids`, in the order asked for; ids not in the library are dropped."""
    import media_library
    import webdb
    if not ids:
        return []
    media_library.ensure_tables()
    with webdb._conn() as c:
        got = {r["photo_id"]: dict(r) for r in c.execute(
            f"SELECT photo_id, ts, channel, centres, caption, minors_identifiable FROM media "
            f"WHERE photo_id IN ({','.join('?' * len(ids))})", ids)}
    return [got[i] for i in ids if i in got]


def _centres(v) -> str:
    try:
        return ", ".join(c for c in json.loads(v or "[]") if c)
    except (TypeError, ValueError):
        return ""


def render(rows: list[dict], title: str = "", missing: int = 0) -> str:
    e = html.escape
    tiles = []
    for r in rows:
        pid = e(r["photo_id"])
        where = " · ".join(x for x in (_centres(r.get("centres")), (r.get("ts") or "")[:10]) if x)
        face = ('<div class="warn">A student is recognisable: check consent before it leaves Avanti</div>'
                if r.get("minors_identifiable") == "1" else "")
        tiles.append(
            f'<figure><a href="/comms-img/{pid}?w=0" target="_blank" rel="noopener">'
            f'<img src="/comms-img/{pid}?w=400" loading="lazy" alt=""></a>'
            f'<figcaption><div>{e(r.get("caption") or "(not described yet)")}</div>'
            f'<div class="meta">{e(where)}</div>{face}<div class="id">{pid}</div></figcaption></figure>')
    note = (f'<p class="meta">{missing} id(s) are not in the photo library and are not shown.</p>'
            if missing else "")
    body = "".join(tiles) or '<p>No photos from the library in this link.</p>'
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{e(title or "Field photos")}</title><style>
body{{font-family:system-ui,sans-serif;margin:0;padding:16px;background:#fafaf9;color:#18181b}}
h1{{font-size:20px;margin:0 0 4px}}.meta{{color:#71717a;font-size:13px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px;margin-top:14px}}
figure{{margin:0;background:#fff;border:1px solid #e4e4e7;border-radius:10px;overflow:hidden}}
img{{width:100%;height:240px;object-fit:cover;display:block;background:#f4f4f5}}
figcaption{{padding:10px 12px;font-size:14px;line-height:1.4}}
.warn{{margin-top:6px;color:#b45309;font-size:12px}}.id{{margin-top:6px;color:#a1a1aa;font-size:11px;word-break:break-all}}
</style></head><body><h1>{e(title or "Field photos")}</h1>
<p class="meta">{len(rows)} photo(s) from the CRM's field photo library. Click a photo for the full-size original.
These are photos of students: use them inside Avanti, and check consent before any leaves it.</p>
{note}<div class="grid">{body}</div></body></html>"""


def _router():
    from fastapi.responses import HTMLResponse, JSONResponse
    r = APIRouter()

    @r.get("/photos", response_class=HTMLResponse)
    def photos(req: Request, ids: str = "", title: str = ""):
        """The gallery. Sync def: FastAPI runs it on a worker thread (one indexed SQLite read)."""
        import server
        if not server._user(req):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        asked = parse_ids(ids)
        rows = rows_for(asked)
        return HTMLResponse(render(rows, title[:120], len(asked) - len(rows)),
                            headers={"Cache-Control": "private, no-store"})
    return r


router = _router()
