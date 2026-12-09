"""Organiser emails (fundraiser_notify.py): one per gift, sent once; the evening summary; and
nothing for a page without an organiser email. Gmail is faked."""
from datetime import datetime, timezone

import pytest

import fundraiser_notify as fn
import fundraiser_page as fp
import fundraisers as fr
from test_fundraisers import _donation, _live, db, _approvers  # noqa: F401  (fixtures)


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(fn, "_send", lambda f, subject, body: out.append((f["organiser_email"], subject, body)) or True)
    return out


def _gift(fid, did, amount, name="Priya Sharma"):
    _donation(did, amount, donor_name=name)
    fr.link(did.replace("DON-RAZORPAY-", ""), fid, did, show_name=False)


def test_each_gift_emails_the_organiser_once(db, sent):
    f = _live(organiser_email="asha@example.com")
    _gift(f["fundraiser_id"], "DON-RAZORPAY-p1", 2500)
    assert fn.on_gift("DON-RAZORPAY-p1") is True
    assert fn.on_gift("DON-RAZORPAY-p1") is False          # a webhook replay sends nothing
    to, subject, body = sent[0]
    assert to == "asha@example.com" and subject == "New gift to Asha's birthday: ₹2,500"
    assert "<b>Priya Sharma</b> gave <b>₹2,500</b>" in body
    assert "adds another ₹2,500" in body and "Raised ₹2,500, matched ₹2,500, total ₹5,000" in body
    assert "ABCDE" not in body and "@" not in body.replace('href="', "")


def test_no_organiser_email_no_emails(db, sent):
    f = _live()
    _gift(f["fundraiser_id"], "DON-RAZORPAY-p1", 2500)
    assert fn.on_gift("DON-RAZORPAY-p1") is False and not sent
    assert "is told your name" not in fp.page_html(f, [], fr.totals(f, []), [], "", False, "")


def test_give_form_tells_donors_the_organiser_sees_their_name(db):
    f = _live(organiser_email="asha@example.com")
    html = fp._give(f, fr.totals(f, []), "india")
    assert "Asha K is told your name and the amount, so they can thank you." in html


def test_evening_summary_once_a_day_and_retries_failed_gift_emails(db, monkeypatch):
    f = _live(organiser_email="asha@example.com")
    fid = f["fundraiser_id"]
    _gift(fid, "DON-RAZORPAY-p1", 2500)
    _gift(fid, "DON-RAZORPAY-p2", 1000, name="Dev Sample")
    out = []
    monkeypatch.setattr(fn, "_send", lambda f, s, b: out.append(s) or True)
    morning = datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc)      # 09:30 IST
    evening = datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc)     # 18:30 IST
    with fn.webdb._conn() as c:                                     # both linked that morning
        c.execute("UPDATE fundraiser_gifts SET created_at = '2026-12-01 03:00'")
    r = fn.run(morning)
    assert r == {"gift_emails": 2, "summaries": 0}                     # both retried, no summary yet
    r = fn.run(evening)
    assert r == {"gift_emails": 0, "summaries": 1}
    assert out[-1] == "Today on Asha's birthday: 2 gifts, ₹3,500"
    assert fn.run(evening) == {"gift_emails": 0, "summaries": 0}      # once a day


def test_team_is_copied_as_on_receipts():
    import receipts
    us = fn.team_cc({"home": "usa"}, "owner@avantifellows.org")
    assert "grants@avantifellowsusa.org" in us and "owner@avantifellows.org" not in us   # not the sender
    import org_config
    with org_config.override(india_cc="partnerships@avantifellows.org, fr@example.org"):
        assert fn.team_cc({"home": "india"}, "owner@avantifellows.org") == \
            "partnerships@avantifellows.org, fr@example.org"
    assert set(fn.team_cc({"home": "usa"}).split(", ")) == {a.strip() for a in receipts.CC_EMAIL.split(",")}


def test_an_appeal_the_team_runs_reads_as_its_own(db):
    """No organiser name = the team's own appeal (the public form requires one): a tagline instead
    of "For …", "What your gift supports" above the give form, the rest of the story after it, and
    the team does the thanking."""
    f = _live(organiser_name="", organiser_email="team@example.org", home="usa")
    html = fp.page_html(f, [], fr.totals(f, []), [], "", False, "")
    assert '<p class="by">Support free coaching for students from low-income families in India.</p>' in html
    assert "For Avanti Fellows USA" not in html and "Organised by" not in html
    top, form, story = (html.index('<div class="hometop">'), html.index('id="give"'),
                        html.index(fp.pitch("usa")["story_heading"]))
    assert top < form < story
    assert html.count('class="eyebrow"') == 1          # "What your gift supports" once, not again below
    assert "Our team sees your name and the amount, so we can thank you." in html
    assert "The organiser is told" not in html


def test_an_organisers_page_keeps_its_layout(db):
    f = _live(organiser_email="asha@example.com")
    html = fp.page_html(f, [], fr.totals(f, []), [], "", False, "")
    assert "Organised by <b>Asha K</b> for" in html and '<div class="hometop">' not in html
    assert html.index('id="give"') < html.index('class="eyebrow"')   # the pitch, gift line first, after the form
