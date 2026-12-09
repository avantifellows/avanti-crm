"""The comms team's photo master folder, in the Field stream and the field photo library.

Why it exists (Nov 2026). The comms team keeps every event's photos in one well-organised Drive
folder, `Avanti Photos - Master Folder` on the Comms Media Dump shared drive:
`<year>/<NN. Month YYYY>/<date: event at centre>/photos`. About 31,000 photos from 2022 on, and
none of them were in the CRM: the Field stream and the photo library (`media_library.py`) only
knew what teachers posted in Discord. The comms team asked for the folder to be added, annotated, nightly.

How. Every event folder becomes one album post in the Field stream, and everything downstream
treats it like a Discord post because `server._comms_posts()` returns albums alongside the
Discord posts: the centre is matched from the folder name ("... at COE JNV Puducherry"), the
nightly classifier can fill it in, people can retag it, it shows on the funding donor's KB, and
`media_library.sync()` gives each photo a `media` row and has Gemini describe it with the folder
name as context.

Worked example. The comms team drops 40 photos into
`2026/10. October 2026/7th October 2026: IIT Madras Mentorship Programme at COE JNV Puducherry`.
Tonight `sync()` lists the drive, sees 40 new photos, downloads each original from Drive (10 MB
on average), and stores a 2048px JPEG as `comms-photos/<drive file id>` and the 400px preview as
`comms-thumbs/<drive file id>.jpg`. It writes the album to the `master_albums` table: post id
`album:<folder id>`, dated 7 Oct 2026, text = the folder name and its path. Later in the chain the
classifier and `media_library` pick it up: centre JNV Puducherry, its donors, 40 `media` rows,
40 captions.

Three decisions (24 Nov 2026):
- GCS holds a 2048px copy, not the original. The folder is 330 GB; the copies are ~15 GB. Drive
  stays the full-resolution master; the album text links the Drive folder, and `media.width` /
  `height` carry the ORIGINAL's size (from Drive's metadata), so "big enough to print?" is
  answered by the real file.
- An album lists only photos already copied. Until a photo's preview is in GCS, /comms-img would
  fetch the 10 MB original from Drive inside the web process, which is the slow path that once
  took the Field stream down (comms_thumbs.py). So an album appears, and grows, as the copy
  works through the backlog newest first.
- Only the year folders (`2022`, `2023`, ...) are read. The other top-level folders hold donor
  logos and video projects, not field photos. A new year's folder is picked up on its own.

Not read (counted by type in each run's summary; 24 Nov 2026 figures): videos; ~7,500 camera RAW
files (Sony ARW, Nikon NEF, Canon CR2), usually shot beside a JPEG of the same frame; and ~1,050
iPhone HEIF photos, which Pillow cannot decode without `pillow-heif`.

Runs in cron (vm/cron/tasks/master_photos.sh), never in a web request; `album_posts()` is the one
function the web app calls, and it only reads the table.
"""
from __future__ import annotations

import io
import json
import logging
import os
import re
import sys
from datetime import date

import comms_thumbs
import gcs_sync
import media_library

ROOT = os.environ.get("AVANTI_MASTER_PHOTOS_FOLDER", "1XXGsQ-VwmYJchJxsYKrKwxbFvwHRHLNT")
COPY_LIMIT = int(os.environ.get("AVANTI_MASTER_PHOTOS_COPY", "2000"))   # Drive → GCS per night
CHANNEL = "comms-master-photos"         # what the Field stream shows as the post's channel
AUTHOR = "Comms photo folder"
COPY_W = 2048                           # long side of the GCS copy: a slide or a web page, not print
IMAGE_TYPES = ("image/jpeg", "image/png", "image/webp")
_FOLDER = "application/vnd.google-apps.folder"
PAGE = 500
LIST_WORKERS = 8
_YEAR = re.compile(r"^(19|20)\d\d$")
_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_FULL_DATE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-]+([A-Za-z]{3,9})[\s,\-]+((?:19|20)\d\d)\b")
_MONTH_YEAR = re.compile(r"\b([A-Za-z]{3,9})[\s,\-]+((?:19|20)\d\d)\b")

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- what the web app reads

# One row per album, in /data/crm.sqlite beside `media` (not a pipeline parquet: those are pushed to
# GCS and pulled back by the next refresh, which would put last night's list over tonight's).
# Rows are upserted and never deleted, so a retag (comms_tags, keyed on post_id) always has its
# album; a folder the comms team deletes keeps its last row.
DDL = ("CREATE TABLE IF NOT EXISTS master_albums (post_id TEXT PRIMARY KEY, folder_id TEXT, "
       "channel TEXT, ts TEXT, author TEXT, text TEXT, photo_file_ids TEXT, n_photos INTEGER, "
       "photo_px TEXT)")
_COLS = ("post_id", "folder_id", "channel", "ts", "author", "text", "photo_file_ids", "n_photos", "photo_px")


def ensure_tables() -> None:
    import webdb
    with webdb._conn() as c:
        c.execute(DDL)


def album_posts() -> list[dict]:
    """The albums as Field-stream posts, in comms_posts' shape. [] before the first run."""
    import webdb
    ensure_tables()
    with webdb._conn() as c:
        rows = c.execute("SELECT post_id, channel, ts, author, text, photo_file_ids, n_photos "
                         "FROM master_albums WHERE n_photos > 0").fetchall()
    return [dict(r, photo_urls="") for r in rows]


# ---------------------------------------------------------------- reading the folder

def _children(drive, drive_id: str, parent: str) -> list[dict]:
    """Everything directly inside one folder (types are filtered by the caller). Raises on a
    failure that survives Drive's retries: a folder silently left out would drop its album."""
    out, token = [], None
    while True:
        page = drive.files().list(
            corpora="drive", driveId=drive_id, includeItemsFromAllDrives=True, supportsAllDrives=True,
            pageSize=PAGE, pageToken=token, q=f"'{parent}' in parents and trashed=false",
            fields="nextPageToken, files(id,name,mimeType,parents,"
                   "imageMediaMetadata(width,height,rotation,time))").execute(num_retries=3)
        out += page.get("files", [])
        token = page.get("nextPageToken")
        if not token:
            return out


def _list_drive(drive_for) -> list[dict]:
    """Every folder and image under ROOT, walked a level at a time with one query per folder,
    LIST_WORKERS folders at once. `drive_for()` returns the calling thread's Drive client
    (httplib2 is not thread-safe; server._drive_svc keeps one per thread).
    Two cheaper-looking ways failed on the real drive (24 Nov 2026): listing the whole shared drive
    reads its 88k items, the raw Comms Dump included (6 minutes); and asking for the children of
    many folders in one query draws Drive 500s on folders of hundreds of photos (13+ minutes)."""
    from concurrent.futures import ThreadPoolExecutor
    drive_id = drive_for().files().get(fileId=ROOT, fields="driveId", supportsAllDrives=True).execute()["driveId"]
    out, level = [], [ROOT]
    with ThreadPoolExecutor(max_workers=LIST_WORKERS) as pool:
        while level:
            got = [f for kids in pool.map(lambda fid: _children(drive_for(), drive_id, fid), level)
                   for f in kids if f.get("mimeType") == _FOLDER or (f.get("mimeType") or "").startswith("image/")]
            out += got
            level = [f["id"] for f in got if f.get("mimeType") == _FOLDER]
    return out


def _date_of(names: list[str]) -> str:
    """The event date from the folder names, nearest folder first: a full date ("7th October
    2026") wins, then a month ("10. October 2026") as its 1st. '' when no folder says."""
    for rx, full in ((_FULL_DATE, True), (_MONTH_YEAR, False)):
        for name in names:
            for m in rx.finditer(name):
                g = m.groups()
                mon = _MONTHS.get((g[1] if full else g[0])[:3].lower())
                if not mon:
                    continue
                try:
                    return date(int(g[-1]), mon, int(g[0]) if full else 1).isoformat()
                except ValueError:
                    continue
    return ""


def _exif_date(t: str) -> str:
    """Drive's imageMediaMetadata.time ("2026:10:07 11:32:05") as a date, else ''."""
    m = re.match(r"((?:19|20)\d\d)[:\-](\d\d)[:\-](\d\d)", t or "")
    return f"{m[1]}-{m[2]}-{m[3]}" if m else ""


def albums(files: list[dict]) -> tuple[list[dict], dict]:
    """Group the listing into albums: one per folder that directly holds photos, anywhere under a
    year folder of ROOT. Each album: folder id, name, path, date, and its photos (id, mime, the
    original's displayed size), newest album first."""
    folders = {f["id"]: f for f in files if f.get("mimeType") == _FOLDER}

    def chain(fid):
        """Folder names from `fid` up to (not including) ROOT, or None if not under ROOT."""
        names, seen = [], set()
        while fid and fid not in seen:
            if fid == ROOT:
                return names
            seen.add(fid)
            f = folders.get(fid)
            if not f:
                return None
            names.append(f.get("name") or "")
            fid = (f.get("parents") or [None])[0]
        return None

    by_folder: dict[str, dict] = {}
    skipped = {"outside_year_folders": 0, "unsupported_type": {}}
    for f in files:
        if f.get("mimeType") == _FOLDER:
            continue
        parent = (f.get("parents") or [None])[0]
        names = chain(parent)
        if names is None:
            continue                                     # elsewhere on the shared drive
        if not names or not _YEAR.match(names[-1]):
            skipped["outside_year_folders"] += 1
            continue
        if f.get("mimeType") not in IMAGE_TYPES:
            t = f.get("mimeType") or "?"                 # HEIC, camera RAW, GIF, ...
            skipped["unsupported_type"][t] = skipped["unsupported_type"].get(t, 0) + 1
            continue
        a = by_folder.get(parent)
        if a is None:
            a = by_folder[parent] = {"folder_id": parent, "name": names[0], "path": list(reversed(names)),
                                     "year": names[-1], "date": _date_of(names), "photos": []}
        md = f.get("imageMediaMetadata") or {}
        w, h = md.get("width"), md.get("height")
        if w and h and (md.get("rotation") or 0) % 2:
            w, h = h, w
        a["photos"].append({"id": f["id"], "name": f.get("name") or "", "px": [w, h] if w and h else None,
                            "when": _exif_date(md.get("time"))})
    for a in by_folder.values():
        a["photos"].sort(key=lambda p: p["name"])
        # No date in any folder name: the earliest camera date in that year, else 1 Jan of the year
        # folder. Never Drive's createdTime: the whole folder was re-uploaded in Feb 2026.
        if not a["date"]:
            a["date"] = min((p["when"] for p in a["photos"] if p["when"][:4] == a["year"]),
                            default=f"{a['year']}-01-01")
    return sorted(by_folder.values(), key=lambda a: a["date"], reverse=True), skipped


# ---------------------------------------------------------------- copying to GCS

def web_copy(raw: bytes) -> bytes:
    """The 2048px JPEG kept in GCS: rotated as displayed, and without the original's EXIF (which
    can carry the phone's GPS position). Decoded at reduced size where the format allows it, so a
    40-megapixel camera file never sits in memory full-size on the 1 GB VM."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(raw))
    im.draft("RGB", (COPY_W, COPY_W))
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((COPY_W, COPY_W))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85, optimize=True)
    return buf.getvalue()


def copy_pending(todo: list[str], drive, limit: int | None = None) -> dict:
    """Copy up to `limit` photos (already ordered newest album first) from Drive to GCS: the
    2048px copy as the photo's original, and its preview. One photo failing is logged with its
    stack and skipped; the next night retries it. Returns the ids copied."""
    copied, errors = [], 0
    for pid in todo[:max(0, int(COPY_LIMIT if limit is None else limit))]:
        try:
            small = web_copy(bytes(drive.files().get_media(fileId=pid, supportsAllDrives=True).execute()))
            if gcs_sync.push_bytes(media_library.original_key(pid), small, "image/jpeg") \
                    and comms_thumbs.push(pid, small):
                copied.append(pid)
        except Exception:  # noqa: BLE001 — logged loudly; the rest still run
            errors += 1
            log.exception("master photos: copying %s to GCS failed", pid)
    return {"copied": copied, "errors": errors}


# ---------------------------------------------------------------- the album posts

def _row(a: dict, ids: list[str], px: dict) -> dict:
    path = " › ".join(a["path"])
    return {"post_id": f"album:{a['folder_id']}", "folder_id": a["folder_id"], "channel": CHANNEL,
            "ts": f"{a['date']}T12:00:00+00:00" if a["date"] else "", "author": AUTHOR,
            "text": f"{a['name']}\n{path}\nFull-size originals: "
                    f"https://drive.google.com/drive/folders/{a['folder_id']}",
            "photo_file_ids": json.dumps(ids), "n_photos": len(ids),
            "photo_px": json.dumps({i: px[i] for i in ids if px.get(i)})}


def write_albums(album_list: list[dict], have: set[str]) -> dict:
    """Upsert every album with at least one copied photo, listing only those. A row is rewritten
    only when it changed, so a night with nothing new writes nothing to the replicated DB."""
    import webdb
    rows = []
    for a in album_list:
        ids = [p["id"] for p in a["photos"] if p["id"] in have]
        if ids:
            rows.append(_row(a, ids, {p["id"]: p["px"] for p in a["photos"]}))
    upd = [c for c in _COLS if c != "post_id"]
    sql = (f"INSERT INTO master_albums ({', '.join(_COLS)}) VALUES ({', '.join('?' * len(_COLS))}) "
           f"ON CONFLICT(post_id) DO UPDATE SET {', '.join(f'{c}=excluded.{c}' for c in upd)} "
           f"WHERE {' OR '.join(f'master_albums.{c} IS NOT excluded.{c}' for c in upd)}")
    ensure_tables()
    with webdb._conn() as c:
        before = c.total_changes
        c.executemany(sql, [tuple(r[k] for k in _COLS) for r in rows])
        return {"albums": len(rows), "written": c.total_changes - before}


def fix_media_sizes() -> int:
    """Set `media.width`/`height` of master-folder photos to the ORIGINAL's size, not the 2048px
    copy that Gemini was shown (describe() records what it decoded). Writes only rows that differ."""
    import webdb
    ensure_tables()
    media_library.ensure_tables()
    want = {}
    with webdb._conn() as c:
        for (px,) in c.execute("SELECT photo_px FROM master_albums"):
            want.update({k: v for k, v in json.loads(px or "{}").items() if v})
        before = c.total_changes
        c.executemany("UPDATE media SET width=?, height=? WHERE photo_id=? "
                      "AND (width IS NOT ? OR height IS NOT ?)",
                      [(w, h, pid, w, h) for pid, (w, h) in want.items()])
        return c.total_changes - before


def sync(drive=None) -> dict:
    """The nightly run: list the folder, copy the next batch, rewrite the albums, then correct the
    sizes of photos already in the library. `drive` (tests) is used from every thread; by default
    each thread gets its own client."""
    if drive is None:
        import server
        drive_for = server._drive_svc
    else:
        drive_for = lambda: drive   # noqa: E731
    album_list, skipped = albums(_list_drive(drive_for))
    have = {k[len(media_library.PREFIX):] for k in gcs_sync.list_keys(media_library.PREFIX)}
    todo = [p["id"] for a in album_list for p in a["photos"] if p["id"] not in have]
    if gcs_sync.writable():
        got = copy_pending(todo, drive_for())
        have |= set(got["copied"])
        copy = {"copied": len(got["copied"]), "errors": got["errors"], "remaining": len(todo) - len(got["copied"])}
    else:
        copy = {"skipped": "GCS not writable here", "remaining": len(todo)}
    out = {"albums": len(album_list), "photos": sum(len(a["photos"]) for a in album_list),
           "not_read": skipped, "copy": copy, "in_stream": write_albums(album_list, have),
           "sizes_fixed": fix_media_sizes()}
    print(f"master photos: {out}", file=sys.stderr)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("→", sync())
