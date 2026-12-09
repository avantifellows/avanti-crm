"""An event's guest book: one card per confirmed guest, printable as a PDF.

WHY. Before the NYC reception (15 Oct 2026) the guest book was built by hand from the CRM, the
invite tracker and LinkedIn: a card per guest with photo, role, giving, a short profile, college,
what to open with, and the LinkedIn link, split into existing donors, prospects and collaborators. Every event
needs the same thing. Now the profile data lives on the contact (contact_profile.py), so the book
is just a view of it: the event page's "Download attendee profiles" opens this page, and the
browser's Save as PDF makes the file.

WHO IS IN IT. Guests whose status is RSVP'd or Attended. Existing donors are the contacts the
Contacts list calls donors (server.listContacts, so the giving rule is the app's own), largest
lifetime giving first; everyone else is a prospect. A guest with no summary, no education and no
LinkedIn is also listed under "Nothing on file" so the gaps are visible.

Served at /event-profiles/<event_id> to editors only: it shows giving. In print the cards flow in
two CSS columns, not a grid: a grid row cannot split, so Chrome pushed each row of two cards onto
a fresh page (15 Oct 2026, a 32-guest book came out as 16 mostly empty pages).
"""
from __future__ import annotations

import asyncio
import html
import re

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

import webdb

_GOING = ("rsvped", "attended")
_COLLEGE = re.compile(r"\b(IIT|NIT|IIIT)\b[ ,-]*([A-Z][a-z]+)?|Indian Institute of Technology,? ?([A-Z][a-z]+)?|"
                      r"National Institute of Technology,? ?([A-Z][a-z]+)?")


def _college_chip(education: str) -> str:
    """'IIT Bombay' / 'NIT Silchar' from the education text, else ''. The IIT/NIT guests are
    the people our students are becoming, so the book flags them."""
    m = _COLLEGE.search(education or "")
    if not m:
        return ""
    kind = m.group(1) or ("IIT" if "Technology" in m.group(0) and "Indian" in m.group(0) else "NIT")
    place = m.group(2) or m.group(3) or m.group(4) or ""
    return f"{kind} {place}".strip()


def _initials(name: str) -> str:
    parts = [p for p in re.split(r"[\s()]+", name or "") if p[:1].isalpha()]
    return ((parts[0][0] + parts[-1][0]) if len(parts) > 1 else (parts[0][:2] if parts else "?")).upper()


def _cards(user: str, event_id: str, statuses=_GOING) -> tuple:
    """(event, [card dict per guest whose status is in `statuses`]). Giving and the owner come
    from server.listContacts, so the giving rule and the owner fallback (the contact's owner, else
    its account's FR POC) are the app's own."""
    import server
    ev = server.getEventFull(user, event_id)
    going = [a for a in ev["attendees"] if a.get("contact_id")
             and (statuses is None or (a.get("status") or "").lower() in statuses)]
    ids = {a["contact_id"] for a in going}
    rows = {c["contact_id"]: c for c in webdb.rows("contacts") if c["contact_id"] in ids}
    money = {x["id"]: x for x in server.listContacts(user) if x["id"] in ids}
    team = {t.get("team_id"): t.get("name") or t.get("team_id") for t in webdb.rows("team")}
    cards = []
    for a in going:
        c, m = rows.get(a["contact_id"], {}), money.get(a["contact_id"], {})
        edu = str(c.get("education") or "")
        cards.append({
            "id": a["contact_id"], "name": c.get("full_name") or a.get("name") or "",
            "role": " · ".join(x for x in (str(c.get("job_title") or "").strip(),
                                           str(c.get("organisation") or "").strip()) if x),
            "photo": c.get("photo") or "", "linkedin": c.get("linkedin") or "",
            "pdf": c.get("profile_pdf") or "",
            "summary": c.get("profile_summary") or "", "talk": c.get("talking_point") or "",
            "education": "; ".join(x.strip() for x in edu.split("\n") if x.strip()),
            "recent": next((x.strip() for x in str(c.get("work_history") or "").split("\n") if x.strip()), ""),
            "college": _college_chip(edu), "partner": c.get("partner") or "",
            "alum": str(c.get("avanti_alum") or "") == "1", "collaborator": str(c.get("collaborator") or "") == "1",
            "donor": bool(m.get("donor")) or (m.get("total_giving_usd") or 0) > 0,
            "giving": m.get("total_giving") or "", "giving_usd": m.get("total_giving_usd") or 0,
            "status": (a.get("status") or "").lower(),
            "owner": ", ".join(team.get(x.strip(), x.strip()) for x in str(m.get("fr_poc") or "").split(",") if x.strip()),
        })
    return ev, cards


def guests(user: str, event_id: str) -> dict:
    """The event and its confirmed guests as card dicts, split into donors / prospects /
    collaborators / thin. A collaborator works with us and is not someone to ask, so they are not
    listed as a prospect (a collaborator who has given still counts as a donor)."""
    ev, cards = _cards(user, event_id)
    donors = sorted((c for c in cards if c["donor"]), key=lambda c: (-c["giving_usd"], c["name"]))
    prospects = sorted((c for c in cards if not c["donor"] and not c["collaborator"]), key=lambda c: c["name"])
    collaborators = sorted((c for c in cards if not c["donor"] and c["collaborator"]), key=lambda c: c["name"])
    thin = [c for c in cards if not (c["summary"] or c["education"] or c["linkedin"])]
    return {"event": ev["event"], "donors": donors, "prospects": prospects, "collaborators": collaborators,
            "thin": thin}


def getEventGuestProfiles(user, event_id):
    """{contact_id: {giving, giving_usd, donor, owner, summary, talk, photo, college, partner, alum,
    collaborator}} for every guest on the event, whatever their status: the event page's Giving /
    Owner columns and the blurb and chips under each name (who is whose partner, who is an Avanti
    alum, who is a collaborator rather than a prospect), so nobody has to open each contact.
    Editors only (giving)."""
    _, cards = _cards(user, event_id, statuses=None)
    keep = ("giving", "giving_usd", "donor", "owner", "summary", "talk", "photo", "college", "partner", "alum",
            "collaborator")
    return {c["id"]: {k: c[k] for k in keep} for c in cards}


def _card(c: dict) -> str:
    e = html.escape
    chips = []
    if c["giving"]:
        chips.append(f'<span class="chip">{e(str(c["giving"]))} lifetime</span>')
    if c["college"]:
        chips.append(f'<span class="chip warm">{e(c["college"])}</span>')
    if c["alum"]:
        chips.append('<span class="chip warm">Avanti alum</span>')
    if c["collaborator"]:
        chips.append('<span class="chip">Collaborator</span>')
    photo = (f'<img class="photo" src="{e(c["photo"])}" alt="">' if c["photo"]
             else f'<div class="photo" aria-hidden="true">{e(_initials(c["name"]))}</div>')
    meta = []
    if c["education"]:
        meta.append(f'<li><span>College</span>{e(c["education"])}</li>')
    if c["recent"]:
        meta.append(f'<li><span>Now</span>{e(c["recent"])}</li>')
    if c["partner"]:
        meta.append(f'<li><span>Partner</span>{e(c["partner"])}</li>')
    if c["owner"]:
        meta.append(f'<li><span>Owner</span>{e(c["owner"])}</li>')
    out = [f'<article class="card{" thin" if not (c["summary"] or c["education"]) else ""}">', photo,
           '<div class="body">', f'<h3>{e(c["name"])}</h3>']
    if c["role"]:
        out.append(f'<p class="role">{e(c["role"])}</p>')
    if chips:
        out.append('<div class="chips">' + "".join(chips) + '</div>')
    out.append(f'<p class="blurb">{e(c["summary"])}</p>' if c["summary"]
               else '<p class="blurb none">No profile summary yet.</p>')
    if meta:
        out.append('<ul class="meta">' + "".join(meta) + '</ul>')
    if c["talk"]:
        out.append(f'<p class="talk"><b>Open with:</b> {e(c["talk"])}</p>')
    out.append(f'<a class="li" href="{e(c["linkedin"])}" target="_blank" rel="noopener">LinkedIn ↗</a>'
               if c["linkedin"] else '<span class="li none">No LinkedIn on file</span>')
    out.append('</div></article>')
    return "".join(out)


_CSS = """
:root{--paper:#f6f7f9;--card:#fff;--ink:#1b2330;--muted:#5b6676;--line:#dde2ea;--accent:#1f5c8f;
--accent-soft:#e6eef6;--warm:#7a4b12;--warm-soft:#f6ecdc;
--display:"Source Serif 4",Georgia,"Times New Roman",serif;--text:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font-family:var(--text);font-size:15px;line-height:1.5}
main{max-width:1080px;margin:0 auto;padding:32px 20px 64px;display:grid;gap:40px}
.bar{display:flex;gap:10px;align-items:center;justify-content:flex-end}
.bar button{font:inherit;font-weight:600;border:1px solid var(--accent);background:var(--accent);color:#fff;border-radius:8px;padding:8px 14px;cursor:pointer}
.top{display:grid;gap:8px;max-width:70ch}
.eyebrow{margin:0;font-size:12.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
h1{margin:0;font-family:var(--display);font-weight:650;font-size:40px;line-height:1.1}
.lede{margin:0;color:var(--muted)}
section{display:grid;gap:14px}
h2{margin:0;font-family:var(--display);font-weight:650;font-size:26px}
.sub{margin:-8px 0 4px;color:var(--muted);font-size:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,460px),1fr));gap:14px}
.card{display:grid;grid-template-columns:64px minmax(0,1fr);gap:16px;align-items:start;background:var(--card);
border:1px solid var(--line);border-radius:10px;padding:18px;break-inside:avoid;page-break-inside:avoid}
.card.thin{border-style:dashed}
img.photo{object-fit:cover;display:block}
.photo{width:64px;height:64px;border-radius:50%;display:grid;place-items:center;background:var(--accent-soft);
color:var(--accent);font-family:var(--display);font-weight:650;font-size:21px}
.body{display:grid;gap:7px;min-width:0}
h3{margin:0;font-family:var(--display);font-weight:650;font-size:20px;line-height:1.2}
.role{margin:-4px 0 0;color:var(--muted);font-size:13.5px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{font-size:12px;font-weight:600;padding:2px 9px;border-radius:999px;background:var(--accent-soft);color:var(--accent)}
.chip.warm{background:var(--warm-soft);color:var(--warm)}
.blurb{margin:0}.blurb.none{color:var(--muted);font-style:italic}
.meta{list-style:none;margin:0;padding:0;display:grid;gap:3px;font-size:13.5px;color:var(--muted)}
.meta span{display:inline-block;min-width:58px;font-size:11.5px;letter-spacing:.05em;text-transform:uppercase;margin-right:6px}
.talk{margin:0;font-size:13.5px;padding:7px 10px;border-radius:8px;background:var(--accent-soft)}
.talk b{color:var(--accent);font-weight:600}
.li{font-size:13.5px;font-weight:500;color:var(--accent);text-decoration:none;justify-self:start}
.li.none{color:var(--muted);font-weight:400}
.gaps p{margin:0;max-width:75ch}
@media (max-width:480px){.card{grid-template-columns:48px minmax(0,1fr);padding:14px}.photo{width:48px;height:48px;font-size:17px}}
@media print{@page{margin:12mm}body{background:#fff;font-size:12.5px}main{padding:0;gap:22px}.bar{display:none}
.grid{display:block;columns:2;column-gap:10px}.card{padding:12px;gap:12px;grid-template-columns:52px minmax(0,1fr);margin:0 0 10px}
.photo{width:52px;height:52px}h1{font-size:30px}h3{font-size:16px}h2{font-size:21px;break-after:avoid}}
"""


def render(book: dict) -> str:
    e, ev = html.escape, book["event"]
    n = len(book["donors"]) + len(book["prospects"]) + len(book.get("collaborators", []))
    when = " · ".join(str(x) for x in (" ".join(str(ev.get(k) or "") for k in ("month", "year")).strip(),
                                         ev.get("host") and f'hosted by {ev["host"]}', ev.get("location")) if x)
    sec = lambda sid, title, sub, cards: (
        f'<section id="{sid}"><h2>{title}</h2><p class="sub">{sub}</p>'
        f'<div class="grid">{"".join(_card(c) for c in cards)}</div></section>' if cards else "")
    thin = ""
    if book["thin"]:
        thin = ('<section class="gaps"><h2>Nothing on file</h2><p>'
                + e(", ".join(c["name"] for c in book["thin"])) + '.</p></section>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(ev.get("name") or "Event")} – guest profiles</title><style>{_CSS}</style></head><body><main>
<div class="bar"><button onclick="window.print()">Save as PDF</button></div>
<header class="top"><p class="eyebrow">{e(when)}</p><h1>{e(ev.get("name") or "")}</h1>
<p class="lede">{n} confirmed guests (RSVP'd or attended), from the CRM. Giving is lifetime, from the CRM's own giving rule.</p></header>
{sec("donors", "Existing donors", "Largest lifetime giving first.", book["donors"])}
{sec("prospects", "Prospects", "No gift on record yet.", book["prospects"])}
{sec("collaborators", "Collaborators", "People we work with — not prospects.", book.get("collaborators", []))}
{thin}
</main>
<script>
// ?print=1 (the event page's button) opens the print dialog once every photo has loaded.
if(new URLSearchParams(location.search).get('print')==='1'){{
  Promise.all([...document.images].map(i=>i.complete?0:new Promise(r=>{{i.onload=i.onerror=r;}})))
    .then(()=>setTimeout(()=>window.print(),300));
}}
</script></body></html>"""


def _router():
    from fastapi.responses import HTMLResponse, JSONResponse
    r = APIRouter()

    @r.get("/event-profiles/{event_id}")
    async def event_profiles(event_id: str, req: Request):
        """The printable guest book for one event. Editors only: it shows giving."""
        import server
        user = server._user(req)
        if not user or not server._is_editor(user):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        try:
            book = await asyncio.to_thread(guests, user, event_id)   # listContacts is heavy; off the event loop
        except ValueError as ex:
            return JSONResponse({"error": str(ex)}, status_code=404)
        return HTMLResponse(render(book), headers={"Cache-Control": "no-store"})
    return r


router = _router()
