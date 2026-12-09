"""Set a contact's photo: from the contact page, or from Claude through the connector.

WHY. Contact photos arrived in Oct 2026 with the stored LinkedIn profiles (contact_profile.py), for
the event guest book. The only way in was a laptop command with bucket-write gcloud creds
(`python contact_profile.py push C-x --photo p.jpg`) followed by `ingestContactProfile`, an
admin-only "AI and heavy jobs" RPC because it also re-reads the LinkedIn PDF and refills education
and roles. 8 Dec 2026: "is it easy to find a contact and add a photo? ... we should also
make sure that is cleanly scoped."

WHAT IT WRITES, and nothing else:
  - the object gs://<bucket>/contact-assets/<contact_id>/photo.jpg (the same key contact_profile
    serves through /contact-asset/<cid>/photo.jpg to signed-in users), and
  - contacts.photo, set to that URL with a fresh ?v= so the browser does not show the old one,
  - one changelog row (field "photo", old -> new URL).
No other column is touched. It does NOT go through saveRecord, which is full-record on edit and
would blank every field the caller did not send. The LinkedIn PDF, education, roles, summary and
talking point stay exactly as they were.

THE IMAGE. JPEG, PNG or WebP only, checked by decoding it (a declared mime is checked too, never
trusted alone), at most 8 MB. Stored re-encoded as a JPEG at most 1000px on its long side, EXIF
(GPS included) dropped, transparency flattened onto white.

WHO. setContactPhoto is an editor RPC on the website (not in server._READ_OK). Through the connector
both methods sit in the "Contact photos" group of agent_permissions (editors and admins by default),
so they are not stuck behind the admin-only "AI and heavy jobs" group with ingestContactProfile.

STAGING writes nothing to the bucket (gcs_sync is read-only there), so an upload on staging is
refused with a clear message rather than linking a photo that does not exist.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import ipaddress
import re
import socket
from urllib.parse import urlparse

import webdb
from apierrors import UserError

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000          # decompression-bomb guard, checked before the pixels are decoded
LONG_SIDE = 1000
MIMES = {"image/jpeg": "JPEG", "image/jpg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
FORMATS = {"JPEG", "PNG", "WEBP"}
_CID = re.compile(r"^[A-Za-z0-9_-]{3,60}$")   # as contact_profile._CID: ids are C-… and CO…
_DATA_URL = re.compile(r"^data:([\w./+-]+);base64,(.*)$", re.S)


def _key(cid: str) -> str:
    return f"contact-assets/{cid}/photo.jpg"


# ------------------------------------------------------------------ the image
def _decode(image_b64: str, mime: str = "") -> bytes:
    """Raw bytes from a data: URL or bare base64. A declared mime (in the data: URL or the mime
    argument) must be one of MIMES; the decoded image is checked again in _jpeg."""
    s = str(image_b64 or "").strip()
    m = _DATA_URL.match(s)
    if m:
        mime, s = mime or m.group(1), m.group(2)
    mime = str(mime or "").strip().lower()
    if mime and mime not in MIMES:
        raise UserError(f"A photo must be a JPEG, PNG or WebP (got {mime})")
    if not s:
        raise UserError("No image was sent")
    if len(s) > (MAX_BYTES * 4) // 3 + 8:
        raise UserError("That photo is too large (8 MB at most)")
    try:
        raw = base64.b64decode(re.sub(r"\s+", "", s), validate=True)
    except (binascii.Error, ValueError):
        raise UserError("That image couldn't be read (not valid base64)")
    if len(raw) > MAX_BYTES:
        raise UserError("That photo is too large (8 MB at most)")
    return raw


def _jpeg(raw: bytes) -> tuple[bytes, dict]:
    """(jpeg bytes, {"width", "height", "bytes"}) for a JPEG / PNG / WebP; anything else refused."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        im = Image.open(io.BytesIO(raw))
        fmt = (im.format or "").upper()
        if fmt not in FORMATS:
            raise UserError(f"A photo must be a JPEG, PNG or WebP (this one is {fmt or 'not an image'})")
        if im.size[0] * im.size[1] > MAX_PIXELS:
            raise UserError("That photo is too large (40 megapixels at most)")
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        else:
            im = im.convert("RGB")
        im.thumbnail((LONG_SIDE, LONG_SIDE))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise UserError("That image couldn't be read; try a JPEG or PNG")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85, optimize=True)   # a fresh JPEG carries no EXIF
    out = buf.getvalue()
    return out, {"width": im.size[0], "height": im.size[1], "bytes": len(out)}


def _fetch(url: str) -> bytes:
    """An image from a public https URL (a LinkedIn photo link, say), for the connector, whose chat
    may have a link but no file. Public addresses only, so the VM's metadata server and anything on
    its private network stay out of reach; no redirects, so a public host cannot bounce the request
    inward; at most MAX_BYTES read."""
    import requests
    u = urlparse(str(url or "").strip())
    if u.scheme != "https" or not u.hostname:
        raise UserError("image_url must be an https:// link")
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)}
    except OSError:
        raise UserError(f"couldn't find {u.hostname}")
    if not addrs or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs):
        raise UserError("image_url must point at a public website")
    try:
        r = requests.get(u.geturl(), timeout=15, allow_redirects=False, stream=True,
                         headers={"User-Agent": "avanti-crm contact photo"})
    except requests.RequestException as e:
        raise UserError(f"couldn't fetch the image: {type(e).__name__}")
    with r:
        if r.status_code != 200:
            raise UserError(f"couldn't fetch the image (HTTP {r.status_code}"
                            + (", a redirect: send the final link" if 300 <= r.status_code < 400 else "") + ")")
        data = b""
        for chunk in r.iter_content(64 * 1024):
            data += chunk
            if len(data) > MAX_BYTES:
                raise UserError("That photo is too large (8 MB at most)")
    return data


# ------------------------------------------------------------------ the contact
def _live(cid: str) -> dict:
    cid = str(cid or "").strip()
    if not _CID.match(cid):
        raise UserError(f"{cid!r} is not a contact id")
    with webdb._conn() as c:
        row = c.execute("SELECT * FROM contacts WHERE contact_id = ?", (cid,)).fetchone()
    if row is None or str(dict(row).get("archived") or "").strip():
        raise UserError(f"no live contact {cid}")
    return dict(row)


def find_contact(who: str) -> dict:
    """The one live contact a chat means: a contact id, an email (primary or other), or an exact
    full name (case and spacing ignored). Refuses when nothing or more than one matches, listing
    the candidates so the chat can ask which."""
    s = " ".join(str(who or "").split())
    if not s:
        raise UserError("say which contact: a contact id, an email or their full name")
    if _CID.match(s):
        with webdb._conn() as c:
            if c.execute("SELECT 1 FROM contacts WHERE contact_id = ?", (s,)).fetchone():
                return _live(s)
    with webdb._conn() as c:
        live = [dict(r) for r in c.execute(
            "SELECT contact_id, full_name, account, primary_email, other_emails, photo FROM contacts "
            "WHERE IFNULL(archived,'') = ''")]
    if "@" in s:
        e = s.lower()
        hits = [r for r in live if e == str(r.get("primary_email") or "").strip().lower()
                or e in [x.strip().lower() for x in re.split(r"[,;\s]+", str(r.get("other_emails") or "")) if x]]
    else:
        n = s.lower()
        hits = [r for r in live if " ".join(str(r.get("full_name") or "").split()).lower() == n]
    if not hits:
        raise UserError(f"no live contact matches {s!r} (try their email or contact id)")
    if len(hits) > 1:
        opts = "; ".join(f"{r['contact_id']} {r.get('full_name') or ''} ({r.get('account') or 'no account'}, "
                         f"{r.get('primary_email') or 'no email'})" for r in hits[:6])
        raise UserError(f"{len(hits)} contacts match {s!r}: {opts}. Call again with the contact id.")
    return _live(hits[0]["contact_id"])


def _store(user: str, row: dict, jpeg: bytes) -> dict:
    """Upload, then point contacts.photo at it. Only that one column and one changelog row."""
    import gcs_sync
    cid = row["contact_id"]
    if not gcs_sync.writable():
        raise UserError("Photos can't be saved here: the photo store is read-only on staging "
                        "(and unset on a laptop). Use the live CRM.")
    if not gcs_sync.push_bytes(_key(cid), jpeg, "image/jpeg"):   # raises on a real upload error
        raise UserError("The photo store refused the upload")
    stamp = webdb.now_iso().replace(":", "").replace("-", "").replace(" ", "T")[:15]
    url = f"/contact-asset/{cid}/photo.jpg?v={stamp}{hashlib.sha256(jpeg).hexdigest()[:6]}"
    old = row.get("photo") or ""
    webdb.update_fields("contacts", "contact_id", cid, {"photo": url})
    webdb.log_change("contacts", cid, "edit", user, [{"field": "photo", "old": old, "new": url}])
    return {"ok": True, "contact_id": cid, "record": row.get("full_name") or "", "photo": url}


# ------------------------------------------------------------------ RPCs
def setContactPhoto(user, contact_id, image_b64, mime=""):
    """Set or replace a contact's photo (the contact page's upload). image_b64: a data: URL or bare
    base64 of a JPEG, PNG or WebP, at most 8 MB. Writes only the stored photo and contacts.photo;
    every other field of the contact is left as it is. Returns {"contact_id", "photo"}."""
    row = _live(contact_id)
    jpeg, _ = _jpeg(_decode(image_b64, mime))
    return _store(user, row, jpeg)


def agentSetContactPhoto(user, contact, image_b64="", mime="", image_url="", confirm=False, if_unchanged=""):
    """Set or replace ONE contact's photo from a chat. contact: a contact id (C-…), an email or the
    exact full name; more than one match is refused with the candidates listed. The image is either
    image_b64 (base64 or a data: URL, with mime image/jpeg, image/png or image/webp) or image_url (a
    public https link straight to the image, e.g. a LinkedIn photo). Only the photo changes, nothing
    else on the contact. Preview first (confirm=false: shows whose photo it will be and whether one
    is replaced), then call again with confirm=true and the returned if_unchanged."""
    import agent_rpc
    confirm = confirm is True or str(confirm).strip().lower() in ("1", "true", "yes")
    row = find_contact(contact)
    if bool(str(image_b64 or "").strip()) == bool(str(image_url or "").strip()):
        raise UserError("send exactly one of image_b64 or image_url")
    raw = _decode(image_b64, mime) if str(image_b64 or "").strip() else _fetch(image_url)
    jpeg, size = _jpeg(raw)
    preview = {"record": row.get("full_name") or "", "contact_id": row["contact_id"],
               "account": row.get("account") or "", "email": row.get("primary_email") or "",
               "replaces_photo": bool(row.get("photo")), "image": size}
    gate = agent_rpc._confirmable({"cid": row["contact_id"], "photo": row.get("photo") or "",
                                   "img": hashlib.sha256(jpeg).hexdigest()}, confirm, if_unchanged, preview)
    if gate:
        return gate
    return _store(user, row, jpeg)
