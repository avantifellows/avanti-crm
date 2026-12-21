"""A linked contact's email history reaches the account at once, not at night (FR call, 21 Dec 2026).

Linking a contact only rewrote contacts.account; its mail reached the account page after the
nightly re-match. email_rekey does that contact's `email:` pass right away, by the nightly rule.
"""
import email_rekey

from tests.conftest import USER  # noqa: E402

EMAIL_COLS = ["thread_id", "message_id", "ts", "is_sent", "viewing_user", "sender", "sender_name", "to_recipients",
              "cc_recipients", "subject", "snippet", "labels", "matched_account_ids", "matched_account_names",
              "match_reasons", "n_matches", "pulled_at"]
EVENT_COLS = ["event_id", "account_id", "ts", "source", "channel", "author", "content", "ref_id", "mailbox"]


def _email(mid, sender, to="", cc="", sent=0, matched="", reasons=""):
    return {"thread_id": "T-" + mid, "message_id": mid, "ts": "2026-12-01 09:00:00+00:00", "is_sent": sent,
            "viewing_user": "rt", "sender": sender, "sender_name": "" if sent else "Asha Example",
            "to_recipients": to, "cc_recipients": cc, "subject": "Proposal", "snippet": "Thanks for the call",
            "labels": "", "matched_account_ids": matched, "matched_account_names": "", "match_reasons": reasons,
            "n_matches": len([m for m in matched.split(",") if m]), "pulled_at": ""}


def _seed(webdb):
    now = webdb.now_iso()
    for aid, name in (("ACC-ACME", "Acme Trust"), ("ACC-EXF", "Example Foundation")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": "Foundation",
                                  "created_by": "t", "created_at": now})
    webdb.insert("contacts", {"contact_id": "C-ASHA", "full_name": "Asha Example", "account": "",
                              "primary_email": "asha@example.org", "other_emails": "asha.alt@example.net",
                              "created_by": "t", "created_at": now})
    with webdb._conn() as c:
        c.execute("DROP TABLE IF EXISTS emails")
        c.execute(f"CREATE TABLE emails ({', '.join(EMAIL_COLS)})")
        c.execute("DROP TABLE IF EXISTS account_events")
        c.execute(f"CREATE TABLE account_events ({', '.join(EVENT_COLS)})")
        rows = [_email("m1", "asha@example.org", to="rt@avantifellows.org"),
                _email("m2", "rt@avantifellows.org", to='"Asha Example" <asha.alt@example.net>', sent=1),
                _email("m3", "someone@example.com", cc="ASHA@example.org", matched="ACC-EXF", reasons="domain:x"),
                _email("m4", "asha@example.org.evil.test", to="rt@avantifellows.org"),   # a lookalike: no
                _email("m5", "other@example.com", to="rt@avantifellows.org")]            # not hers: no
        for r in rows:
            c.execute(f"INSERT INTO emails ({', '.join(EMAIL_COLS)}) VALUES ({', '.join('?' * len(EMAIL_COLS))})",
                      [r[k] for k in EMAIL_COLS])


def _emails(webdb):
    return {r["message_id"]: r for r in webdb.rows("emails")}


def test_assigning_a_contact_files_its_mail_under_the_account_now(crm_full):
    import server
    import webdb
    _seed(webdb)
    res = server.assignContact(USER, "C-ASHA", "Acme Trust")
    assert res["ok"] and res["emails"] == 3
    em = _emails(webdb)
    assert em["m1"]["matched_account_ids"] == "ACC-ACME" and em["m1"]["n_matches"] == 1
    assert em["m1"]["matched_account_names"] == "Acme Trust"
    assert em["m2"]["match_reasons"] == "email:asha.alt@example.net", "a display name and other_emails count"
    assert em["m3"]["matched_account_ids"] == "ACC-ACME,ACC-EXF", "an existing match is kept"
    assert em["m3"]["match_reasons"] == "domain:x; email:asha@example.org"
    assert em["m4"]["matched_account_ids"] == "" and em["m5"]["matched_account_ids"] == ""
    ev = {e["event_id"]: e for e in webdb.rows("account_events")}
    assert set(ev) == {"email:ACC-ACME:m1", "email:ACC-ACME:m2", "email:ACC-ACME:m3"}
    assert ev["email:ACC-ACME:m1"]["author"] == "Asha Example"
    assert ev["email:ACC-ACME:m2"]["author"] == email_rekey.SENT_AUTHOR
    assert ev["email:ACC-ACME:m1"]["ts"] == "2026-12-01T09:00:00+00:00"
    assert ev["email:ACC-ACME:m1"]["channel"] == "thread:T-m1" and ev["email:ACC-ACME:m1"]["mailbox"] == "rt"
    assert ev["email:ACC-ACME:m1"]["content"] == "Proposal — Thanks for the call"


def test_running_it_twice_adds_nothing(crm_full):
    import server
    import webdb
    _seed(webdb)
    server.assignContact(USER, "C-ASHA", "Acme Trust")
    assert email_rekey.rekey("C-ASHA") == 0
    assert len(webdb.rows("account_events")) == 3


def test_the_nightly_owner_rule_decides_the_account(crm_full):
    """build_email_map files an address under the contact's FIRST account; so does this, or
    tonight's run would move the mail back."""
    import server
    import webdb
    _seed(webdb)
    webdb.update_fields("contacts", "contact_id", "C-ASHA", {"account": "Example Foundation"})
    server.assignContact(USER, "C-ASHA", "Acme Trust")
    assert _emails(webdb)["m1"]["matched_account_ids"] == "ACC-EXF"


def test_saving_the_contact_form_with_a_new_account_rekeys(crm_full):
    import server
    import webdb
    _seed(webdb)
    c = webdb.one("contacts", "contact_id", "C-ASHA")
    assert email_rekey.on_contact_saved("C-ASHA", dict(c), dict(c)) == 0, "nothing that routes mail changed"
    webdb.update_fields("contacts", "contact_id", "C-ASHA", {"account": "Acme Trust"})
    assert email_rekey.on_contact_saved("C-ASHA", {**c, "account": "Acme Trust"}, dict(c)) == 3
    assert server  # imported for its startup schema


def test_a_failure_is_logged_and_does_not_undo_the_link(crm_full, monkeypatch, capsys):
    import server
    import webdb
    _seed(webdb)

    def boom(_cid):
        raise RuntimeError("disk full")
    monkeypatch.setattr(email_rekey, "rekey", boom)
    res = server.assignContact(USER, "C-ASHA", "Acme Trust")
    assert res["ok"] and res["emails"] == -1
    assert webdb.one("contacts", "contact_id", "C-ASHA")["account"] == "Acme Trust"
    out = capsys.readouterr().out
    assert "FAILED for C-ASHA" in out and "RuntimeError: disk full" in out


def test_no_address_or_no_emails_table_does_nothing(crm_full):
    import webdb
    webdb.insert("contacts", {"contact_id": "C-NONE", "full_name": "Ravi Test", "account": "Acme Trust",
                              "created_by": "t", "created_at": webdb.now_iso()})
    assert email_rekey.rekey("C-NONE") == 0
    assert email_rekey.rekey("C-MISSING") == 0
