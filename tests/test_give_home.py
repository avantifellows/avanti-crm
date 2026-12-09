"""The general donate pages and the Google sign-in to start a fundraiser (give_home.py).
Razorpay, Stripe and Google are faked."""
import pytest

import fundraisers as fr
import give_home
import giving
import giving_india as gi
from test_fundraisers import DONOR, client, db, _approvers, signed_in  # noqa: F401  (fixtures)


def test_home_page_has_the_form_the_story_and_a_start_button(client):
    page = client.get("/give/home/india").text
    assert "Give to Avanti Fellows" in page and 'id="give-form"' in page
    assert 'href="/give/start"' in page and "Start a fundraiser" in page
    assert '"/give/home/india"' in page                     # the form posts to this page, not a fundraiser
    assert "What your gift supports" in page                # the Avanti story
    assert 'class="tot"' not in page                        # no totals or match
    us = client.get("/give/home/usa").text
    assert "Give to Avanti Fellows USA" in us and 'name="citizen"' not in us
    assert client.get("/give/home/elsewhere", follow_redirects=False).status_code in (302, 307)


def test_home_checkout_is_a_plain_gift_tied_to_no_fundraiser(client, monkeypatch):
    calls = []
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_x", "secret"))
    monkeypatch.setattr(gi, "_rzp", lambda m, p, b=None: calls.append(b) or {"id": "order_1"})
    r = client.post("/give/home/india/checkout", json={**DONOR, "citizen": "yes", "amount": "2500"})
    assert r.status_code == 200, r.text
    assert not calls[0]["notes"].get("fundraiser")
    assert r.json()["description"] == "Gift via the Avanti Fellows giving page"
    assert client.post("/give/home/india/checkout", json={**DONOR, "citizen": "no", "amount": "2500"}).status_code == 400
    assert fr.link_from_notes("DON-RAZORPAY-x", "x", calls[0]["notes"]) is False


def test_home_dollar_checkout_returns_to_the_home_page(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(giving, "_stripe", lambda m, p, data=None, params=None: seen.update(data or {}) or
                        {"client_secret": "cs_secret"})
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "publishable_key", lambda: "pk_test")
    r = client.post("/give/home/usa/checkout", json={"amount": "100"})
    assert r.status_code == 200, r.text
    assert "/give/home/usa/thanks" in seen["return_url"] and not seen.get("metadata[fundraiser]")
    assert "Thank you" in client.get("/give/home/usa/thanks").text


def test_starting_a_fundraiser_needs_a_google_sign_in(client):
    page = client.get("/give/start").text
    assert "Continue with Google" in page and 'href="/give/signin?next=/give/start"' in page
    r = client.post("/give/start", data={"organiser_name": "X", "title": "T", "goal": "100", "agree": "yes",
                                         "citizenship": "India"})
    assert r.status_code == 401 and fr.get("t") is None


def test_the_organiser_email_is_the_signed_in_one_not_a_typed_one(client, signed_in):
    page = client.get("/give/start").text
    assert "Signed in as <b>n@example.com</b>" in page and 'value="Ravi T"' in page
    r = client.post("/give/start", data={"organiser_name": "Ravi T", "organiser_email": "someone@else.example.com",
                                         "citizenship": "India", "title": "Mumbai run", "goal": "50000",
                                         "agree": "yes"})
    assert r.status_code == 200, r.text
    assert fr.get("mumbai-run")["organiser_email"] == "n@example.com"


class _Req:
    def __init__(self, session, query=None):
        self.session, self.query_params = session, query or {}


def test_sign_in_state_and_who_counts_as_signed_in():
    assert give_home.signed_in(_Req({})) is None
    assert give_home.signed_in(_Req({"give_user": {"email": "a@b.example.com", "name": "A"}}))["email"] == "a@b.example.com"
    assert give_home.signed_in(_Req({"user": "asha@example.org"}))["email"] == "asha@example.org"
    assert give_home.is_mine(_Req({"st_give": "s1"}, {"state": "s1"})) is True
    assert give_home.is_mine(_Req({"st_give": "s1"}, {"state": "other"})) is False   # a CRM login
    assert give_home.is_mine(_Req({}, {"state": "s1"})) is False
    assert give_home._safe_next("https://evil.example/") == "/give/start"
    assert give_home._safe_next("//evil.example/give/") == "/give/start"
    assert give_home._safe_next("/give/start") == "/give/start"


def test_start_box_sits_below_the_give_form(client):
    page = client.get("/give/home/india").text.split("</head>", 1)[1]
    assert page.index('id="give-form"') < page.index('class="startbox"') < page.index("This is Kajal.")


def test_gift_block_sits_at_the_top_and_only_once(client):
    page = client.get("/give/home/india").text.split("</head>", 1)[1]
    assert page.count("What your gift supports") == 1
    assert page.index("<h1>") < page.index("What your gift supports") < page.index('id="give-form"')
    assert "toughest entrance exams" not in page                 # the India intro line is gone
    us = client.get("/give/home/usa").text
    assert "Avanti Fellows USA is a US nonprofit" in us          # the US line stays
