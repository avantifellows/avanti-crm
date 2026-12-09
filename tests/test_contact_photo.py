"""contact_photo: set one contact's photo from the contact page or through the connector, touching
only the stored photo and contacts.photo (never the rest of the record)."""
import base64
import io

import pytest
from PIL import Image

import contact_photo as cph

from tests.conftest import USER  # noqa: E402
# Every field the contact page or the LinkedIn ingest fills: none of them may move on a photo write.
KEEP = {"full_name": "Leela Nair", "account": "Example Foundation", "primary_email": "s@example.org",
        "job_title": "Trustee", "organisation": "Example", "linkedin": "https://www.linkedin.com/in/leela",
        "education": "IIT Bombay (BTech)", "work_history": "Trustee, Example (2020-)", "profile_pdf":
        "/contact-asset/C-1/linkedin.pdf?v=1", "profile_summary": "Leela runs Example.", "talking_point": "Ask about Pune",
        "notes": "Met in NYC", "next_steps": "Send report", "priority": "High", "goes_by": "Steve"}


def _img(fmt="JPEG", size=(2400, 1600), mode="RGB", exif=False) -> bytes:
    im = Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30))
    buf = io.BytesIO()
    kw = {}
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "SecretCam"   # Make
        kw["exif"] = ex.tobytes()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def _b64(data: bytes, mime="image/jpeg", data_url=True) -> str:
    s = base64.b64encode(data).decode()
    return f"data:{mime};base64,{s}" if data_url else s


@pytest.fixture
def bucket(monkeypatch):
    import gcs_sync
    store = {}
    monkeypatch.setattr(gcs_sync, "writable", lambda: True)
    monkeypatch.setattr(gcs_sync, "push_bytes", lambda key, data, ct="": store.__setitem__(key, (data, ct)) or True)
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda key: (store.get(key) or (None,))[0])
    return store


@pytest.fixture
def full(crm_full):
    import webdb
    sets = ",".join(f'"{k}"=?' for k in KEEP)
    with webdb._conn() as c:
        c.execute(f"UPDATE contacts SET {sets} WHERE contact_id='C-1'", list(KEEP.values()))
    return crm_full


def _row(cid="C-1"):
    import webdb
    with webdb._conn() as c:
        return dict(c.execute("SELECT * FROM contacts WHERE contact_id=?", (cid,)).fetchone())


def _photo_log():
    import webdb
    with webdb._conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT field, old, new FROM changelog WHERE table_name='contacts' AND row_id='C-1' ORDER BY rowid")]


# ------------------------------------------------------------------ the website RPC
def test_photo_write_touches_only_the_photo(full, bucket):
    """The point of the module: a photo-only call cannot blank any other field (saveRecord on EDIT
    is full-record and would)."""
    before = _row()
    r = cph.setContactPhoto(USER, "C-1", _b64(_img()), "image/jpeg")
    after = _row()
    assert r["photo"].startswith("/contact-asset/C-1/photo.jpg?v=") and after["photo"] == r["photo"]
    changed = {k for k in after if after[k] != before[k]}
    assert changed == {"photo"}, changed
    assert all(after[k] == v for k, v in KEEP.items())
    assert _photo_log() == [{"field": "photo", "old": "", "new": r["photo"]}]
    data, ct = bucket["contact-assets/C-1/photo.jpg"]
    assert ct == "image/jpeg" and list(bucket) == ["contact-assets/C-1/photo.jpg"]   # never the PDF


def test_stored_as_a_small_jpeg_without_exif(full, bucket):
    cph.setContactPhoto(USER, "C-1", _b64(_img(exif=True), data_url=False), "image/jpeg")
    im = Image.open(io.BytesIO(bucket["contact-assets/C-1/photo.jpg"][0]))
    assert im.format == "JPEG" and max(im.size) == cph.LONG_SIDE and im.size == (1000, 667)
    assert 0x010F not in im.getexif()


@pytest.mark.parametrize("fmt,mime,mode", [("PNG", "image/png", "RGBA"), ("WEBP", "image/webp", "RGB")])
def test_png_and_webp_become_jpeg(full, bucket, fmt, mime, mode):
    cph.setContactPhoto(USER, "C-1", _b64(_img(fmt, (300, 300), mode), mime))
    assert Image.open(io.BytesIO(bucket["contact-assets/C-1/photo.jpg"][0])).format == "JPEG"


def test_replacing_gets_a_new_url(full, bucket):
    a = cph.setContactPhoto(USER, "C-1", _b64(_img(size=(100, 100))))["photo"]
    b = cph.setContactPhoto(USER, "C-1", _b64(_img(size=(120, 100))))["photo"]
    assert a != b and _row()["photo"] == b and _photo_log()[-1] == {"field": "photo", "old": a, "new": b}


@pytest.mark.parametrize("payload,mime,msg", [
    (lambda: _b64(_img("GIF", (50, 50), "P"), "image/gif"), "", "JPEG, PNG or WebP"),   # declared gif
    (lambda: _b64(_img("GIF", (50, 50), "P"), data_url=False), "image/jpeg", "this one is GIF"),   # lies about it
    (lambda: _b64(b"%PDF-1.4 not an image", data_url=False), "image/png", "couldn't be read"),
    (lambda: "!!!not base64!!!", "image/jpeg", "not valid base64"),
    (lambda: "", "image/jpeg", "No image"),
    (lambda: _b64(b"\xff" * (cph.MAX_BYTES + 10), data_url=False), "image/jpeg", "too large"),
])
def test_refuses_what_is_not_a_small_photo(full, bucket, payload, mime, msg):
    from apierrors import UserError
    with pytest.raises(UserError, match=msg):
        cph.setContactPhoto(USER, "C-1", payload(), mime)
    assert not bucket and _row()["photo"] in ("", None)


def test_refuses_archived_unknown_and_odd_ids(full, bucket):
    import webdb
    from apierrors import UserError
    for cid in ("C-404", "../etc", ""):
        with pytest.raises(UserError):
            cph.setContactPhoto(USER, cid, _b64(_img(size=(50, 50))))
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET archived='1' WHERE contact_id='C-1'")
    with pytest.raises(UserError, match="no live contact"):
        cph.setContactPhoto(USER, "C-1", _b64(_img(size=(50, 50))))


def test_staging_refuses_instead_of_linking_a_missing_photo(full, monkeypatch):
    from apierrors import UserError
    monkeypatch.setenv("AVANTI_ENV", "staging")
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "some-bucket")
    with pytest.raises(UserError, match="read-only on staging"):
        cph.setContactPhoto(USER, "C-1", _b64(_img(size=(50, 50))))
    assert (_row()["photo"] or "") == ""


def test_editor_only_on_the_website_and_in_its_own_connector_group():
    import agent_permissions as ap
    import server
    for m in ("setContactPhoto", "agentSetContactPhoto"):
        assert m in server.RPC and m not in server._READ_OK
        assert ap.GROUP_OF[m] == "contact_photos"
    assert ap.GROUPS["contact_photos"][2] == frozenset({"editor", "admin"})
    assert ap.GROUP_OF["ingestContactProfile"] == "ai_jobs"   # the PDF re-read stays admin-only


def test_through_the_website_rpc(full, bucket):
    from fastapi.testclient import TestClient
    import server
    r = TestClient(server.app).post("/api/rpc", json={"method": "setContactPhoto",
                                                      "args": ["C-1", _b64(_img(size=(80, 80))), "image/jpeg"]})
    if r.status_code == 401:   # this environment has no test login; the RPC body is covered above
        pytest.skip("no signed-in user in this test client")
    assert r.status_code == 200, r.text
    assert _row()["photo"] == r.json()["result"]["photo"]


# ------------------------------------------------------------------ the connector
def test_find_contact_by_id_email_or_exact_name(full):
    import webdb
    from apierrors import UserError
    assert cph.find_contact("C-1")["contact_id"] == "C-1"
    assert cph.find_contact("S@Example.org")["contact_id"] == "C-1"
    assert cph.find_contact("  leela   nair ")["contact_id"] == "C-1"
    with pytest.raises(UserError, match="no live contact"):
        cph.find_contact("Leela")
    webdb.insert("contacts", {"contact_id": "C-2", "full_name": "Leela Nair", "account": "Other",
                              "primary_email": "", "other_emails": "s2@x.test, s@example.org"})
    with pytest.raises(UserError, match="2 contacts match") as e:
        cph.find_contact("Leela Nair")
    assert "C-1" in str(e.value) and "C-2" in str(e.value)
    with pytest.raises(UserError, match="2 contacts match"):
        cph.find_contact("s@example.org")   # primary on one, other_emails on the other


def test_agent_previews_then_confirms_and_touches_only_the_photo(full, bucket):
    before = _row()
    img = _b64(_img(size=(400, 300)), data_url=False)
    p = cph.agentSetContactPhoto(USER, "s@example.org", img, "image/jpeg")
    assert p["preview"] is True and p["contact_id"] == "C-1" and p["replaces_photo"] is False
    assert p["image"]["width"] == 400 and not bucket and _row() == before   # a preview writes nothing
    assert cph.agentSetContactPhoto(USER, "s@example.org", img, "image/jpeg", "", "false", p["if_unchanged"])["preview"]
    r = cph.agentSetContactPhoto(USER, "s@example.org", img, "image/jpeg", "", True, p["if_unchanged"])
    after = _row()
    assert r["ok"] and {k for k in after if after[k] != before[k]} == {"photo"}


def test_agent_confirm_cannot_swap_the_image(full, bucket):
    from apierrors import UserError
    p = cph.agentSetContactPhoto(USER, "C-1", _b64(_img(size=(400, 300))))
    with pytest.raises(UserError, match="preview again"):
        cph.agentSetContactPhoto(USER, "C-1", _b64(_img(size=(300, 400))), "", "", True, p["if_unchanged"])
    assert not bucket


def test_agent_needs_exactly_one_image_source(full, bucket):
    from apierrors import UserError
    for args in (("", ""), (_b64(_img(size=(50, 50))), "https://example.com/a.jpg")):
        with pytest.raises(UserError, match="exactly one"):
            cph.agentSetContactPhoto(USER, "C-1", args[0], "", args[1])


@pytest.mark.parametrize("url,msg", [
    ("http://example.com/a.jpg", "https"),
    ("https://169.254.169.254/computeMetadata/v1/", "public website"),
    ("https://127.0.0.1/a.jpg", "public website"),
    ("https://10.0.0.5/a.jpg", "public website"),
])
def test_image_url_is_public_https_only(url, msg):
    from apierrors import UserError
    with pytest.raises(UserError, match=msg):
        cph._fetch(url)


def test_image_url_fetch_reads_a_public_image(full, bucket, monkeypatch):
    import socket

    import requests
    jpg = _img(size=(200, 200))

    class Resp:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def iter_content(self, n): yield jpg

    seen = {}
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(10, 1, 6, "", ("2001:4860:4860::8888", 443, 0, 0))])
    monkeypatch.setattr(requests, "get", lambda url, **kw: seen.update(kw) or Resp())
    p = cph.agentSetContactPhoto(USER, "C-1", image_url="https://media.licdn.com/x/photo.jpg")
    assert p["preview"] and seen["allow_redirects"] is False
    cph.agentSetContactPhoto(USER, "C-1", image_url="https://media.licdn.com/x/photo.jpg",
                             confirm=True, if_unchanged=p["if_unchanged"])
    assert _row()["photo"].startswith("/contact-asset/C-1/photo.jpg?v=")


def test_connector_lets_editors_and_admins_call_it_and_no_one_else(full):
    import agent_permissions as ap
    import agent_rpc
    import server
    for tier, ok in (("editor", True), ("admin", True), ("finance", False), ("", False)):
        assert agent_rpc.method_ok(server, "agentSetContactPhoto", {"tier": tier}) is ok, tier
    assert "agentSetContactPhoto" not in agent_rpc.FIELDS["Contacts"] and "photo" not in agent_rpc.FIELDS["Contacts"]
    assert "photo" not in [m for m in ap.NEVER]
