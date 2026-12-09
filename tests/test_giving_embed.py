"""embed.js: our giving form inside the donate pages on avantifellowsusa.org / avantifellows.org."""
import json
import os
import re
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import server  # noqa: E402
import giving_embed  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

c = TestClient(server.app)


def test_script_and_fragments_are_public():
    r = c.get("/give/embed.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")
    assert "attachShadow" in r.text and "initEmbeddedCheckout" in r.text and "Razorpay" in r.text
    for ent, sym in (("usa", "$"), ("india", "₹")):
        f = c.get(f"/give/embed/{ent}")
        assert f.status_code == 200 and f.headers["access-control-allow-origin"] == "*"
        assert 'id="give"' in f.text and "<style>" in f.text
        assert "<script>" not in f.text                      # the page script is never shipped
        cfg = json.loads(re.search(r'id="cfg">(.*?)</script>', f.text).group(1))
        assert cfg["entity"] == ent and cfg["symbol"] == sym
    assert c.get("/give/embed/other").status_code == 404


def test_cors_only_for_the_donate_sites():
    pre = c.options("/give/checkout/session", headers={
        "Origin": "https://avantifellowsusa.org", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type"})
    assert pre.status_code == 204
    assert pre.headers["access-control-allow-origin"] == "https://avantifellowsusa.org"
    r = c.post("/give/india/checkout/session", json={"frequency": "once", "amount": "50"},
               headers={"Origin": "https://www.avantifellows.org"})
    assert r.status_code == 400 and r.headers["access-control-allow-origin"] == "https://www.avantifellows.org"
    r = c.post("/give/checkout/session", json={"frequency": "once", "amount": "1"},
               headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    assert "https://avantifellowsusa.org" in giving_embed.ORIGINS


def test_one_time_only_form_still_starts():
    """AF India offers one-time gifts only while RECURRING is off: its fragment carries a single
    hidden frequency input, not a checked radio. embed.js read `input[name=frequency]:checked`,
    got null, threw inside start(), and the catch showed "couldn't load" on avantifellows.org/donate
    (10 Dec 2026). It reads form.elements.frequency, which covers both shapes."""
    import giving_india
    f = c.get("/give/embed/india").text
    if not giving_india.RECURRING:
        assert '<input type="hidden" name="frequency" value="once">' in f
    js = c.get("/give/embed.js").text
    assert "frequency]:checked" not in js and "form.elements.frequency.value" in js
    assert 'console.error("Avanti giving form failed to load"' in js   # never fail silently
