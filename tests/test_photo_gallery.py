"""/photos?ids= — the page the connector links to, because in claude.ai a person cannot see the
images a tool returns (Nov 2026). Pins: only library photos, in the order asked; login required;
everything a row holds is escaped; minors' photos carry the consent warning and are not cached."""
import pytest

import media_library
import photo_gallery
import server
import webdb


class _Req:
    def __init__(self, user="tester@example.org"):
        self.session = {"user": user} if user else {}


@pytest.fixture
def media():
    media_library.ensure_tables()
    with webdb._conn() as c:
        c.execute("DELETE FROM media")
        c.executemany(
            "INSERT INTO media(photo_id, ts, channel, centres, caption, minors_identifiable, field_update) "
            "VALUES (?,?,?,?,?,?,'1')",
            [("1PhotoAaaaaaaa", "2026-09-07T10:00:00", "#chalo-school-chalein", '["JNV Solan"]',
              "An older man with grey hair talks to a class", ""),
             ("dc-1300000000001", "2026-10-15T10:00:00", "#field-photos", '["JNV Barwani - CoE"]',
              "A teacher <b>talks</b> with girls outdoors", "1")])
    yield
    with webdb._conn() as c:
        c.execute("DELETE FROM media")


def test_parse_ids_keeps_order_drops_junk_and_repeats():
    got = photo_gallery.parse_ids("1PhotoAaaaaaaa, dc-1300000000001 ../etc/passwd,1PhotoAaaaaaaa,x")
    assert got == ["1PhotoAaaaaaaa", "dc-1300000000001"]
    assert len(photo_gallery.parse_ids(",".join(f"1PhotoId{i:06d}" for i in range(100)))) == photo_gallery.MAX_PHOTOS


def test_page_shows_library_photos_in_order_and_skips_others(media):
    resp = photo_gallery.router.routes[0].endpoint(
        _Req(), ids="dc-1300000000001,1NotInLibrary00,1PhotoAaaaaaaa", title="Visits")
    page = resp.body.decode()
    assert resp.status_code == 200 and resp.headers["cache-control"] == "private, no-store"
    assert page.index("dc-1300000000001") < page.index("1PhotoAaaaaaaa")
    assert 'src="/comms-img/1PhotoAaaaaaaa?w=400"' in page and 'href="/comms-img/1PhotoAaaaaaaa?w=0"' in page
    assert "1NotInLibrary00" not in page and "1 id(s) are not in the photo library" in page
    assert "JNV Solan · 2026-09-07" in page
    assert "&lt;b&gt;talks&lt;/b&gt;" in page and "<b>talks</b>" not in page      # escaped
    assert page.count("A student is recognisable") == 1                            # only the minor's photo


def test_page_needs_a_signed_in_user(media, monkeypatch):
    monkeypatch.setattr(server, "_user", lambda req: "")
    resp = photo_gallery.router.routes[0].endpoint(_Req(user=None), ids="1PhotoAaaaaaaa")
    assert resp.status_code == 403
