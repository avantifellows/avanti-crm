"""A derived feed that stops being written must alert; a run that skips an expected
step must say so.

Both exist because of the same 70-day outage: reconcile (step 7f) printed
`SKIPPED (no ANTHROPIC_API_KEY)` every night from 2026-07-14 to 2026-09-22, wrote
nothing, and the chain still recorded {"ok":true,"step":"done"} — a skip is not a
failure, so neither the exit code nor the status file could tell "ran fine" from
"ran fine and produced nothing". Row COUNT could not catch it either: the table kept
its 4,476 old rows. Only the newest write time can.
"""
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import connector_health  # noqa: E402
import pipeline  # noqa: E402
import webdb  # noqa: E402


def _db(tmp_path, feeds: dict):
    """feeds: {table: iso_timestamp or None to leave the table empty}"""
    path = tmp_path / "crm.sqlite"
    con = sqlite3.connect(path)
    try:
        for table, stamp in feeds.items():
            col = dict((t, c) for t, c, _ in connector_health.FEEDS)[table]
            con.execute(f"CREATE TABLE {table} ({col} TEXT)")
            if stamp:
                con.execute(f"INSERT INTO {table} ({col}) VALUES (?)", (stamp,))
        con.commit()
    finally:
        con.close()
    return str(path)


def _iso(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


def _all_fresh():
    return {t: _iso(0.2) for t, _, _ in connector_health.FEEDS}


def test_fresh_feeds_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DB_PATH", _db(tmp_path, _all_fresh()))
    r = connector_health.probe_derived_feeds()
    assert r["ok"] is True and "fresh" in r["detail"]


def test_the_70_day_outage_is_caught(tmp_path, monkeypatch):
    """account_updates frozen while every other feed keeps filling — exactly the
    shape of the real incident."""
    feeds = _all_fresh()
    feeds["account_updates"] = _iso(70)
    monkeypatch.setattr(webdb, "DB_PATH", _db(tmp_path, feeds))
    r = connector_health.probe_derived_feeds()
    assert r["ok"] is False
    assert "donor updates" in r["detail"] and "70." in r["detail"]


def test_empty_or_missing_table_is_not_silently_ok(tmp_path, monkeypatch):
    feeds = _all_fresh()
    feeds["account_tasks"] = None                      # table exists, no rows
    monkeypatch.setattr(webdb, "DB_PATH", _db(tmp_path, feeds))
    r = connector_health.probe_derived_feeds()
    assert r["ok"] is False and "missing or empty" in r["detail"]


def test_space_separated_timestamp_parses(tmp_path, monkeypatch):
    """emails writes '2026-09-22 07:37:42+00:00', not ISO 'T' — a parse failure here
    would report a healthy feed as broken every night."""
    feeds = _all_fresh()
    feeds["emails"] = _iso(0.2).replace("T", " ")
    monkeypatch.setattr(webdb, "DB_PATH", _db(tmp_path, feeds))
    assert connector_health.probe_derived_feeds()["ok"] is True


def test_unparseable_timestamp_is_reported(tmp_path, monkeypatch):
    feeds = _all_fresh()
    feeds["account_events"] = "not-a-date"
    monkeypatch.setattr(webdb, "DB_PATH", _db(tmp_path, feeds))
    r = connector_health.probe_derived_feeds()
    assert r["ok"] is False and "unparseable" in r["detail"]


def test_probe_is_registered():
    assert connector_health.probe_derived_feeds in connector_health.PROBES


def test_skipped_expected_step_is_shouted(capsys):
    steps = [s for s in pipeline.STEPS if s.id == "7f"]
    pipeline._report_skips(steps, ["[7f] Reconcile donor tasks — no ANTHROPIC_API_KEY"])
    out = capsys.readouterr().out
    assert "1 step(s) skipped" in out
    assert "EXPECTED step(s) SKIPPED: 7f" in out


def test_routine_skip_is_listed_but_not_shouted(capsys):
    steps = [s for s in pipeline.STEPS if s.id == "1c"]
    pipeline._report_skips(steps, ["[1c] Google Calendar pull — no token"])
    out = capsys.readouterr().out
    assert "1 step(s) skipped" in out
    assert "EXPECTED step(s) SKIPPED" not in out


def test_no_skips_prints_nothing(capsys):
    pipeline._report_skips(list(pipeline.STEPS), [])
    assert capsys.readouterr().out == ""
