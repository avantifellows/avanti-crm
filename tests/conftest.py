"""Shared test fixtures.

`crm_full` is the fixture that finally stands up the *parquet-derived* layers the
real app reads on top of the SQLite human tables — the piece that previously
made getTodos's followup/tagging lanes and the accounts/contacts/grants
serializer overlay impossible to pin:

  - SQLite human tables (accounts, grants, contacts, donations, tasks, …)
  - `account_tasks` (ships as parquet/reconcile in prod — no SQLite DDL)
  - the OVERLAY parquet (`_overlay_map` reads <table>.parquet directly off
    TABLES_DIR for summary / comm_status / domain / closing_cash …)
  - `open_questions` parquet (the followup + tagging task lanes)

It redirects the relevant module path globals at RUNTIME via monkeypatch
(`datastore.TABLES_DIR`, `webdb.DB_PATH`, `open_questions.PATH`) plus
AVANTI_SQLITE_PATH/AVANTI_DATASTORE. All imports are lazy (inside the fixture)
and it is opt-in (not autouse), so importing this conftest has no global
side-effects and the rest of the suite's DB-path binding is untouched.

Returns a small namespace of seeded ids for assertions.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

USER = "owner@avantifellows.org"

# Keep the whole suite off the repo's own data. webdb binds DB_PATH at import from
# AVANTI_SQLITE_PATH, falling back to datastore.TABLES_DIR / "crm.sqlite" = the repo's
# data/tables/. Several test modules import webdb without setting either, and the first of
# those to be collected decided the default DB for every module after it — so each run was
# migrating and writing data/tables/crm.sqlite (and its parquet) in the checkout, and parallel
# workers raced on that one file. Set both here, before any test module is imported, to a
# directory private to this process; _module_db below then gives each module its own file in it.
# realpath: macOS hands out /var/..., which is a symlink to /private/var/..., and tests that
# compare a resolve()d path against DB_PATH would otherwise see two different directories.
_SANDBOX = os.path.realpath(tempfile.mkdtemp(prefix="crm-tests-"))
os.environ["AVANTI_TABLES_DIR"] = _SANDBOX
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_SANDBOX, "crm.sqlite")


# ---------------------------------------------------------------------------
# Fresh-DB schema template.
#
# Nearly every test points webdb.DB_PATH at a brand-new temp file, and the first write to it
# runs the full DDL + ~100 migrations (~80ms). Across the suite that was ~840 identical runs
# and ~68s of a ~90s suite. The result of migrating an EMPTY database is the same every time,
# so build it once per process and copy the file for each new path instead.
#
# Only a path with no file on it takes the shortcut. A database that already exists — a test
# that hand-builds an old schema to exercise a migration, or wipes and rebuilds one — still
# gets the real migrations run against it. The template itself is built by the real code
# inside a test, so the PYTEST_CURRENT_TEST gates in the seed migrations see what they always
# did.
#
# webdb is never imported here — test modules set AVANTI_SQLITE_PATH before their own import
# and expect webdb to bind it — so the wrapper is installed at the first test setup that finds
# webdb already imported.
def _install_schema_template():
    webdb = sys.modules.get("webdb")
    if webdb is None or getattr(webdb, "_TEST_SCHEMA_TEMPLATE", None):
        return
    real = webdb._run_schema_and_migrations
    template = os.path.join(tempfile.mkdtemp(prefix="crm-schema-template-"), "crm.sqlite")

    def run_from_template():
        target = webdb.DB_PATH
        if os.path.exists(target):
            return real()
        if not os.path.exists(template):
            webdb.DB_PATH = template
            try:
                real()
            finally:
                webdb.DB_PATH = target
            # Fold the WAL into the main file so a plain file copy carries everything.
            with contextlib.closing(sqlite3.connect(template)) as c:
                c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copyfile(template, target)

    webdb._run_schema_and_migrations = run_from_template
    webdb._TEST_SCHEMA_TEMPLATE = template


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    _install_schema_template()


# One database per test MODULE.
#
# Many modules set AVANTI_SQLITE_PATH to their own temp file and then `import webdb` — but
# webdb binds DB_PATH once, at its first import, so every module after the first was really
# sharing one database for the whole run. That only held together because the run order never
# changed: under pytest-xdist a worker gets a different mix of modules and their team/account
# fixture rows collide (UNIQUE constraint failed: team.initials). Give each module its own
# file, already migrated, as each was written to expect. Function-level monkeypatches of
# DB_PATH still win inside a test and restore to this. The env var is set too: datastore reads
# it per call, and a module that imports webdb lazily binds DB_PATH from it.
@pytest.fixture(scope="session", autouse=True)
def _owner_is_the_suite_user():
    """Owner-admins are private org config now (server._bootstrap_admins), empty in a fork. The
    suite's USER plays the owner: break-glass admin, and the open-mode user a session-less
    TestClient request acts as. A test that wants none uses org_config.override(owner_admins=[])."""
    import org_config
    with org_config.override(owner_admins=[USER]):
        yield


@pytest.fixture(autouse=True)
def _no_stored_task_list():
    """todos_cache keys the shared task list on the database and files a test changes, not on
    code a test monkeypatches (a frozen date, a stubbed reader): start each test without one."""
    m = sys.modules.get("todos_cache")
    if m:
        m.clear()
    yield


@pytest.fixture(scope="module", autouse=True)
def _module_db(request):
    path = os.path.join(_SANDBOX, f"{request.module.__name__}.sqlite")
    old_env = os.environ.get("AVANTI_SQLITE_PATH")
    os.environ["AVANTI_SQLITE_PATH"] = path
    webdb = sys.modules.get("webdb")
    old_path = webdb.DB_PATH if webdb else None
    if webdb:
        webdb.DB_PATH = path
        # Modules that call ensure_schema() at import ran it against the previous path, and
        # webdb.insert does not migrate on its own. A copy of the template, so cheap.
        _install_schema_template()
        webdb.ensure_schema()
    yield
    if old_env is None:
        os.environ.pop("AVANTI_SQLITE_PATH", None)
    else:
        os.environ["AVANTI_SQLITE_PATH"] = old_env
    if webdb:
        webdb.DB_PATH = old_path


_ACCOUNT_TASKS_DDL = (
    "CREATE TABLE IF NOT EXISTS account_tasks (task_id TEXT, account_id TEXT, "
    "account_name TEXT, owner TEXT, text TEXT, deadline TEXT, evidence TEXT, "
    "source TEXT, status TEXT)"
)


class _Seeded:
    user = USER
    account_id = "ACC-EXAMPLE"
    individual_id = "ACC-IND-VIVEK"
    contact_id = "C-1"
    grant_id = "GR-1"


@pytest.fixture
def crm_full(tmp_path, monkeypatch):
    import pandas as pd

    import datastore
    import open_questions
    import server
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    monkeypatch.setattr(open_questions, "PATH", str(tmp_path / "open_questions.parquet"), raising=False)

    webdb.ensure_schema()
    with sqlite3.connect(db) as c:
        c.execute(_ACCOUNT_TASKS_DDL)

    now = webdb.now_iso()
    webdb.insert("team", {"initials": "AS", "name": "Alex Sample", "email": USER,
                          "other_emails": "", "discord_id": "",
                          "department": "Fundraising", "role": "admin", "active": "1"})
    webdb.insert("team", {"initials": "RV", "name": "Ravi Ops", "email": "ravi@avantifellows.org",
                          "other_emails": "", "discord_id": "",
                          "department": "Operations", "role": "editor", "active": "1"})
    webdb.insert("team", {"initials": "ZZ", "name": "Zed Gone", "email": "zed@avantifellows.org",
                          "other_emails": "", "discord_id": "",
                          "department": "Fundraising", "role": "editor", "active": ""})
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation",
                              "type": "Foundation", "fr_poc": "AS", "created_by": "test", "created_at": now})
    webdb.insert("accounts", {"account_id": "ACC-IND-VIVEK", "account_name": "Neha Example",
                              "type": "Individual", "fr_poc": "AS", "created_by": "test", "created_at": now})
    webdb.insert("contacts", {"contact_id": "C-1", "account": "Example Foundation",
                              "full_name": "Leela Nair", "primary_email": "s@example.org",
                              "created_by": "test", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-1", "account": "Example Foundation",
                            "grant_name": "FY27", "status": "Approved", "fy27_amount": "250000",
                            "currency": "USD", "entity": "AF USA", "fr_poc": "AS",
                            "created_by": "test", "created_at": now})
    webdb.insert("donations", {"donation_id": "DON-1", "platform": "Chase", "date": "2026-04-01",
                               "year": "2026", "currency": "USD", "amount": 50000.0, "amount_usd": 50000.0,
                               "donor_name": "Example Foundation",
                               "account_name": "Example Foundation", "account_id": "ACC-EXAMPLE",
                               "tag_type": "Institution", "entity": "AF USA", "ingested_at": now})

    # OVERLAY parquet — derived columns _overlay_map merges onto canonical rows.
    pd.DataFrame([{"account_id": "ACC-EXAMPLE", "summary": "Long-time supporter.",
                   "action_items": "", "comm_status": "Active", "last_contact_on": "2026-05-01",
                   "contacted_by": "AS", "legal_name": "Example Foundation",
                   "domain": "example.org"}]).to_parquet(tmp_path / "accounts.parquet")
    pd.DataFrame([{"contact_id": "C-1", "summary": "Warm intro.", "comm_status": "Active",
                   "last_contact_on": "2026-05-01", "contacted_by": "AS"}]).to_parquet(tmp_path / "contacts.parquet")
    pd.DataFrame([{"grant_id": "GR-1",
                   "summary": "On track."}]).to_parquet(tmp_path / "grants.parquet")

    # open_questions parquet — the followup + tagging task lanes.
    oq = pd.DataFrame([
        {"question_id": "Q-FOL", "display_number": 1, "kind": "followup",
         "question_text": "Send Example the deck",
         "context": json.dumps({"account": "ACC-EXAMPLE", "account_name": "Example Foundation"}),
         "candidates": "", "suggested_owner": "AS", "status": "open", "resolution": "",
         "created_at": now, "resolved_at": ""},
        {"question_id": "Q-AMB", "display_number": 2, "kind": "ambiguous_donor",
         "question_text": "Who is J. Smith?", "context": json.dumps({"query": "J. Smith"}),
         "candidates": "", "suggested_owner": "AS", "status": "open", "resolution": "",
         "created_at": now, "resolved_at": ""},
    ]).reindex(columns=open_questions.COLUMNS, fill_value="")
    oq.to_parquet(open_questions.PATH)

    return _Seeded()


# ---------------------------------------------------------------------------
# Running the SPA's own JS under node.
#
# Python never executes Preview.html, so front-end logic used to be checked by asserting on the
# SOURCE TEXT — which proves a string is present, not that the code behaves. `preview_js` pulls named
# declarations out of Preview.html so a test can run the REAL functions under node. Shared by
# test_preview_search.py and test_preview_dupes.py rather than copied into each.
PREVIEW_HTML = Path(__file__).resolve().parent.parent / "apps_script" / "Preview.html"


def preview_js(*decls: str) -> str:
    """Concatenate the named declarations from Preview.html, in the order given.

    Each `decl` is the literal start of a top-level declaration, e.g. "function _lvHay(" or
    "var _LVHAY=new WeakMap();". A `var …;` one-liner is taken to its semicolon; anything else is
    taken to the point where its brace depth returns to zero. Missing names fail loudly — a renamed
    function must break the test rather than silently test nothing.
    """
    html = PREVIEW_HTML.read_text()
    out = []
    for decl in decls:
        i = html.find(decl)
        assert i >= 0, f"{decl!r} not found in Preview.html — was it renamed?"
        if decl.startswith("var ") and decl.rstrip().endswith(";"):
            out.append(decl)
            continue
        depth, j, started = 0, i, False
        while j < len(html):
            ch = html[j]
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}":
                depth -= 1
                if started and depth == 0:
                    break
            j += 1
        out.append(html[i:j + 1])
    return "\n".join(out)
