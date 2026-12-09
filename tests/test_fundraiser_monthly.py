"""Fundraiser pages, 5 Dec 2026: the team's preview link before approval, each page's own gift
amounts, and monthly gifts (Razorpay / Stripe subscriptions) counted on the page. Razorpay and
Stripe are faked."""
import pytest

import fundraiser_notify as fn
import fundraiser_page as fp
import fundraisers as fr
import giving
import giving_india as gi
import webdb
from apierrors import UserError
from test_fundraisers import DONOR, _approvers, _donation, _live, client, db  # noqa: F401  (fixtures)


def _pending(**kw):
    return fr.create({"title": "Ravi's run", "organiser_name": "Ravi P", "goal_inr": 50000, **kw}, by="x")


# ------------------------------------------------------------------ preview
def test_a_pending_page_previews_with_its_key_and_takes_no_gifts(client):
    f = _pending(story="Running 21 km for Avanti.")
    fid, key = f["fundraiser_id"], f["preview_key"]
    assert key and len(key) >= 16
    assert "isn't open yet" in client.get(f"/give/f/{fid}").text                  # the public address
    assert "isn't open yet" in client.get(f"/give/f/{fid}?preview=wrong").text
    page = client.get(f"/give/f/{fid}?preview={key}")
    assert page.status_code == 200 and page.headers["x-robots-tag"] == "noindex"
    assert "<b>Preview.</b>" in page.text and "Running 21 km for Avanti." in page.text
    assert "Gifts open once the page is approved" in page.text and 'id="go" disabled' in page.text
    assert client.post(f"/give/f/{fid}/checkout", json={**DONOR, "citizen": "yes", "amount": "2500"}).status_code == 400
    fr.set_status(fid, "live", "x")                                               # live: the page itself
    assert "<b>Preview.</b>" not in client.get(f"/give/f/{fid}?preview={key}").text


def test_the_crm_gets_a_preview_link_only_before_approval(db):
    f = _pending()
    fid = f["fundraiser_id"]
    with webdb._conn() as c:                                       # a page from before previews
        c.execute("UPDATE fundraisers SET preview_key = NULL WHERE fundraiser_id = ?", (fid,))
    got = fr.getFundraiser("x", fid)
    key = fr.get(fid)["preview_key"]
    assert key and got["preview_url"].endswith(f"/give/f/{fid}?preview={key}")
    assert fr.getFundraiser("x", fid)["preview_url"] == got["preview_url"]   # made once, then kept
    fr.set_status(fid, "live", "x")
    assert fr.getFundraiser("x", fid)["preview_url"] == ""


def test_a_rejected_page_still_previews_for_the_team_but_is_otherwise_gone(client):
    f = _pending()
    fr.set_status(f["fundraiser_id"], "rejected", "x")
    assert client.get(f"/give/f/{f['fundraiser_id']}").status_code == 404
    assert client.get(f"/give/f/{f['fundraiser_id']}?preview={f['preview_key']}").status_code == 200


def test_preview_shows_the_photo_only_with_the_key(client):
    import base64
    import io
    from PIL import Image
    f = _pending()
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (1, 2, 3)).save(buf, "PNG")
    fr.save_photo(f["fundraiser_id"], "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())
    fid, key = f["fundraiser_id"], f["preview_key"]
    assert client.get(f"/give/f/{fid}/photo").status_code == 404
    p = client.get(f"/give/f/{fid}/photo?preview={key}")
    assert p.status_code == 200 and "no-store" in p.headers["cache-control"]
    assert f"/give/f/{fid}/photo?v=" in client.get(f"/give/f/{fid}?preview={key}").text


# ------------------------------------------------------------------ amounts
def test_amounts_parse_within_what_the_checkout_takes():
    assert fp.parse_amounts("1000, 2500 ; ₹5000 1000,", "india", "once") == [1000, 2500, 5000]
    assert fp.parse_amounts("$25,50,100", "usa", "month") == [25, 50, 100]
    assert fp.parse_amounts("", "usa", "once") == []
    for bad in ("50", "abc", "2,500", "1000, 600000", "100 200 300 400 500 600 700"):
        with pytest.raises(UserError):
            fp.parse_amounts(bad, "india", "once")
    with pytest.raises(UserError):
        fp.parse_amounts("2,00,000", "india", "month")               # above the monthly maximum


def test_a_page_sets_its_own_amounts_and_the_second_is_picked(client):
    f = _live(amounts="₹500, 1500, 3000")
    assert f["amounts"] == "500, 1500, 3000"                       # stored tidy
    page = client.get(f"/give/f/{f['fundraiser_id']}").text
    assert 'data-v="1500" aria-pressed="true"' in page and "Give ₹1,500" in page
    assert 'data-v="2500"' not in page                             # the charity's buttons are gone
    with pytest.raises(UserError):
        fr.update(f["fundraiser_id"], {"amounts": "5"}, "x")


def test_blank_amounts_follow_the_charitys_page_content(client):
    f = _live()
    assert 'data-v="2500" aria-pressed="true"' in client.get(f"/give/f/{f['fundraiser_id']}").text
    with webdb._conn() as c:
        fp.ensure_tables()
        c.execute("INSERT INTO fundraiser_pitch (home, key, value) VALUES ('india', 'amounts_once', '700, 1400')")
    assert 'data-v="1400" aria-pressed="true"' in client.get(f"/give/f/{f['fundraiser_id']}").text
    assert 'data-v="1400" aria-pressed="true"' in client.get("/give/home/india").text   # the donate page too


def test_page_content_checks_amounts(db, _approvers):
    with pytest.raises(UserError):
        fp.saveFundraiserPitch("owner@avantifellows.org", "usa", {"amounts_once": "2, 50"})
    with pytest.raises(UserError):
        fp.saveFundraiserPitch("owner@avantifellows.org", "usa", {"amounts_once": ""})
    got = fp.saveFundraiserPitch("owner@avantifellows.org", "usa", {"amounts_month": "$10, 20"})
    assert next(x for x in got["fields"] if x["key"] == "amounts_month")["value"] == "10, 20"


# ------------------------------------------------------------------ monthly
def test_monthly_is_offered_only_when_the_page_turns_it_on(client, monkeypatch):
    monkeypatch.setattr(gi, "RECURRING", True)
    old = _live()                                                  # pages from before: one-time only
    with webdb._conn() as c:
        c.execute("UPDATE fundraisers SET monthly = NULL WHERE fundraiser_id = ?", (old["fundraiser_id"],))
    assert 'id="freq"' not in client.get(f"/give/f/{old['fundraiser_id']}").text
    r = client.post(f"/give/f/{old['fundraiser_id']}/checkout",
                    json={**DONOR, "citizen": "yes", "amount": "1000", "frequency": "month"})
    assert r.status_code == 400 and "one-time" in r.json()["error"]
    new = _live(title="Monthly run")                               # new pages: on
    assert new["monthly"] == "1"
    page = client.get(f"/give/f/{new['fundraiser_id']}").text
    assert 'id="freq"' in page and '"month": [500, 1000, 2500, 5000]' in page


def test_rupee_monthly_is_a_subscription_carrying_the_page(client, monkeypatch):
    monkeypatch.setattr(gi, "RECURRING", True)
    f = _live()
    calls = []

    def rzp(m, p, b=None):
        calls.append((m, p, b))
        return {"id": "plan_1"} if p == "/plans" else {"id": "sub_1"}
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_x", "secret"))
    monkeypatch.setattr(gi, "_rzp", rzp)
    r = client.post(f"/give/f/{f['fundraiser_id']}/checkout",
                    json={**DONOR, "citizen": "yes", "amount": "1000", "frequency": "month", "show_name": "1"})
    assert r.status_code == 200, r.text
    sub = next(b for m, p, b in calls if p == "/subscriptions")
    assert sub["notes"]["fundraiser"] == f["fundraiser_id"] and sub["notes"]["giving_frequency"] == "month"
    assert r.json()["subscription_id"] == "sub_1" and "order_id" not in r.json()


def test_rupee_pages_offer_no_monthly_until_razorpay_subscriptions_is_on(client, monkeypatch):
    monkeypatch.setattr(gi, "RECURRING", False)
    calls = []
    monkeypatch.setattr(gi, "_rzp", lambda *a: calls.append(a) or {})
    f = _live(title="Monthly run")
    assert f["monthly"] == "1"                                     # the page asks for monthly…
    assert 'id="freq"' not in client.get(f"/give/f/{f['fundraiser_id']}").text   # …but none is shown
    assert 'id="freq"' not in client.get("/give/home/india").text
    r = client.post(f"/give/f/{f['fundraiser_id']}/checkout",
                    json={**DONOR, "citizen": "yes", "amount": "1000", "frequency": "month"})
    assert r.status_code == 400 and "one-time" in r.json()["error"] and calls == []


def test_each_rupee_month_counts_the_giver_is_listed_once_and_emailed_once(db, monkeypatch):
    f = _live(organiser_email="ravi@example.com", show_supporters="1", ends_on="2026-12-31")
    fid = f["fundraiser_id"]
    sent = []
    monkeypatch.setattr(fn, "_send", lambda f, subject, body: sent.append(subject) or True)
    notes = {**gi._notes({**DONOR}, "month"), "fundraiser": fid, "show_name": "1"}
    for pid, day in (("pay_m1", "2026-12-02"), ("pay_m2", "2027-01-02")):
        _donation(f"DON-RAZORPAY-{pid}", 1000, date=day)
        assert fr.link_from_notes(f"DON-RAZORPAY-{pid}", pid, {**notes, "subscription": "sub_1"})
        fn.on_gift(f"DON-RAZORPAY-{pid}")
    rows = fr._gift_rows([fid])[fid]
    t = fr.totals(f, rows)["INR"]
    assert t["raised"] == 1000 and t["donors"] == 1                # January is after the last day
    fr.update(fid, {"ends_on": ""}, "x")
    t = fr.totals(fr.get(fid), rows)["INR"]
    assert t["raised"] == 2000 and t["donors"] == 2                # with no last day, every month counts
    sup = fr.supporters(rows)
    assert len(sup) == 1 and sup[0]["monthly"]
    assert len(sent) == 1 and sent[0].endswith("₹1,000 a month")


def test_dollar_monthly_subscription_ties_every_charge_through_its_customer(client, monkeypatch):
    f = _live(home="usa", goal_usd=5000)
    fid = f["fundraiser_id"]
    seen = {}
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "publishable_key", lambda: "pk_test")
    monkeypatch.setattr(giving, "_stripe", lambda m, p, data=None, params=None: seen.update(data or {}) or
                        {"client_secret": "cs_secret"})
    r = client.post(f"/give/f/{fid}/checkout", json={"amount": "25", "frequency": "month", "show_name": "1"})
    assert r.status_code == 200, r.text
    assert seen["mode"] == "subscription" and seen["subscription_data[metadata][fundraiser]"] == fid
    assert seen["line_items[0][price_data][recurring][interval]"] == "month"
    assert not any(k.startswith("payment_intent_data") for k in seen)   # Stripe refuses those on a subscription

    def charge(n):
        return {"id": f"ch_{n}", "payment_intent": f"pi_{n}", "status": "succeeded", "paid": True, "amount": 2500,
                "amount_refunded": 0, "created": 1764547200 + n * 2_600_000, "currency": "usd", "invoice": f"in_{n}",
                "payment_method_details": {"type": "card"}, "billing_details": {"name": "Sam Lee", "email": "s@e.test"},
                "customer": {"id": "cus_9", "metadata": {}}}
    charges = {"ch_1": charge(1), "ch_2": charge(2)}

    def fake(method, path, data=None, params=None):
        if path.startswith("/charges/"):
            return charges[path.split("/")[-1]]
        if path == "/charges":
            return {"data": [charges["ch_1"]] if (params or {}).get("customer") == "cus_9" else []}
        return {}
    monkeypatch.setattr(giving, "_stripe", fake)
    giving.handle_event({"type": "charge.succeeded", "data": {"object": {"id": "ch_1"}}})   # first month, before the session
    giving.handle_event({"type": "checkout.session.completed", "data": {"object": {
        "metadata": {"source": "crm-give", "fundraiser": fid, "show_name": "1", "giving_frequency": "month"},
        "mode": "subscription", "subscription": "sub_9", "customer": "cus_9", "payment_intent": None}}})
    giving.handle_event({"type": "charge.succeeded", "data": {"object": {"id": "ch_2"}}})   # the next month
    rows = fr._gift_rows([fid])[fid]
    assert {r["donation_id"] for r in rows} == {"DON-STRIPE-ch_1", "DON-STRIPE-ch_2"}
    assert {r["sub"] for r in rows} == {"sub_9"}
    assert fr.totals(fr.get(fid), rows)["USD"]["raised"] == 50


def test_the_donate_pages_offer_monthly_when_the_charity_has_monthly_amounts(client, db, _approvers):
    assert 'id="freq"' in client.get("/give/home/usa").text
    fp.saveFundraiserPitch("owner@avantifellows.org", "usa", {"amounts_month": ""})
    assert 'id="freq"' not in client.get("/give/home/usa").text
