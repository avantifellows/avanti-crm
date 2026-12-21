"""The Giving sheet's Last interaction counts notes, email and WhatsApp (FR call, 21 Dec 2026).

It read only the activity feed's inbound emails and held meetings, so an account the team had
called (and written up) or messaged on WhatsApp read "never". What we sent with no reply still
does not count.
"""
import giving_history
import last_heard

from tests.conftest import USER  # noqa: E402


def _seed(webdb):
    now = webdb.now_iso()
    for aid, name in (("ACC-ACME", "Acme Trust"), ("ACC-EXF", "Example Foundation"), ("ACC-SMP", "Sample Corp")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": "Foundation",
                                  "created_by": "t", "created_at": now})
    webdb.insert("contacts", {"contact_id": "C-RAVI", "account": "Sample Corp, Example Foundation",
                              "full_name": "Ravi Test", "created_by": "t", "created_at": now})
    with webdb._conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS account_events (event_id TEXT, account_id TEXT, ts TEXT, source TEXT, "
                  "channel TEXT, author TEXT, content TEXT, ref_id TEXT, mailbox TEXT)")
        ev = [("e1", "ACC-ACME", "2026-12-10T09:00:00+00:00", "whatsapp", "Asha Example"),
              ("e2", "ACC-ACME", "2026-12-15T09:00:00+00:00", "whatsapp", last_heard.SENT),   # ours: no
              ("e3", "ACC-ACME", "2026-12-16T09:00:00+00:00", "email", last_heard.SENT),      # ours: no
              ("e4", "ACC-ACME", "2026-12-17T09:00:00+00:00", "discord", "someone"),          # internal: no
              ("e5", "ACC-EXF", "2026-11-01T09:00:00+00:00", "email", "Asha Example")]
        c.executemany("INSERT INTO account_events (event_id, account_id, ts, source, author) VALUES (?,?,?,?,?)", ev)
    webdb.insert("donor_notes", {"account_id": "ACC-EXF", "ts": "2026-12-05 10:00", "user": "rt@example.org",
                                 "note": "Call: they will review in January"})
    webdb.insert("donor_notes", {"account_id": "ACC-EXF", "ts": "2026-12-20 10:00", "user": "email-scan",
                                 "note": "Last email 2026-12-20 (staff inbox)"})          # a job's note: no
    webdb.insert("contact_notes", {"contact_id": "C-RAVI", "ts": "2026-12-08T10:00:00", "user": "rt@example.org",
                                   "note": "Met at the event"})
    webdb.rows_cache_clear()


def test_notes_whatsapp_and_email_from_them_count_and_ours_do_not(crm_full):
    import webdb
    _seed(webdb)
    a = giving_history.getGivingHistory(USER, ["ACC-ACME", "ACC-EXF", "ACC-SMP"])["accounts"]
    assert (a["ACC-ACME"]["last_heard"], a["ACC-ACME"]["last_heard_from"]) == ("2026-12-10", "whatsapp")
    assert (a["ACC-EXF"]["last_heard"], a["ACC-EXF"]["last_heard_from"]) == ("2026-12-08", "note"), \
        "a note on one of its contacts counts, and beats the account note and an older email"
    assert (a["ACC-SMP"]["last_heard"], a["ACC-SMP"]["last_heard_from"]) == ("2026-12-08", "note"), \
        "a contact on two accounts counts for both"


def test_accounts_outside_the_list_are_left_out(crm_full):
    import webdb
    _seed(webdb)
    assert set(last_heard.latest({"ACC-EXF"}, {"C-RAVI": ["ACC-SMP", "ACC-EXF"]})) == {"ACC-EXF"}


def test_no_tables_no_crash(crm_full):
    assert last_heard.latest(set(), {}) == {}
