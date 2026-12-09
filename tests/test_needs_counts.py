"""The ⚠ needs badge must count the work the app will actually show you.

`getNeedsCounts` feeds the ⚠ badge on Giving and the Accounts list, and the Needs filter on
both. It used to count the DERIVED `todos` table — which `getTodos` stopped reading when
`account_tasks` superseded it, and which nothing has rendered since. The badge kept counting
it, so AF USA read "⚠ 697" against 2 real open tasks: 695 rows of `unanswered_email` (Notion
invoices, Chase balance alerts, newsletters) matched to that account because Avanti's own
staff addresses are contacts on it. Nobody could reconcile the number, on a badge whose whole
job is to be trusted at a glance.

So the invariant is not "the count is plausible" — it is that the badge and the list come from
one source. These tests hold that.
"""
USER = "asha@example.org"


_TODO_COLS = ["todo_id", "type", "entity_type", "entity_id", "entity_name",
              "owner", "text", "ask", "age_days", "source_thread", "status"]


def _seed_retired_todos(n, account_id):
    """Recreate the retired derived `todos` table as a pre-migration DB holds it. The
    columns are spelled out here rather than imported: `webdata.TODO_COLS` is gone with
    the builder, and a test for a retired table must not depend on live code."""
    import sqlite3

    import webdb
    with sqlite3.connect(webdb.DB_PATH) as c:
        c.execute("CREATE TABLE IF NOT EXISTS todos (%s)"
                  % ",".join(f'"{col}" TEXT' for col in _TODO_COLS))
        c.executemany(
            "INSERT INTO todos (%s) VALUES (%s)"
            % (",".join(f'"{col}"' for col in _TODO_COLS), ",".join("?" * len(_TODO_COLS))),
            [(f"unanswered:t{i}", "unanswered_email", "account", account_id, "", "",
              "Awaiting reply — Notion Labs: your invoice", "", "3", f"t{i}", "open")
             for i in range(n)])


def test_the_badge_counts_what_the_account_page_lists(crm_full):
    """One source, so the two can never disagree. The badge is what a reader compares
    against the account's own Tasks card."""
    import server
    counts = server.getNeedsCounts(USER)
    listed = server.getTodos(USER, "ACC-EXAMPLE")["items"]
    assert counts.get("ACC-EXAMPLE", 0) == len(listed) > 0


def test_a_row_in_the_retired_todos_table_does_not_inflate_the_badge(crm_full):
    """The AF USA bug, in miniature: 695 of these claimed to be needs on one account and
    not one of them could be opened, because no view read this table. Belt and braces
    now that the table is dropped outright — a DB restored from an old backup, or a
    stale parquet re-import, must not bring the phantom count back."""
    import server
    before = server.getNeedsCounts(USER).get("ACC-EXAMPLE", 0)
    _seed_retired_todos(695, "ACC-EXAMPLE")
    assert server.getNeedsCounts(USER).get("ACC-EXAMPLE", 0) == before, \
        "a table nothing renders must not move the badge"
    assert not [t for t in server.getTodos(USER, "ACC-EXAMPLE")["items"]
                if str(t.get("task_id", "")).startswith("unanswered:")], \
        "and getTodos does not list them either — that is the whole point"


def test_the_migration_drops_the_table(crm_full):
    """Retired for good: step 8c is gone from the pipeline, so nothing refills it."""
    import webdb
    _seed_retired_todos(3, "ACC-EXAMPLE")
    assert webdb.has_table("todos")
    webdb._migrate_drop_todos_table()
    assert not webdb.has_table("todos")
    webdb._migrate_drop_todos_table()          # idempotent — a rebuilt DB never has it
    assert not webdb.has_table("todos")


def test_nothing_builds_todos_any_more():
    """The nightly step and its builder are gone, not merely unused. A step left in the
    pipeline would keep writing rows for a table the app has stopped reading."""
    import pathlib
    import webdata
    root = pathlib.Path(__file__).resolve().parent.parent
    assert not hasattr(webdata, "run_todos")
    assert not hasattr(webdata, "build_unanswered_todos")
    assert 'lambda: _call_fn("webdata", "run_todos")' not in (root / "pipeline.py").read_text()
    assert '"todos"' not in [t for t in (root / "server.py").read_text().splitlines()
                             if t.startswith("DERIVED = ")][0]


def test_a_real_task_does_move_the_badge(crm_full):
    """The counterpart: the badge is not simply inert."""
    import server
    import webdb
    before = server.getNeedsCounts(USER).get("ACC-EXAMPLE", 0)
    webdb.insert("tasks", {"task_id": "TASK-NEW", "title": "Chase the countersigned MoU",
                           "account": "Example Foundation", "assignee": "AS",
                           "status": "Open", "created_by": "test",
                           "created_at": webdb.now_iso()})
    assert server.getNeedsCounts(USER).get("ACC-EXAMPLE", 0) == before + 1


def test_an_account_with_no_open_work_gets_no_badge(crm_full):
    """`counts[aid]` absent (not 0) is what suppresses the badge in the SPA."""
    import server
    assert "ACC-IND-VIVEK" not in server.getNeedsCounts(USER)


def test_the_parquet_import_never_re_creates_the_retired_table(crm_full, tmp_path):
    """The drop is not enough on its own. `_import_derived` globs every parquet under the
    tables dir and `to_sql(…, if_exists="replace")`, and `refresh_derived` downloads them
    all from GCS — so the stale `todos.parquet` the pipeline last wrote re-created the
    table seconds after the migration dropped it. Prod came up with it dropped and then
    back, 1,481 rows and all. `server.DERIVED` is the READ path; `webdb._RETIRED_TABLES` is
    what this one consults.
    """
    import sqlite3

    import pandas as pd

    import datastore
    import webdb
    assert "todos" in webdb._RETIRED_TABLES, \
        "the import path is gated on this set, not server.DERIVED"
    assert "todos" not in webdb._SKIP_SQL, \
        ("_SKIP_SQL means human-owned — datastore._protected_tables() re-exports it, so a "
         "retired DERIVED table listed there makes datastore.write() refuse it as if it "
         "held notes/archived rows")

    _seed_retired_todos(5, "ACC-EXAMPLE")
    webdb._migrate_drop_todos_table()
    assert not webdb.has_table("todos")

    # a stale parquet, exactly as GCS still holds it
    pd.DataFrame([{c: "" for c in _TODO_COLS}]).to_parquet(datastore.TABLES_DIR / "todos.parquet")
    with sqlite3.connect(webdb.DB_PATH) as c:
        webdb._import_derived(c)
    assert not webdb.has_table("todos"), \
        "a retired table must not come back from the parquet the pipeline no longer writes"
