"""Give forms, Dec 2026: an error names the input it is about, so the form can show it beside
that input (on phones the old message sat off-screen above the form and Give looked dead), and
supporters' messages are quoted with real curly quotes (a Python escape had turned them into
"C" and "D")."""
import re

import giving_india as gi
from test_fundraisers import DONOR, _live, client, db  # noqa: F401  (fixtures)

CIT = {**DONOR, "citizen": "yes", "amount": "1000"}


def test_check_names_the_field_and_validate_keeps_the_one_line_message():
    assert gi.check(CIT)[1:] == ("", "")
    for field, bad, why in (("name", "", True), ("email", "nope", False), ("pan", "123", True),
                            ("address", "Pune", True)):
        d, error, f = gi.check({**CIT, field: bad})
        assert f == field and "Why we ask" not in error
        assert gi.validate({**CIT, field: bad})[1] == error + (gi.WHY_WE_ASK if why else "")
        assert bool(gi.error_json(error, f)["why"]) is why
    assert gi.check({**CIT, "citizen": ""})[2] == "citizen"


def test_fundraiser_checkout_error_names_the_field(client):
    f = _live()
    url = f"/give/f/{f['fundraiser_id']}/checkout"
    j = client.post(url, json={**CIT, "pan": ""}).json()
    assert j["field"] == "pan" and j["error"].startswith("Please enter your PAN") and "80G" in j["why"]
    j = client.post(url, json={**CIT, "email": "x"}).json()
    assert j["field"] == "email" and j["why"] == ""
    j = client.post(url, json={**CIT, "amount": "5"}).json()
    assert j["field"] == "amount" and "between" in j["error"]


def test_india_page_session_error_names_the_field(client):
    j = client.post("/give/india/checkout/session", json={**CIT, "name": "", "frequency": "once"}).json()
    assert j["field"] == "name" and j["error"] == "Please enter your full name." and j["why"]


def test_form_shows_errors_beside_the_field_and_scrolls_without_scrollintoview(client):
    f = _live()
    for page in (client.get(f"/give/f/{f['fundraiser_id']}").text, client.get("/give/home/india").text,
                 client.get("/give/india").text):
        assert "scrollIntoView(" not in page and "window.scrollTo" in page
        assert "fail(j.error,j.field,j.why)" in page or "fail(opts.error, opts.field, opts.why)" in page


def test_supporter_messages_have_real_quote_marks(client):
    page = client.get(f"/give/f/{_live()['fundraiser_id']}").text
    assert 'quotes:"“" "”"' in page
    assert not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", page)   # no stray control bytes


def test_an_error_also_shows_under_the_give_button(client):
    f = _live()
    for page in (client.get(f"/give/f/{f['fundraiser_id']}").text, client.get("/give/india").text):
        assert "Show me ↑" in page and "go.after(note)" in page.replace(" ", "")
