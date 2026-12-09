"""Student stories — one row per story about one named student, tagged to that student's
record in the student database (the BigQuery warehouse) where we can find it.

WHAT A ROW IS. A story is a piece of writing about one student: a staff member's post in
Discord's #student-stories, a longer field post that turns out to be about one student, or
a section of a comms doc (the JEE/NEET 2026 LinkedIn captions). A post about three students
becomes three rows. Worked example:

    story_id        discord:1471234567890:0
    source          discord                 (post 1471234567890, first student in it)
    student_name    Ravi Test               (as the author wrote it)
    centre          JNV Example             (as written; "" when the post doesn't say)
    outcome         IIT Kanpur, B.Tech CSE
    donor_account_id ACC-EXAMPLE            (from the field-stream tags on the post)
    student_id      <pk_student_id>         (the warehouse's dim_student key; "" = not found)
    match_status    matched                 (see below)

WHERE THE STORIES COME FROM. `sync()` runs nightly in the web process (after the field-stream
classifier) and on demand from the Stories page:
  - Discord: every post in #student-stories, plus long posts (>= MIN_FIELD_LEN characters) in
    the field channels. Gemini reads each post once and lists the students it is *about*;
    a visit report that mentions a student in passing yields none. Posts already read are
    remembered in `student_story_scan`, so Gemini sees each post once, not every night.
  - Drive: the docs in STORY_DOCS, parsed by heading ("# COE Bundi" → centre, "#### Asha"
    → student), or by Google Docs tab when each centre has its own tab (see parse_story_doc).
    No LLM. The CRM's service account must be able to read each doc.

MATCHING TO THE STUDENT DATABASE. The CRM cannot query BigQuery, so it matches against a
roster snapshot: every grade 11-13 student at a JNV / EMRS / Meritorious / SoE school or an
Avanti centre, all years (~180k rows: student_id, name, school, centre, last_year). It lives
in the CRM's private GCS bucket at ROSTER_KEY and is refreshed weekly on the VM
(vm/cron/tasks/student_roster.sh → `python student_stories.py push-roster`). For each story:
  - candidates = roster rows whose school or centre shares a distinctive word with the story's
    centre ("Bundi"), and whose name contains every word of the story's name ("Asha" ⊂
    "Asha Example"; a 5+ letter word also matches as a prefix or a near-spelling, so
    "Testa" finds "Testarossa").
  - exactly one candidate                → matched   (student_id set)
  - several candidates, or a name-only hit with no centre to confirm it → review
                                           (student_id blank; candidates listed for a human)
  - none                                  → unmatched
  - a person set it on the Stories page  → manual    (never overwritten by a re-sync)
Candidates are stored as JSON in `match_candidates` so the page can offer them as one-click
picks.

GOTCHAS.
  - `student_id` blank does not mean "not our student". Scholarship students (corporate
    and foundation scholarships) and students from outside the JNV system are often not in the student database
    at all; "unmatched" is a question for comms, not an error.
  - A story's centre is the centre the WRITER named. A CoE student is often enrolled in the
    CoE's JNV but came from a feeder JNV ("JNV Banswara-II and CoE Bundi"), which is why the
    roster carries both school and centre.
"""
from __future__ import annotations

import difflib
import io
import json
import logging
import os
import re
import sys
import traceback

import webdb

log = logging.getLogger(__name__)

DDL = ("CREATE TABLE IF NOT EXISTS student_stories ("
       "story_id TEXT PRIMARY KEY, source TEXT, post_id TEXT, source_url TEXT, posted_at TEXT, "
       "author TEXT, student_name TEXT, centre TEXT, outcome TEXT, story_text TEXT, "
       "donor_account_id TEXT, student_id TEXT, match_status TEXT, match_candidates TEXT, "
       "edited TEXT, updated_by TEXT, updated_at TEXT)")
# One row per Discord post Gemini has read (story or not), so the nightly run reads only new posts.
# One row per photo of a story. photo_id is a Drive file id (served by /comms-img) or, for a
# picture pasted inside a doc, sdocimg-<doc id>-<n>. source: post (the Discord post's own photos),
# doc_link (a photo file the testimonial doc links to), doc_pasted (a picture inside that doc).
# hidden='1': a person removed it (wrong student, a consent scan). The row stays so a re-sync,
# which only INSERT OR IGNOREs, never brings the photo back.
PHOTOS_DDL = ("CREATE TABLE IF NOT EXISTS student_story_photos ("
              "story_id TEXT, photo_id TEXT, source TEXT, hidden TEXT, PRIMARY KEY (story_id, photo_id))")
SCAN_DDL = ("CREATE TABLE IF NOT EXISTS student_story_scan ("
            "post_id TEXT PRIMARY KEY, n_students INTEGER, scanned_at TEXT)")

ROSTER_KEY = "student_stories/roster.parquet"
STORY_CHANNELS = {"#student-stories"}
FIELD_CHANNELS = {"#field-photos", "#chalo-school-chalein", "#celebrations", "#thanks",
                  "#updates", "#events", "#program-updates"}
MIN_FIELD_LEN = 400
# Drive docs holding finished stories, parsed by heading. (doc id, what it is)
STORY_DOCS = [
    ("1y2L3BSFGL0pFknMxmhcICTUN1PpICWNkAwfeY19EzU0", "JEE/NEET 2026 LinkedIn stories (Comms)"),
]

# Words that name the KIND of school, not which one — useless for telling centres apart.
_CENTRE_STOP = {"jnv", "coe", "nodal", "emrs", "school", "centre", "center", "of", "the",
                "jawahar", "navodaya", "vidyalaya", "meritorious", "eminence", "soe", "and",
                "excellence", "urban", "rural", "ii", "i", "pmu", "cooe", "coae"}
_NAME_STOP = {"mr", "ms", "miss", "dr", "kumari", "kumar", "km"}
# "an AIIMS student", "the topper": Gemini sometimes lists an unnamed student. Not a story we can tag.
_UNNAMED = re.compile(r"^(an?|the|one|our)\s", re.I)
_HONORIFIC = re.compile(r"^(mr|ms|mrs|miss|dr)\.?\s+", re.I)

_EXTRACT_SYS = (
    "You read ONE internal post by Avanti Fellows staff (an Indian nonprofit coaching students "
    "from government schools for JEE/NEET). List the students the post is ABOUT. Return ONLY JSON:\n"
    '{"students":[{"name":str,"centre":str|null,"outcome":str|null}]}\n'
    "- Include a student only if the post tells their story, testimonial or achievement. Omit "
    "students named in passing in a school-visit report or a bare list of toppers, and omit "
    "teachers and staff.\n"
    "- name: as written, full name if given.\n"
    "- centre: the school or centre the student studied at, as written (e.g. \"JNV Bundi\"); null if not stated.\n"
    "- outcome: short, e.g. \"IIT Kanpur, B.Tech CSE\" or \"NEET 538\"; null if none.\n"
    '- Not about any student → {"students":[]}.'
)


def ensure_tables() -> None:
    with webdb._conn() as c:
        c.execute(DDL)
        c.execute(SCAN_DDL)
        c.execute(PHOTOS_DDL)
        cols = {r[1] for r in c.execute("PRAGMA table_info(student_stories)")}
        if "edited" not in cols:   # added after the table first shipped (#568)
            c.execute("ALTER TABLE student_stories ADD COLUMN edited TEXT")
        if "hidden" not in {r[1] for r in c.execute("PRAGMA table_info(student_story_photos)")}:
            c.execute("ALTER TABLE student_story_photos ADD COLUMN hidden TEXT")


# ---------------------------------------------------------------- matching

def _norm(s) -> str:
    return re.sub(r"[^a-z ]+", " ", str(s or "").lower()).strip()


def _name_tokens(s) -> list[str]:
    return [t for t in _norm(s).split() if t not in _NAME_STOP and len(t) > 1]


def _centre_tokens(s) -> set[str]:
    return {t for t in _norm(s).split() if t not in _CENTRE_STOP and len(t) >= 3}


def _tok_hit(t: str, r: str) -> bool:
    """Story name word `t` matches roster name word `r`: equal, or (5+ letters) one is a prefix
    of the other or they are a near-spelling ("Ridiekmen" / "Rediekmen")."""
    if t == r:
        return True
    if len(t) < 5 or len(r) < 5:
        return False
    return r.startswith(t) or t.startswith(r) or difflib.SequenceMatcher(None, t, r).ratio() >= 0.85


def _name_hit(story_toks: list[str], roster_toks: list[str]) -> bool:
    return bool(story_toks) and all(any(_tok_hit(t, x) for x in roster_toks) for t in story_toks)


def index_roster(rows: list[dict]) -> dict:
    """Roster rows indexed by centre word and by name word, so a story looks at the few
    hundred rows that could be it instead of all ~180k."""
    by_c: dict[str, list] = {}
    by_n: dict[str, list] = {}
    for r in rows:
        r["_ntoks"] = _name_tokens(r["name"])
        for t in _centre_tokens(r["school"]) | _centre_tokens(r.get("centre")):
            by_c.setdefault(t, []).append(r)
        for t in r["_ntoks"]:
            by_n.setdefault(t, []).append(r)
    return {"by_c": by_c, "by_n": by_n}


def match_one(name: str, centre: str, roster: dict) -> tuple[str, str, list[dict]]:
    """(student_id, match_status, candidates) for one story against the indexed roster."""
    toks = _name_tokens(name)
    if not toks:
        return "", "unmatched", []
    pool = {id(r): r for t in _centre_tokens(centre) for r in roster["by_c"].get(t, [])}
    hits = {r["student_id"]: r for r in pool.values() if _name_hit(toks, r["_ntoks"])}
    if len(hits) == 1:
        return next(iter(hits)), "matched", _cands(hits)
    if not hits and len(toks) >= 2:
        # No centre, or nobody by that name there: look for the full name anywhere. Never
        # auto-matched — a name without a centre to confirm it goes to a person.
        first = [r for k, rs in roster["by_n"].items() if _tok_hit(toks[0], k) for r in rs]
        hits = {r["student_id"]: r for r in first if _name_hit(toks, r["_ntoks"])}
    return "", ("review" if hits else "unmatched"), _cands(hits)


def _cands(by_id: dict) -> list[dict]:
    out = sorted(by_id.values(), key=lambda r: r.get("last_year") or "", reverse=True)[:8]
    return [{"student_id": r["student_id"], "name": r["name"], "school": r["school"],
             "centre": r.get("centre") or "", "last_year": r.get("last_year") or ""} for r in out]


# The roster stays in the web process as one Arrow table (~20 MB), not as Python dicts: the
# full dict index peaks at ~250 MB, too much for the prod box. Each lookup filters the table
# down to the few hundred rows whose name could fit, and only those become dicts.
_ROSTER: dict = {"table": None, "at": 0.0}
_ROSTER_TTL = 3600


def roster_table():
    """The roster snapshot from GCS as an Arrow table with lower-cased `_lname` and `_lplace`
    (school + centre) columns,
    cached for an hour. Raises if it is missing — matching without it would mark every story
    unmatched, which looks like a finding and isn't one."""
    import time
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    import gcs_sync
    if _ROSTER["table"] is not None and time.time() - _ROSTER["at"] < _ROSTER_TTL:
        return _ROSTER["table"]
    raw = gcs_sync.pull_bytes(ROSTER_KEY)
    if not raw:
        raise RuntimeError(f"student roster not found at gs://<bucket>/{ROSTER_KEY} — run "
                           "vm/cron/tasks/student_roster.sh (or `python student_stories.py push-roster`)")
    import pyarrow as pa
    t = pq.read_table(io.BytesIO(raw))   # pandas writes large_string; normalise so kernels line up
    t = pa.table({c: pc.cast(pc.fill_null(t[c], ""), pa.string()) for c in t.column_names})
    t = t.append_column("_lname", pc.utf8_lower(t["name"]))
    t = t.append_column("_lplace", pc.utf8_lower(pc.binary_join_element_wise(t["school"], t["centre"], " ")))
    _ROSTER.update(table=t, at=time.time())
    return t


def _filter(table, toks: list[str], strict: bool, places: set[str] | None = None) -> list[dict]:
    """Roster rows that could fit these name tokens, as dicts — a superset of what match_one
    accepts, kept small so a lookup never turns thousands of rows into Python objects.
      strict=False: each token's first letter starts a word of the name. Only used together
        with `places` (the centre words), which is what keeps it small. Not three letters: a
        near-spelling can differ as early as the second ("Tsering" / "Tshering").
      strict=True: a short token (<5 letters, which match_one only accepts exactly) must be a
        whole word; a longer one must start a word with its first two letters. For the
        name-only fallback, which has no centre to narrow it."""
    import pyarrow.compute as pc
    mask = None
    for t in toks:
        if not strict:
            pat = r"(^|[^a-z])" + re.escape(t[0])
        elif len(t) < 5:
            pat = r"(^|[^a-z])" + re.escape(t) + r"($|[^a-z])"
        else:
            pat = r"(^|[^a-z])" + re.escape(t[:2])
        m = pc.match_substring_regex(table["_lname"], pat)
        mask = m if mask is None else pc.and_(mask, m)
    if places:
        pm = None
        for p in places:
            m = pc.match_substring(table["_lplace"], p)
            pm = m if pm is None else pc.or_(pm, m)
        mask = pc.and_(mask, pm)
    return [{k: (v or "") for k, v in r.items()}
            for r in table.filter(mask).drop(["_lname", "_lplace"]).to_pylist()]


def match_story(name: str, centre: str, table=None) -> tuple[str, str, list[dict]]:
    """match_one against the roster, looking only at the rows that could fit: those at the
    story's centre, plus (for a 2+ word name) those anywhere whose name could be it."""
    toks = _name_tokens(name)
    if not toks:
        return "", "unmatched", []
    table = table if table is not None else roster_table()
    ctoks = _centre_tokens(centre)
    rows = _filter(table, toks, strict=False, places=ctoks) if ctoks else []
    if len(toks) >= 2:
        rows += _filter(table, toks, strict=True)
    uniq = {(r["student_id"], r["school"], r["centre"]): r for r in rows}
    return match_one(name, centre, index_roster(list(uniq.values())))


def rematch(table=None) -> dict:
    """Re-run matching for every story not set by hand. Returns counts by status."""
    ensure_tables()
    table = table if table is not None else roster_table()
    counts: dict[str, int] = {}
    with webdb._conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT story_id, student_name, centre, match_status FROM student_stories")]
        for r in rows:
            if r["match_status"] == "manual":
                counts["manual"] = counts.get("manual", 0) + 1
                continue
            sid, status, cands = match_story(r["student_name"], r["centre"], table)
            c.execute("UPDATE student_stories SET student_id=?, match_status=?, match_candidates=? "
                      "WHERE story_id=?", (sid, status, json.dumps(cands), r["story_id"]))
            counts[status] = counts.get(status, 0) + 1
    return counts


# ---------------------------------------------------------------- sources

def _upsert(c, row: dict) -> None:
    """Insert, or refresh the story fields of an existing row. Match fields are left alone
    here — rematch() owns them, and a manual match is never touched. A row a person has
    edited (edited='1') is not refreshed at all, so a nightly re-parse can't undo the edit."""
    row = {**row, "updated_by": row.get("updated_by", "sync"), "updated_at": webdb.now_iso()}
    cols = ["story_id", "source", "post_id", "source_url", "posted_at", "author", "student_name",
            "centre", "outcome", "story_text", "donor_account_id", "updated_by", "updated_at"]
    vals = [str(row.get(k) or "") for k in cols]
    upd = ", ".join(f"{k}=excluded.{k}" for k in cols[1:])
    c.execute(f"INSERT INTO student_stories ({', '.join(cols)}, student_id, match_status, match_candidates) "
              f"VALUES ({', '.join('?' * len(cols))}, '', 'unmatched', '[]') "
              f"ON CONFLICT(story_id) DO UPDATE SET {upd} WHERE IFNULL(student_stories.edited, '') = ''", vals)


def _extract(post: dict) -> list[dict]:
    import llm_utils
    text = (post.get("text") or "").strip()[:4000]
    user = f"CHANNEL: {post.get('channel')}\n\nPOST:\n{text}"

    def _real():
        return llm_utils.llm_complete(_EXTRACT_SYS, user, max_tokens=500)

    stub = json.dumps({"students": []})
    raw = llm_utils._llm_cached("student_story", [post.get("post_id")], _real, stub)
    d = json.loads(llm_utils.strip_fences(raw or "{}"))
    out = []
    for s in d.get("students") or []:
        name = _HONORIFIC.sub("", (s.get("name") or "").strip())
        if name and not _UNNAMED.match(name):
            out.append({**s, "name": name})
    return out


def _post_donor(pid: str, classify: dict, tags: dict) -> str:
    t = tags.get(pid) or {}
    try:
        ids = json.loads(t.get("account_ids") or "[]")
    except ValueError:
        ids = []
    if ids and ids[0] != "(none)":
        return ids[0]
    return (classify.get(pid) or {}).get("donor_account_id") or ""



def _story_posts() -> list[dict]:
    """server._comms_posts() (the Field stream: photo posts and albums) plus the text-only
    #student-stories posts comms_pull keeps for this page alone (comms_pull.TEXT_CHANNELS)."""
    import datastore
    import server
    text = []
    if datastore.exists("comms_posts"):
        text = [p for p in datastore.read("comms_posts").fillna("").to_dict("records")
                if not server._post_photos(p)[0]]
    return server._comms_posts() + text

def sync_discord(limit: int = 300) -> dict:
    """Read new candidate posts from the field stream and store the stories found."""
    import server
    ensure_tables()
    with webdb._conn() as c:
        seen = {r[0] for r in c.execute("SELECT post_id FROM student_story_scan")}
    classify = {r["post_id"]: r for r in webdb.rows("comms_classify")}
    tags = {r["post_id"]: r for r in webdb.rows("comms_tags")}
    read = stories = errors = 0
    for p in _story_posts():
        pid, ch, text = p.get("post_id"), p.get("channel") or "", (p.get("text") or "").strip()
        base = ch.split("›")[0]
        if not pid or pid in seen or not text:
            continue
        if base not in STORY_CHANNELS and not (base in FIELD_CHANNELS and len(text) >= MIN_FIELD_LEN):
            continue
        if read >= int(limit):
            break
        try:
            students = _extract(p)
        except Exception:  # noqa: BLE001 — one bad post must not stop the batch; logged, retried next run
            errors += 1
            log.error("student_stories: extract failed for post %s\n%s", pid, traceback.format_exc())
            continue
        read += 1
        with webdb._conn() as c:
            for i, s in enumerate(students):
                _upsert(c, {"story_id": f"discord:{pid}:{i}", "source": "discord", "post_id": pid,
                            "posted_at": p.get("ts") or "", "author": p.get("author") or "",
                            "student_name": s.get("name", "").strip(), "centre": s.get("centre") or "",
                            "outcome": s.get("outcome") or "", "story_text": text,
                            "donor_account_id": _post_donor(pid, classify, tags)})
            c.execute("INSERT OR REPLACE INTO student_story_scan VALUES (?,?,?)",
                      (pid, len(students), webdb.now_iso()))
        stories += len(students)
    return {"posts_read": read, "stories": stories, "errors": errors}


def _clean_heading(h: str) -> str:
    h = re.sub(r"[*\\]", "", h).strip()
    return re.sub(r"\s*\((JEE|NEET)\)\s*$", "", h, flags=re.I).strip()


def _heading_centre(h: str) -> str:
    """'COE Bundi' / 'CoAE Kohima (NEET)' / 'JNV Adilabad' → 'JNV …'; any other heading → ''."""
    h = _clean_heading(h)
    return re.sub(r"^co[ae]?e\s+", "JNV ", h, flags=re.I) if re.match(r"^(co[ae]?e|jnv|emrs)\b", h, re.I) else ""


def _heading_key(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _clean_heading(h).lower())


def parse_story_doc(md: str, tabs: list[tuple[str, list[str]]] | None = None) -> list[dict]:
    """Split a comms story doc (Drive markdown export) into stories. '# <centre>' starts a
    centre, '#### <student>' starts a story, which runs to the next heading or '***'.

    A doc that keeps each centre in its own Google Docs TAB ("COE Bundi", "COE Kohima (NEET)")
    loses the centre in the export: Drive's markdown export runs the tabs together and, since
    late Oct 2026, drops the tab titles it used to print as '# COE Bundi'. `tabs` puts them
    back: [(tab title, [the tab's '####' headings in order])] from `doc_tabs()`. Each story
    heading is matched, in order, to the tab holding it, and a centre-named tab wins over a
    '#' heading. Without `tabs` (or for a tab not named after a centre) the '#' heading rule
    applies, so older docs parse as before."""
    out, centre, cur = [], "", None
    queue = [(_heading_key(h), _heading_centre(title)) for title, heads in (tabs or []) for h in heads]
    qi = 0

    for line in md.splitlines():
        s = line.strip()
        if re.match(r"^#{1,3}\s", s):
            cur = None
            centre = _heading_centre(s.lstrip("#")) or centre
            continue
        if s.startswith("####"):
            name = _clean_heading(s.lstrip("#"))
            tab_centre, key = "", _heading_key(name)
            j = next((j for j in range(qi, len(queue)) if queue[j][0] == key), None)
            if j is not None:
                tab_centre, qi = queue[j][1], j + 1
            cur = {"student_name": name, "centre": tab_centre or centre, "lines": []}
            out.append(cur)
            continue
        if re.fullmatch(r"[\\*\s]{3,}", s):
            cur = None
            continue
        if cur is not None:
            cur["lines"].append(line)
    unesc = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|~>])")   # Drive's markdown export escapes "-" as "\-"
    return [{"student_name": o["student_name"], "centre": o["centre"],
             "story_text": unesc.sub(r"\1", "\n".join(o["lines"])).strip()} for o in out if o["student_name"]]


_DOC_LINK = re.compile(r"docs\.google\.com/document/d/([A-Za-z0-9_-]{20,})")
_FILE_LINK = re.compile(r"drive\.google\.com/(?:file/d/|open\?id=)([A-Za-z0-9_-]{20,})")
_FOLDER_LINK = re.compile(r"drive\.google\.com/drive/(?:u/\d+/)?folders/([A-Za-z0-9_-]{20,})")
_FOLDER_MAX = 6   # photos taken from one linked folder
_IMG_EXT = ("png", "jpg", "jpeg", "gif", "webp")
_CONSENT = re.compile(r"consent", re.I)


def _link_ids(url: str) -> list[str]:
    """Drive ids a link points at: a file as `<id>`, a folder as `folder:<id>`."""
    return _FILE_LINK.findall(url) + [f"folder:{f}" for f in _FOLDER_LINK.findall(url)]


def _gdoc_parts(svc, doc_id):
    """(links, images) of a Google Doc, from its HTML export: links = [(label, drive file id)];
    images = [(text just before it, bytes)] for images pasted into the doc."""
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(svc.files().export(fileId=doc_id, mimeType="application/zip").execute()))
    html = z.read(next(n for n in z.namelist() if n.endswith(".html"))).decode("utf-8", "ignore")
    links = [(re.sub(r"<[^>]+>", "", lab), fid) for href, lab in re.findall(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)
             for fid in _link_ids(href.replace("%3F", "?").replace("%3D", "="))]
    images, before = [], ""
    for m in re.finditer(r'<img[^>]*src="([^"]+)"|>([^<]+)<', html):
        if m.group(1):
            if m.group(1) in z.namelist():
                images.append((before[-160:], z.read(m.group(1))))
        else:
            before += " " + m.group(2)
    return links, images


def _docx_parts(svc, file_id):
    """The same (links, images) for a Word file stored in Drive: hyperlinks and embedded
    pictures read straight from the .docx (a zip of XML)."""
    import html as _html
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(svc.files().get_media(fileId=file_id, supportsAllDrives=True).execute()))
    rels = dict(re.findall(r'Id="(rId\d+)"[^>]*Target="([^"]+)"', z.read("word/_rels/document.xml.rels").decode()))
    rels.update({k: v for v, k in re.findall(r'Target="([^"]+)"[^>]*Id="(rId\d+)"', z.read("word/_rels/document.xml.rels").decode())})
    doc = z.read("word/document.xml").decode("utf-8", "ignore")
    links = [("".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", body)), fid)
             for rid, body in re.findall(r'<w:hyperlink[^>]*r:id="(rId\d+)"[^>]*>(.*?)</w:hyperlink>', doc, re.S)
             for fid in _link_ids(_html.unescape(rels.get(rid, "")))]
    images, before = [], ""
    for m in re.finditer(r'<w:t[^>]*>([^<]*)</w:t>|r:embed="(rId\d+)"', doc):
        if m.group(2):
            path = "word/" + rels.get(m.group(2), "")
            if path in z.namelist() and path.lower().rsplit(".", 1)[-1] in _IMG_EXT:
                images.append((before[-160:], z.read(path)))
        else:
            before += " " + m.group(1)
    return links, images


def story_photos(svc, story_text: str) -> tuple[list[str], list[str]]:
    """Photos of the student from the testimonial doc(s) a story links to. Returns (photo ids,
    problems). A photo is a Drive image the doc links to — "Photo 1", "MALLIKA MOG.jpg" —
    a linked folder of photos (up to _FOLDER_MAX images in it), or an image pasted into the doc.
    Consent forms are not photos: a link or folder labelled / named "consent", a non-image
    (the signed form is usually a PDF), or a pasted image right after the
    template's "Consent Form:" line is skipped. A pasted image is cached under a made-up id
    (sdocimg-<doc>-<n>) that /comms-img serves like a Drive file."""
    import server
    ids, problems = [], []
    for doc_id in dict.fromkeys(_DOC_LINK.findall(story_text or "")):
        try:
            mime = svc.files().get(fileId=doc_id, fields="mimeType", supportsAllDrives=True).execute()["mimeType"]
            links, images = (_gdoc_parts if mime == "application/vnd.google-apps.document" else _docx_parts)(svc, doc_id)
        except Exception as e:  # noqa: BLE001 — reported per doc
            problems.append(f"doc {doc_id}: {type(e).__name__}: {str(e)[:120]}")
            continue
        for label, fid in dict.fromkeys(links):
            if _CONSENT.search(label) or fid in ids:
                continue
            try:
                if fid.startswith("folder:"):
                    # A linked folder of photos ("Photo: <folder>"): the images directly in it,
                    # unless the folder itself is the consent-forms folder.
                    folder = fid[7:]
                    if _CONSENT.search(svc.files().get(fileId=folder, fields="name", supportsAllDrives=True).execute()["name"]):
                        continue
                    files = svc.files().list(q=f"'{folder}' in parents and trashed=false and mimeType contains 'image/'",
                                             fields="files(id,name)", orderBy="name", pageSize=_FOLDER_MAX,
                                             supportsAllDrives=True, includeItemsFromAllDrives=True).execute()["files"]
                    ids += [f["id"] for f in files if not _CONSENT.search(f["name"]) and f["id"] not in ids]
                elif svc.files().get(fileId=fid, fields="mimeType", supportsAllDrives=True).execute()["mimeType"].startswith("image/"):
                    ids.append(fid)
            except Exception as e:  # noqa: BLE001 — a photo or folder not shared with the CRM
                problems.append(f"photo {fid} ({label[:30]}): {type(e).__name__}")
        for i, (before, raw) in enumerate(images):
            if _CONSENT.search(before[-100:]):
                continue
            pid = f"sdocimg-{doc_id}-{i}"
            try:
                server.store_comms_thumb(pid, raw)
                ids.append(pid)
            except Exception as e:  # noqa: BLE001 — e.g. an image PIL can't read
                problems.append(f"image {i} in {doc_id}: {type(e).__name__}")
    return ids, problems


def sync_drive() -> dict:
    """Parse every doc in STORY_DOCS. A doc the service account cannot read is reported by id
    in `errors` (not skipped silently) — the fix is to share it with the CRM's service account."""
    import server
    ensure_tables()
    svc = server._drive_svc()
    n, errors = 0, []
    folded = []
    for doc_id, label in STORY_DOCS:
        # The tab titles carry the centres, and a story's id includes its centre: parsing without
        # them would mint a second, centre-less row for every story (what happened on 26 Oct 2026).
        # So a doc whose tabs can't be read is skipped and reported, like an unreadable doc.
        try:
            md = svc.files().export(fileId=doc_id, mimeType="text/markdown").execute().decode("utf-8", "ignore")
            tabs = doc_tabs(svc, doc_id)
        except Exception as e:  # noqa: BLE001 — reported to the caller per doc
            log.error("student_stories: cannot read doc %s (%s)\n%s", doc_id, label, traceback.format_exc())
            errors.append({"doc_id": doc_id, "label": label, "error": f"{type(e).__name__}: {str(e)[:200]}"})
            continue
        url = f"https://docs.google.com/document/d/{doc_id}/edit"
        ids = []
        with webdb._conn() as c:
            for s in parse_story_doc(md, tabs):
                slug = re.sub(r"[^a-z0-9]+", "-", f"{s['centre']} {s['student_name']}".lower()).strip("-")
                ids.append(f"drive:{doc_id}:{slug}")
                _upsert(c, {"story_id": ids[-1], "source": "drive", "source_url": url,
                            "author": label, **s})
                n += 1
        folded += fold_drive_twins(keep_ids=ids, apply=True)
    # Photos from each story's linked testimonial doc. Read once: a story whose photos were
    # found keeps them; one with none found yet is tried again each night.
    photos, problems = 0, []
    with webdb._conn() as c:
        todo = [dict(r) for r in c.execute(
            "SELECT story_id, story_text FROM student_stories s WHERE source='drive' AND NOT EXISTS "
            "(SELECT 1 FROM student_story_photos p WHERE p.story_id = s.story_id)")]
    for r in todo:
        ids, probs = _store_doc_photos(svc, r)
        problems += probs
        photos += len(ids)
    if problems:
        log.warning("student_stories: photo problems\n%s", "\n".join(problems))
    return {"stories": n, "errors": errors, "photos": photos, "photo_problems": problems,
            "folded_twins": len(folded)}


def _docs_svc(drive_svc):
    """Docs API client on the Drive client's own authorised http (the runner SA; the Docs API
    accepts the drive.readonly scope). None under AVANTI_FAKE_DRIVE, which has no tabs."""
    import fake_drive
    if fake_drive.fake_drive_enabled() or not hasattr(drive_svc, "_http"):
        return None
    from googleapiclient.discovery import build
    return build("docs", "v1", http=drive_svc._http, cache_discovery=False)


def doc_tabs(drive_svc, doc_id: str) -> list[tuple[str, list[str]]]:
    """[(tab title, [the tab's heading-4..6 texts, in order])] for every tab of a Google Doc, in
    the order Drive's export runs them together. A child tab not named after a centre takes
    its parent's title. [] when there is no Docs client (offline fake)."""
    docs = _docs_svc(drive_svc)
    if docs is None:
        return []
    doc = docs.documents().get(documentId=doc_id, includeTabsContent=True).execute()
    out: list[tuple[str, list[str]]] = []

    def walk(tabs, parent_title):
        for t in tabs or []:
            title = (t.get("tabProperties") or {}).get("title") or ""
            if not _heading_centre(title):
                title = parent_title or title
            heads = []
            for el in ((t.get("documentTab") or {}).get("body") or {}).get("content") or []:
                p = el.get("paragraph") or {}
                if (p.get("paragraphStyle") or {}).get("namedStyleType") in ("HEADING_4", "HEADING_5", "HEADING_6"):
                    text = "".join((e.get("textRun") or {}).get("content", "") for e in p.get("elements") or [])
                    if text.strip():
                        heads.append(text.strip())
            out.append((title, heads))
            walk(t.get("childTabs"), title)

    walk(doc.get("tabs"), "")
    return out


def fold_drive_twins(keep_ids=None, apply: bool = False) -> list[dict]:
    """Fold each centre-less Drive story into its twin that has a centre, then delete it.

    From 26 Oct to Dec 2026 the doc's centres were lost in the export (see parse_story_doc), so
    every story got a second row, `drive:<doc>:<student>` beside `drive:<doc>:<centre>-<student>`,
    and the manual matches stayed on the old one. A twin = same doc, centre-less, same student
    name as exactly one row with a centre. The kept row gains what the twin held that it lacks:
    a manual match (student_id, match_status, match_candidates), an edit (student_name, outcome,
    edited), and its photos (hidden ones stay hidden). `keep_ids`: only fold into these ids
    (sync_drive passes what the parser just produced). Idempotent: once folded, there is no twin.
    Returns the pairs; writes only with apply=True."""
    ensure_tables()
    with webdb._conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM student_stories WHERE source='drive'")]
        doc = lambda sid: sid.rsplit(":", 1)[0]  # noqa: E731
        name = lambda r: _heading_key(r.get("student_name") or "")  # noqa: E731
        with_centre: dict[tuple, list[dict]] = {}
        for r in rows:
            if (r.get("centre") or "").strip():
                with_centre.setdefault((doc(r["story_id"]), name(r)), []).append(r)
        pairs = []
        for drop in rows:
            if (drop.get("centre") or "").strip() or (keep_ids is not None and drop["story_id"] in keep_ids):
                continue
            keeps = with_centre.get((doc(drop["story_id"]), name(drop))) or []
            if keep_ids is not None:
                keeps = [k for k in keeps if k["story_id"] in keep_ids]
            if len(keeps) != 1:
                continue   # no twin, or the same name at two centres: leave it for a person
            keep = keeps[0]
            carry = {}
            if drop.get("match_status") == "manual" and keep.get("match_status") != "manual":
                carry.update({k: drop.get(k) or "" for k in ("student_id", "match_status", "match_candidates")})
            if drop.get("edited") == "1" and keep.get("edited") != "1":
                carry.update({k: drop.get(k) or "" for k in ("student_name", "outcome", "edited")})
            photos = [dict(p) for p in c.execute(
                "SELECT photo_id, source, hidden FROM student_story_photos WHERE story_id=?", (drop["story_id"],))]
            pairs.append({"drop": drop["story_id"], "keep": keep["story_id"], "carry": sorted(carry),
                          "photos": len(photos), "hidden": sum(p["hidden"] == "1" for p in photos)})
            if not apply:
                continue
            if carry:
                c.execute(f"UPDATE student_stories SET {', '.join(f'{k}=?' for k in carry)} WHERE story_id=?",
                          [*carry.values(), keep["story_id"]])
            for p in photos:
                c.execute("INSERT OR IGNORE INTO student_story_photos (story_id, photo_id, source, hidden) "
                          "VALUES (?,?,?,?)", (keep["story_id"], p["photo_id"], p["source"], p["hidden"]))
                if p["hidden"] == "1":
                    c.execute("UPDATE student_story_photos SET hidden='1' WHERE story_id=? AND photo_id=?",
                              (keep["story_id"], p["photo_id"]))
            c.execute("DELETE FROM student_story_photos WHERE story_id=?", (drop["story_id"],))
            c.execute("DELETE FROM student_stories WHERE story_id=?", (drop["story_id"],))
    if apply:
        for p in pairs:
            webdb.log_change("student_stories", p["drop"], "delete", "system",
                             [{"field": "folded_into", "old": p["drop"], "new": p["keep"]}])
        if pairs:
            log.info("student_stories: folded %d centre-less Drive twins", len(pairs))
    return pairs


def _store_doc_photos(svc, r: dict) -> tuple[list[str], list[str]]:
    """Read one testimonial-doc story's photos and add them to student_story_photos."""
    ids, probs = story_photos(svc, r["story_text"])
    with webdb._conn() as c:
        c.executemany("INSERT OR IGNORE INTO student_story_photos (story_id, photo_id, source) VALUES (?,?,?)",
                      [(r["story_id"], i, "doc_pasted" if i.startswith("sdocimg-") else "doc_link") for i in ids])
    return ids, [f"{r['story_id']}: {p}" for p in probs]


def rereadStoryPhotos(user, story_id):
    """Forget a testimonial-doc story's photos — hidden ones too — and read its doc's links again
    now. For when the photos behind a link changed: Comms re-filed a folder that held the wrong
    student, or a photo was newly shared with the CRM. (The nightly sync reads a story's photos
    once, while it has none.) Editors only; a Discord story's photos are its post's."""
    import server
    _require_editor(user)
    sid = str(story_id or "").strip()
    ensure_tables()
    with webdb._conn() as c:
        r = c.execute("SELECT story_id, source, story_text FROM student_stories WHERE story_id=?", (sid,)).fetchone()
    if not r:
        raise ValueError(f"no story {sid}")
    if r["source"] != "drive":
        raise ValueError("only a testimonial-doc story's photos can be re-read")
    with webdb._conn() as c:
        old = c.execute("DELETE FROM student_story_photos WHERE story_id=?", (sid,)).rowcount
    ids, problems = _store_doc_photos(server._drive_svc(), dict(r))
    webdb.log_change("student_stories", sid, "edit", user,
                     [{"field": "photos", "old": str(old), "new": f"{len(ids)} (re-read)"}])
    if problems:
        log.warning("student_stories: photo problems on re-read\n%s", "\n".join(problems))
    return {"photos": [f"/comms-img/{i}" for i in ids], "problems": problems}


def sync_post_photos(story_ids=None) -> int:
    """Copy each Discord / tagged story's post photos into student_story_photos. Idempotent;
    runs every sync, so it also backfills stories made before the table existed. Returns rows added."""
    import server
    ensure_tables()
    posts = {p.get("post_id"): p for p in server._comms_posts()}
    with webdb._conn() as c:
        q = "SELECT story_id, post_id FROM student_stories WHERE IFNULL(post_id, '') <> ''"
        rows = [dict(r) for r in c.execute(q)]
        if story_ids is not None:
            rows = [r for r in rows if r["story_id"] in set(story_ids)]
        before = c.total_changes
        for r in rows:
            ids = server._json_list((posts.get(r["post_id"]) or {}).get("photo_file_ids"))
            c.executemany("INSERT OR IGNORE INTO student_story_photos (story_id, photo_id, source) VALUES (?,?,'post')",
                          [(r["story_id"], i) for i in ids])
        return c.total_changes - before


def sync(limit: int = 300) -> dict:
    """Discord + Drive (with their photos), then re-match everything against the roster."""
    out = {"discord": sync_discord(limit), "drive": sync_drive()}
    out["post_photos"] = sync_post_photos()
    out["match"] = rematch()
    return out


# ---------------------------------------------------------------- RPCs

def syncStudentStories(user, limit=300):
    """Pull new stories and re-match. Admins (and the nightly loop, as 'system')."""
    import server
    if user != "system" and not server._is_admin(user):
        raise PermissionError("Only an admin can re-sync student stories")
    return sync(int(limit or 300))


def listStudentStories(user):
    """Every story, with the post's photos and the donor's name, for the Stories page."""
    import server
    ensure_tables()
    with webdb._conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM student_stories ORDER BY posted_at DESC, story_id")]
        photos: dict[str, list] = {}
        for sid, pid in c.execute("SELECT story_id, photo_id FROM student_story_photos "
                                  "WHERE IFNULL(hidden, '') = '' ORDER BY rowid"):
            photos.setdefault(sid, []).append(f"/comms-img/{pid}")
    posts = {p.get("post_id"): p for p in _story_posts()} if any(r["post_id"] for r in rows) else {}
    names = {a.get("account_id"): a.get("account_name") for a in server._rows("accounts")}
    for r in rows:
        p = posts.get(r["post_id"]) or {}
        # student_story_photos is the record; a post's legacy raw URLs (no Drive ids) are the fallback
        r["photos"] = photos.get(r["story_id"], [])
        r["channel"] = p.get("channel") or ""
        r["donor"] = names.get(r["donor_account_id"], "")
        r["match_candidates"] = json.loads(r["match_candidates"] or "[]")
    return {"rows": rows}


def setStoryStudent(user, story_id, student_id, student_name=""):
    """A person sets (or, with a blank id, clears) the student a story is about. Marks the row
    'manual' so a re-sync never undoes it. `student_name` is the roster name, kept as the only
    candidate so the page can show who was picked."""
    _require_editor(user)
    sid, stid = str(story_id or "").strip(), str(student_id or "").strip()
    ensure_tables()
    with webdb._conn() as c:
        old = c.execute("SELECT student_id FROM student_stories WHERE story_id=?", (sid,)).fetchone()
        if not old:
            raise ValueError(f"no story {sid}")
        cands = [{"student_id": stid, "name": str(student_name or "")}] if stid else []
        c.execute("UPDATE student_stories SET student_id=?, match_status='manual', match_candidates=?, "
                  "updated_by=?, updated_at=? WHERE story_id=?",
                  (stid, json.dumps(cands), user, webdb.now_iso(), sid))
    webdb.log_change("student_stories", sid, "edit", user,
                     [{"field": "student_id", "old": old["student_id"] or "", "new": stid}])
    return {"ok": True, "story_id": sid, "student_id": stid}


def _require_editor(user) -> None:
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can change student stories")


def searchStudents(user, q, centre=""):
    """Students in the roster whose name contains every word of `q` (or whose student_id is
    `q`), those at `centre` first, newest first. Up to 25."""
    import pyarrow.compute as pc
    q = str(q or "").strip()
    table = roster_table()
    if q.isdigit() and len(q) >= 5:
        mask = pc.equal(table["student_id"], q)
    else:
        toks = _name_tokens(q)
        if not toks:
            return {"students": []}
        mask = None
        for t in toks:
            m = pc.match_substring(table["_lname"], t)
            mask = m if mask is None else pc.and_(mask, m)
    rows = [{k: (v or "") for k, v in r.items()}
            for r in table.filter(mask).drop(["_lname", "_lplace"]).slice(0, 2000).to_pylist()]
    ctoks = _centre_tokens(centre)
    rows.sort(key=lambda r: (bool(ctoks & (_centre_tokens(r["school"]) | _centre_tokens(r["centre"]))),
                             r["last_year"]), reverse=True)
    return {"students": rows[:25]}


def _row(c, sid):
    r = c.execute("SELECT * FROM student_stories WHERE story_id=?", (sid,)).fetchone()
    if not r:
        raise ValueError(f"no story {sid}")
    return dict(r)


def editStory(user, story_id, student_name, centre, outcome):
    """Correct a story's name, centre and outcome. The row is marked edited, so a re-sync never
    overwrites it, and — unless a person already chose its student — it is re-matched at once.
    Returns the updated row."""
    _require_editor(user)
    sid = str(story_id or "").strip()
    new = {"student_name": str(student_name or "").strip(), "centre": str(centre or "").strip(),
           "outcome": str(outcome or "").strip()}
    if not new["student_name"]:
        raise ValueError("a story needs a student name")
    ensure_tables()
    with webdb._conn() as c:
        old = _row(c, sid)
        c.execute("UPDATE student_stories SET student_name=?, centre=?, outcome=?, edited='1', "
                  "updated_by=?, updated_at=? WHERE story_id=?",
                  (new["student_name"], new["centre"], new["outcome"], user, webdb.now_iso(), sid))
        if old["match_status"] != "manual":
            stid, status, cands = match_story(new["student_name"], new["centre"])
            c.execute("UPDATE student_stories SET student_id=?, match_status=?, match_candidates=? "
                      "WHERE story_id=?", (stid, status, json.dumps(cands), sid))
        row = _row(c, sid)
    webdb.log_change("student_stories", sid, "edit", user,
                     [{"field": k, "old": old[k] or "", "new": v} for k, v in new.items() if (old[k] or "") != v])
    row["match_candidates"] = json.loads(row["match_candidates"] or "[]")
    return row


def tagPostStudent(user, post_id, student_id):
    """Tag a field post with a student chosen from the roster (the Field stream's '+ student').
    Makes a story row set by hand; tagging the same student twice is a no-op."""
    import server
    _require_editor(user)
    pid, stid = str(post_id or "").strip(), str(student_id or "").strip()
    post = next((p for p in server._comms_posts() if p.get("post_id") == pid), None)
    if not post:
        raise ValueError(f"no field post {pid}")
    import pyarrow.compute as pc
    table = roster_table()
    hit = table.filter(pc.equal(table["student_id"], stid)).drop(["_lname", "_lplace"]).to_pylist()
    if not hit:
        raise ValueError(f"no student {stid} in the roster")
    s = {k: (v or "") for k, v in hit[0].items()}
    ensure_tables()
    with webdb._conn() as c:
        if c.execute("SELECT 1 FROM student_stories WHERE post_id=? AND student_id=?", (pid, stid)).fetchone():
            return {"ok": True, "already": True}
        tags = {r["post_id"]: r for r in webdb.rows("comms_tags") if r.get("post_id") == pid}
        classify = {r["post_id"]: r for r in webdb.rows("comms_classify") if r.get("post_id") == pid}
        story_id = f"tag:{pid}:{stid}"
        _upsert(c, {"story_id": story_id, "source": "tag", "post_id": pid, "posted_at": post.get("ts") or "",
                    "author": post.get("author") or "", "student_name": s["name"].strip(),
                    "centre": s["centre"] or s["school"], "story_text": post.get("text") or "",
                    "donor_account_id": _post_donor(pid, classify, tags), "updated_by": user})
        c.execute("UPDATE student_stories SET student_id=?, match_status='manual', match_candidates=?, edited='1' "
                  "WHERE story_id=?", (stid, json.dumps([{"student_id": stid, "name": s["name"].strip(),
                                                          "school": s["school"], "centre": s["centre"],
                                                          "last_year": s["last_year"]}]), story_id))
    sync_post_photos([story_id])
    webdb.log_change("student_stories", story_id, "create", user, [{"field": "student_id", "old": "", "new": stid}])
    return {"ok": True, "story_id": story_id}


def removeStory(user, story_id):
    """Drop a story that isn't one (a wrong AI read, or a tag added by mistake). Discord posts
    are read once, so the row stays gone. Drive stories come back on the next re-parse, so
    those are refused — fix the doc, or edit the story instead."""
    _require_editor(user)
    sid = str(story_id or "").strip()
    ensure_tables()
    with webdb._conn() as c:
        old = _row(c, sid)
        if old["source"] == "drive":
            raise ValueError("a Drive story comes back from its doc — edit it instead")
        c.execute("DELETE FROM student_stories WHERE story_id=?", (sid,))
        c.execute("DELETE FROM student_story_photos WHERE story_id=?", (sid,))
    webdb.log_change("student_stories", sid, "delete", user,
                     [{"field": "student_name", "old": old["student_name"], "new": ""}])
    return {"ok": True}


def removeStoryPhoto(user, story_id, photo_id):
    """Hide one photo from a story (wrong student, a consent scan that slipped through). Hidden,
    not deleted, so the next sync doesn't add it back. Editors only."""
    _require_editor(user)
    sid, pid = str(story_id or "").strip(), str(photo_id or "").strip()
    ensure_tables()
    with webdb._conn() as c:
        n = c.execute("UPDATE student_story_photos SET hidden='1' WHERE story_id=? AND photo_id=?", (sid, pid)).rowcount
    if not n:
        raise ValueError(f"no photo {pid} on story {sid}")
    webdb.log_change("student_stories", sid, "edit", user, [{"field": "photo", "old": pid, "new": "(removed)"}])
    return {"ok": True}


def listPostStudents(user):
    """{post_id: [{story_id, student_name, student_id, match_status}]} — the Field stream's chips."""
    ensure_tables()
    out: dict[str, list] = {}
    with webdb._conn() as c:
        for r in c.execute("SELECT story_id, post_id, student_name, student_id, match_status FROM student_stories "
                           "WHERE IFNULL(post_id, '') <> '' ORDER BY story_id"):
            out.setdefault(r["post_id"], []).append({k: r[k] for k in ("story_id", "student_name", "student_id", "match_status")})
    return out


# ---------------------------------------------------------------- roster refresh (weekly, VM)

ROSTER_SQL = r"""
WITH u AS (
  SELECT pk_student_id, student_full_name, student_school, student_centre, academic_year
  FROM `avantifellows.production_dbt_final.dim_student` WHERE student_grade IN (11, 12, 13)
  UNION ALL
  SELECT pk_student_id, student_full_name, student_school, CAST(NULL AS STRING), academic_year
  FROM `avantifellows.production_dbt_final.dim_student_historical` WHERE student_grade IN (11, 12, 13))
SELECT pk_student_id AS student_id, ANY_VALUE(student_full_name) AS name,
       IFNULL(student_school, '') AS school, IFNULL(student_centre, '') AS centre,
       MAX(academic_year) AS last_year
FROM u
WHERE student_full_name IS NOT NULL
  AND (student_centre IS NOT NULL
       OR REGEXP_CONTAINS(LOWER(IFNULL(student_school, '')), r'jnv|navodaya|emrs|eklavya|meritorious|eminence'))
GROUP BY student_id, school, centre
"""


_BQ = "https://bigquery.googleapis.com/bigquery/v2/projects/avantifellows"
_BQ_PAGE = 20000


def _bq_session():
    """An authorised HTTP session for the BigQuery REST API: the CRM's service account
    (GOOGLE_SERVICE_ACCOUNT_JSON, avanti-crm-runner, which has BigQuery Data Viewer + Job User)
    on the VM, else this machine's gcloud application-default login."""
    import google.auth
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account
    scope = ["https://www.googleapis.com/auth/bigquery"]
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    creds = (service_account.Credentials.from_service_account_info(json.loads(raw), scopes=scope) if raw
             else google.auth.default(scopes=scope)[0])
    return AuthorizedSession(creds)


def fetch_roster(session=None) -> tuple[list[str], list[list[str]]]:
    """(column names, rows) of ROSTER_SQL, read page by page over the REST API — no BigQuery client
    library or `bq` CLI needed, so it runs on the VM. Raises if the rows read don't add up to the
    total BigQuery reports: a short roster would mark real students "Not found"."""
    s = session or _bq_session()

    def _ok(r):
        if r.status_code != 200:
            raise RuntimeError(f"BigQuery {r.status_code}: {r.text[:500]}")
        return r.json()

    d = _ok(s.post(f"{_BQ}/queries", json={"query": ROSTER_SQL, "useLegacySql": False,
                                            "maxResults": _BQ_PAGE, "timeoutMs": 120000}, timeout=180))
    job = d["jobReference"]

    def _page(token=None):
        params = {"location": job.get("location", ""), "maxResults": _BQ_PAGE, "timeoutMs": 120000}
        if token:
            params["pageToken"] = token
        return _ok(s.get(f"{_BQ}/queries/{job['jobId']}", params=params, timeout=180))

    while not d.get("jobComplete"):
        d = _page()
    names = [f["name"] for f in d["schema"]["fields"]]
    total = int(d.get("totalRows") or 0)
    rows: list[list[str]] = []
    while True:
        rows += [[c.get("v") or "" for c in r["f"]] for r in d.get("rows", [])]
        if not d.get("pageToken"):
            break
        d = _page(d["pageToken"])
    if len(rows) != total:
        raise RuntimeError(f"read {len(rows)} roster rows but BigQuery reports {total}")
    return names, rows


def push_roster(bucket: str = "avantifellows-avanti-crm") -> str:
    """BigQuery → parquet → gs://<bucket>/ROSTER_KEY. Weekly on the VM (vm/cron/tasks/
    student_roster.sh); also runs from a laptop logged in with `gcloud auth application-default
    login`. The roster holds student names, so it goes only to the CRM's private bucket, never to
    git or a public bucket. Where GCS is read-only (staging) it reads and counts but writes nothing."""
    import pandas as pd
    import gcs_sync
    names, rows = fetch_roster()
    df = pd.DataFrame(rows, columns=names).fillna("")
    if len(df) < 10000:
        raise RuntimeError(f"roster has only {len(df)} rows — refusing to upload a truncated roster")
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    os.environ.setdefault("AVANTI_GCS_BUCKET", bucket)
    wrote = gcs_sync.push_bytes(ROSTER_KEY, buf.getvalue())
    msg = (f"roster: {len(df)} rows, {df.student_id.nunique()} students → "
           + (f"gs://{os.environ['AVANTI_GCS_BUCKET']}/{ROSTER_KEY}" if wrote else "NOT written (GCS is read-only here)"))
    print(msg)
    return msg


if __name__ == "__main__":
    if sys.argv[1:] == ["push-roster"]:
        push_roster()
    elif sys.argv[1:2] == ["fold-drive-twins"]:
        # Dry run by default: lists the pairs. --apply writes (the nightly sync_drive does this too).
        for p in fold_drive_twins(apply="--apply" in sys.argv):
            print(json.dumps(p))
    else:
        sys.exit("usage: python student_stories.py push-roster | fold-drive-twins [--apply]")
