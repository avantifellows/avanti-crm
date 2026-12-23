"""Correctness + loud failures (spec: the internal summaries plan, not in this repo, §13, PR 1).

Each test is a way the CRM wrote false data or hid a failure:
  * the overlay let a BLANK pipeline value replace a stored summary / last-contact date;
  * find_last_contact marked real contacts Inactive when a Gmail search failed (it reads stored mail now);
  * Mailchimp created contacts with a raw insert (no saveRecord) and rewrote every match nightly;
  * pipeline steps 0a / 9 / 9b could fail and the run still went green;
  * the backup's prune swallowed every delete failure.
"""
import pandas as pd
import pytest

import webdb


def test_a_blank_overlay_value_never_hides_a_stored_one(crm_full, monkeypatch):
    import datastore
    import server
    webdb.update_fields("contacts", "contact_id", "C-1", {"last_contact_on": "2026-10-01", "comm_status": "Active"})
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"summary": "Stored summary"})
    pd.DataFrame([{"contact_id": "C-1", "summary": "", "comm_status": "Warm",
                   "last_contact_on": "", "contacted_by": "AS"}]).to_parquet(
        datastore.TABLES_DIR / "contacts.parquet", index=False)
    pd.DataFrame([{"account_id": "ACC-EXAMPLE", "summary": "", "last_contact_on": "2026-11-01"}]).to_parquet(
        datastore.TABLES_DIR / "accounts.parquet", index=False)
    server._overlay_cache.clear()
    c = next(r for r in server._rows("contacts") if r["contact_id"] == "C-1")
    assert c["last_contact_on"] == "2026-10-01"                          # blank did not win
    assert c["comm_status"] == "Warm" and c["contacted_by"] == "AS"      # a real value still does
    # comm_status is relative to today: a stored "Active" from months ago must not show through.
    pd.DataFrame([{"contact_id": "C-1", "comm_status": "", "last_contact_on": ""}]).to_parquet(
        datastore.TABLES_DIR / "contacts.parquet", index=False)
    server._overlay_cache.clear()
    c = next(r for r in server._rows("contacts") if r["contact_id"] == "C-1")
    assert c["comm_status"] == "" and c["last_contact_on"] == "2026-10-01"
    a = next(r for r in server._rows("accounts") if r["account_id"] == "ACC-EXAMPLE")
    assert a["summary"] == "Stored summary" and a["last_contact_on"] == "2026-11-01"



def _individual(cid, email):
    webdb.insert("accounts", {"account_id": "ACC-" + cid, "account_name": "Person " + cid,
                              "type": "Individual", "created_by": "t", "created_at": webdb.now_iso()})
    webdb.insert("contacts", {"contact_id": cid, "full_name": cid, "account": "Person " + cid,
                              "primary_email": email, "created_by": "t", "created_at": webdb.now_iso()})


def _stored_mail(*rows):
    import pandas as pd
    with webdb._conn() as c:
        pd.DataFrame([{"message_id": f"m{i}", "ts": ts, "sender": frm, "to_recipients": to, "cc_recipients": "",
                       "matched_account_ids": acc} for i, (ts, frm, to, acc) in enumerate(rows)]
                     ).to_sql("emails", c, if_exists="replace", index=False)


def test_last_contact_comes_from_stored_donor_mail_and_only_moves_forward(crm_full, monkeypatch):
    import email_common
    import find_last_contact as flc
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda p: pytest.fail("opened a mailbox"))
    for cid, mail in (("C-IND-1", "one@x.test"), ("C-IND-2", "two@x.test"), ("C-IND-3", "three@x.test")):
        _individual(cid, mail)
    webdb.update_fields("contacts", "contact_id", "C-IND-2", {"last_contact_on": "2026-12-20"})
    _stored_mail(("2026-12-01 10:00:00+00:00", "one@x.test", "asha@example.org", "ACC-C-IND-1"),
                 ("2026-12-09 10:00:00+00:00", "asha@example.org", "one@x.test", "ACC-C-IND-1"),
                 ("2026-12-10 10:00:00+00:00", "two@x.test", "asha@example.org", "ACC-C-IND-2"),
                 ("2026-12-11 10:00:00+00:00", "three@x.test", "asha@example.org", ""))      # matched no account
    before = webdb.one("contacts", "contact_id", "C-IND-1").get("last_contact_on") or ""
    assert flc.run(dry_run=True)["updated"] == 1
    assert (webdb.one("contacts", "contact_id", "C-IND-1").get("last_contact_on") or "") == before
    assert flc.run()["updated"] == 1
    got = {c: webdb.one("contacts", "contact_id", c) for c in ("C-IND-1", "C-IND-2", "C-IND-3")}
    assert got["C-IND-1"]["last_contact_on"] == "2026-12-09" and got["C-IND-1"]["comm_status"] == "Active"
    assert got["C-IND-2"]["last_contact_on"] == "2026-12-20"                  # an older email never moves it back
    assert not got["C-IND-3"].get("last_contact_on") and got["C-IND-3"].get("comm_status") != "Inactive"
    assert flc.run()["updated"] == 0


def _mc_people(*emails):
    return {e: {"email": e, "mc_id": "mc-" + e, "statuses": {"subscribed"}, "lists": set(),
                "mf": {"FNAME": "New", "LNAME": "Person", "MMERGE9": "Acme"}} for e in emails}


def test_mailchimp_creates_through_saverecord_and_skips_unchanged(crm_full, monkeypatch):
    import mailchimp_api as mc
    import server
    saved = []
    real = server.saveRecord
    monkeypatch.setattr(server, "saveRecord", lambda u, p: saved.append(p) or real(u, p))
    monkeypatch.setattr(mc, "_load_key", lambda: "k")
    monkeypatch.setattr(mc, "_pull_all", lambda key: _mc_people("new@x.test"))
    monkeypatch.setattr(mc, "_seed_catalog", lambda people, user: 0)
    monkeypatch.setattr(webdb, "export_mailing_to_parquet", lambda push=False: None)
    first = mc.run()
    assert first["created"] == 1 and [p["table"] for p in saved] == ["Contacts"]
    row = next(c for c in webdb.rows("contacts") if c["primary_email"] == "new@x.test")
    assert row["organisation"] == "Acme" and row["mail_status"] == "subscribed"
    assert any(r["action"] == "add" and r["row_id"] == row["contact_id"] for r in webdb.rows("changelog")), \
        "saveRecord's changelog row"
    again = mc.run()
    assert again["created"] == 0 and again["matched"] == 1 and not again.get("updated"), \
        "an unchanged member must not be rewritten"


def test_gcs_pull_push_and_refresh_are_required():
    import pipeline
    req = {s.id: s.required for s in pipeline.STEPS}
    assert req["0a"] and req["9"] and req["9b"]


def test_backup_prune_ignores_404_but_fails_on_other_errors(monkeypatch):
    import backup_db_to_drive as b

    class Err(Exception):
        def __init__(self, status):
            super().__init__(f"HttpError {status}")
            self.resp = type("R", (), {"status": status})()

    class Svc:
        def __init__(self, status):
            self.status = status

        def files(self):
            return self

        def list(self, q, **kw):
            old = [{"id": "old", "name": "crm-2020-01-01.sqlite.gz"}]
            self._out = {"files": [] if "name = '" in q else old}
            return self

        def create(self, **kw):
            self._out = {"id": "new"}
            return self

        def delete(self, **kw):
            raise Err(self.status)

        def execute(self, **kw):
            return self._out

    monkeypatch.setattr(b, "_snapshot_bytes", lambda: b"gz")
    monkeypatch.setattr(b, "_drive", lambda: Svc(404))
    assert b.run()["pruned"] == 0                      # already gone: fine, no failure
    monkeypatch.setattr(b, "_drive", lambda: Svc(403))
    with pytest.raises(RuntimeError, match="could not be pruned"):
        b.run()


def test_two_emails_on_one_contact_settle_on_one_value(crm_full, monkeypatch):
    import mailchimp_api as mc
    webdb.insert("contacts", {"contact_id": "C-TWO", "full_name": "Two", "primary_email": "a@x.test",
                              "other_emails": "b@x.test", "created_by": "t", "created_at": webdb.now_iso()})
    monkeypatch.setattr(mc, "_load_key", lambda: "k")
    monkeypatch.setattr(mc, "_pull_all", lambda key: _mc_people("a@x.test", "b@x.test"))
    monkeypatch.setattr(mc, "_seed_catalog", lambda people, user: 0)
    monkeypatch.setattr(webdb, "export_mailing_to_parquet", lambda push=False: None)
    mc.run()
    first = webdb.one("contacts", "contact_id", "C-TWO")["mc_member_id"]
    mc.run()
    assert webdb.one("contacts", "contact_id", "C-TWO")["mc_member_id"] == first, "no night-to-night flip"


def test_gcs_pull_is_retried_once(monkeypatch):
    import time

    import gcs_sync
    import pipeline
    calls = []
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(gcs_sync, "pull", lambda: calls.append(1) or (len(calls) == 1 and (_ for _ in ()).throw(OSError("503"))))
    pipeline._gcs("pull")
    assert len(calls) == 2
