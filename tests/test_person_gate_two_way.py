"""The contact gate turned away people we were actually corresponding with.

A donor (Oct 2026): a call with the owner, ACH/Zelle details from a staff member, a Zelle gift to
AF USA — and no contact. The participant rule counted only outside humans (him: 1), so the
thread went to the LLM, which read a personal Gmail as "not work" and the verdict was cached
for good. 369 people were rejected that way; not one personal mailbox had ever been kept.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from tests.conftest import USER  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import calendar_ingest  # noqa: E402
import contact_rescreen  # noqa: E402
import link_profiles  # noqa: E402
import person_gate  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402

DONOR = "donorperson1999@gmail.example.com"


def _thread():
    """The real shape of the thread: him writing in, then several of us replying to him."""
    return pd.DataFrame([
        {"ts": "2026-10-05 08:17:21+00:00", "sender": f'"Ravi Test" <{DONOR}>',
         "to_recipients": '"Asha Example" <partnerships@avantifellows.org>', "cc_recipients": "",
         "subject": "Re: Avanti Connect"},
        {"ts": "2026-10-06 04:28:18+00:00", "sender": "info@avantifellows.org",
         "to_recipients": f'"Ravi Test" <{DONOR}>',
         "cc_recipients": '"Eshan Wadiaahu" <social@avantifellows.org>', "subject": "Re: Avanti Connect"},
        # someone who only ever wrote IN to us, never answered — no two-way signal
        {"ts": "2026-10-06 05:00:00+00:00", "sender": "stranger@gmail.example.com",
         "to_recipients": "partnerships@avantifellows.org", "cc_recipients": "", "subject": "Avanti Connect"},
    ]).assign(ts=lambda d: [datetime.now(timezone.utc).isoformat()] * len(d))


def test_collect_candidates_marks_who_we_wrote_to():
    c = link_profiles.collect_candidates(_thread(), set(), since_days=30)
    assert c[DONOR]["we_wrote"] is True
    assert c[DONOR]["participants"] == 1          # the old floor would have deferred him
    assert c["stranger@gmail.example.com"]["we_wrote"] is False


def test_two_way_is_judged_not_waved_through():
    # A keyword pass on "we wrote to them" let in payroll vendors ("Re: PF matter of Avanti
    # Fellows") with the donors, so a 1-outsider two-way thread goes to the LLM, flagged.
    assert person_gate.rule_verdict(DONOR, 1, "Re: Avanti Connect", we_wrote=True) == \
        (None, "rule:two-way")
    assert person_gate.rule_verdict("rajesh@sgcservices.example.com", 1, "Re: PF matter of Avanti Fellows",
                                    we_wrote=True)[0] is None
    # two-way does not override the non-person or not-work rules
    assert person_gate.rule_verdict("hr@sattva.example.in", 1, "Grant proposal", we_wrote=True)[0] is False
    assert person_gate.rule_verdict(DONOR, 1, "Your order has shipped", we_wrote=True)[0] is False


def test_the_llm_is_told_about_two_way_contact_and_what_work_means(monkeypatch):
    import llm_utils
    seen = {}
    monkeypatch.setattr(llm_utils, "llm_complete", lambda sys_, prompt, **kw: seen.setdefault("p", prompt) and "[]")
    person_gate.ask_llm([{"email": DONOR, "name": "Ravi Test", "text": "Re: Avanti Connect", "we_wrote": True}])
    p = seen["p"]
    assert "our staff wrote to or met them directly" in p
    assert "NOT evidence" in p and "gmail.com" in p          # a personal mailbox is fine
    assert "vendors" in p and "students" in p and "job applicants" in p


@pytest.fixture
def gate_db(tmp_path, monkeypatch):
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(tmp_path / "crm.sqlite"))
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "crm.sqlite"), raising=False)
    webdb.ensure_schema()
    ignored = []
    import ignore_list
    monkeypatch.setattr(ignore_list, "add_email", ignored.append)
    return ignored


def _seed_not_work(email, days_ago=1):
    person_gate.remember(webdb, email, False,
                         "llm:person=True,work=False (Personal Gmail address)", "llm", ignore=False)
    at = (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M")
    with webdb._conn() as c:
        c.execute("UPDATE person_checks SET checked_at=? WHERE email=?", (at, email))


def test_a_not_work_verdict_reached_without_two_way_evidence_is_reasked(gate_db, monkeypatch):
    calls = []

    def llm(batch):
        calls.append([(b["email"], b["we_wrote"]) for b in batch])
        return {b["email"]: {"is_person": True, "work": True, "why": "donor call"} for b in batch}
    monkeypatch.setattr(person_gate, "ask_llm", llm)
    _seed_not_work(DONOR)                       # the Oct 6 verdict, judged blind
    info = {"name": "Ravi Test", "participants": 1, "text": "Re: Avanti Connect", "we_wrote": True}
    keep, _ = person_gate.screen({DONOR: info}, webdb=webdb)
    assert calls == [[(DONOR, True)]] and DONOR in keep
    assert person_gate.cached_verdicts(webdb)[DONOR]["reason"].endswith("[two-way]")
    # a verdict already reached WITH the evidence is not re-asked every night
    calls.clear()
    with webdb._conn() as c:
        c.execute("UPDATE person_checks SET is_person='', reason=? WHERE email=?",
                  ("llm:person=True,work=False (vendor) [two-way]", DONOR))
    person_gate.screen({DONOR: info}, webdb=webdb)
    assert calls == []


def test_a_fresh_not_work_rejection_stands_and_a_stale_one_is_reasked(gate_db, monkeypatch):
    asked = []
    monkeypatch.setattr(person_gate, "ask_llm", lambda b: asked.extend(x["email"] for x in b) or {})
    _seed_not_work("a@gmail.example.com", days_ago=1)
    _seed_not_work("b@gmail.example.com", days_ago=person_gate.RECHECK_DAYS + 1)
    info = {"name": "", "participants": 1, "text": "Hello", "we_wrote": False}
    _, rej = person_gate.screen({"a@gmail.example.com": info, "b@gmail.example.com": info}, webdb=webdb)
    assert rej["a@gmail.example.com"].startswith("cached:")
    assert asked == ["b@gmail.example.com"]


def test_only_a_non_person_is_ignore_listed(gate_db, monkeypatch):
    monkeypatch.setattr(person_gate, "ask_llm", lambda b: {
        "p@gmail.example.com": {"is_person": True, "work": False, "why": "personal"},
        "news@brand.example.com": {"is_person": False, "work": False, "why": "campaign"}})
    info = {"name": "", "participants": 3, "text": "Hello"}
    person_gate.screen({"p@gmail.example.com": info, "news@brand.example.com": info}, webdb=webdb)
    assert gate_db == ["news@brand.example.com"]


def test_a_personal_guest_who_is_the_only_outsider_becomes_a_contact(crm_full, monkeypatch):
    monkeypatch.setattr(person_gate, "screen", lambda cands, webdb=None: (
        {e: "test" for e, c in cands.items() if c["we_wrote"]}, {}))
    ev = {"id": "X", "summary": "Avanti Connect", "start": "2026-10-06T03:00:00+00:00",
          "end": "2026-10-06T03:30:00+00:00",
          "attendees": [{"email": USER}, {"email": "contact@avantifellows.org"},
                        {"email": DONOR, "name": "Ravi Test"}]}
    res = calendar_ingest.contacts_from_events("system", [ev])
    assert res["contacts_added"] == 1
    assert any((c.get("primary_email") or "").lower() == DONOR for c in webdb.rows("contacts"))


def test_rescreen_dry_run_lists_and_apply_creates(crm_full, monkeypatch):
    _seed_not_work(DONOR)
    _seed_not_work("stranger@gmail.example.com")
    real_rows = server._rows
    monkeypatch.setattr(server, "_rows", lambda t: _thread().to_dict("records") if t == "emails" else real_rows(t))
    monkeypatch.setattr(server, "_is_admin", lambda u: True)

    dry = contact_rescreen.rescreenRejectedContacts("system")
    # only the person we wrote to is up for review; the one-way stranger is not
    assert dry["review"] == 1 and dry["created"] == 0 and dry["rows"][0].startswith(DONOR)
    assert not any((c.get("primary_email") or "").lower() == DONOR for c in webdb.rows("contacts"))

    with pytest.raises(ValueError):             # nothing is created wholesale
        contact_rescreen.rescreenRejectedContacts("system", apply=True)
    done = contact_rescreen.rescreenRejectedContacts(
        "system", emails=[DONOR, "stranger@gmail.example.com"], apply=True)
    assert done["created"] == 1 and done["not_in_review"] == ["stranger@gmail.example.com"]
    assert any((c.get("primary_email") or "").lower() == DONOR for c in webdb.rows("contacts"))
    assert person_gate.cached_verdicts(webdb)[DONOR]["is_person"] is True
    # idempotent: he is a contact now, so a second run creates nothing
    assert contact_rescreen.rescreenRejectedContacts("system", emails=[DONOR], apply=True)["created"] == 0
