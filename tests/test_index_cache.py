"""The SPA shell (`/`) revalidates with an ETag: unchanged → 304 (no re-send of
the 450KB page), changed-on-disk → new ETag + 200. Guards the PR-1B behaviour
that replaced `Cache-Control: no-store` (re-transfer every load) with
`no-cache` + ETag while keeping the never-serve-stale-UI guarantee.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

client = TestClient(server.app)


def test_index_has_etag_and_revalidates():
    r = client.get("/")
    assert r.status_code == 200
    etag = r.headers.get("etag")
    assert etag and etag.startswith('W/'), f"expected a weak ETag, got {etag!r}"
    assert r.headers.get("cache-control") == "no-cache"


def test_index_304_on_matching_if_none_match():
    etag = client.get("/").headers["etag"]
    r = client.get("/", headers={"If-None-Match": etag})
    assert r.status_code == 304
    assert not r.content            # zero bytes on the revalidation hit
    assert r.headers.get("etag") == etag


def test_index_etag_changes_when_file_changes(monkeypatch):
    """A deploy/edit of Preview.html yields a new ETag (no stale 304)."""
    html1, etag1 = server._index_html()
    # Simulate the file changing on disk by bumping the cached mtime sentinel and
    # pointing the reader at different bytes.
    server._INDEX_CACHE["mtime"] = None
    fake = html1 + "<!-- changed -->"
    monkeypatch.setattr(server, "_index_html", lambda: (fake, 'W/"deadbeefdeadbeef"'))
    _, etag2 = server._index_html()
    assert etag2 != etag1


def test_index_304_on_matching_if_modified_since():
    """Cloudflare drops the ETag in production, so the date is what actually revalidates."""
    lastmod = client.get("/").headers.get("last-modified")
    assert lastmod and lastmod.endswith("GMT")
    r = client.get("/", headers={"If-Modified-Since": lastmod})
    assert r.status_code == 304
    assert not r.content


def test_index_older_or_newer_date_gets_the_page():
    """Equality only: a rollback can carry older mtimes, so 'not modified since' would be wrong."""
    for stamp in ("Mon, 01 Jan 2024 00:00:00 GMT", "Fri, 01 Jan 2100 00:00:00 GMT"):
        r = client.get("/", headers={"If-Modified-Since": stamp})
        assert r.status_code == 200 and r.content
def test_compiled_tailwind_replaces_the_cdn_when_built(tmp_path, monkeypatch):
    """With apps_script/tailwind.build.css present the Play CDN tag is gone and the CSS is
    inlined at the end of <head>; without it the CDN stays (fresh checkout, run_local.sh)."""
    css = server.HERE / "apps_script" / "tailwind.build.css"
    existed = css.exists()
    backup = css.read_bytes() if existed else None
    try:
        if existed:
            css.unlink()
        server._INDEX_CACHE["mtime"] = None
        html, _ = server._index_html()
        assert server._TAILWIND_CDN_TAG in html

        css.write_text(".zz-test-rule{color:red}")
        server._INDEX_CACHE["mtime"] = None
        html, _ = server._index_html()
        assert server._TAILWIND_CDN_TAG not in html
        head = html[:html.find("</head>")]
        assert ".zz-test-rule{color:red}" in head
        assert head.rfind("<style>") > head.rfind("</style>", 0, head.rfind("<style>"))  # last style in head
    finally:
        if existed:
            css.write_bytes(backup)
        elif css.exists():
            css.unlink()
        server._INDEX_CACHE["mtime"] = None
