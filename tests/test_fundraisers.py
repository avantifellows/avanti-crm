"""Fundraiser pages (fundraisers.py): the match maths, which gifts count, the public pages, the
₹ → $ switch for donors who aren't Indian citizens, and how Razorpay / Stripe gifts are tied to
their page. Razorpay and Stripe are faked."""
import hashlib
import hmac
import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import webdb  # noqa: E402
import server  # noqa: E402
import fundraisers as fr  # noqa: E402
import fundraiser_page as fp  # noqa: E402
from apierrors import UserError as UserErr  # noqa: E402
import giving  # noqa: E402
import giving_india as gi  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

DONOR = {"name": "Priya Sharma", "email": "priya@example.in", "phone": "+91 90000 43210",
         "pan": "ABCDE1234F", "address": "12 MG Road, Pune 411001"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    server._DONOR_HITS.clear()
    return p


@pytest.fixture
def client(db):
    return TestClient(server.app)


def _live(**kw):
    f = fr.create({"title": "Asha's birthday", "organiser_name": "Asha K", "home": "india",
                   "goal_inr": 100000, "goal_usd": 2000, "match_name": "A friend",
                   "match_ratio_inr": 1, "match_cap_inr": 20000, "match_per_gift_inr": 5000,
                   "usd_follows_inr": "", **kw},
                  by="owner@avantifellows.org")
    fr.set_status(f["fundraiser_id"], "live", "owner@avantifellows.org")
    return fr.get(f["fundraiser_id"])


def _donation(did, amount, currency="INR", **kw):
    row = {"donation_id": did, "platform": "Razorpay", "entity": "AF India", "date": "2026-12-01",
           "currency": currency, "amount": amount, "donor_name": "Dev Sample", "tag_type": "Individual",
           "source": "razorpay_api", **kw}
    with webdb._conn() as c:
        cols = list(row)
        c.execute(f"INSERT INTO donations ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                  [row[k] for k in cols])


# ------------------------------------------------------------------ the match
def test_matched_applies_ratio_per_gift_cap_and_total_cap():
    assert fr.matched([1000, 2500], 1, 0, 0) == 3500
    assert fr.matched([1000, 10000], 1, 0, 5000) == 6000          # per-gift cap
    assert fr.matched([1000, 10000], 2, 8000, 5000) == 8000       # 2:1, then the total cap
    assert fr.matched([1000], 0.5, 0, 0) == 500
    assert fr.matched([1000], 0, 0, 0) == 0                       # no ratio, no match


def test_totals_count_only_banked_gifts_and_keep_currencies_apart(db):
    f = _live()
    fid = f["fundraiser_id"]
    _donation("DON-RAZORPAY-p1", 2500)
    _donation("DON-RAZORPAY-p2", 10000)
    _donation("DON-RAZORPAY-p3", 3000, tag_type="Reimbursement")             # refunded
    _donation("DON-STRIPE-c1", 100, "USD", platform="Stripe", entity="AF USA", source="stripe_api")
    _donation("DON-STRIPE-c2", 50, "USD", platform="Stripe", entity="AF USA",
              source="stripe_api-pending")                                   # still clearing
    for ref, did in (("p1", "DON-RAZORPAY-p1"), ("p2", "DON-RAZORPAY-p2"), ("p3", "DON-RAZORPAY-p3"),
                     ("pi_1", "DON-STRIPE-c1"), ("pi_2", "DON-STRIPE-c2")):
        fr.link(ref, fid, did, show_name=True)
    _donation("DON-RAZORPAY-other", 9999)                                    # not from the page
    t = fr.totals(f, fr._gift_rows([fid])[fid])
    assert t["INR"]["raised"] == 12500 and t["INR"]["donors"] == 2
    assert t["INR"]["matched"] == 7500           # 2,500 + 5,000 (per-gift cap), 1:1
    assert t["INR"]["match_left"] == 12500
    assert t["USD"] == {**t["USD"], "raised": 100, "matched": 0, "donors": 1}
    rows = fr._gift_rows([fid])[fid]
    assert [s["name"] for s in fr.supporters(rows)] == ["Dev", "Dev", "Dev"]


def test_matchers_own_gift_pays_the_match_not_counted_twice(db):
    """The matching donor gives on the page to pay their match: that money is the match, so it is
    neither raised nor matched again (it used to show twice: raised, then matched 1:1)."""
    with webdb._conn() as c:
        c.execute("INSERT INTO accounts (account_id, account_name) VALUES ('ACC-EXAMPLE', 'Ravi Test')")
    f = _live(match_ratio_inr=1, match_cap_inr=0, match_per_gift_inr=0, match_account_id="ACC-EXAMPLE")
    fid = f["fundraiser_id"]
    _donation("DON-RAZORPAY-g1", 3000)
    _donation("DON-RAZORPAY-g2", 2000)
    _donation("DON-RAZORPAY-m1", 5000, account_id="ACC-EXAMPLE", donor_name="Ravi Test")
    _donation("DON-STRIPE-m2", 50, "USD", platform="Stripe", entity="AF USA", source="stripe_api",
              account_id="ACC-EXAMPLE")                               # no $ match: an ordinary gift
    for ref, did in (("g1", "DON-RAZORPAY-g1"), ("g2", "DON-RAZORPAY-g2"), ("m1", "DON-RAZORPAY-m1"),
                     ("pi_m2", "DON-STRIPE-m2")):
        fr.link(ref, fid, did, show_name=True)
    rows = fr._gift_rows([fid])[fid]
    t = fr.totals(f, rows)
    assert (t["INR"]["raised"], t["INR"]["matched"], t["INR"]["total"]) == (5000, 5000, 10000)
    assert t["INR"]["donors"] == 2 and t["INR"]["match_paid"] == 5000
    assert t["USD"]["raised"] == 50 and t["USD"]["match_paid"] == 0
    assert [s["amount"] for s in fr.supporters(rows, f=f) if s["currency"] == "INR"] == [2000, 3000]
    # Without the account set, the old behaviour: the matcher's gift is raised and matched.
    t0 = fr.totals({**f, "match_account_id": ""}, rows)["INR"]
    assert (t0["raised"], t0["matched"]) == (10000, 10000)


def test_match_account_must_exist(db):
    with pytest.raises(UserErr):
        _live(match_account_id="ACC-NOSUCH")


# ------------------------------------------------------------------ CRM RPCs
@pytest.fixture(autouse=True)
def _approvers(monkeypatch):
    """owner@ is an admin; fr@ is a Fundraising editor; ops@ an Operations editor."""
    team = {"fr@avantifellows.org": {"role": "editor", "department": "Fundraising"},
            "ops@avantifellows.org": {"role": "editor", "department": "Operations"},
            "owner@avantifellows.org": {"role": "admin", "department": "Fundraising"}}
    monkeypatch.setattr(server, "_is_admin", lambda u: u == "owner@avantifellows.org")
    monkeypatch.setattr(server, "_is_active_member", lambda u: team.get(u, {}))


def test_anyone_proposes_only_admins_and_fundraising_approve(db):
    f = fr.saveFundraiser("ops@avantifellows.org", "", {"title": "Ops team run", "goal_inr": 50000})["fundraiser"]
    fid = f["fundraiser_id"]
    fr.saveFundraiser("ops@avantifellows.org", fid, {"story": "still pending, still editable"})
    with pytest.raises(PermissionError):
        fr.setFundraiserStatus("ops@avantifellows.org", fid, "live")
    assert fr.getFundraiser("ops@avantifellows.org", fid)["can_approve"] is False
    assert fr.setFundraiserStatus("fr@avantifellows.org", fid, "live")["fundraiser"]["status"] == "live"
    with pytest.raises(PermissionError):   # once approved, only approvers change it
        fr.saveFundraiser("ops@avantifellows.org", fid, {"match_ratio_inr": 5})
    fr.saveFundraiser("fr@avantifellows.org", fid, {"match_ratio_inr": 1, "match_name": "A friend"})
    assert fr.setFundraiserStatus("owner@avantifellows.org", fid, "closed")["fundraiser"]["status"] == "closed"
    assert fr.listFundraisers("fr@avantifellows.org")["can_approve"] is True


def test_rpcs_create_edit_and_approve(db):
    user = "owner@avantifellows.org"
    out = fr.saveFundraiser(user, "", {"title": "Bengaluru alumni drive", "home": "usa", "goal_usd": "2,000"})
    f = out["fundraiser"]
    assert f["status"] == "pending" and f["fundraiser_id"] == "bengaluru-alumni-drive"
    assert f["show_supporters"] == "1" and f["goal_usd"] == 2000
    # a partial edit changes only what was sent
    f2 = fr.saveFundraiser(user, f["fundraiser_id"], {"match_ratio_usd": "1", "match_cap_usd": "1000",
                                                      "match_name": "A friend"})["fundraiser"]
    assert f2["title"] == "Bengaluru alumni drive" and f2["match_ratio_usd"] == 1
    assert fr.setFundraiserStatus(user, f["fundraiser_id"], "live")["fundraiser"]["status"] == "live"
    with pytest.raises(ValueError):
        fr.setFundraiserStatus(user, f["fundraiser_id"], "deleted")
    # a second page with the same title gets its own address
    assert fr.saveFundraiser(user, "", {"title": "Bengaluru alumni drive", "goal_inr": 1})[
        "fundraiser"]["fundraiser_id"] == "bengaluru-alumni-drive-2"
    rows = fr.listFundraisers(user)["rows"]
    assert len(rows) == 2 and "totals" in rows[0]
    with pytest.raises(ValueError):
        fr.saveFundraiser(user, "", {"title": "", "goal_inr": 5})


def test_fundraiser_rpcs_are_registered_and_kept_from_the_connector():
    for m in ("listFundraisers", "getFundraiser", "saveFundraiser", "setFundraiserStatus"):
        assert m in server.RPC
    import agent_permissions
    assert {agent_permissions.GROUP_OF[m] for m in ("saveFundraiser", "setFundraiserStatus")} == {"outbound"}


# ------------------------------------------------------------------ public pages
@pytest.fixture
def signed_in(monkeypatch):
    """Someone signed in with Google (give_home.py) — the start page needs it."""
    import give_home
    monkeypatch.setattr(give_home, "signed_in", lambda req: {"email": "n@example.com", "name": "Ravi T"})


def test_start_page_creates_a_pending_page_that_is_not_public_yet(client, signed_in):
    r = client.post("/give/start", data={"organiser_name": "Ravi T", "organiser_email": "n@example.com",
                                         "citizenship": "United States", "title": "Bay Bridge half",
                                         "goal": "5000", "story": "Running for Avanti", "agree": "yes"})
    assert r.status_code == 200 and "with our team" in r.text
    f = fr.get("bay-bridge-half")
    assert f["status"] == "pending" and f["home"] == "usa" and f["goal_usd"] == 5000
    page = client.get("/give/f/bay-bridge-half")
    assert "isn't open yet" in page.text and 'id="give-form"' not in page.text
    assert client.post("/give/start", data={"organiser_name": "X", "organiser_email": "x@ecom.test",
                                             "title": "T", "goal": "1"}).status_code == 400   # no agree


def test_live_page_shows_totals_story_and_form(client):
    f = _live(story="Thirty students, one more year")
    _donation("DON-RAZORPAY-p1", 2500)
    fr.link("p1", f["fundraiser_id"], "DON-RAZORPAY-p1", show_name=True)
    r = client.get(f"/give/f/{f['fundraiser_id']}")
    assert r.status_code == 200
    assert "₹2,500" in r.text and "matched 1:1 by A friend" in r.text
    assert "Thirty students" in r.text and "Dev" in r.text
    # the form is on the page, rupees only, with the citizenship question first and the AF USA way out
    assert 'id="give-form"' in r.text and 'name="citizen" value="yes"' in r.text and 'name="pan"' in r.text
    assert "avantifellowsusa.org/donate" in r.text and "Visit Avanti Fellows USA" in r.text
    assert "$" not in r.text.split('id="give"')[1].split("</section>")[0]          # no dollar form
    assert "80G" in r.text and "/give/logo/india.png" in r.text and "avantifellows.org/about" in r.text
    assert "This is Kajal." in r.text and "1 in 267" in r.text                      # the default pitch
    assert client.get("/give/f/nope").status_code == 404
    fr.set_status(f["fundraiser_id"], "closed", "x")
    assert "has closed" in client.get(f"/give/f/{f['fundraiser_id']}").text


# ------------------------------------------------------------------ checkout
def test_rupee_checkout_refuses_non_citizens_and_points_them_to_usa(client, monkeypatch):
    f = _live()
    monkeypatch.setattr(gi, "_rzp", lambda *a, **k: pytest.fail("no Razorpay call for a non-citizen"))
    for citizen in ("no", ""):
        r = client.post(f"/give/f/{f['fundraiser_id']}/checkout",
                        json={**DONOR, "citizen": citizen, "amount": "2500"})
        assert r.status_code == 400 and r.json()["redirect"] == "https://avantifellowsusa.org/donate"


def test_rupee_checkout_puts_the_fundraiser_on_the_order(client, monkeypatch):
    f = _live()
    calls = []
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_x", "secret"))
    monkeypatch.setattr(gi, "_rzp", lambda m, p, b=None: calls.append((m, p, b)) or {"id": "order_1"})
    r = client.post(f"/give/f/{f['fundraiser_id']}/checkout",
                    json={**DONOR, "citizen": "yes", "amount": "2500", "show_name": "1"})
    assert r.status_code == 200, r.text
    body = calls[0][2]
    assert calls[0][:2] == ("POST", "/orders") and body["amount"] == 250000
    assert body["notes"]["fundraiser"] == f["fundraiser_id"] and body["notes"]["show_name"] == "1"
    assert r.json()["order_id"] == "order_1"


def test_dollar_checkout_tags_the_session(client, monkeypatch):
    f = _live(home="usa", goal_usd=5000, match_ratio_usd=1)
    seen = {}
    monkeypatch.setattr(giving, "_stripe", lambda m, p, data=None, params=None: seen.update(data) or
                        {"client_secret": "cs_secret"})
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "publishable_key", lambda: "pk_test")
    r = client.post(f"/give/f/{f['fundraiser_id']}/checkout",
                    json={"amount": "100", "email": "a@b.test"})
    assert r.status_code == 200, r.text
    assert seen["metadata[fundraiser]"] == f["fundraiser_id"]
    assert seen["payment_intent_data[metadata][fundraiser]"] == f["fundraiser_id"]
    assert seen["mode"] == "payment" and seen["line_items[0][price_data][unit_amount]"] == 10000
    assert f"/give/f/{f['fundraiser_id']}/thanks" in seen["return_url"]


def test_pending_page_takes_no_gifts(client):
    f = fr.create({"title": "Not yet", "goal_inr": 1000}, by="x")
    r = client.post(f"/give/f/{f['fundraiser_id']}/checkout", json={"entity": "usa", "amount": "10"})
    assert r.status_code == 400


# ------------------------------------------------------------------ webhooks → page
def test_razorpay_webhook_ties_the_gift_to_its_page(db, monkeypatch):
    f = _live()
    notes = {**gi._notes({**DONOR}, "once"), "fundraiser": f["fundraiser_id"], "show_name": "1"}
    pay = {"id": "pay_9", "status": "captured", "amount": 250000, "fee": 0, "tax": 0, "amount_refunded": 0,
           "created_at": 1764547200, "currency": "INR", "email": DONOR["email"], "method": "upi",
           "description": "Gift via fundraiser", "notes": notes}
    monkeypatch.setattr(gi, "_rzp", lambda m, p, b=None: pay)
    gi.handle_event({"event": "order.paid", "payload": {"payment": {"entity": {"id": "pay_9"}},
                                                        "order": {"entity": {"notes": notes}}}})
    t = fr.getFundraiser("x", f["fundraiser_id"])["totals"]
    assert t["INR"]["raised"] == 2500 and t["INR"]["matched"] == 2500


def test_stripe_session_then_charge_ties_the_gift_in_either_order(db, monkeypatch):
    f = _live()
    fid = f["fundraiser_id"]
    charge = {"id": "ch_1", "payment_intent": "pi_1", "status": "succeeded", "paid": True, "amount": 10000,
              "amount_refunded": 0, "created": 1764547200, "currency": "usd",
              "payment_method_details": {"type": "card"}, "billing_details": {"name": "Sam Lee", "email": "s@e.test"},
              "customer": {"id": "cus_1", "metadata": {}}}

    def fake(method, path, data=None, params=None):
        if path.startswith("/charges/"):
            return charge
        if path == "/charges":
            return {"data": [charge] if params.get("payment_intent") else []}
        return {}
    monkeypatch.setattr(giving, "_stripe", fake)
    # charge first: nothing to tie yet
    giving.handle_event({"type": "charge.succeeded", "data": {"object": {"id": "ch_1"}}})
    assert fr.totals(f, fr._gift_rows([fid]).get(fid, []))["USD"]["raised"] == 0
    # then the session: records the PaymentIntent and finds the charge
    giving.handle_event({"type": "checkout.session.completed", "data": {"object": {
        "metadata": {"source": "crm-give", "fundraiser": fid, "show_name": "1", "giving_frequency": "once"},
        "payment_intent": "pi_1", "customer": "cus_1"}}})
    assert fr.totals(f, fr._gift_rows([fid])[fid])["USD"]["raised"] == 100
    # a replayed charge event is harmless
    giving.handle_event({"type": "charge.succeeded", "data": {"object": {"id": "ch_1"}}})
    assert fr.totals(f, fr._gift_rows([fid])[fid])["USD"]["donors"] == 1


def test_razorpay_signature_helper_still_matches():   # the page reuses /give/india/verify
    resp = {"razorpay_order_id": "order_1", "razorpay_payment_id": "pay_1"}
    resp["razorpay_signature"] = hmac.new(b"k", b"order_1|pay_1", hashlib.sha256).hexdigest()
    assert gi.verify_payment(resp, "k")
    assert json.dumps(resp)


# ------------------------------------------------------------------ validation (27 Nov: "100" meant 1:1)
def test_ratio_must_come_from_the_list_and_messages_reach_the_user(db):
    from apierrors import UserError
    base = {"title": "Run", "goal_inr": 50000, "match_name": "A friend"}
    with pytest.raises(UserError, match="match ratio from the list"):
        fr.create({**base, "match_ratio_inr": 100}, by="x")
    with pytest.raises(UserError, match="per-gift cap can't be more"):
        fr.create({**base, "match_ratio_inr": 1, "match_cap_inr": 1000, "match_per_gift_inr": 5000}, by="x")
    with pytest.raises(UserError, match="Name the matching donor"):
        fr.create({"title": "Run", "goal_inr": 50000, "match_ratio_inr": 1}, by="x")
    with pytest.raises(UserError, match="Set a goal in rupees"):
        fr.create({"title": "Run", "home": "india"}, by="x")
    with pytest.raises(UserError, match="can't be in the past"):
        fr.create({**base, "ends_on": "2020-01-01"}, by="x")
    with pytest.raises(UserError, match="too large"):
        fr.create({**base, "goal_inr": 10**10}, by="x")
    f = fr.create({**base, "match_ratio_inr": 0.5}, by="x")
    assert f["match_ratio_inr"] == 0.5


def test_one_charity_per_fundraiser(db, client):
    u = fr.create({"title": "Bay run", "home": "usa", "goal_usd": 3000}, by="x")
    assert u["home"] == "usa" and u["show_pitch"] == "1" and u["usd_follows_inr"] == ""
    fr.set_status(u["fundraiser_id"], "live", "x")
    page = client.get(f"/give/f/{u['fundraiser_id']}").text
    assert "/give/logo/usa.png" in page and "EIN 27-3567586" in page and 'name="citizen"' not in page
    assert 'name="pan"' not in page and "₹" not in page.split('id="give"')[1].split("</section>")[0]
    # a rupee-only fundraiser doesn't need valid dollar terms, and vice versa
    i = fr.create({"title": "Diwali", "goal_inr": 88000, "match_ratio_usd": 100}, by="x")
    assert i["home"] == "india"
    # the charity can't change once the page has gifts
    _donation("DON-STRIPE-x1", 100, "USD", platform="Stripe", entity="AF USA", source="stripe_api")
    fr.link("pi_x1", u["fundraiser_id"], "DON-STRIPE-x1")
    with pytest.raises(UserErr, match="can't change"):
        fr.update(u["fundraiser_id"], {"home": "india", "goal_inr": 1000}, "x")
    with pytest.raises(UserErr, match="match ratio"):    # moving to USA brings its dollar terms under check
        fr.update(i["fundraiser_id"], {"home": "usa", "goal_usd": 1000}, "x")
    fr.update(i["fundraiser_id"], {"home": "usa", "goal_usd": 1000, "match_ratio_usd": 0}, "x")    # no gifts yet: fine


def test_the_pitch_can_be_switched_off_per_fundraiser(client):
    f = _live()
    fr.update(f["fundraiser_id"], {"show_pitch": ""}, "x")
    page = client.get(f"/give/f/{f['fundraiser_id']}").text
    assert "This is Kajal." not in page and 'id="give-form"' in page


def test_ratio_list_matches_the_crm_form():
    import re as _re
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "apps_script/modules/fundraisers.js")).read()
    pairs = _re.search(r"var RATIOS=(\[.*?\]\]);", js).group(1)
    assert json.loads(pairs.replace("'", '"')) == [[k if k % 1 else int(k), v] for k, v in fr.RATIOS.items()]
    assert f"var INR_PER_USD={fr.INR_PER_USD};" in js


def test_photo_is_shrunk_stripped_and_private_until_approved(client, signed_in):
    import base64 as b64
    import io as _io
    from PIL import Image
    buf = _io.BytesIO()
    Image.new("RGB", (3000, 2000), (200, 120, 40)).save(buf, "PNG")
    data = "data:image/png;base64," + b64.b64encode(buf.getvalue()).decode()
    r = client.post("/give/start", data={"organiser_name": "Meera", "organiser_email": "m@example.com",
                                         "citizenship": "India", "title": "Photo run", "goal": "20000",
                                         "agree": "yes", "photo": data})
    assert r.status_code == 200, r.text
    fid = "photo-run"
    assert client.get(f"/give/f/{fid}/photo").status_code == 404          # pending: not public
    fr.set_status(fid, "live", "x")
    p = client.get(f"/give/f/{fid}/photo")
    assert p.status_code == 200 and p.headers["content-type"] == "image/jpeg"
    assert max(Image.open(_io.BytesIO(p.content)).size) == 1600
    assert f"/give/f/{fid}/photo" in client.get(f"/give/f/{fid}").text
    bad = client.post("/give/start", data={"organiser_name": "X", "organiser_email": "x@example.com",
                                           "citizenship": "India", "title": "Bad photo", "goal": "100",
                                           "agree": "yes", "photo": "data:image/png;base64,bm90IGFuIGltYWdl"})
    assert bad.status_code == 400 and fr.get("bad-photo") is None       # refused before the page exists


def test_page_stops_taking_gifts_after_its_last_day(client, monkeypatch):
    f = _live(ends_on="2099-12-31")
    assert "Gifts close at the end of 31 December 2099" in client.get(f"/give/f/{f['fundraiser_id']}").text
    monkeypatch.setattr(fr, "today", lambda: "2100-01-01")
    assert "has closed" in client.get(f"/give/f/{f['fundraiser_id']}").text
    r = client.post(f"/give/f/{f['fundraiser_id']}/checkout", json={**DONOR, "citizen": "yes", "amount": "1000"})
    assert r.status_code == 400


def test_approving_emails_the_organiser_from_the_approvers_mailbox(db, monkeypatch):
    import email_common
    sent = []
    monkeypatch.setattr(email_common, "send_gmail", lambda sender, **kw: sent.append((sender, kw)) or {"id": "m1"})
    monkeypatch.setattr(server, "_token_slug", lambda e: "slug")
    f = fr.create({"title": "Office drive", "goal_inr": 5000, "organiser_name": "Meera S",
                   "organiser_email": "meera@example.com"}, by="x")
    out = fr.setFundraiserStatus("fr@avantifellows.org", f["fundraiser_id"], "live")
    assert out["emailed"] is True
    sender, kw = sent[0]
    assert sender == "fr@avantifellows.org" and kw["to"] == "meera@example.com"
    assert "/give/f/office-drive" in kw["html_body"] and "Hi Meera" in kw["html_body"]
    assert "an email each time someone gives" in kw["html_body"]
    fr.setFundraiserStatus("fr@avantifellows.org", f["fundraiser_id"], "closed")
    assert len(sent) == 1                                            # only on approval
    monkeypatch.setattr(email_common, "send_gmail", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no token")))
    g = fr.create({"title": "Second", "goal_inr": 5000, "organiser_email": "k@example.com"}, by="x")
    out = fr.setFundraiserStatus("fr@avantifellows.org", g["fundraiser_id"], "live")
    assert out["fundraiser"]["status"] == "live" and out["emailed"] is False and "by hand" in out["email_error"]


# ------------------------------------------------------------------ the editable pitch
def test_the_team_edits_the_pitch_and_can_go_back_to_the_default(client):
    user = "fr@avantifellows.org"
    out = fp.saveFundraiserPitch(user, "india", {"story_heading": "This is Priya.", "story_quote": ""})
    f = {x["key"]: x for x in out["fields"]}
    assert f["story_heading"]["value"] == "This is Priya." and f["story_heading"]["edited"] is True
    page = fp.pitch_html("india")
    assert "This is Priya." in page and "“" not in page.split("This is Priya.")[1].split("</section>")[0]  # quote hidden
    assert "This is Kajal." in fp.pitch_html("usa")                                    # each charity separate
    fp.saveFundraiserPitch(user, "india", {"story_heading": fp.DEFAULTS["india"]["story_heading"]})
    assert fp.pitch("india")["story_heading"] == "This is Kajal."                    # back to the default
    fp.saveFundraiserPitch(user, "india", {"odds_heading": ""})                       # a blank heading drops it
    assert "1 in 267" not in fp.pitch_html("india")
    with pytest.raises(PermissionError):
        fp.saveFundraiserPitch("ops@avantifellows.org", "india", {"eyebrow": "x"})
    with pytest.raises(UserErr, match="web address"):
        fp.saveFundraiserPitch(user, "india", {"film_url": "not a link"})
    with pytest.raises(UserErr):
        fp.saveFundraiserPitch(user, "india", {"nope": "x"})


def test_pitch_photos_and_logos_are_served(client):
    import base64 as b64
    import io as _io
    from PIL import Image
    assert client.get("/give/pitch/india/story.jpg").status_code == 200              # the default photo
    assert client.get("/give/logo/india.png").status_code == 200
    assert client.get("/give/logo/usa.png").headers["content-type"] == "image/png"
    assert client.get("/give/pitch/india/nope.jpg").status_code == 404
    buf = _io.BytesIO()
    Image.new("RGB", (40, 30), (10, 200, 10)).save(buf, "PNG")
    fp.setFundraiserPitchPhoto("fr@avantifellows.org", "usa", "outcome",
                               "data:image/png;base64," + b64.b64encode(buf.getvalue()).decode())
    got = Image.open(_io.BytesIO(client.get("/give/pitch/usa/outcome.jpg").content))
    assert got.size == (40, 30)
    fp.setFundraiserPitchPhoto("fr@avantifellows.org", "usa", "outcome", "")
    assert Image.open(_io.BytesIO(client.get("/give/pitch/usa/outcome.jpg").content)).size != (40, 30)


def test_deck_pdf_is_read_from_gcs_and_linked_only_when_there(client, monkeypatch):
    import gcs_sync
    store = {}
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda k: store.get(k))
    monkeypatch.setattr(gcs_sync, "push_bytes", lambda k, d, ct="": store.__setitem__(k, d) or True)
    monkeypatch.setattr(gcs_sync, "writable", lambda: True)
    fp._DECK_CACHE.clear()
    assert client.get("/give/deck/india.pdf").status_code == 404
    assert "/give/deck/india.pdf" not in fp.pitch_html("india")
    import base64 as b64
    with pytest.raises(UserErr, match="isn't a PDF"):
        fp.setFundraiserDeck("fr@avantifellows.org", "india", "data:application/pdf;base64," + b64.b64encode(b"hello").decode())
    fp.setFundraiserDeck("fr@avantifellows.org", "india", "data:application/pdf;base64," + b64.b64encode(b"%PDF-1.4 deck").decode())
    assert store["give/decks/india.pdf"].startswith(b"%PDF")
    r = client.get("/give/deck/india.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    first = fp.deck_url("india", b"%PDF-1.4 deck")
    assert first.startswith("/give/deck/india.pdf?v=") and first in fp.pitch_html("india")
    # a new upload gets a new link, so Cloudflare's long cache of the old URL can't hide it
    fp.setFundraiserDeck("fr@avantifellows.org", "india", "data:application/pdf;base64," + b64.b64encode(b"%PDF-1.4 new").decode())
    assert first not in fp.pitch_html("india") and fp.deck_url("india", b"%PDF-1.4 new") in fp.pitch_html("india")
    monkeypatch.setattr(gcs_sync, "writable", lambda: False)
    with pytest.raises(UserErr, match="live CRM"):
        fp.setFundraiserDeck("fr@avantifellows.org", "usa", "data:application/pdf;base64," + b64.b64encode(b"%PDF-1.4").decode())


def test_pitch_rpcs_registered_and_kept_from_the_connector():
    names = {"getFundraiserPitch", "saveFundraiserPitch", "setFundraiserPitchPhoto", "setFundraiserDeck"}
    import agent_permissions
    assert names <= set(server.RPC) and {agent_permissions.GROUP_OF[m] for m in names} == {"outbound"}


def test_af_usa_wording_stays_fcra_safe(client):
    """AF USA is a separate charity with its own discretion, never a route for gifts to AF India."""
    f = _live()
    page = client.get(f"/give/f/{f['fundraiser_id']}").text
    for bad in ("same students", "partner organisation", "on behalf of", "passed on", "forwarded"):
        assert bad not in page
    assert "separate US nonprofit" in page and "decides for itself how its funds are used" in page
    assert "OCI and PIO card holders" in page and "Indian bank account, card or UPI" in page
    u = fr.create({"title": "Bay run", "home": "usa", "goal_usd": 3000}, by="x")
    fr.set_status(u["fundraiser_id"], "live", "x")
    us = client.get(f"/give/f/{u['fundraiser_id']}").text
    # no organiser = the team's own appeal: the tagline (support, never "runs") and the discretion note
    assert "full discretion and control" in us and fp.OWN_TAGLINE in us
    assert "which coaches students" not in us                        # AF USA doesn't run the programmes
    assert "We find students like her" not in fp.pitch_html("usa")


def test_pitch_opens_with_what_a_gift_supports_and_deck_results():
    india, usa = fp.pitch_html("india"), fp.pitch_html("usa")
    assert "What your gift supports" in india and "Where your gift goes" not in india
    assert '<p class="gift"><b>₹1,15,000</b> supports one low-income student' in india
    assert '<p class="gift"><b>$1,300</b> supports one low-income student' in usa
    assert "intergenerational poverty" in india
    assert "Kajal is one of thousands" not in india
    assert "8,062" in india and "87%" in india and "2,877 students" in india
    # a cleared gift paragraph leaves just the label
    assert 'class="gift"' not in fp.pitch_html("india", {**fp.DEFAULTS["india"], "gift_text": ""})


def test_match_line_only_mentions_running_out_when_capped():
    t = lambda cap, per: {"INR": {"ratio": 1.0, "cap": cap, "per_gift": per, "raised": 0, "matched": 0,   # noqa: E731
                                  "total": 0, "donors": 0, "goal": 1, "match_left": None}}
    f = {"fundraiser_id": "x"}
    assert "Every gift is matched 1:1.</p>" in fp._give(f, t(0, 0), "india")
    assert "matched 1:1 until the match runs out.</p>" in fp._give(f, t(50000, 0), "india")
    assert "matched 1:1, up to ₹5,000 a gift, until the match runs out.</p>" in fp._give(f, t(50000, 5000), "india")
    assert "matched 1:1, up to ₹5,000 a gift.</p>" in fp._give(f, t(0, 5000), "india")


def test_organiser_story_sits_between_the_totals_and_the_give_form(db):
    f = _live(story="For Asha's birthday, gifts instead of presents.")
    page = fp.page_html(f, [], fr.totals(f, []), [], "", False, "").split("</head>", 1)[1]
    assert page.index('class="tot"') < page.index("gifts instead of presents") < page.index('id="give"')


def test_gift_paragraphs_use_the_papers_and_link_them():
    india = fp.pitch_html("india", fp.DEFAULTS["india"])
    assert "₹9.2 lakh" in india and "₹1.09 crore" in india and "14.5 times" in india
    assert 'href="https://docs.avantifellows.org/analyses/alumni-roi/paper/"' in india
    assert 'href="https://docs.avantifellows.org/analyses/avanti-impact-paper/paper/"' in india
    # no return paragraph, no links or source under it
    bare = fp.pitch_html("india", {**fp.DEFAULTS["india"], "gift_link1_url": "", "gift_link2_url": ""})
    assert "Read more:" not in bare


def test_link_previews_show_the_page_photo_else_kajal(client):
    import io as _io
    import re as _re
    from PIL import Image
    f = _live(story="For Asha's birthday, gifts instead of presents.")
    fid = f["fundraiser_id"]
    page = client.get(f"/give/f/{fid}").text
    img = _re.search(r'<meta property="og:image" content="([^"]+)"', page).group(1)
    assert "/give/pitch/india/share.jpg" in img                       # no photo yet: Kajal's
    assert '<meta property="og:title" content="Asha&#x27;s birthday">' in page
    assert "gifts instead of presents" in page and 'name="twitter:card" content="summary_large_image"' in page
    share = client.get("/give/pitch/india/share.jpg")
    assert share.status_code == 200 and share.headers["content-type"] == "image/jpeg"
    assert Image.open(_io.BytesIO(share.content)).size == (1200, 630) and len(share.content) <= 280_000
    # an uploaded photo takes over
    buf = _io.BytesIO()
    Image.new("RGB", (2000, 1500), (30, 90, 160)).save(buf, "PNG")
    import base64 as b64
    fr.save_photo(fid, "data:image/png;base64," + b64.b64encode(buf.getvalue()).decode())
    page = client.get(f"/give/f/{fid}").text
    img = _re.search(r'<meta property="og:image" content="([^"]+)"', page).group(1)
    assert f"/give/f/{fid}/share.jpg" in img
    shot = client.get(f"/give/f/{fid}/share.jpg")
    assert shot.status_code == 200 and Image.open(_io.BytesIO(shot.content)).size == (1200, 630)
    home = client.get("/give/home/india").text
    assert "/give/pitch/india/share.jpg" in _re.search(r'property="og:image" content="([^"]+)"', home).group(1)


def test_a_parent_can_give_gift_for_of_a_child(client):
    """The receipt names the PAN holder (notes.name); the child's name rides along as gift_for,
    and the page's supporters list shows it instead of the parent's."""
    f = _live(organiser_email="asha@example.com", show_supporters="1")
    fid = f["fundraiser_id"]
    page = client.get(f"/give/f/{fid}").text
    assert "Your full name, as on your PAN" in page and 'name="gift_for"' in page
    d, err, _ = gi.check({**DONOR, "citizen": "yes", "gift_for": "  Ravi   Test "})
    assert not err and gi._notes(d, "once")["gift_for"] == "Ravi Test"
    assert gi._notes(gi.check({**DONOR, "citizen": "yes"})[0], "once").get("gift_for") is None
    _donation("DON-RAZORPAY-pb1", 1000, donor_name="Priya Sharma")
    assert fr.link_from_notes("DON-RAZORPAY-pb1", "pb1", {"fundraiser": fid, "show_name": "1",
                                                          "gift_for": "Ravi Test"})
    rows = fr._gift_rows([fid])[fid]
    assert [s["name"] for s in fr.supporters(rows)] == ["Ravi"]
    import fundraiser_notify as fn
    assert "Priya Sharma (for Ravi Test)" in fn.gift_email(f, rows, rows[0])[1]
    fr.link("pb1", fid, "DON-RAZORPAY-pb1", True, "")                  # a replay keeps it
    assert fr._gift_rows([fid])[fid][0]["gift_for"] == "Ravi Test"


def test_a_giver_can_leave_a_message(client, monkeypatch):
    f = _live(organiser_email="asha@example.com")
    fid = f["fundraiser_id"]
    page = client.get(f"/give/f/{fid}").text
    assert "A message for Asha (optional)" in page and 'name="comments"' in page
    assert "Shown on the page with your first name" in page
    _donation("DON-RAZORPAY-pm1", 2500, donor_name="Priya Sharma")
    assert fr.link_from_notes("DON-RAZORPAY-pm1", "pm1", {"fundraiser": fid, "show_name": "1",
                                                          "comments": "Happy birthday,  Asha!"})
    _donation("DON-RAZORPAY-pm2", 1000, donor_name="Dev Sample")
    fr.link_from_notes("DON-RAZORPAY-pm2", "pm2", {"fundraiser": fid, "show_name": "", "comments": "Private note"})
    rows = fr._gift_rows([fid])[fid]
    sup = fr.supporters(rows)
    assert [(s["name"], s["message"]) for s in sup] == [("Priya", "Happy birthday, Asha!")]
    page = client.get(f"/give/f/{fid}").text
    assert "<q>Happy birthday, Asha!</q>" in page and "Private note" not in page   # hidden giver stays hidden
    import fundraiser_notify as fn
    gift = next(r for r in rows if r["donation_id"] == "DON-RAZORPAY-pm2")
    assert "Private note" in fn.gift_email(f, rows, gift)[1]                       # the organiser still sees it
    # a replay without the message keeps it
    fr.link("pm1", fid, "DON-RAZORPAY-pm1", True, "")
    assert fr.supporters(fr._gift_rows([fid])[fid])[0]["message"] == "Happy birthday, Asha!"


def test_dollar_checkout_carries_the_message(client, monkeypatch):
    f = _live(home="usa", goal_usd=5000, match_ratio_usd=1)
    seen = {}
    monkeypatch.setattr(giving, "_stripe", lambda m, p, data=None, params=None: seen.update(data or {}) or
                        {"client_secret": "cs_secret"})
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "publishable_key", lambda: "pk_test")
    client.post(f"/give/f/{f['fundraiser_id']}/checkout", json={"amount": "100", "comments": "Go team"})
    assert seen["metadata[comments]"] == "Go team"
    assert fr.on_stripe_session({"metadata": {"fundraiser": f["fundraiser_id"], "comments": "Go team"},
                                 "payment_intent": "pi_m"}, lambda *a, **k: {"data": []})
    with webdb._conn() as c:
        assert c.execute("SELECT message FROM fundraiser_gifts WHERE ref='pi_m'").fetchone()[0] == "Go team"


def test_required_fields_are_starred(client):
    f = _live()
    page = client.get(f"/give/f/{f['fundraiser_id']}").text
    star = fp.REQ
    for label in ("Your full name, as on your PAN", "Email", "PAN", "Address, with PIN code"):
        assert f">{label}{star}<" in page or f'class="f">{label}{star}' in page, label
    assert f"Mobile (optional){star}" not in page
    us = _live(title="US run", home="usa", goal_usd=1000)
    assert f"Full name{star}" not in client.get(f"/give/f/{us['fundraiser_id']}").text   # Stripe asks for it


def test_other_amount_is_a_button_that_opens_the_box(client):
    page = client.get(f"/give/f/{_live()['fundraiser_id']}").text
    assert fp.OTHER in page and 'class="presets" id="presets" style="--cols:4"' in page   # four amounts, one row
    assert "monthnote" not in page
    assert '<label class="f" id="otherbox" hidden><span>Your amount' in page


def test_messages_can_be_for_someone_other_than_the_organiser(client):
    f = _live(organiser_name="Ravi Example")
    assert "A message for Ravi (optional)" in client.get(f"/give/f/{f['fundraiser_id']}").text
    fr.update(f["fundraiser_id"], {"message_for": "Asha"}, "owner@avantifellows.org")
    page = client.get(f"/give/f/{f['fundraiser_id']}").text
    assert "A message for Asha (optional)" in page and "A message for Ravi" not in page
