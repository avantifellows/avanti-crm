"""Field-photo media library: every Field-stream photo's original in GCS, and one `media` row
per photo saying where it is from and what is in it.

Why it exists (Nov 2026). The Avanti connector (Claude) could not find a field photo by what
is in it. The posts sat in a parquet file it cannot read (`comms_posts`), a post's centre and
donor were worked out only when the Field stream page loaded, nothing described the picture,
and the full-size originals were only in Google Drive, which the connector cannot open. This
module puts all of that in `/data/crm.sqlite`, which the connector reads (`crm_query`), and
the originals in the private bucket, which the connector's photo tool and the CRM's
login-gated `/comms-img/<id>` both read.

Worked example. A teacher posts a titration photo in `#jnv-bundi-fr-msdf`. comms_pull stores
the bytes at `comms-photos/dc-<attachment id>` (store_original) and the 400px preview at
`comms-thumbs/dc-<attachment id>.jpg`. Tonight `sync()` adds the `media` row, with centre
JNV Bundi and donor MSDF exactly as the Field stream page shows them, then Gemini describes it:
caption "Four students in lab coats doing a titration", activity `lab`, subject `Chemistry`,
minors_identifiable `1`, donor_report_ok `1`.

Photo ids. A photo posted before this module shipped (Nov 2026) keeps its Google Drive file id (the id
`comms_posts.photo_file_ids`, `/comms-img` and `student_story_photos` already use). A new one
is `dc-<Discord attachment id>`: Discord never changes it, so reading a post twice can't mint
a second id for the same photo (Drive uploads did, which is how ~2,000 thumbnails were
orphaned). Drive mirroring stopped at the same time; the old Drive folders are a frozen archive.

Everything here runs in cron (vm/cron/tasks/media_library.sh), never in a web request, except
`original_bytes`, which /comms-img calls on its own small thread pool.
"""
from __future__ import annotations

import io
import json
import logging
import os
import sys

import gcs_sync

PREFIX = "comms-photos/"
ORIGINAL_BACKFILL = int(os.environ.get("AVANTI_MEDIA_ORIGINAL_BACKFILL", "600"))   # Drive → GCS per night
# Gemini calls per night, DESCRIBE_WORKERS at a time. 2,000 since the comms master folder joined
# (master_photos.py, ~31k photos): at 500 its backlog took two months; at 2,000 about two weeks.
DESCRIBE_LIMIT = int(os.environ.get("AVANTI_MEDIA_DESCRIBE", "2000"))
DESCRIBE_WORKERS = int(os.environ.get("AVANTI_MEDIA_DESCRIBE_WORKERS", "4"))
DESCRIBE_W = 1024           # the size Gemini sees: enough to read a board, a fraction of the tokens
# Bump when the prompt changes what a description holds: older ones are re-described, after every
# never-described photo. v2 (18 Nov 2026): adults' apparent age and look, and where it was taken
# from the post text. "A grey-haired man talking to students" found nothing; the captions said
# "a male visitor", and a Chalo School Chalein visit's photos never said which school.
DESCRIBE_VERSION = 2

ACTIVITIES = ("class", "lab", "test", "event", "ceremony", "sports", "visit", "group_photo",
              "document", "other")
SETTINGS = ("classroom", "lab", "hall", "outdoors", "office", "other")
SUBJECTS = ("Physics", "Chemistry", "Maths", "Biology")

# One row per photo. Rows are never deleted: comms_posts is trimmed to a rolling year, and
# this table is the long-term record. Flags are TEXT, "1" or "" (the CRM's rule).
DDL = ("CREATE TABLE IF NOT EXISTS media ("
       "photo_id TEXT PRIMARY KEY, post_id TEXT, channel TEXT, ts TEXT, author TEXT, post_text TEXT, "
       "centres TEXT, donor_account_ids TEXT, field_update TEXT, original_key TEXT, "
       "width INTEGER, height INTEGER, caption TEXT, activity TEXT, setting TEXT, "
       "people_count INTEGER, subject TEXT, minors_identifiable TEXT, donor_report_ok TEXT, "
       "described_at TEXT, describe_version INTEGER)")
# Refreshed from the post every night while the post is in comms_posts; the rest is ours.
_POST_COLS = ("post_id", "channel", "ts", "author", "post_text", "centres", "donor_account_ids",
              "field_update")

_DESCRIBE_PROMPT = (
    "You describe ONE photo posted by staff of Avanti Fellows, an Indian nonprofit that coaches "
    "students from government schools (grades 11-12) for the JEE and NEET exams. The description "
    "is used to find photos for reports to funders. Return ONLY JSON:\n"
    '{"caption":str,"activity":str,"setting":str,"people_count":int,"subject":str,'
    '"minors_identifiable":bool,"donor_report_ok":bool}\n'
    "- caption: two or three plain sentences on what is happening, written so someone can find "
    "the photo by searching words. Describe each visible adult by apparent age and look (\"an "
    "older man with grey hair and glasses\", \"a young woman in a saree\"); for students, say "
    "girls, boys or mixed and roughly how many. If the post text below names the school, centre, "
    "town, state or event, say where it is (\"at JNV Solan\", \"during a Chalo School Chalein "
    "visit\"). NEVER name a person, even if the post or the photo names them: say \"a student\", "
    "\"a teacher\", \"a visitor\".\n"
    "- activity, exactly one of: class (teaching in progress), lab (a practical or experiment), "
    "test (students writing an exam), event (a function, celebration or outing), ceremony (an "
    "award, felicitation or certificate handover), sports, visit (staff or guests visiting a "
    "school or centre), group_photo (people posing for the camera), document (a screenshot, "
    "sheet, poster, certificate or slide rather than a scene), other.\n"
    "- setting, exactly one of: classroom, lab, hall, outdoors, office, other.\n"
    "- people_count: about how many people are visible; 0 if none.\n"
    "- subject: Physics, Chemistry, Maths or Biology only if a board, notebook or apparatus shows "
    "it clearly; otherwise \"\".\n"
    "- minors_identifiable: true if any school-age student's face is clear enough to recognise.\n"
    "- donor_report_ok: true if it is in focus, reasonably lit, and shows students learning or a "
    "programme event: a photo a funder report would use. False for documents and screenshots, "
    "blurred or dark shots, selfies, food, and office or meeting-room photos."
)
_FAKE = ('{"caption":"[fake-llm]","activity":"other","setting":"other","people_count":0,'
         '"subject":"","minors_identifiable":false,"donor_report_ok":false}')

log = logging.getLogger(__name__)


def ensure_tables() -> None:
    import webdb
    with webdb._conn() as c:
        c.execute(DDL)
        if "describe_version" not in {r[1] for r in c.execute("PRAGMA table_info(media)")}:
            c.execute("ALTER TABLE media ADD COLUMN describe_version INTEGER")   # v1 rows read as 0
        c.execute("CREATE INDEX IF NOT EXISTS media_ts ON media(ts)")
        c.execute("CREATE INDEX IF NOT EXISTS media_post ON media(post_id)")


# ---------------------------------------------------------------- the originals

def discord_photo_id(attachment_id) -> str:
    return f"dc-{attachment_id}"


def original_key(photo_id: str) -> str:
    return f"{PREFIX}{photo_id}"


def mime_of(raw: bytes) -> str:
    """The image's real type from its header (Discord's content_type can be blank or wrong)."""
    try:
        from PIL import Image
        fmt = (Image.open(io.BytesIO(raw)).format or "").upper()
    except Exception:  # noqa: BLE001 — not an image Pillow reads (HEIC): serve as bytes
        return "application/octet-stream"
    return {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
            "GIF": "image/gif"}.get(fmt, "application/octet-stream")


def store_original(photo_id: str, raw: bytes) -> bool:
    """Keep the full-size photo in GCS. False when GCS isn't writable here (local dev,
    staging); raises on a real upload error."""
    return gcs_sync.push_bytes(original_key(photo_id), raw, mime_of(raw))


def original_bytes(photo_id: str, drive=None) -> bytes:
    """The full-size photo: GCS, else Drive for a photo posted before GCS originals existed
    (until the nightly backfill has copied it). `drive` is a Drive client; the web app's
    per-thread one by default. Raises when neither has it."""
    got = gcs_sync.pull_bytes(original_key(photo_id))
    if got:
        return got
    if photo_id.startswith("dc-"):
        raise FileNotFoundError(f"{original_key(photo_id)} is not in GCS, and a Discord photo has no Drive copy")
    if drive is None:
        import server
        drive = server._drive_svc()
    return bytes(drive.files().get_media(fileId=photo_id, supportsAllDrives=True).execute())


# ---------------------------------------------------------------- the nightly sync

def _rows_from_stream() -> list[dict]:
    """One row per photo of every post in comms_posts, with centres, donors and the field
    flag resolved by getCommsStream, the function the Field stream page itself uses, so the
    library and the page never disagree."""
    import server
    stream = {p["post_id"]: p for p in server.getCommsStream("system", limit=10**9)["posts"]}
    name2id = {a.get("account_name"): a.get("account_id") for a in server._rows("accounts")
               if a.get("account_name")}
    out = []
    for p in server._comms_posts():
        s = stream.get(p.get("post_id")) or {}
        donors = set(s.get("account_ids") or []) | {name2id[n] for n in s.get("donors") or [] if n in name2id}
        for pid in server._json_list(p.get("photo_file_ids")):
            out.append({"photo_id": pid, "post_id": p.get("post_id"), "channel": p.get("channel"),
                        "ts": p.get("ts"), "author": p.get("author"), "post_text": p.get("text") or "",
                        "centres": json.dumps(s.get("centres") or []),
                        "donor_account_ids": json.dumps(sorted(donors)),
                        "field_update": "1" if s.get("is_field_update") else ""})
    return out


def upsert_rows(rows: list[dict]) -> dict:
    """Insert new photos; refresh the post-derived columns of known ones only when they
    changed (no rewrite of 4,000 identical rows a night into the replicated DB)."""
    import webdb
    cols = ("photo_id",) + _POST_COLS
    sets = ", ".join(f"{c}=excluded.{c}" for c in _POST_COLS)
    changed = " OR ".join(f"media.{c} IS NOT excluded.{c}" for c in _POST_COLS)
    sql = (f"INSERT INTO media ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
           f"ON CONFLICT(photo_id) DO UPDATE SET {sets} WHERE {changed}")
    with webdb._conn() as c:
        before = c.total_changes
        c.executemany(sql, [tuple(r[k] for k in cols) for r in rows])
        return {"photos": len(rows), "written": c.total_changes - before}


def backfill_originals(limit: int = ORIGINAL_BACKFILL, drive=None) -> dict:
    """Record which photos already have an original in GCS, then copy up to `limit` missing
    ones from Drive, newest first. One photo failing is logged with its stack and skipped;
    the next night retries it."""
    import webdb
    have = {k[len(PREFIX):] for k in gcs_sync.list_keys(PREFIX)}
    with webdb._conn() as c:
        missing = [r[0] for r in c.execute(
            "SELECT photo_id FROM media WHERE IFNULL(original_key,'')='' ORDER BY ts DESC")]
        c.executemany("UPDATE media SET original_key=? WHERE photo_id=?",
                      [(original_key(p), p) for p in missing if p in have])
    todo = [p for p in missing if p not in have and not p.startswith("dc-")]
    if not gcs_sync.writable():
        return {"skipped": "GCS not writable here", "copied": 0, "errors": 0, "remaining": len(todo)}
    if todo and drive is None:
        import server
        drive = server._drive_svc()
    copied = errors = 0
    for pid in todo[:max(0, int(limit))]:
        try:
            if store_original(pid, original_bytes(pid, drive)):
                with webdb._conn() as c:
                    c.execute("UPDATE media SET original_key=? WHERE photo_id=?", (original_key(pid), pid))
                copied += 1
        except Exception:  # noqa: BLE001 — logged loudly; the rest still run
            errors += 1
            log.exception("media: copying the original of %s to GCS failed", pid)
    return {"copied": copied, "errors": errors, "remaining": len(todo) - copied}


def _clean(d: dict) -> dict:
    """Gemini's answer, held to the column contract: unknown enums fall back, flags are "1"/""."""
    def pick(v, allowed, default):
        return v if v in allowed else default
    try:
        people = max(0, int(d.get("people_count") or 0))
    except (TypeError, ValueError):
        people = 0
    return {"caption": str(d.get("caption") or "").strip()[:500],
            "activity": pick(d.get("activity"), ACTIVITIES, "other"),
            "setting": pick(d.get("setting"), SETTINGS, "other"),
            "people_count": people,
            "subject": pick(d.get("subject"), SUBJECTS, ""),
            "minors_identifiable": "1" if d.get("minors_identifiable") is True else "",
            "donor_report_ok": "1" if d.get("donor_report_ok") is True else ""}


def _context(post_text: str = "", centres: str = "", channel: str = "") -> str:
    """What the post says around the photo, for the prompt: where and what, never who."""
    try:
        cs = ", ".join(c for c in json.loads(centres or "[]") if c)
    except (TypeError, ValueError):
        cs = ""
    parts = [f"Channel: {channel}" if channel else "", f"Filed under centre(s): {cs} (the programme it belongs to, not always where it was taken)" if cs else "",
             f"Post text: {' '.join((post_text or '').split())[:1200]}" if post_text else ""]
    return "\n".join(p for p in parts if p)


def describe(raw: bytes, context: str = "") -> dict:
    """Width, height and Gemini's descriptors for one photo. Decodes at reduced size (JPEG
    draft mode) so a 12-megapixel phone photo never sits in memory full-size on the 1 GB VM."""
    import llm_utils
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(raw))
    w, h = im.size
    if im.getexif().get(0x0112) in (5, 6, 7, 8):     # EXIF says rotated 90°: report as displayed
        w, h = h, w
    im.draft("RGB", (DESCRIBE_W, DESCRIBE_W))
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((DESCRIBE_W, DESCRIBE_W))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    prompt = _DESCRIBE_PROMPT + (f"\n\nThe post this photo came with (context only):\n{context}" if context else "")
    text = llm_utils.gemini_read_image(buf.getvalue(), prompt, max_tokens=500, stub=_FAKE)
    return {"width": w, "height": h, **_clean(json.loads(llm_utils.strip_fences(text)))}


def describe_pending(limit: int = DESCRIBE_LIMIT) -> dict:
    """Describe up to `limit` field-update photos that have an original and no description at
    the current DESCRIBE_VERSION: never-described ones first, then older descriptions, newest
    first within each. Chit-chat photos (memes in the Share channels) are never sent."""
    import llm_utils
    import webdb
    if not llm_utils.gemini_available():
        return {"skipped": "Gemini not configured here", "described": 0, "errors": 0}
    with webdb._conn() as c:
        todo = c.execute("SELECT photo_id, original_key, post_text, centres, channel FROM media "
                         "WHERE field_update='1' AND IFNULL(original_key,'')<>'' "
                         "AND IFNULL(describe_version,0) < ? "
                         "ORDER BY IFNULL(described_at,'')<>'', ts DESC LIMIT ?",
                         (DESCRIBE_VERSION, max(0, int(limit)))).fetchall()

    def one(row):
        """Gemini's description of one photo (runs on a worker; only the main thread writes)."""
        pid, key, post_text, centres, channel = row
        raw = gcs_sync.pull_bytes(key)
        if not raw:
            raise FileNotFoundError(f"{key} is listed but could not be read")
        return pid, describe(raw, _context(post_text, centres, channel))

    from concurrent.futures import ThreadPoolExecutor, as_completed
    described = errors = 0
    with ThreadPoolExecutor(max_workers=max(1, DESCRIBE_WORKERS)) as pool:
        futs = {pool.submit(one, tuple(r)): r[0] for r in todo}
        for fut in as_completed(futs):
            try:
                pid, d = fut.result()
                with webdb._conn() as c:
                    c.execute(f"UPDATE media SET {', '.join(f'{k}=?' for k in d)}, described_at=?, "
                              "describe_version=? WHERE photo_id=?",
                              (*d.values(), webdb.now_iso(), DESCRIBE_VERSION, pid))
                described += 1
            except Exception:  # noqa: BLE001 — logged loudly; the rest still run
                errors += 1
                log.exception("media: describing %s failed", futs[fut])
    return {"described": described, "errors": errors}


# ---------------------------------------------------------------- the connector's photo fetch

# The connector cuts a tool result at 60,000 characters (data-assistant crm_write.MAX_CHARS), and
# base64 adds a third, so an image must stay under ~45k characters of data URI.
_URI_BUDGET = 45_000
_SIZES = {"small": 400, "large": 640}


def getFieldPhoto(user, photo_id, size="small"):
    """One field photo as a data URI, for the Avanti connector (staff signed in to it): `small`
    is the 400px preview, `large` up to 640px from the original, stepped down to fit a tool
    result. Only photos in the `media` library. These are photos of minors: for the person in
    the chat to look at and choose from, never to publish without them."""
    import base64

    import server
    import webdb
    from apierrors import UserError
    from PIL import Image, ImageOps
    pid = str(photo_id or "").strip()
    ensure_tables()
    with webdb._conn() as c:
        row = c.execute("SELECT photo_id, caption, minors_identifiable, width, height FROM media "
                        "WHERE photo_id=?", (pid,)).fetchone()
    if not row:     # also what keeps this from reading any other Drive file the CRM can see
        raise UserError(f"{pid!r} is not in the field photo library (media.photo_id)")
    want = _SIZES.get(size)
    if not want:
        raise UserError(f"size must be one of {', '.join(_SIZES)}")
    raw = server.comms_thumb_bytes(pid) if size == "small" else original_bytes(pid)
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    uri = ""
    for px, q in ((want, 72), (want, 58), (int(want * .8), 58), (int(want * .6), 55), (240, 50)):
        im.thumbnail((px, px))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True)
        uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        if len(uri) <= _URI_BUDGET:
            break
    return {"photo_id": pid, "data_uri": uri, "shown_px": list(im.size),
            "original_px": [row["width"], row["height"]], "caption": row["caption"] or "",
            "minors_identifiable": row["minors_identifiable"] or "",
            "full_size_in_crm": f"/comms-img/{pid}"}


def sync() -> dict:
    """The nightly run: rows, then originals, then descriptions (each needs the one before)."""
    ensure_tables()
    out = {"rows": upsert_rows(_rows_from_stream()),
           "originals": backfill_originals(),
           "descriptions": describe_pending()}
    print(f"media library: {out}", file=sys.stderr)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("→", sync())
