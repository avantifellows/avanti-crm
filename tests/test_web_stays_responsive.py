"""Background work must not slow every page (Nov 2026: after each deploy Giving took 55 s and
Bank Recon 11 s, because a restart re-imported every pipeline table and recomputed scores as
threads inside the web process, and the cron jobs ran at the web app's own priority)."""
import asyncio
import inspect
import pathlib
import sqlite3
import sys

import pandas as pd

import datastore
import housekeeping
import server
import webdb

ROOT = pathlib.Path(__file__).parent.parent


class _Blob:
    def __init__(self, name, generation=None, store=None):
        self.name, self.generation, self._store = name, generation, store

    def download_to_filename(self, path):
        self._store["downloads"].append(self.name)
        pd.DataFrame([{"k": self.name}]).to_parquet(path)


class _Bucket:
    def __init__(self, store):
        self._store = store

    def blob(self, name):
        return _Blob(name, store=self._store)


class _Cli:
    def __init__(self, store):
        self._store = store

    def list_blobs(self, bucket, prefix=""):
        return [_Blob(f"data/tables/{n}.parquet", g) for n, g in self._store["gens"].items()]

    def bucket(self, name):
        return _Bucket(self._store)


def test_refresh_only_downloads_and_imports_changed_tables(tmp_path, monkeypatch):
    import google.cloud.storage as gcs
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path / "tables")
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", db)
    store = {"gens": {"alpha_derived": 1, "beta_derived": 1}, "downloads": []}
    monkeypatch.setattr(gcs, "Client", lambda *a, **k: _Cli(store))

    first = webdb.refresh_derived("b")
    assert sorted(first) == ["alpha_derived", "beta_derived"]
    store["downloads"].clear()

    assert webdb.refresh_derived("b") == {}          # nothing changed: no download, no import
    assert store["downloads"] == []

    store["gens"]["beta_derived"] = 2                # the pipeline rewrote one table
    assert list(webdb.refresh_derived("b")) == ["beta_derived"]
    assert store["downloads"] == ["data/tables/beta_derived.parquet"]


def test_a_derived_table_missing_from_sqlite_is_imported_even_if_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    pd.DataFrame([{"k": 1}]).to_parquet(tmp_path / "gamma_derived.parquet")
    with sqlite3.connect(str(tmp_path / "x.sqlite")) as c:
        assert webdb._import_derived(c, only=set()) == {"gamma_derived": 1}
        assert webdb._import_derived(c, only=set()) == {}


def test_startup_and_daily_work_runs_in_a_niced_child_not_in_the_web_process():
    src = inspect.getsource(server._daily_loop)
    for heavy in ("refresh_derived", "recomputeEngagement", "recomputeTargetGifts",
                  "recomputeDossiers", "classifyCommsPosts", "stripe_api_import", "post_boot_refresh"):
        assert heavy not in src, f"{heavy} is back in the web process"
    assert 'run_child("startup")' in src and 'run_child("daily")' not in src   # cron owns daily work
    assert "_CC_BUDGET_CACHE = _PROJ_BUDGET_CACHE = None" in src   # after the child's budget pull
    cmd = housekeeping.command("startup")
    assert cmd[:3] == ["nice", "-n", "15"] and cmd[-2:] == ["housekeeping", "startup"]


def test_run_child_waits_for_the_child_and_reports_its_exit(monkeypatch):
    monkeypatch.setattr(housekeeping, "command", lambda p: [sys.executable, "-c", "import sys; sys.exit(3)"])
    assert asyncio.run(housekeeping.run_child("startup")) == 3


def test_cron_jobs_run_below_the_web_app():
    lib = (ROOT / "vm/cron/lib.sh").read_text()
    assert "renice -n 15 -p $$" in lib


def test_giving_can_load_without_the_needs_counts(monkeypatch):
    monkeypatch.setattr(server, "getPipeline", lambda user, back=0: {"AF USA": {}})
    monkeypatch.setattr(server, "getNeedsCounts", lambda user: (_ for _ in ()).throw(AssertionError("called")))
    out = server.getDashboard("u@x", 0, False)
    assert out["counts"] is None and out["pipeline"] == {"AF USA": {}}


def test_a_restart_skips_the_slow_recomputes():
    """Engagement (114 s) and target gifts (35 s) kept pages slow for four minutes after every
    deploy on the swapping 1 GB VM (Nov 2026). They are nightly-chain steps only."""
    start = inspect.getsource(housekeeping.startup)
    for slow in ("recomputeEngagement", "recomputeTargetGifts"):
        assert slow not in start.split('"""')[-1]
    assert {"engagement", "target_gifts"} <= set(housekeeping.STEPS)
    assert "post_boot_refresh" in start


def test_the_web_process_drops_its_budget_caches_after_the_startup_child(monkeypatch):
    seen = []

    async def fake_child(phase):
        seen.append(phase)
        return 0

    async def no_sleep(_):
        return None

    monkeypatch.setattr(housekeeping, "run_child", fake_child)
    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", ["stale"])
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", ["stale"])
    asyncio.run(server._daily_loop())                 # returns: there is no daily loop any more
    assert seen == ["startup"]
    assert server._CC_BUDGET_CACHE is None and server._PROJ_BUDGET_CACHE is None
