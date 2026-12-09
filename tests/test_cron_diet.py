"""Guards for the per-process cost of the cron tasks (audit 21 Nov 2026).

Every VM cron task is a fresh Python process that imports webdb and runs the migration list,
a few hundred times a day on the box the web app shares. Three properties keep that cheap:
importing webdb does not load pandas, a repeat migration pass writes nothing, and a dated
one-time fix wrapped in _once runs once per database.
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_importing_webdb_does_not_load_pandas(tmp_path):
    env = {**os.environ, "AVANTI_SQLITE_PATH": str(tmp_path / "x.sqlite"), "PYTHONPATH": str(REPO)}
    out = subprocess.run([sys.executable, "-c", "import sys, webdb, datastore; print('pandas' in sys.modules)"],
                         cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip().splitlines()[-1] == "False", out.stdout + out.stderr


def test_lazy_pandas_still_works():
    import webdb
    df = webdb.pd.DataFrame([{"a": 1}])
    assert list(df.columns) == ["a"]


def test_repeat_migration_pass_writes_nothing(tmp_path, monkeypatch):
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "m.sqlite"))
    webdb.ensure_schema(force=True)
    orig = sqlite3.connect
    changes = []

    class Counting(sqlite3.Connection):
        def close(self):
            try:
                changes.append(self.total_changes)
            except sqlite3.ProgrammingError:
                pass
            super().close()

    monkeypatch.setattr(webdb.sqlite3, "connect", lambda *a, **k: orig(*a, factory=Counting, **k))
    webdb.ensure_schema(force=True)
    assert sum(changes) == 0, f"a repeat pass wrote {sum(changes)} rows"


def test_once_runs_a_fix_once_per_database(tmp_path, monkeypatch):
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "o.sqlite"))
    webdb.ensure_schema(force=True)
    calls = []
    webdb._once("test_fix", lambda: calls.append(1))
    webdb._once("test_fix", lambda: calls.append(1))
    assert calls == [1]
    assert webdb.config_get("migration_done:test_fix") == "1"
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "other.sqlite"))
    webdb.ensure_schema(force=True)
    webdb._once("test_fix", lambda: calls.append(1))
    assert calls == [1, 1]          # a different database runs it again


def test_once_does_not_mark_a_fix_that_raised(tmp_path, monkeypatch):
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "r.sqlite"))
    webdb.ensure_schema(force=True)

    def boom():
        raise RuntimeError("half-applied")

    try:
        webdb._once("raising_fix", boom)
    except RuntimeError:
        pass
    assert webdb.config_get("migration_done:raising_fix") is None
