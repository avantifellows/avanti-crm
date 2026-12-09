"""job_runs: every scheduled job and step leaves a row — start, seconds, ok/failed, summary, error.

Covers the Python API, the CLI the cron scripts call, guard.sh's run_step/fenced wiring run
through real bash, and pipeline.run's per-step rows (including that a failed OPTIONAL step now
makes the run exit 1 instead of 0).
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "vm" / "cron" / "guard.sh"


@pytest.fixture
def logdb(tmp_path, monkeypatch):
    p = tmp_path / "live.sqlite"
    sqlite3.connect(p).close()
    monkeypatch.setenv("AVANTI_JOBLOG_PATH", str(p))
    monkeypatch.delenv("JOB_PARENT", raising=False)
    return p


def _rows(p):
    c = sqlite3.connect(p)
    c.row_factory = sqlite3.Row
    out = [dict(r) for r in c.execute("SELECT * FROM job_runs ORDER BY started_at, rowid")]
    c.close()
    return out


def test_start_finish_and_track(logdb):
    import job_runs
    rid = job_runs.start("money", "bank_pull")
    job_runs.finish(rid, True, rc=0, summary="→ 3 new")
    with job_runs.track("housekeeping:daily", "engagement") as r:
        r.summary = "{'Champion': 17}"
    with pytest.raises(ValueError):
        with job_runs.track("housekeeping:daily", "dossiers"):
            raise ValueError("gemini quota")
    rows = _rows(logdb)
    assert [(r["job"], r["step"], r["status"]) for r in rows] == [
        ("money", "bank_pull", "ok"),
        ("housekeeping:daily", "engagement", "ok"),
        ("housekeeping:daily", "dossiers", "failed")]
    assert rows[0]["summary"] == "→ 3 new" and rows[0]["seconds"] is not None
    assert "gemini quota" in rows[2]["error"]


def test_track_uses_job_parent_env(logdb, monkeypatch):
    import job_runs
    monkeypatch.setenv("JOB_PARENT", "abc123")
    with job_runs.track("pipeline", "[7] match"):
        pass
    assert _rows(logdb)[0]["parent_id"] == "abc123"


def test_skip_is_recorded(logdb):
    import job_runs
    job_runs.skip("nightly", "lock held by another run")
    r = _rows(logdb)[0]
    assert r["status"] == "skipped" and "lock held" in r["summary"]


def test_logger_never_breaks_the_job(tmp_path, monkeypatch, capsys):
    import job_runs
    monkeypatch.setenv("AVANTI_JOBLOG_PATH", str(tmp_path / "no" / "such" / "dir" / "x.sqlite"))
    assert job_runs.start("money") == ""
    job_runs.finish("", True)                       # no-op, no raise
    with job_runs.track("money", "x"):               # the work still runs
        pass
    assert "[job_runs] could not record" in capsys.readouterr().err


def test_cli_finish_takes_summary_from_last_output_line_and_error_from_stderr(logdb, tmp_path):
    env = dict(os.environ)
    rid = subprocess.run([sys.executable, str(ROOT / "job_runs.py"), "start", "nightly", "backup"],
                         env=env, capture_output=True, text=True, check=True).stdout.strip()
    out, err = tmp_path / "o", tmp_path / "e"
    out.write_text("=== backup ===\n→ uploaded crm.sqlite.gz\n\n")
    err.write_text("Traceback ...\nHttpError 403: insufficient permissions\n")
    subprocess.run([sys.executable, str(ROOT / "job_runs.py"), "finish", rid, "1", str(out), str(err)],
                   env=env, check=True)
    r = _rows(logdb)[0]
    assert r["status"] == "failed" and r["rc"] == 1
    assert r["summary"] == "→ uploaded crm.sqlite.gz"
    assert "HttpError 403" in r["error"]


def _bash(script: str, logdb: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    h = tmp_path / "chain.sh"
    h.write_text("set -e; set -o pipefail\n"
                 f"PIPELINE_STATUS_FILE={tmp_path / 'status.json'}\n"
                 f"CHAIN=testchain . {GUARD}\n" + script)
    env = dict(os.environ, AVANTI_JOBLOG_PATH=str(logdb))
    return subprocess.run(["bash", str(h)], env=env, capture_output=True, text=True, timeout=60)


def test_guard_records_chain_and_steps(logdb, tmp_path):
    r = _bash('run_step one bash -c "echo working; echo → done one"\n'
              'run_step two true\n'
              'chain_ok\n', logdb, tmp_path)
    assert r.returncode == 0, r.stderr
    assert "→ done one" in r.stdout                 # output still streams to the chain's log
    rows = _rows(logdb)
    chain = [x for x in rows if x["step"] == ""][0]
    steps = {x["step"]: x for x in rows if x["step"]}
    assert chain["status"] == "ok" and chain["job"] == "testchain"
    assert steps["one"]["summary"] == "→ done one" and steps["one"]["parent_id"] == chain["run_id"]
    assert steps["two"]["status"] == "ok"


def test_fenced_failure_lets_later_steps_run_then_fails_the_chain(logdb, tmp_path):
    r = _bash('fenced flaky bash -c "echo boom >&2; exit 3"\n'
              'fenced backup bash -c "echo → backed up"\n'
              'chain_ok\n', logdb, tmp_path)
    assert r.returncode != 0
    rows = _rows(logdb)
    steps = {x["step"]: x for x in rows if x["step"]}
    assert steps["flaky"]["status"] == "failed" and steps["flaky"]["rc"] == 3
    assert "boom" in steps["flaky"]["error"]
    assert steps["backup"]["status"] == "ok", "a fenced failure must not stop the backup"
    chain = [x for x in rows if x["step"] == ""][0]
    assert chain["status"] == "failed" and "flaky" in chain["error"]
    assert '"ok":false' in (tmp_path / "status.json").read_text()


def test_guard_logging_is_off_without_a_live_db(tmp_path):
    missing = tmp_path / "absent.sqlite"
    r = _bash('run_step one true\nchain_ok\n', missing, tmp_path)
    assert r.returncode == 0 and not missing.exists()


def test_pipeline_records_each_step_and_fails_on_optional_failure(logdb):
    import pipeline

    def boom():
        raise RuntimeError("gcs push failed")

    steps = [pipeline.Step("1", "first", lambda: {"rows": 5}, required=True),
             pipeline.Step("9", "push", boom),
             pipeline.Step("9b", "refresh", lambda: None, gate=lambda: False, skip_msg="no token")]
    assert pipeline.run(steps) == 1, "a failed optional step must no longer exit 0"
    rows = {r["step"]: r for r in _rows(logdb)}
    assert rows["[1] first"]["status"] == "ok" and "rows" in rows["[1] first"]["summary"]
    assert rows["[9] push"]["status"] == "failed" and "gcs push failed" in rows["[9] push"]["error"]
    assert rows["[9b] refresh"]["status"] == "skipped"


def test_summary_of_a_multiline_block_is_the_whole_block(tmp_path):
    import job_runs
    out = tmp_path / "o"
    out.write_text('=== llm_pass1 ===\n{\n  "classified": 3,\n  "errors": 0\n}\n')
    assert job_runs._last_line(str(out)) == '{ "classified": 3, "errors": 0 }'
    out.write_text('[df] start\nresult: {\n  "a": {\n    "b": 1\n  }\n}\n')
    assert job_runs._last_line(str(out)) == 'result: { "a": { "b": 1 } }'
    out.write_text("→ uploaded crm.sqlite.gz\n")
    assert job_runs._last_line(str(out)) == "→ uploaded crm.sqlite.gz"


def test_skip_step_records_a_skipped_step_under_the_chain(logdb, tmp_path):
    r = _bash('skip_step weekly_thing "weekly: runs on Saturday night (UTC)"\n'
              'run_step one true\nchain_ok\n', logdb, tmp_path)
    assert r.returncode == 0, r.stderr
    rows = _rows(logdb)
    chain = [x for x in rows if x["step"] == ""][0]
    sk = [x for x in rows if x["step"] == "weekly_thing"][0]
    assert sk["status"] == "skipped" and sk["parent_id"] == chain["run_id"] and "weekly" in sk["summary"]
    assert chain["status"] == "ok"


def test_housekeeping_step_cli_runs_one_job_and_fails_loudly(monkeypatch, capsys):
    import housekeeping
    monkeypatch.setitem(housekeeping.STEPS, "ok_job", lambda: {"n": 3})
    assert housekeeping.run_step("ok_job") == 0
    assert "→ {'n': 3}" in capsys.readouterr().out          # guard.sh stores the last line
    monkeypatch.setitem(housekeeping.STEPS, "bad_job", lambda: 1 / 0)
    with pytest.raises(ZeroDivisionError):                   # non-zero exit; guard records it
        housekeeping.run_step("bad_job")


def test_connector_health_reads_job_runs(logdb, monkeypatch):
    import connector_health as ch
    import job_runs
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", str(logdb))
    monkeypatch.setattr(ch, "JOB_WINDOWS_H", {"pipeline": 26, "money": 7})
    rid = job_runs.start("pipeline")
    sid = job_runs.start("pipeline", "receipts_verify", rid)
    job_runs.finish(sid, False, rc=1, error="Traceback...\nHttpError 403: insufficient permissions")
    job_runs.finish(rid, False, rc=1, error="failed at step: receipts_verify")
    r = ch.probe_scheduled_jobs()
    assert not r["ok"]
    assert "pipeline failed" in r["detail"] and "at receipts_verify: HttpError 403" in r["detail"]
    assert "money has not run for ever" in r["detail"]
    job_runs.finish(job_runs.start("money"), True)
    job_runs.finish(job_runs.start("pipeline"), True)
    assert "money" not in ch.probe_scheduled_jobs()["detail"]
    job_runs.finish(job_runs.start("connector_health"), False, rc=1, error="CONNECTOR DOWN: x")
    assert "connector_health" not in ch.probe_scheduled_jobs()["detail"], "it must not report itself"


def test_health_windows_name_the_jobs_the_chains_record():
    """Each JOB_WINDOWS_H key must be a name guard.sh actually records (STATUS_NAME or CHAIN)."""
    import re
    import connector_health as ch
    recorded = set()
    for f in (ROOT / "vm" / "cron").rglob("*.sh"):
        t = f.read_text()
        m = re.search(r"^STATUS_NAME=(\w+)", t, re.M) or re.search(r"CHAIN=(\w+)", t)
        if m and "guard.sh" in t:
            recorded.add(m.group(1))
    assert set(ch.JOB_WINDOWS_H) <= recorded, set(ch.JOB_WINDOWS_H) - recorded
