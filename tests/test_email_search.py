"""Email search reads the donor emails the CRM already stores, never anyone's inbox."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

import email_search
from tests.conftest import PREVIEW_HTML, preview_js

ME = "asha@avantifellows.org"
_COLS = ("thread_id", "message_id", "ts", "is_sent", "viewing_user", "sender", "sender_name", "to_recipients",
         "cc_recipients", "subject", "snippet", "matched_account_ids")


@pytest.fixture()
def db(tmp_path, monkeypatch):
    import webdb
    path = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    webdb.ensure_schema()
    with webdb._conn() as c:
        c.execute(f"CREATE TABLE IF NOT EXISTS emails ({', '.join(x + ' TEXT' for x in _COLS)})")
        for aid, name, arch in (("ACC-EXAMPLE", "Example Foundation", ""), ("ACC-ACME", "Acme Trust", ""),
                                ("ACC-OLD", "Sample Corp", "1")):
            c.execute("INSERT INTO accounts (account_id, account_name, archived) VALUES (?,?,?)", (aid, name, arch))
    return webdb


def _mail(webdb, mid, accounts="ACC-EXAMPLE", subject="Scholarship report", box="ravi", ts="2026-12-01 09:00:00+00:00", **kw):
    row = {"thread_id": "t" + mid, "message_id": mid, "ts": ts, "is_sent": "0", "viewing_user": box,
           "sender": "donor@example.org", "sender_name": "Test Donor", "to_recipients": "team@example.com",
           "cc_recipients": "", "subject": subject, "snippet": "Please send the figures", "matched_account_ids": accounts, **kw}
    with webdb._conn() as c:
        c.execute(f"INSERT INTO emails ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))


def _subjects(q):
    return [e["subject"] for e in email_search.searchEmails(ME, q)["emails"]]


def test_an_email_that_matched_no_donor_is_never_found_or_counted(db):
    _mail(db, "m1")
    _mail(db, "m2", accounts="", subject="Scholarship: salary review")
    _mail(db, "m3", accounts=None, subject="Scholarship: a medical note")
    _mail(db, "m4", accounts="ACC-OLD", subject="Scholarship: archived donor")
    _mail(db, "m5", accounts="ACC-GONE", subject="Scholarship: deleted donor")
    r = email_search.searchEmails(ME, "scholarship")
    assert r["total"] == 1 and [e["subject"] for e in r["emails"]] == ["Scholarship report"]
    assert email_search.searchEmails(ME, "salary")["total"] == 0


def test_it_never_opens_gmail(db, monkeypatch):
    import email_common
    import email_engine
    import gmail_pull

    def no(*a, **k):
        raise AssertionError("opened a mailbox")
    monkeypatch.setattr(email_engine.EmailEngine, "search", no)
    monkeypatch.setattr(gmail_pull, "connect", no)
    monkeypatch.setattr(email_common, "discover_user_tokens", no)
    _mail(db, "m1")
    assert _subjects("scholarship") == ["Scholarship report"]


@pytest.mark.parametrize("q,hit", [
    ("SCHOLARSHIP figures", True), ("figures nothing", False), ("donor@example.org", True), ("Test Donor", True),
    ('"send the figures"', True), ('"figures the send"', False), ("team@example.com", True),
    ("100%", False), ("sch_larship", False), ("' OR 1=1 --", False)])
def test_every_word_must_be_there_and_symbols_are_plain_text(db, q, hit):
    _mail(db, "m1")
    assert bool(_subjects(q)) is hit


@pytest.mark.parametrize("q", ["", "  ", "a", '""', None])
def test_too_short_a_search_is_refused(db, q):
    with pytest.raises(ValueError, match="two letters"):
        email_search.searchEmails(ME, q)


def test_copies_in_several_inboxes_are_one_result_linked_only_from_your_own(db):
    _mail(db, "m1", box="ravi")
    r = email_search.searchEmails(ME, "scholarship")
    assert r["total"] == 1 and r["emails"][0]["link"] == ""     # someone else's copy: the link would not open
    _mail(db, "m2", box="asha")
    r = email_search.searchEmails(ME, "scholarship")
    assert r["total"] == 1 and r["emails"][0]["link"].endswith("/m2")


def test_newest_first_with_its_live_donors_and_a_cap(db, monkeypatch):
    monkeypatch.setattr(email_search, "LIMIT", 2)
    for i in (1, 3, 2):
        _mail(db, f"m{i}", accounts="ACC-EXAMPLE,ACC-OLD,ACC-ACME", subject=f"Report {i}", ts=f"2026-12-0{i} 09:00:00+00:00",
              snippet="It&#39;s ready")
    r = email_search.searchEmails(ME, "report")
    assert r["total"] == 3 and [e["subject"] for e in r["emails"]] == ["Report 3", "Report 2"]
    assert [a["name"] for a in r["emails"][0]["accounts"]] == ["Example Foundation", "Acme Trust"]
    assert r["emails"][0]["snippet"] == "It's ready"


def test_no_email_table_yet_is_an_empty_answer(db):
    with db._conn() as c:
        c.execute("DROP TABLE emails")
    assert email_search.searchEmails(ME, "report") == {"query": "report", "total": 0, "emails": []}


def test_the_old_inbox_search_is_gone():
    import server
    assert "searchEmails" in server.RPC and not {"startEmailSearch", "getEmailSearch"} & set(server.RPC)
    assert "startEmailSearch" not in PREVIEW_HTML.read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_results_escape_what_an_email_says():
    m = {"ts": "2026-12-01 09:00", "sender": "<b>x</b>", "to": "t@example.org", "subject": "<img src=x>", "snippet": "<script>",
         "accounts": [{"id": "ACC-EXAMPLE", "name": "A & B"}], "link": ""}
    js = (preview_js("function esc(") + "\n" + preview_js("function aesc(") + "\n" + preview_js("function _esRows(")
          + f"\nconsole.log(_esRows({json.dumps([m])}));")
    h = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    assert not re.search(r"<(img|script|b)\b", h) and "Example" not in h and "A &amp; B" in h and "Open in Gmail" not in h
