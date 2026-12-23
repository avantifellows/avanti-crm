"""Searching people's mail for receipts, cheques and grant papers happens when an admin presses it,
never on a timer (mail_searches.py)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import mail_searches as M
from tests.conftest import preview_js

ROOT = Path(__file__).resolve().parent.parent
ADMIN, EDITOR = "admin@example.org", "editor@example.org"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    import server
    import webdb
    path = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.delenv("AVANTI_JOBLOG_PATH", raising=False)
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    webdb.ensure_schema()
    monkeypatch.setattr(server, "_is_admin", lambda u: u == ADMIN)
    monkeypatch.setattr(server, "_is_editor", lambda u: u in (ADMIN, EDITOR))
    monkeypatch.setattr(M, "_PROCS", {})
    return webdb


def _ran(webdb, key, days_ago, status="ok", **kw):
    import job_runs
    rid = job_runs.start(M.JOB, key)
    at = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")
    if status != "running":
        job_runs.finish(rid, status == "ok", **kw)
    with webdb._conn() as c:
        c.execute("UPDATE job_runs SET started_at=? WHERE run_id=?", (at, rid))


def test_no_timer_runs_a_search_of_mail():
    cron = "\n".join(ln for f in [*(ROOT / "vm/cron/chains").glob("*.sh"), *(ROOT / "vm/cron/tasks").glob("*.sh")]
                     for ln in f.read_text().splitlines() if not ln.lstrip().startswith("#"))
    for gone in ("fidelity", "checks_archive", "virtual_office_archive", "receipts_verify", "check_sent",
                 "--gather", "mail_searches"):
        assert gone not in cron, gone
    assert re.findall(r"donor_hints\.py.*", cron) == ["donor_hints.py --apply --no-gmail | tail -1"]
    assert "doc_sweep.py --link --apply" in cron


def test_the_scheduled_80g_step_reads_drive_and_not_mail(monkeypatch):
    import housekeeping
    import india_80g_receipts as I

    def no():
        raise AssertionError("opened a mailbox")
    monkeypatch.setattr(I, "_drive", lambda: None)
    monkeypatch.setattr(I, "from_drive", lambda svc: [])
    monkeypatch.setattr(I, "from_gmail", no)
    monkeypatch.setattr(I, "match", lambda r: None)
    monkeypatch.setattr(I, "plan", lambda r: {k: [] for k in ("insert", "stamp", "unchanged", "rp_unmatched",
                                                             "no_account", "no_grant")} | {"gaps": {}})
    monkeypatch.setattr(I, "apply", lambda *a: {"inserted": 0, "stamped": 0, "filed": 0})
    assert housekeeping.STEPS["80g_receipts"]()["receipts"] == 0
    with pytest.raises(AssertionError, match="opened a mailbox"):
        I.run()


def test_the_80g_search_needs_the_sender_and_80g_in_the_subject():
    import india_80g_receipts as I
    assert I.GMAIL_QUERY.format("from:books@example.org ").endswith(
        "subject:80G {from:books@example.org from:avantifellows.org}")
    assert I.GMAIL_QUERY.format("").endswith("subject:80G {from:avantifellows.org}")


def test_a_run_without_mail_keeps_the_donor_the_report_named(db):
    import donor_hints as H
    day = (datetime.now() - timedelta(days=5)).date().isoformat()
    for did, source in (("U1", "weekly_report"), ("U2", "check_scan")):
        db.insert("donations", {"donation_id": did, "entity": "AF USA", "platform": "Chase", "amount": 500.0,
                                "date": day, "tag_hint": json.dumps({"name": "Test Donor", "source": source})})
    H.run(apply=True, use_gmail=False)
    assert db.one("donations", "donation_id", "U1")["tag_hint"]            # this run could not see the report
    assert not db.one("donations", "donation_id", "U2")["tag_hint"]        # its cheque evidence is gone


@pytest.mark.parametrize("call", [lambda: M.listMailSearches(EDITOR), lambda: M.runMailSearch(EDITOR, "cheques"),
                                  lambda: __import__("receipt_queue").startReceiptEmailCheck(EDITOR)])
def test_only_an_admin_can_search_mail(db, call, monkeypatch):
    monkeypatch.setattr(M.subprocess, "Popen", lambda *a, **k: pytest.fail("started"))
    with pytest.raises(PermissionError, match="Only an admin"):
        call()


class _Proc:
    done = None

    def poll(self):
        return self.done


def test_pressing_run_starts_one_child_and_says_who(db, monkeypatch):
    started = []
    monkeypatch.setattr(M.subprocess, "Popen", lambda cmd, **k: started.append(cmd) or _Proc())
    assert M.runMailSearch(ADMIN, "cheques") == {"started": "cheques"}
    assert started[0][-3:] == ["-m", "mail_searches", "cheques"]
    with pytest.raises(ValueError, match="US cheque scans is still running"):
        M.runMailSearch(ADMIN, "fidelity")
    r = M.listMailSearches(ADMIN)
    assert r["running"] == "cheques" and {s["key"]: s["status"] for s in r["searches"]}["cheques"] == "running"
    M._PROCS["cheques"].done = 0
    M.runMailSearch(ADMIN, "fidelity")
    log = db.rows("changelog", "action='run'")
    assert [x["user"] for x in log] == [ADMIN, ADMIN]


def test_an_unknown_search_and_staging_are_refused(db, monkeypatch):
    monkeypatch.setattr(M.subprocess, "Popen", lambda *a, **k: pytest.fail("started"))
    with pytest.raises(ValueError, match="no such search"):
        M.runMailSearch(ADMIN, "everything; rm")
    monkeypatch.setenv("AVANTI_ENV", "staging")
    with pytest.raises(ValueError, match="Staging"):
        M.runMailSearch(ADMIN, "cheques")


def test_the_window_reaches_back_past_the_last_run_that_worked(db):
    assert M.window_days("cheques") == M.FIRST_DAYS
    _ran(db, "cheques", 40)
    _ran(db, "cheques", 2, status="failed", error="x")       # a failed run doesn't move the start
    assert M.window_days("cheques") == 44
    _ran(db, "fidelity", 1)
    assert M.window_days("fidelity") == 45                    # never shorter than its own minimum
    _ran(db, "grant_documents", 2000)
    assert M.window_days("grant_documents") == M.MAX_DAYS
    assert M.window_days("receipts_80g") == 0


def test_a_run_is_recorded_with_what_it_found_or_why_it_failed(db, monkeypatch):
    def boom(days):
        raise RuntimeError("2 filed. Could not read: ravi")
    monkeypatch.setitem(M.SEARCHES, "cheques", (*M.SEARCHES["cheques"][:4], boom))
    monkeypatch.setitem(M.SEARCHES, "fidelity", (*M.SEARCHES["fidelity"][:4], lambda days: f"looked {days}"))
    assert (M.run("cheques"), M.run("fidelity")) == (1, 0)
    _ran(db, "donation_report", 0, status="running")          # a restart took its process
    got = {s["key"]: (s["status"], s["result"]) for s in M.listMailSearches(ADMIN)["searches"]}
    assert got["cheques"] == ("failed", "2 filed. Could not read: ravi")
    assert got["fidelity"] == ("ok", "looked 90") and got["donation_report"][0] == "stopped"
    assert got["grant_documents"] == ("", "")


def test_each_search_reports_its_own_result(monkeypatch):
    import doc_sweep
    import donor_hints
    import fidelity_email_import
    import india_80g_receipts
    import virtual_office
    import virtual_office_archive
    seen = {}
    monkeypatch.setattr(M, "_not_connected", lambda labels: [])
    monkeypatch.setattr(india_80g_receipts, "run", lambda **k: seen.update(k) or {"receipts": 3, "inserted": 1, "filed": 2})
    assert "1 new gifts" in M._receipts_80g(0) and seen["mail"] is True
    monkeypatch.setattr(virtual_office, "run", lambda **k: {"stats": {"applied": 4}})
    monkeypatch.setattr(virtual_office_archive, "run",
                        lambda **k: seen.update(k) or {"mailboxes": 2, "new_files": [1], "errors": []})
    assert M._cheques(20).startswith("1 new cheques") and seen["since_days"] == 20 and seen["upload"] is True
    monkeypatch.setattr(virtual_office_archive, "run",
                        lambda **k: {"mailboxes": 1, "new_files": [], "errors": [{"mailbox": "ravi", "error": "x"}]})
    with pytest.raises(RuntimeError, match="Could not read: ravi"):
        M._cheques(20)
    monkeypatch.setattr(fidelity_email_import, "run",
                        lambda **k: seen.update(k) or {"imported": [1], "inserted": 2, "waiting": 1})
    assert "1 more to read" in M._fidelity(45) and seen["days"] == 45 and seen["reconcile"] is True
    monkeypatch.setattr(donor_hints, "run", lambda **k: seen.update(k) or {"stats": {"report_rows": 9, "hinted": 1, "untagged": 2}})
    assert "1 of 2" in M._donation_report(0) and "use_gmail" not in seen

    def sweep():
        import sys
        seen["argv"] = sys.argv[1:]
        print("[ravi] FAILED: X: y\n=== SCREEN: 2 of 5 are donor paperwork, safe to file")
    monkeypatch.setattr(doc_sweep, "main", sweep)
    with pytest.raises(RuntimeError, match=r"^2 of 5 .*Could not read: ravi$"):
        M._grant_documents(7)
    assert seen["argv"][-4:] == ["--since-days", "7", "--limit", "40"] and "--link" not in seen["argv"]
    assert "--rescan" in seen["argv"]                        # without it the first scan is replayed for ever


def test_a_mailbox_nobody_connected_is_a_failure_not_zero_found(monkeypatch):
    import donor_hints
    import email_common
    import india_80g_receipts
    import org_config
    ran = []
    monkeypatch.setattr(india_80g_receipts, "run", lambda **k: pytest.fail("ran without its mailbox"))
    monkeypatch.setattr(donor_hints, "run",
                        lambda **k: ran.append(1) or {"stats": {"report_rows": 4, "hinted": 1, "untagged": 2}})
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda prefix: [("tokens/token_asha.json", "asha")])
    with org_config.override(india_80g_mailbox="ravi", donor_hints_mailboxes={"ravi": "0"}):
        with pytest.raises(RuntimeError, match="ravi is not connected"):
            M._receipts_80g(0)
        with pytest.raises(RuntimeError, match="ravi is not connected"):
            M._donation_report(0)
        assert not ran                                        # a run without the report would drop its hints
    with org_config.override(donor_hints_mailboxes={"ravi": "0", "asha": "1"}):
        with pytest.raises(RuntimeError, match=r"^4 report lines .*Could not read: ravi$"):
            M._donation_report(0)
    with org_config.override(india_80g_mailbox="", donor_hints_mailboxes={}):
        with pytest.raises(RuntimeError, match="no mailbox is set for it"):
            M._receipts_80g(0)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_list_shows_each_state_and_locks_run_while_one_is_going():
    row = {"key": "cheques", "name": "US cheque scans", "looks_for": "x", "whose": "<b>", "at": "2026-12-20T01:00:00+00:00",
           "days": 14, "result": "3 new <i>"}
    js = preview_js("function esc(") + "\n" + (ROOT / "apps_script/modules/mail_searches.js").read_text()
    js += "".join(f"\nconsole.log(_mailSearchRows({json.dumps({'running': run, 'searches': [{**row, 'status': st}]})}));"
                  for st, run in (("ok", ""), ("running", "cheques"), ("stopped", ""), ("failed", "")))
    ok, going, stopped, failed = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True,
                                               env={**os.environ}).stdout.strip().split("\n")
    assert "Last run 2026-12-20: 3 new &lt;i&gt;" in ok and "disabled " not in ok.split("class=")[-2] and "<b>" not in ok
    assert "Running…" in going and "<button onclick=\"_mailSearchRun('cheques')\" disabled" in going
    assert "Run it again" in stopped and "Failed 2026-12-20" in failed
