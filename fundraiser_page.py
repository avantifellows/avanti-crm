"""The public fundraiser page (/give/f/<id>) and the Avanti pitch under it, which the team edits.

Each fundraiser belongs to ONE charity, its `home`:
  india  rupees, Avanti Fellows (India): Razorpay, an 80G receipt, Indian citizens only (FCRA)
  usa    dollars, Avanti Fellows USA: Stripe, a 501(c)(3) receipt
The page shows that charity's logo, links and tax details, the give form right under the
totals (no click to reach it), the organiser's story, then the pitch.

THE PITCH is one default per charity, edited on the CRM's Fundraisers › Page content screen
(admins and the fundraising team): every heading, paragraph, number, source line and link is a
field in PITCH_FIELDS, plus three photos and the deck PDF. A field nobody edited keeps its value
in DEFAULTS (Kajal's story, Nov 2026); an edited one is a row in `fundraiser_pitch`; a field set
blank is left off the page (a blank heading drops its whole section). A fundraiser can turn the
pitch off (`fundraisers.show_pitch`).

  /give/pitch/<home>/<slot>.jpg   a pitch photo: the edited one, else data/sources/fundraiser/<slot>.jpg
  /give/logo/<home>.png           the charity's logo
  /give/deck/<home>.pdf           the deck PDF, read from GCS (give/decks/<home>.pdf), uploaded here

Non-citizens on an India page: the form's first question. "I am not an Indian citizen" hides the
form and sends them to Avanti Fellows USA's own donate page (a gift there doesn't count toward
the fundraiser). FCRA goes by citizenship, not residence: an Indian passport holder abroad may give
from personal savings; OCI / PIO card holders are foreigners (MHA FCRA FAQ).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import html
import io
import json
import re
import time
from pathlib import Path

import webdb
from apierrors import Forbidden, UserError

HOMES = ("india", "usa")
HERE = Path(__file__).resolve().parent
ASSETS = HERE / "data" / "sources" / "fundraiser"
DDL = (
    "CREATE TABLE IF NOT EXISTS fundraiser_pitch ("
    "home TEXT, key TEXT, value TEXT, updated_at TEXT, updated_by TEXT, PRIMARY KEY (home, key))",
    "CREATE TABLE IF NOT EXISTS fundraiser_pitch_photos ("
    "home TEXT, slot TEXT, mime TEXT, data BLOB, updated_at TEXT, PRIMARY KEY (home, slot))",
)

SITE = {
    "india": {"name": "Avanti Fellows", "home": "https://www.avantifellows.org",
              "nav": [("About", "https://www.avantifellows.org/about"),
                      ("Stories", "https://www.avantifellows.org/articles")],
              "donate": "https://www.avantifellows.org/donate",
              "cur": "INR", "sym": "₹",
              "pay": "UPI, cards or netbanking, by Razorpay"},
    "usa": {"name": "Avanti Fellows USA", "home": "https://avantifellowsusa.org",
            "nav": [("About", "https://avantifellowsusa.org")],
            "donate": "https://avantifellowsusa.org/donate",
            "cur": "USD", "sym": "$",
            "pay": "US bank account (lowest fee), card or Apple Pay, by Stripe"},
}
AF_USA_DONATE = SITE["usa"]["donate"]
# What each charity does, said precisely: Avanti Fellows (India) runs the programmes; Avanti Fellows USA
# is a separate US charity that supports education in India, and never a channel for gifts to India.
WHAT = {"india": ", which coaches students from low-income families for India's toughest entrance exams, free.",
        "usa": ", a US nonprofit that supports free coaching for students from low-income families in India."}

# The line under the title on an appeal the team runs for itself (no organiser name: the public
# sign-up form requires one), in place of "Organised by … for …" (Akshay, 9 Dec 2026).
OWN_TAGLINE = "Support free coaching for students from low-income families in India."

# (key, label shown in the editor, kind). Order = the order on the page and in the editor.
PITCH_FIELDS = [
    # The amount buttons on every give form of this charity: the donate page, and each fundraiser page
    # that doesn't set its own. A blank monthly list = no monthly option on the donate page.
    ("amounts_once", "Gift amounts · one-time (comma-separated; the second is picked to start)", "amounts"),
    ("amounts_month", "Gift amounts · monthly (blank = one-time gifts only on the donate page)", "amounts"),
    ("home_title", "Donate page · title", "text"),
    ("home_intro", "Donate page · line under the title", "textarea"),
    ("home_start_heading", "Donate page · start-a-fundraiser box, heading", "text"),
    ("home_start_text", "Donate page · start-a-fundraiser box, text", "textarea"),
    ("home_start_button", "Donate page · start-a-fundraiser box, button", "text"),
    ("eyebrow", "Label above the pitch", "text"),
    ("gift_text", "What a gift supports (under the label; its first ₹ or $ amount is shown bold)", "textarea"),
    ("gift_return", "What a gift supports · the return (paragraph under it)", "textarea"),
    ("gift_source", "What a gift supports · source", "textarea"),
    ("gift_link1_label", "What a gift supports · paper 1, link text", "text"),
    ("gift_link1_url", "What a gift supports · paper 1, address", "url"),
    ("gift_link2_label", "What a gift supports · paper 2, link text", "text"),
    ("gift_link2_url", "What a gift supports · paper 2, address", "url"),
    ("story_heading", "Student · heading", "text"),
    ("story_text", "Student · who they are", "textarea"),
    ("story_quote", "Student · in their own words", "textarea"),
    ("odds_heading", "The odds · heading", "text"),
    ("odds_stat1", "The odds · first number", "text"),
    ("odds_stat1_label", "The odds · first number, what it means", "textarea"),
    ("odds_stat2", "The odds · second number", "text"),
    ("odds_stat2_label", "The odds · second number, what it means", "textarea"),
    ("odds_text", "The odds · line under the numbers", "textarea"),
    ("odds_source", "The odds · source", "textarea"),
    ("programme_heading", "What Avanti did · heading", "text"),
    ("programme_text", "What Avanti did · paragraph", "textarea"),
    ("programme_point1", "What Avanti did · point 1", "text"),
    ("programme_point2", "What Avanti did · point 2", "text"),
    ("programme_point3", "What Avanti did · point 3", "text"),
    ("programme_closing", "What Avanti did · closing line", "text"),
    ("outcome_heading", "Outcome · heading", "text"),
    ("outcome_stat1", "Outcome · first number", "text"),
    ("outcome_stat1_label", "Outcome · first number, what it means", "textarea"),
    ("outcome_stat2", "Outcome · second number", "text"),
    ("outcome_stat2_label", "Outcome · second number, what it means", "textarea"),
    ("outcome_source", "Outcome · source", "textarea"),
    ("results_heading", "Results · heading", "text"),
    ("results_stat1", "Results · number 1", "text"),
    ("results_stat1_label", "Results · number 1, what it means", "text"),
    ("results_stat2", "Results · number 2", "text"),
    ("results_stat2_label", "Results · number 2, what it means", "text"),
    ("results_stat3", "Results · number 3", "text"),
    ("results_stat3_label", "Results · number 3, what it means", "text"),
    ("results_text", "Results · paragraph under the numbers", "textarea"),
    ("results_source", "Results · source", "text"),
    ("links_heading", "Links · heading", "text"),
    ("film_label", "Film · link text", "text"),
    ("film_note", "Film · note", "text"),
    ("film_url", "Film · address", "url"),
    ("deck_label", "Deck PDF · link text", "text"),
    ("deck_note", "Deck PDF · note", "text"),
    ("report_label", "Annual report · link text", "text"),
    ("report_note", "Annual report · note", "text"),
    ("report_url", "Annual report · address", "url"),
    ("financials_label", "Financials · link text", "text"),
    ("financials_note", "Financials · note", "text"),
    ("financials_url", "Financials · address", "url"),
]
FIELD_KEYS = {k for k, _, _ in PITCH_FIELDS}
PHOTO_SLOTS = [("story", "Student photo"), ("programme", "The programme"), ("outcome", "The outcome")]
MAX_DECK_BYTES = 25 * 1024 * 1024

_INDIA = {
    "home_title": "Give to Avanti Fellows",
    "home_intro": "",   # blank hides it (28 Nov 2026); the gift line under the title says it
    "home_start_heading": "Raise money with your own page",
    "home_start_text": "A birthday, a run, an office drive: start a fundraiser and ask friends and family to give.",
    "home_start_button": "Start a fundraiser",
    "eyebrow": "What your gift supports",
    # From Avanti's public papers (docs.avantifellows.org), not the deck: "What an Avanti graduate
    # earns" (alumni-roi) gives the ₹2.3 lakh two-year CoE cost (so ₹1,15,000 a year), ₹9.2 lakh starting pay,
    # ₹109 lakh over ten years, the ₹52 lakh gap and 14.5x (23x undiscounted). 87% is the deck's 2026
    # JNV Centre of Excellence placement rate (coe-results), what these gifts fund. "Often" first-
    # generation: demographics_2026 says 52%.
    "gift_text": ("₹1,15,000 supports one low-income student, often the first in their family to go "
                  "to college, through a year of Avanti's residential coaching. In 2026, 87% of students at "
                  "our Centres of Excellence in Jawahar Navodaya Vidyalayas won seats at top colleges like "
                  "the IITs, NITs and government medical colleges, breaking the cycle of intergenerational "
                  "poverty."),
    "gift_return": ("Our Centres of Excellence graduates start on about ₹9.2 lakh a year and earn about "
                    "₹1.09 crore over their first ten years: ₹52 lakh more than engineering and science "
                    "graduates outside the top colleges. That is 14.5 times the ₹2.3 lakh that two years "
                    "at a Centre of Excellence cost, or 23 times before discounting."),
    "gift_source": ("Centre of Excellence students who sat JEE or NEET in 2024, 2025 and 2026, each valued at "
                    "the college they reached, from its NIRF placement filing. The figures value where "
                    "students go; they do not estimate how many of those results Avanti caused."),
    "gift_link1_label": "What an Avanti graduate earns",
    "gift_link1_url": "https://docs.avantifellows.org/analyses/alumni-roi/paper/",
    "gift_link2_label": "Non-Linear Returns: what a Centre of Excellence adds",
    "gift_link2_url": "https://docs.avantifellows.org/analyses/avanti-impact-paper/paper/",
    "story_heading": "This is Kajal.",
    "story_text": "A farmer's daughter from Roopnagar, Punjab. She scored 100 in Grade 10 science.",
    "story_quote": "So what if I was born a girl? I have a life to live too.",
    "odds_heading": "Students like Kajal rarely make it to India's top colleges.",
    "odds_stat1": "1 in 267",
    "odds_stat1_label": "students from low-income families win a seat at India's top 5% of STEM colleges.",
    "odds_stat2": "36×",
    "odds_stat2_label": "more likely for a student from the richest fifth of families.",
    "odds_text": "The difference is coaching, guidance and money for exam forms. It isn't talent.",
    "odds_source": ("India's top 5% of STEM colleges: IITs, NITs, IIITs, government medical colleges and the "
                    "best engineering colleges, about 388,000 seats a year. Avanti analysis of NIRF, NMC and "
                    "AISHE data."),
    "programme_heading": "In 2025, Kajal joined Avanti's Centre of Excellence in Mohali.",
    "programme_text": ("We find students like her through tests we run with state governments, and coach the "
                       "best of them for two years inside their own government school. On top of the school's "
                       "teachers, each Centre of Excellence gives them:"),
    "programme_point1": "Physics, Chemistry and Maths teachers who live on campus",
    "programme_point2": "Six hours of coaching a day, and a test every week",
    "programme_point3": "A tablet, a mentor, and help with exam forms, college applications and scholarships",
    "programme_closing": "It costs the family nothing.",
    "outcome_heading": "Six months later, Kajal won a seat at NIT Jalandhar.",
    "outcome_stat1": "₹7.9 lakh",
    "outcome_stat1_label": "a year: what NIT Jalandhar's engineering graduates typically earn.",
    "outcome_stat2": "4×",
    "outcome_stat2_label": "what her whole family earns in a year.",
    "outcome_source": ("Median salary, B.Tech graduates 2023–24 (NIRF 2025). Family income: the ₹2 lakh a "
                       "year limit for Punjab's Meritorious Schools."),
    "results_heading": ("Avanti finds India's top 1% of low-income students and places them in India's top "
                        "STEM colleges."),
    "results_stat1": "8,062",
    "results_stat1_label": "seats won at India's top STEM colleges, 2013 to 2026",
    "results_stat2": "87%",
    "results_stat2_label": "of our 2026 JNV Centre of Excellence students placed (0.38% nationally)",
    "results_stat3": "43",
    "results_stat3_label": "centres in 18 states and union territories",
    "results_text": ("Since 2013, 771 Avanti students have gone to an IIT, 1,765 to an NIT or IIIT, 393 to a "
                     "government medical college and 5,133 to other top engineering colleges. This year, 2,877 "
                     "students in Classes 11 and 12 study at our centres."),
    "results_source": ("Avanti Fellows results, 2013 to 2026. 2026 placement rate: 12 Centres of Excellence with "
                       "a graduating batch, including JEE Advanced and NEET; the national figure is the chance "
                       "for a student from the bottom 80% of families."),
    "links_heading": "See the work for yourself.",
    "film_label": "Watch Kajal's story",
    "film_note": "\"It Starts With Them\", a short film",
    "film_url": "https://www.youtube.com/watch?v=X5RKrmhbsSU",
    "deck_label": "Download our deck (PDF)",
    "deck_note": "Who we are, how we work, and our results",
    "report_label": "Read our annual report",
    "report_note": "2024–25, PDF",
    "report_url": ("https://cdn.prod.website-files.com/6863aabbf1c33a11e813dc06/694a945eb5325c9149984cba_"
                   "Avanti%20Fellows%20Annual%20Report%202024-2025%20comp.pdf"),
    "financials_label": "Financials and registrations",
    "financials_note": "Audited accounts, 80G, 12A and FCRA certificates",
    "financials_url": "https://www.avantifellows.org/donate#reports",
}
_INDIA.update(amounts_once="1000, 2500, 5000, 10000", amounts_month="500, 1000, 2500, 5000")
DEFAULTS = {
    "india": _INDIA,
    "usa": {**_INDIA,
            "outcome_stat1_label": ("a year (about $8,000): what NIT Jalandhar's engineering graduates "
                                    "typically earn."),
            "programme_text": ("Avanti Fellows, in India, finds students like her through tests run with state "
                               "governments, and coaches the best of them for two years inside their own government "
                               "school. On top of the school's teachers, each Centre of Excellence gives them:"),
            "gift_text": ("$1,300 supports one low-income student, often the first in their family to go "
                          "to college, through a year of Avanti's residential coaching. In 2026, 87% of students at "
                          "our Centres of Excellence in Jawahar Navodaya Vidyalayas won seats at top colleges like "
                          "the IITs, NITs and government medical colleges, breaking the cycle of intergenerational "
                          "poverty."),
            "gift_return": ("Centres of Excellence graduates start on about ₹9.2 lakh a year (about $10,500) and "
                            "earn about ₹1.09 crore (about $124,000) over their first ten years: ₹52 lakh more "
                            "than engineering and science graduates outside the top colleges. That is 14.5 times "
                            "the cost of two years at a Centre of Excellence, or 23 times before discounting."),
            "amounts_once": "50, 100, 250, 500", "amounts_month": "25, 50, 100, 250",
            "home_title": "Give to Avanti Fellows USA",
            "home_intro": ("Avanti Fellows USA is a US nonprofit that supports free coaching for students from "
                           "low-income families in India."),
            "financials_label": "Financials and transparency",
            "financials_note": "Avanti Fellows USA, a 501(c)(3) nonprofit: annual reports",
            "financials_url": "https://avantifellowsusa.org/donate"},
}
assert all(set(d) == FIELD_KEYS for d in DEFAULTS.values())


def ensure_tables() -> None:
    with webdb._conn() as c:
        for s in DDL:
            c.execute(s)


def _home(home: str) -> str:
    if home not in HOMES:
        raise UserError("Pick India or USA")
    return home


# ------------------------------------------------------------------ the pitch: read / edit
def pitch(home: str) -> dict:
    """The pitch for a charity: DEFAULTS with the team's edits on top."""
    ensure_tables()
    out = dict(DEFAULTS[_home(home)])
    with webdb._conn() as c:
        for r in c.execute("SELECT key, value FROM fundraiser_pitch WHERE home = ?", (home,)).fetchall():
            if r["key"] in FIELD_KEYS:
                out[r["key"]] = r["value"] or ""
    return out


def _photo_row(home: str, slot: str) -> dict | None:
    ensure_tables()
    with webdb._conn() as c:
        r = c.execute("SELECT mime, data, updated_at FROM fundraiser_pitch_photos WHERE home=? AND slot=?",
                      (home, slot)).fetchone()
    return dict(r) if r else None


def photo_bytes(home: str, slot: str) -> tuple[bytes, str, str] | None:
    """(bytes, mime, version) of a pitch photo: the edited one, else the default file."""
    if home not in HOMES or slot not in dict(PHOTO_SLOTS):
        return None
    r = _photo_row(home, slot)
    if r:
        return r["data"], r["mime"], r["updated_at"] or ""
    # The deployment's own default photo (its bucket; students' photos never ship in the
    # repo), else the neutral placeholder the repo carries.
    import private_assets
    data = private_assets.read(f"fundraiser/{slot}.jpg")
    if data:
        return data, "image/jpeg", "default"
    p = ASSETS / f"{slot}.jpg"
    return (p.read_bytes(), "image/jpeg", "default") if p.exists() else None


def _require_editor(user: str) -> None:
    import fundraisers
    if not fundraisers.can_approve(user):
        raise Forbidden("Only admins and the fundraising team can edit the fundraiser page content")


def getFundraiserPitch(user, home):
    """Everything the Page content screen shows for one charity."""
    home = _home(home)
    values, defaults = pitch(home), DEFAULTS[home]
    photos = []
    for slot, label in PHOTO_SLOTS:
        b = photo_bytes(home, slot)
        photos.append({"slot": slot, "label": label, "edited": bool(_photo_row(home, slot)),
                       "src": f"data:{b[1]};base64,{base64.b64encode(b[0]).decode()}" if b else ""})
    d = deck(home)
    import fundraisers
    return {"home": home, "can_edit": fundraisers.can_approve(user),
            "fields": [{"key": k, "label": lab, "kind": kind, "value": values[k], "default": defaults[k],
                        "edited": values[k] != defaults[k]} for k, lab, kind in PITCH_FIELDS],
            "photos": photos, "deck": {"exists": bool(d), "bytes": len(d) if d else 0,
                                       "url": deck_url(home, d) if d else ""}}


def saveFundraiserPitch(user, home, values):
    """Save edited fields. A value equal to the default goes back to following the default."""
    _require_editor(user)
    home = _home(home)
    values = values or {}
    unknown = set(values) - FIELD_KEYS
    if unknown:
        raise UserError(f"Unknown field: {sorted(unknown)[0]}")
    ensure_tables()
    before, now, changes = pitch(home), webdb.now_iso(), []
    with webdb._conn() as c:
        for k, v in values.items():
            v = str(v if v is not None else "").strip()[:2000]
            if dict((f[0], f[2]) for f in PITCH_FIELDS)[k] == "url" and v and not re.match(r"^https?://\S+$", v):
                raise UserError(f"“{v[:60]}” isn't a web address (it should start with https://)")
            if dict((f[0], f[2]) for f in PITCH_FIELDS)[k] == "amounts":
                v = ", ".join(str(n) for n in parse_amounts(v, home, "once" if k == "amounts_once" else "month"))
                if k == "amounts_once" and not v:
                    raise UserError("List at least one one-time amount")
            if v == before[k]:
                continue
            if v == DEFAULTS[home][k]:
                c.execute("DELETE FROM fundraiser_pitch WHERE home=? AND key=?", (home, k))
            else:
                c.execute("INSERT INTO fundraiser_pitch (home, key, value, updated_at, updated_by) VALUES (?,?,?,?,?) "
                          "ON CONFLICT(home, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, "
                          "updated_by=excluded.updated_by", (home, k, v, now, user))
            changes.append({"field": k, "old": before[k][:200], "new": v[:200]})
    if changes:
        webdb.log_change("fundraiser_pitch", home, "edit", user, changes)
    return getFundraiserPitch(user, home)


def setFundraiserPitchPhoto(user, home, slot, data_url):
    """Set a pitch photo (a data: URL) or, with "", go back to the default photo."""
    _require_editor(user)
    home = _home(home)
    if slot not in dict(PHOTO_SLOTS):
        raise UserError("Unknown photo")
    ensure_tables()
    with webdb._conn() as c:
        if not data_url:
            c.execute("DELETE FROM fundraiser_pitch_photos WHERE home=? AND slot=?", (home, slot))
        else:
            import fundraisers
            jpeg = fundraisers._jpeg(data_url)        # validated, shrunk to 1600px, EXIF dropped
            c.execute("INSERT INTO fundraiser_pitch_photos (home, slot, mime, data, updated_at) VALUES (?,?,?,?,?) "
                      "ON CONFLICT(home, slot) DO UPDATE SET mime=excluded.mime, data=excluded.data, "
                      "updated_at=excluded.updated_at", (home, slot, "image/jpeg", jpeg, webdb.now_iso()))
    webdb.log("fundraiser_pitch", home, "edit", f"photo {slot} " + ("set" if data_url else "back to default"), user)
    return getFundraiserPitch(user, home)


# ------------------------------------------------------------------ deck PDF (GCS)
_DECK_CACHE: dict = {}
DECK_TTL = 600


def _deck_key(home: str) -> str:
    return f"give/decks/{home}.pdf"


def deck(home: str) -> bytes | None:
    """The deck PDF for a charity from GCS, cached for 10 minutes (a miss too)."""
    hit = _DECK_CACHE.get(home)
    if hit and time.time() - hit[0] < DECK_TTL:
        return hit[1]
    data = None
    try:
        import gcs_sync
        data = gcs_sync.pull_bytes(_deck_key(home))
    except Exception as e:  # noqa: BLE001 — no deck is a page without the link, not an error page
        print(f"[fundraiser_page] deck read failed: {e}")
    _DECK_CACHE[home] = (time.time(), data)
    return data


def deck_url(home: str, data: bytes) -> str:
    """The deck's link, versioned by its content: Cloudflare keeps /give/deck/* for hours
    whatever max-age we send, so a new upload needs a new URL to show up at once."""
    return f"/give/deck/{home}.pdf?v={hashlib.sha1(data).hexdigest()[:10]}"


def setFundraiserDeck(user, home, data_url):
    """Upload the deck PDF (a data: URL) to GCS, replacing the current one."""
    _require_editor(user)
    home = _home(home)
    m = re.match(r"^data:application/pdf;base64,(.*)$", data_url or "", re.S)
    if not m:
        raise UserError("Choose a PDF file")
    try:
        data = base64.b64decode(m.group(1), validate=False)
    except (binascii.Error, ValueError):
        raise UserError("That PDF couldn't be read")
    if not data.startswith(b"%PDF"):
        raise UserError("That file isn't a PDF")
    if len(data) > MAX_DECK_BYTES:
        raise UserError("That PDF is over 25 MB; export a smaller one")
    import gcs_sync
    if not gcs_sync.writable() or not gcs_sync.push_bytes(_deck_key(home), data, "application/pdf"):
        raise UserError("The deck couldn't be saved here; upload it on the live CRM")
    _DECK_CACHE.pop(home, None)
    webdb.log("fundraiser_pitch", home, "edit", f"deck PDF uploaded ({len(data) // 1024} KB)", user)
    return getFundraiserPitch(user, home)


# ------------------------------------------------------------------ the page
def _e(s) -> str:
    return html.escape(str(s or ""))


def _money(cur: str, n: float) -> str:
    import giving_india
    return giving_india._inr(round(n)) if cur == "INR" else f"${round(n):,}"


def _ratio(r: float) -> str:
    return {1.0: "1:1", 2.0: "2:1", 3.0: "3:1", 0.5: "1:2"}.get(r, f"{r:g}:1")


CSS = """
:root{--cream:#FDFAF1;--paper:#FFFFFF;--ink:#141413;--body:#3C3C3C;--muted:#6F6858;--amber:#B5610A;
--orange:#E2750F;--terracotta:#CD4638;--match:#F6B61C;--rule:#EBE4D5;--tint:#FBF2E2;
--head:'Lora',Georgia,serif;--sans:'Figtree',-apple-system,'Segoe UI',Helvetica,Arial,sans-serif}
*{box-sizing:border-box}body{background:var(--cream);color:var(--ink);font-family:var(--sans);font-size:17px;line-height:1.55;margin:0}
img{max-width:100%;display:block}h1,h2,h3{font-family:var(--head);margin:0;line-height:1.15;text-wrap:balance}p{margin:0}a{color:var(--amber)}
[hidden]{display:none!important}.col{max-width:620px;margin:0 auto;padding:0 18px}
header.site{display:flex;align-items:center;gap:12px;padding:14px 0;border-bottom:1px solid var(--rule)}
header.site .brand{flex:1;display:flex;align-items:center}header.site .brand img{height:36px;width:auto}
header.site nav{display:flex;gap:14px;font-size:14px;font-weight:600}header.site nav a{color:var(--body);text-decoration:none}header.site nav a.cta{color:var(--amber)}
.ask{padding:22px 0 8px;display:flex;flex-direction:column;gap:16px}.ask .hero{width:100%;max-height:360px;object-fit:cover;border-radius:14px}
.ask h1{font-size:clamp(28px,6vw,36px)}.by{color:var(--body);font-size:16px}
.card{background:var(--paper);border:1px solid var(--rule);border-radius:14px;padding:18px}
.tot{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}.tot .k{font-size:12px;font-weight:600;color:var(--muted)}.tot .v{font-size:22px;font-weight:800;font-variant-numeric:tabular-nums}
.bar{display:flex;height:12px;border-radius:99px;background:var(--rule);overflow:hidden;margin:12px 0 6px}.bar i{display:block;height:100%}
.meta{display:flex;justify-content:space-between;font-size:13px;color:var(--muted)}.matchline{font-size:14px;color:var(--body)}
.give{background:var(--paper);border:1px solid var(--rule);border-radius:16px;padding:20px 16px;display:flex;flex-direction:column;gap:14px}
.give h2{font-size:22px}#give-form,#fields{display:flex;flex-direction:column;gap:12px}
.cit{background:var(--tint);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px;font-size:15px}
.cit label{display:flex;gap:10px;align-items:flex-start}.cit input{width:18px;height:18px;margin-top:3px;accent-color:var(--amber);flex:none}
.presets{display:grid;grid-template-columns:repeat(var(--cols,3),minmax(0,1fr));gap:8px}
.presets button{font:inherit;font-weight:700;font-size:15px;padding:11px 4px;border:1px solid var(--rule);background:var(--cream);border-radius:9px;cursor:pointer;color:var(--ink)}
.presets button[aria-pressed="true"]{border-color:var(--amber);color:var(--amber);background:var(--tint)}
.presets button.other{grid-column:1/-1;justify-self:start;border:0;background:none;padding:2px 0;font-weight:600;font-size:14px;color:var(--muted);text-decoration:underline;text-underline-offset:3px}
.presets button.other[aria-pressed="true"]{color:var(--amber);background:none}
.freq{display:grid;grid-template-columns:1fr 1fr;gap:0;margin-bottom:10px;border:1px solid var(--rule);border-radius:9px;overflow:hidden}
.freq button{font:inherit;font-weight:700;font-size:14px;padding:9px 4px;border:0;background:var(--cream);cursor:pointer;color:var(--ink)}
.freq button[aria-pressed="true"]{background:var(--amber);color:#fff}
.previewbar{background:var(--tint);border:1px solid var(--amber);border-radius:10px;padding:12px 14px;margin-top:18px;font-size:15px}
.f{display:flex;flex-direction:column;gap:4px;font-size:13px;font-weight:600;color:var(--body)}
.f input,.f textarea{font:inherit;font-size:16px;font-weight:400;border:1px solid #DCD3C0;border-radius:9px;padding:10px 12px;background:#fff;width:100%;color:var(--ink)}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:10px}.ck{display:flex;gap:10px;align-items:flex-start;font-size:15px;color:var(--body)}
.ck input{width:18px;height:18px;margin-top:3px;accent-color:var(--amber);flex:none}
.btn{display:block;text-align:center;background:var(--amber);color:#fff;font:inherit;font-weight:700;font-size:18px;border:0;border-radius:10px;padding:14px;text-decoration:none;cursor:pointer;width:100%}
.btn:disabled{opacity:.6}.redirect{background:#EAF2FC;color:#173F68;border:1px solid #C7DBF3;border-radius:10px;padding:14px;font-size:15px;display:flex;flex-direction:column;gap:12px}
.redirect .btn{background:#1F5A95}.err{background:#FBE9E6;color:var(--terracotta);border-radius:8px;padding:10px 12px;font-size:15px}
.ferr{background:#FBE9E6;color:var(--terracotta);border-radius:8px;padding:9px 12px;font-size:15px;font-weight:600}
.ferr .why{display:block;margin-top:4px;font-weight:400;font-size:13px;line-height:1.45;color:var(--body)}
#give-form [aria-invalid="true"]{border-color:var(--terracotta);box-shadow:0 0 0 2px #FBE9E6}
.ferr.below{margin-top:8px;font-weight:500}.ferr.below a{color:var(--terracotta);font-weight:700;white-space:nowrap}
.pay{font-size:13px;color:var(--muted);text-align:center}.startbox{display:flex;gap:14px;align-items:center;justify-content:space-between;background:var(--tint);border-radius:12px;padding:14px 16px;margin:18px 0 4px}.startbox b{display:block;color:var(--ink)}.startbox span{font-size:14px;color:var(--body)}.btn2{flex:none;border:1.5px solid var(--amber);color:var(--amber);border-radius:10px;padding:10px 14px;font-weight:700;text-decoration:none;white-space:nowrap}.btn2:hover{background:var(--amber);color:#fff}@media (max-width:420px){.startbox{flex-direction:column;align-items:stretch;text-align:left}.btn2{text-align:center}}.note{font-size:13px;color:var(--muted);margin-top:-4px}.tax{font-size:14px;color:var(--body);background:var(--cream);border-radius:10px;padding:12px 14px}
#checkout{min-height:420px}.story-p{white-space:pre-line}
.sup{list-style:none;padding:0;margin:0}.sup li{display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-bottom:1px solid var(--rule);font-size:15px}.sup q{display:block;font-family:var(--head);font-style:italic;color:var(--body);margin-top:2px;quotes:"“" "”"}
h2.sec{font-size:20px;margin-top:8px}
.divider{margin-top:36px;padding-top:26px;border-top:1px solid var(--rule)}.eyebrow{font-size:12px;font-weight:700;letter-spacing:.09em;text-transform:uppercase;color:var(--amber)}
.beat{padding:24px 0;display:flex;flex-direction:column;gap:14px}.beat h2{font-size:clamp(25px,5.4vw,32px)}
.photo{border-radius:14px;width:100%;aspect-ratio:16/10;object-fit:cover}.photo.tall{aspect-ratio:4/3;object-position:58% 60%}
.quote{font-family:var(--head);font-style:italic;font-size:21px;line-height:1.4;border-left:3px solid var(--orange);padding-left:14px}
.stats{display:grid;grid-template-columns:1fr 1fr;gap:12px}.stat{background:var(--paper);border:1px solid var(--rule);border-radius:12px;padding:14px 16px}
.stat b{display:block;font-size:32px;font-weight:800;line-height:1.05;color:var(--terracotta)}.stat.g b{color:var(--amber)}.stat span{font-size:14px;line-height:1.35;color:var(--body);display:block;margin-top:6px}
.tiles{display:grid;gap:10px}.tile{display:flex;gap:12px;align-items:flex-start;background:var(--paper);border:1px solid var(--rule);border-radius:12px;padding:12px 14px;font-size:15px}
.tile .n{flex:none;width:28px;height:28px;border-radius:50%;background:var(--tint);color:var(--amber);font-weight:800;display:grid;place-items:center;font-size:14px}
.gift{font-family:var(--head);font-size:20px;line-height:1.45;color:var(--ink);background:var(--tint);border-radius:12px;padding:16px 18px;margin-top:12px}.gift b{color:var(--amber)}.hometop{margin:6px 0 18px}.hometop .gift{margin-top:8px}.gift-ret{font-size:17px;line-height:1.5;color:var(--ink);margin:12px 0 6px}.papers a{color:var(--amber);text-decoration:underline}
.src{font-size:12px;color:var(--muted);line-height:1.45}.big3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.big3 div{background:var(--paper);border:1px solid var(--rule);border-radius:12px;padding:12px}.big3 b{display:block;font-size:26px;font-weight:800;color:var(--amber)}.big3 span{font-size:13px;color:var(--body);line-height:1.3;display:block}
.links{display:grid;gap:10px}.links a{display:flex;justify-content:space-between;gap:12px;align-items:center;background:var(--paper);border:1px solid var(--rule);border-radius:12px;padding:14px 16px;text-decoration:none;color:var(--ink);font-weight:600}
.links small{display:block;font-weight:400;color:var(--muted);font-size:13px}.links .go{color:var(--amber);font-size:20px}
footer{font-size:12px;color:var(--muted);padding:22px 0 36px;border-top:1px solid var(--rule);margin-top:24px}
@media (max-width:420px){.big3 b{font-size:21px}.stat b{font-size:27px}.row2{grid-template-columns:1fr}}
"""

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="stylesheet" '
         'href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;600;700;800&family=Lora:ital,wght@0,600;0,700;1,500&display=swap">')


def share_tags(title: str, description: str, image: str, url: str) -> str:
    """Open Graph + Twitter tags, so WhatsApp, iMessage, LinkedIn and X show a card with the
    photo when the link is shared. `image` and `url` are paths on this site; crawlers need them
    absolute."""
    import server
    base = server.WEB_BASE_URL
    desc = " ".join((description or "").split())
    desc = desc if len(desc) <= 200 else desc[:197].rsplit(" ", 1)[0] + "…"
    tags = [("og:type", "website"), ("og:title", title), ("og:description", desc), ("og:url", base + url),
            ("og:image", base + image), ("og:image:width", "1200"), ("og:image:height", "630"),
            ("og:image:type", "image/jpeg")]
    out = "".join(f'<meta property="{k}" content="{_e(v)}">' for k, v in tags)
    return (out + '<meta name="twitter:card" content="summary_large_image">'
            f'<meta name="description" content="{_e(desc)}">')


def share_jpeg(data: bytes) -> bytes:
    """A photo cut to 1200×630 (the shape link previews use) and kept small: WhatsApp skips a
    preview image much over 300 KB."""
    from PIL import Image, ImageOps
    im = ImageOps.fit(Image.open(io.BytesIO(data)).convert("RGB"), (1200, 630), centering=(0.5, 0.4))
    for q in (82, 72, 62, 52):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
        if buf.tell() <= 280_000:
            break
    return buf.getvalue()


def pitch_share_url(home: str) -> str:
    b = photo_bytes(home, "story")
    return f"/give/pitch/{home}/share.jpg?v={_e(b[2] if b else '')}"


def shell(home: str, title: str, body: str, share: str = "") -> str:
    s = SITE[home]
    nav = "".join(f'<a href="{_e(u)}">{_e(t)}</a>' for t, u in s["nav"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{_e(title)} · {_e(s['name'])}</title>
{share}{FONTS}<style>{CSS}</style></head><body><div class="col">
<header class="site"><a class="brand" href="{_e(s['home'])}"><img src="/give/logo/{home}.png" alt="{_e(s['name'])}"></a>
<nav>{nav}<a class="cta" href="{_e(s['donate'])}">Website ›</a></nav></header>
{body}
{_footer(home)}
</div></body></html>"""


def _footer(home: str) -> str:
    import giving_india
    import receipts
    if home == "india":
        return (f'<footer>{_e(giving_india.ORG)} is a charitable trust registered in India (PAN {giving_india.ORG_PAN}). '
                'Gifts are eligible for a tax deduction under section 80G. Payments are processed by Razorpay. '
                f'Questions? {_e(giving_india.ORG_EMAIL)} · <a href="/privacy/india">Privacy</a> · <a href="/terms/india">Terms</a></footer>')
    return (f'<footer>{_e(receipts.ORG_NAME)} is a 501(c)(3) nonprofit, EIN {receipts.ORG_EIN}, which has full discretion '
            'and control over the use of all gifts. Gifts are tax-deductible to the extent allowed by law. Payments are processed by Stripe. Questions? {_e(receipts.ORG_EMAIL)} · '
            '<a href="/privacy/usa">Privacy</a> · <a href="/terms/usa">Terms</a></footer>')


def _tax(home: str) -> str:
    import giving_india
    import receipts
    if home == "india":
        return (f'<div class="tax"><b>Tax receipt.</b> {_e(giving_india.ORG)} is a charitable trust registered in India '
                f'(PAN {giving_india.ORG_PAN}). Your gift is eligible for a tax deduction under section 80G, and your '
                '80G receipt arrives by email. We need your PAN and address for it, and for our annual report to the '
                'Income Tax Department.</div>')
    return (f'<div class="tax"><b>Tax receipt.</b> {_e(receipts.ORG_NAME)} is a 501(c)(3) nonprofit, EIN '
            f'{receipts.ORG_EIN}. It has full discretion and control over how gifts are used, including any grants '
            'it makes to organisations in India. Your gift is tax-deductible to the extent allowed by law, and your '
            'receipt arrives by email.</div>')


def _totals(f: dict, t: dict, cur: str) -> str:
    x = t[cur]
    goal = x["goal"] or max(x["total"], 1)
    rw = min(100, x["raised"] / goal * 100)
    mw = min(100 - rw, x["matched"] / goal * 100)
    match = ""
    if x["ratio"]:
        per = f", up to {_money(cur, x['per_gift'])} a gift" if x["per_gift"] else ""
        left = (f" {_money(cur, x['match_left'])} of the {_money(cur, x['cap'])} match is left."
                if x["match_left"] is not None else "")
        match = (f'<p class="matchline">Gifts are matched {_ratio(x["ratio"])} by '
                 f'{_e(f.get("match_name") or "a supporter")}{per}.{left}</p>')
    mcell = (f'<div><div class="k">Matched</div><div class="v">{_money(cur, x["matched"])}</div></div>'
             if x["ratio"] else "<div></div>")
    pct = (f'<b>{round(x["total"] / x["goal"] * 100)}%</b> of {_money(cur, x["goal"])}' if x["goal"] else "")
    return f"""<div class="card">
<div class="tot"><div><div class="k">Raised</div><div class="v">{_money(cur, x["raised"])}</div></div>{mcell}
<div><div class="k">Total</div><div class="v" style="color:var(--amber)">{_money(cur, x["total"])}</div></div></div>
<div class="bar" role="img" aria-label="Raised and matched against the goal"><i style="width:{rw:.1f}%;background:var(--amber)"></i><i style="width:{mw:.1f}%;background:var(--match)"></i></div>
<div class="meta"><span>{pct}</span><span>{x["donors"]} gift{'s' if x['donors'] != 1 else ''}</span></div>{match}</div>"""


REQ = '<span class="req" aria-hidden="true" style="color:#CD4638"> *</span>'   # marks a required field
MAX_AMOUNTS = 6
FREQ_WORD = {"once": "", "month": " a month"}


def _limits(home: str, freq: str) -> tuple[float, float]:
    """The smallest and largest gift each checkout takes (giving_india / giving)."""
    import giving
    import giving_india
    if home == "india":
        return giving_india.MIN_INR, giving_india.MAX_INR[freq]
    return giving.MIN_USD, giving.MAX_USD


def parse_amounts(text, home: str, freq: str) -> list[int]:
    """“1000, 2500, 5000” → [1000, 2500, 5000]: whole amounts the checkout accepts, in order,
    no repeats, at most MAX_AMOUNTS. Blank → []. Raises UserError for anything else. A comma
    always separates two amounts (“2,500” is 2 and 500), so the rule is the same in ₹ and $."""
    out: list[int] = []
    lo, hi = _limits(home, freq)
    sym = SITE[home]["sym"]
    for part in re.split(r"[,;\s]+", str(text or "").strip()):
        raw = part.replace("₹", "").replace("$", "").strip()
        if not raw:
            continue
        if not re.fullmatch(r"\d+", raw):
            raise UserError(f"“{part.strip()}” isn't a whole amount: list amounts like 1000, 2500, 5000")
        n = int(raw)
        if not lo <= n <= hi:
            raise UserError(f"{sym}{n} is outside what the form takes ({_range(home, freq)}). "
                            "Write each amount without commas inside it, like 2500, and put a comma between amounts")
        if n not in out:
            out.append(n)
    if len(out) > MAX_AMOUNTS:
        raise UserError(f"Up to {MAX_AMOUNTS} amounts fit on the form")
    return out


def gift_amounts(f: dict, home: str) -> dict:
    """{"once": [...], "month": [...]} for a give form. A fundraiser's own lists win, else the
    charity's (Page content). Monthly is offered on a fundraiser page only when it turns it on
    (`monthly`), and on the donate page whenever the charity has monthly amounts. A stored list
    that no longer parses (limits changed) falls back rather than breaking the page."""
    p = pitch(home)
    out = {}
    for freq, own, dflt in (("once", "amounts", "amounts_once"), ("month", "amounts_month", "amounts_month")):
        got = []
        for text in (f.get(own) if f.get("fundraiser_id") else "", p.get(dflt), DEFAULTS[home][dflt]):
            try:
                got = parse_amounts(text, home, freq)
            except UserError:
                got = []
            if got:
                break
        out[freq] = got
    if not out["once"]:
        out["once"] = parse_amounts(DEFAULTS[home]["amounts_once"], home, "once")
    offer = (f.get("monthly") == "1") if f.get("fundraiser_id") else bool((p.get("amounts_month") or "").strip())
    if home == "india":   # ₹ monthly needs Razorpay Subscriptions, not yet on (giving_india.RECURRING)
        import giving_india
        offer = offer and giving_india.RECURRING
    if not offer:
        out["month"] = []
    return out


def _range(home: str, freq: str) -> str:
    lo, hi = _limits(home, freq)
    cur = SITE[home]["cur"]
    return f"{_money(cur, lo)} to {_money(cur, hi)}{FREQ_WORD[freq]}"


# "Other" sits under the amount buttons as a small link, so the amounts stay the main choice.
OTHER = '<button type="button" class="other" data-v="other" aria-pressed="false">Other amount</button>'


def _cols(n: int) -> int:
    """Amount buttons per row: all in one row up to four, else rows of three."""
    return n if n <= 4 else 3


def _start(amounts: list[int]) -> int:
    """The amount picked when the form opens: the second, as on the main sites' forms."""
    return amounts[1] if len(amounts) > 1 else amounts[0]


def _give(f: dict, t: dict, home: str, base: str = "", preview: bool = False) -> str:
    """The give form. `base` is where it posts and returns (default this fundraiser's /give/f/<id>;
    the general donate pages pass /give/home/<home>). `preview`: the team's look at a page before
    approval, with the Give button switched off."""
    s, cur = SITE[home], SITE[home]["cur"]
    x = t[cur]
    fid = f["fundraiser_id"]
    am = gift_amounts(f, home)
    pick = _start(am["once"])
    chips = "".join(f'<button type="button" data-v="{a}" aria-pressed="{str(a == pick).lower()}">'
                    f'{_money(cur, a)}</button>' for a in am["once"])
    chips += OTHER
    ranges = {k: _range(home, k) for k in am if am[k]}
    freq = ""
    if am["month"]:
        freq = ('<div class="freq" id="freq" role="radiogroup" aria-label="How often">'
                '<button type="button" data-f="once" aria-pressed="true">Once</button>'
                '<button type="button" data-f="month" aria-pressed="false">Monthly</button></div>')
    matchline = ""
    if x["ratio"]:
        per = f", up to {_money(cur, x['per_gift'])} a gift" if x["per_gift"] else ""
        until = (", " if per else " ") + "until the match runs out" if x["cap"] else ""   # no cap: every gift
        matchline = f'<p class="matchline">Every gift is matched {_ratio(x["ratio"])}{per}{until}.</p>'
    india = home == "india"
    cit = ""
    if india:
        cit = f"""<div class="cit" role="radiogroup" aria-label="Citizenship">
<label><input type="radio" name="citizen" value="yes" required><span><b>I am an Indian citizen</b> (I hold an Indian passport), and this gift is from my own money. Indian citizens living abroad can give from their own savings, through an Indian bank account, card or UPI.</span></label>
<label><input type="radio" name="citizen" value="no"><span>I am not an Indian citizen (this includes OCI and PIO card holders)</span></label></div>
<div class="redirect" id="notcit" hidden><span><b>This page can only accept gifts from Indian citizens.</b> Under India's Foreign Contribution (Regulation) Act, a gift from anyone else, including OCI and PIO card holders, can only be received into a separate, specially registered bank account, and not through this page.</span>
<span>You may wish to give to <b>Avanti Fellows USA</b> instead. It is a separate US nonprofit, a 501(c)(3), that supports education in India and decides for itself how its funds are used. A gift to it is not part of this fundraiser.</span>
<a class="btn" href="{AF_USA_DONATE}">Visit Avanti Fellows USA ›</a></div>"""
    india_fields = f"""<div class="row2"><label class="f"><span>PAN{REQ}</span><input name="pan" maxlength="10" style="text-transform:uppercase" placeholder="ABCDE1234F" autocomplete="off"></label>
<label class="f">Mobile (optional)<input name="phone" type="tel" autocomplete="tel"></label></div>
<label class="f"><span>Address, with PIN code{REQ}</span><textarea name="address" rows="2" autocomplete="street-address"></textarea></label>
<label class="f">Giving for your child or someone else? Their name (optional)<input name="gift_for" maxlength="100"></label>
<p class="note">The receipt stays in your name, for your 80G deduction. Where the page lists givers, it shows their name instead of yours.</p>""" if india else ""
    first = ((f.get("message_for") or "").strip()
             or (f.get("organiser_name") or "").strip().split(" ")[0])   # "Messages are for", else the organiser
    public = f.get("show_supporters") == "1"
    msg_label = (f"A message for {_e(first)} (optional)" if first
                 else "A message (optional)" if f.get("fundraiser_id") else "Comments (optional)")
    message = (f'<label class="f">{msg_label}<textarea name="comments" rows="2" maxlength="250"></textarea></label>'
               + ('<p class="note">Shown on the page with your first name if you tick the box below.</p>' if public else ""))
    show = ('<label class="ck"><input type="checkbox" name="show_name" value="1" checked><span>Show my first name and '
            'amount on this page</span></label>') if f.get("show_supporters") == "1" else ""
    if (f.get("organiser_email") or "").strip():   # fundraiser_notify emails them each gift
        who = (f.get("organiser_name") or "").strip()
        # No organiser name = an appeal the team runs for itself (the public sign-up form requires
        # a name), so the team, not "the organiser", is who thanks the donor.
        show += (f'<p class="note">{_e(who)} is told your name and the amount, so they can thank you.</p>' if who
                 else '<p class="note">Our team sees your name and the amount, so we can thank you.</p>')
    return f"""<section class="give" id="give"><h2>Give</h2>{matchline}
<form id="give-form" novalidate>{cit}
<div id="fields">{freq}<div class="presets" id="presets" style="--cols:{_cols(len(am['once']))}">{chips}</div>
<label class="f" id="otherbox" hidden><span>Your amount (<span id="range">{_e(ranges["once"])}</span>)</span><input name="amount" id="amount" inputmode="decimal" placeholder="{s['sym']}" autocomplete="off"></label>
<label class="f"><span>{"Your full name, as on your PAN" if india else "Full name"}{REQ if india else ""}</span><input name="name" autocomplete="name"></label>
<label class="f"><span>Email{REQ if india else ""}</span><input name="email" type="email" autocomplete="email"></label>{india_fields}{message}{show}
<button class="btn" type="submit" id="go"{" disabled" if preview else ""}>{"Gifts open once the page is approved" if preview else "Give " + _money(cur, pick)}</button><p class="pay">{_e(s['pay'])}</p></div></form>
<div id="pay" hidden><div id="checkout"></div></div>
{_tax(home)}</section>
<script>
(function(){{
  const BASE={json.dumps(base or "/give/f/" + fid)}, HOME={json.dumps(home)}, SYM={json.dumps(s['sym'])}, LOC={json.dumps('en-IN' if india else 'en-US')};
  const AM={json.dumps(am)}, RANGE={json.dumps(ranges)}, PREVIEW={json.dumps(preview)};
  const form=document.getElementById("give-form"), go=document.getElementById("go"),
        amount=document.getElementById("amount"), presets=document.getElementById("presets"), fields=document.getElementById("fields"),
        notcit=document.getElementById("notcit"), freqs=document.getElementById("freq");
  let pick={pick}, freq="once";
  const otherbox=document.getElementById("otherbox");
  const val=()=>pick?pick:(parseFloat(String(amount.value).replace(/[^0-9.]/g,""))||0);
  const label=()=>{{if(PREVIEW)return; go.textContent=val()>0?"Give "+SYM+val().toLocaleString(LOC)+(freq==="month"?" a month":""):"Give";}};
  const chip=a=>'<button type="button" data-v="'+a+'" aria-pressed="'+(a===pick)+'">'+SYM+a.toLocaleString(LOC)+'</button>';
  // Once / Monthly: each has its own amount buttons.
  if(freqs)freqs.addEventListener("click",e=>{{const b=e.target.closest("button"); if(!b)return;
    freq=b.dataset.f; const l=AM[freq]; pick=l[l.length>1?1:0];
    presets.innerHTML=l.map(chip).join("")+{json.dumps(OTHER)}; presets.style.setProperty("--cols",l.length<=4?l.length:3);
    otherbox.hidden=true; amount.value=""; document.getElementById("range").textContent=RANGE[freq];
    freqs.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed",String(x===b))); label();}});
  // A preset, or "Other", which alone opens the amount box: one amount at a time.
  presets.addEventListener("click",e=>{{const b=e.target.closest("button"); if(!b)return;
    const other=b.dataset.v==="other"; pick=other?0:+b.dataset.v; otherbox.hidden=!other;
    if(other)amount.focus(); else amount.value="";
    presets.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed",String(x===b))); label();}});
  amount.addEventListener("input",label);
  form.addEventListener("change",e=>{{if(e.target.name==="citizen"){{const no=e.target.value==="no"; fields.hidden=no; if(notcit)notcit.hidden=!no; clearErr();}}}});
  // An error shows beside the input it is about (the server names it), else just above Give, so it
  // is on screen where the donor tapped. Plain window.scrollTo, not scrollIntoView's options: on
  // phones those were ignored and the message sat off-screen, so Give looked dead (Dec 2026).
  const clearErr=()=>{{form.querySelectorAll(".ferr").forEach(x=>x.remove());
    form.querySelectorAll("[aria-invalid]").forEach(x=>x.removeAttribute("aria-invalid"));}};
  const bring=el=>window.scrollTo(0,Math.max(0,el.getBoundingClientRect().top+window.pageYOffset-window.innerHeight/3));
  const fail=(m,field,why)=>{{
    clearErr(); go.disabled=false;
    const box=document.createElement("div"); box.className="ferr"; box.setAttribute("role","alert");
    box.textContent=m||"Something went wrong. Please try again.";
    if(why){{const w=document.createElement("span"); w.className="why"; w.textContent=why; box.appendChild(w);}}
    const el=field&&field!=="citizen"?form.elements[field]:null;
    let host=field==="citizen"?form.querySelector(".cit"):(el&&el.offsetParent!==null?el.closest("label"):null);
    if(host&&host.parentElement.classList.contains("row2"))host=host.parentElement;
    if(!host){{go.after(box); bring(box); return;}}   // no field to point at: under the button
    host.after(box);
    if(el){{el.setAttribute("aria-invalid","true"); try{{el.focus({{preventScroll:true}});}}catch(x){{}}}}
    // …and a line under Give, where the donor tapped, in case the page didn't move for them.
    const note=document.createElement("div"); note.className="ferr below"; note.setAttribute("aria-hidden","true");
    note.textContent=box.firstChild.textContent+" ";
    const back=document.createElement("a"); back.href="#"; back.textContent="Show me ↑";
    back.addEventListener("click",ev=>{{ev.preventDefault(); bring(box); if(el)try{{el.focus();}}catch(x){{}}}});
    note.appendChild(back); go.after(note);
    bring(box);
  }};
  form.addEventListener("input",e=>{{if(e.target.getAttribute("aria-invalid")==="true")clearErr();}});
  const load=(src,g)=>new Promise((ok,bad)=>{{if(window[g])return ok(); const s=document.createElement("script"); s.src=src; s.onload=ok; s.onerror=bad; document.head.appendChild(s);}});
  form.addEventListener("submit",async e=>{{
    e.preventDefault(); clearErr(); if(PREVIEW)return;
    const d=Object.fromEntries(new FormData(form).entries()); d.amount=String(val()); d.frequency=freq;
    if(HOME==="india"&&d.citizen!=="yes") return fail("Please tell us whether you are an Indian citizen.","citizen");
    if(!(val()>0)) return fail("Please enter the amount you'd like to give.", pick?"":"amount");
    go.disabled=true; let j;
    try{{
      const r=await fetch(BASE+"/checkout",{{method:"POST",headers:{{"Content-Type":"application/json"}},body:JSON.stringify(d)}});
      j=await r.json(); if(!r.ok) return fail(j.error,j.field,j.why);
      if(HOME==="usa"){{
        await load("https://js.stripe.com/v3/","Stripe");
        const co=await Stripe(j.publishable_key).initEmbeddedCheckout({{fetchClientSecret:()=>Promise.resolve(j.client_secret)}});
        form.hidden=true; document.getElementById("pay").hidden=false; co.mount("#checkout"); return;
      }}
      await load("https://checkout.razorpay.com/v1/checkout.js","Razorpay");
    }}catch(x){{return fail("We couldn't open the payment window. Please try again in a minute.");}}
    j.handler=async resp=>{{const v=await fetch("/give/india/verify",{{method:"POST",headers:{{"Content-Type":"application/json"}},body:JSON.stringify(resp)}});
      location.href=BASE+"/thanks?paid="+(v.ok?"1":"0");}};
    j.modal={{ondismiss:()=>{{go.disabled=false;}}}};
    const rzp=new Razorpay(j); rzp.on("payment.failed",()=>fail("That payment didn't go through, and nothing was charged. Please try again.")); rzp.open();
  }});
}})();
</script>"""


def _paper_links(v) -> str:
    """The papers behind the gift paragraphs, as small links under them."""
    links = [(v(f"gift_link{i}_url"), v(f"gift_link{i}_label")) for i in (1, 2)]
    links = [(u, t) for u, t in links if u and t]
    if not links:
        return ""
    return ('<p class="src papers">Read more: ' + " · ".join(
        f'<a href="{_e(u)}" target="_blank" rel="noopener">{_e(t)}</a>' for u, t in links) + "</p>")


def gift_top(home: str, p: dict | None = None) -> str:
    """"What your gift supports": the label, the gift line (its first amount bold), the return
    paragraph, its source and the paper links. Opens the story on fundraiser pages; the donate
    pages show it right under their title instead."""
    p = p or pitch(home)
    v = lambda k: (p.get(k) or "").strip()   # noqa: E731
    gift = re.sub(r"([₹$][\d,.]+(?:\s?(?:lakh|crore))?)", r"<b>\1</b>", _e(v("gift_text")), count=1)
    return ((f'<p class="eyebrow">{_e(v("eyebrow"))}</p>' if v("eyebrow") else "")
            + (f'<p class="gift">{gift}</p>' if gift else "")
            + (f'<p class="gift-ret">{_e(v("gift_return"))}</p>' if v("gift_return") else "")
            + (f'<p class="src">{_e(v("gift_source"))}</p>' if v("gift_return") and v("gift_source") else "")
            + _paper_links(v))


def pitch_html(home: str, p: dict | None = None, with_top: bool = True) -> str:
    """The pitch sections. A blank heading drops its section; a blank field drops that piece."""
    p = p or pitch(home)
    v = lambda k: (p.get(k) or "").strip()   # noqa: E731
    ph = lambda slot, cls="photo": (f'<img class="{cls}" src="/give/pitch/{home}/{slot}.jpg?v={_e(photo_bytes(home, slot)[2])}" alt="">'  # noqa: E731
                                     if photo_bytes(home, slot) else "")

    def stats(prefix, n, cls):
        cells = [(v(f"{prefix}_stat{i}"), v(f"{prefix}_stat{i}_label")) for i in range(1, n + 1)]
        cells = [c for c in cells if c[0]]
        return "".join(f'<div class="{cls}"><b>{_e(a)}</b><span>{_e(b)}</span></div>' for a, b in cells)

    out = []
    if v("story_heading"):
        out.append(f'<section class="beat">{ph("story", "photo tall")}<h2>{_e(v("story_heading"))}</h2>'
                   + (f'<p>{_e(v("story_text"))}</p>' if v("story_text") else "")
                   + (f'<p class="quote">“{_e(v("story_quote"))}”</p>' if v("story_quote") else "") + "</section>")
    if v("odds_heading"):
        s = stats("odds", 2, "stat")
        out.append(f'<section class="beat"><h2>{_e(v("odds_heading"))}</h2>' + (f'<div class="stats">{s}</div>' if s else "")
                   + (f'<p>{_e(v("odds_text"))}</p>' if v("odds_text") else "")
                   + (f'<p class="src">{_e(v("odds_source"))}</p>' if v("odds_source") else "") + "</section>")
    if v("programme_heading"):
        pts = [v(f"programme_point{i}") for i in (1, 2, 3) if v(f"programme_point{i}")]
        tiles = "".join(f'<div class="tile"><span class="n">{i}</span><span>{_e(t)}</span></div>' for i, t in enumerate(pts, 1))
        out.append(f'<section class="beat">{ph("programme")}<h2>{_e(v("programme_heading"))}</h2>'
                   + (f'<p>{_e(v("programme_text"))}</p>' if v("programme_text") else "")
                   + (f'<div class="tiles">{tiles}</div>' if tiles else "")
                   + (f'<p>{_e(v("programme_closing"))}</p>' if v("programme_closing") else "") + "</section>")
    if v("outcome_heading"):
        s = stats("outcome", 2, "stat g")
        out.append(f'<section class="beat">{ph("outcome")}<h2>{_e(v("outcome_heading"))}</h2>'
                   + (f'<div class="stats">{s}</div>' if s else "")
                   + (f'<p class="src">{_e(v("outcome_source"))}</p>' if v("outcome_source") else "") + "</section>")
    if v("results_heading"):
        s = stats("results", 3, "")
        out.append(f'<section class="beat"><h2>{_e(v("results_heading"))}</h2>' + (f'<div class="big3">{s}</div>' if s else "")
                   + (f'<p>{_e(v("results_text"))}</p>' if v("results_text") else "")
                   + (f'<p class="src">{_e(v("results_source"))}</p>' if v("results_source") else "") + "</section>")
    if v("links_heading"):
        links = []
        if v("film_url") and v("film_label"):
            links.append((v("film_url"), v("film_label"), v("film_note"), "›"))
        d = deck(home) if v("deck_label") else None
        if d:
            links.append((deck_url(home, d), v("deck_label"), v("deck_note"), "↓"))
        if v("report_url") and v("report_label"):
            links.append((v("report_url"), v("report_label"), v("report_note"), "↓"))
        if v("financials_url") and v("financials_label"):
            links.append((v("financials_url"), v("financials_label"), v("financials_note"), "›"))
        if links:
            out.append(f'<section class="beat"><h2>{_e(v("links_heading"))}</h2><div class="links">' + "".join(
                f'<a href="{_e(u)}"><span>{_e(t)}<small>{_e(n)}</small></span><span class="go">{g}</span></a>'
                for u, t, n, g in links) + "</div></section>")
    if not out:
        return ""
    return f'<div class="divider">{gift_top(home, p) if with_top else ""}</div>' + "".join(out)


def page_html(f: dict, rows: list[dict], t: dict, supporters: list[dict], hero_version: str | None,
              closed: bool, ends_text: str, preview: str = "") -> str:
    """`preview`: the page's preview key, when the team is looking at it before approval. The page
    is drawn as it will look once live, under a banner, with the Give button switched off."""
    home = "usa" if f.get("home") == "usa" else "india"
    cur = SITE[home]["cur"]
    org = _e(f.get("organiser_name"))
    pv = f"&preview={_e(preview)}" if preview else ""
    hero = (f'<img class="hero" src="/give/f/{_e(f["fundraiser_id"])}/photo?v={_e(hero_version)}{pv}" alt="">'
            if hero_version else "")
    give = ('<div class="card">This fundraiser has closed. Thank you to everyone who gave.</div>' if closed
            else (f'<p class="matchline">{_e(ends_text)}</p>' if ends_text else "") + _give(f, t, home, preview=bool(preview)))
    bar = ('<div class="previewbar" role="status"><b>Preview.</b> This page is not live yet: the Avanti Fellows '
           'team reviews it first. This is how it will look; gifts open once it is approved.</div>' if preview else "")
    sup = ""
    if supporters:
        sup = '<h2 class="sec">Supporters</h2><ul class="sup">' + "".join(
            f'<li><div><b>{_e(s["name"])}</b>' + (f'<q>{_e(s["message"])}</q>' if s.get("message") else "")
            + f'</div><span>{_money(s["currency"], s["amount"])}{" a month" if s.get("monthly") else ""}</span></li>'
            for s in supporters if s["currency"] == cur) + "</ul>"
    pitch_on = f.get('show_pitch', '1') != ''
    if org:
        by, top, rest = (f"Organised by <b>{org}</b> for {_e(SITE[home]['name'])}{_e(WHAT[home])}", "",
                         pitch_html(home) if pitch_on else "")
    else:
        # The team's own appeal: laid out like the donate home page (give_home.py), so "What your
        # gift supports" sits above the form and the rest of the story follows it.
        by = _e(OWN_TAGLINE)
        top = f'<div class="hometop">{gift_top(home)}</div>' if pitch_on else ""
        rest = pitch_html(home, with_top=False) if pitch_on else ""
    body = f"""<section class="ask">{bar}{hero}<h1>{_e(f.get('title'))}</h1>
<p class="by">{by}</p>
{_totals(f, t, cur)}
{('<p class="story-p">' + _e(f.get('story')) + '</p>') if f.get('story') else ''}
{top}
{give}
{sup}</section>
{rest}"""
    fid = f["fundraiser_id"]
    image = (f"/give/f/{_e(fid)}/share.jpg?v={_e(hero_version)}" if hero_version else pitch_share_url(home))
    story = (f.get("story") or "").strip()
    desc = story or (f"Organised by {f.get('organiser_name')} for {SITE[home]['name']}." if org
                     else f"An appeal from {SITE[home]['name']}.")
    return shell(home, f.get("title") or "Fundraiser", body,
                 share_tags(f.get("title") or "Fundraiser", desc, image, f"/give/f/{fid}"))


# ------------------------------------------------------------------ routes
def install_routes(r) -> None:
    from fastapi.responses import Response

    @r.get("/give/pitch/{home}/share.jpg")
    def give_pitch_share(home: str):
        b = photo_bytes(home, "story")
        if not b:
            return Response(status_code=404)
        return Response(share_jpeg(b[0]), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})

    @r.get("/give/pitch/{home}/{slot}.jpg")
    def give_pitch_photo(home: str, slot: str):
        b = photo_bytes(home, slot)
        if not b:
            return Response(status_code=404)
        return Response(b[0], media_type=b[1], headers={"Cache-Control": "public, max-age=300"})

    @r.get("/give/logo/{home}.png")
    def give_logo(home: str):
        if home == "usa":
            import receipts
            data = base64.b64decode(receipts._LOGO_PNG_B64)
        elif home == "india" and (ASSETS / "logo-india.png").exists():
            data = (ASSETS / "logo-india.png").read_bytes()
        else:
            return Response(status_code=404)
        return Response(data, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})

    @r.get("/give/deck/{home}.pdf")
    def give_deck(home: str):
        data = deck(home) if home in HOMES else None
        if not data:
            return Response(status_code=404)
        name = "Avanti-Fellows-USA.pdf" if home == "usa" else "Avanti-Fellows.pdf"
        return Response(data, media_type="application/pdf",
                        headers={"Cache-Control": "public, max-age=600",
                                 "Content-Disposition": f'inline; filename="{name}"'})
