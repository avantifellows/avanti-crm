"""Pins the reconcile status-carry-forward so a human/earlier close can't be
resurrected by the nightly LLM rephrasing the task.

Root bug: `_process_tasks` matched a fresh task to a prior row only by exact
`_norm(text)`. The model bakes the deadline into the task text, so a date slip
("…by 21 June" → "…by 22 June") changed the key, the prior `done` wasn't matched,
and a new OPEN duplicate was appended next to the surviving done row.

`_process_tasks` is pure (no Anthropic call), so we drive it directly. The
over-merge guard (distinct months must NOT collapse) is pinned too.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import reconcile  # noqa: E402
from reconcile import TASK_COLS, _process_tasks, dedup_tasks  # noqa: E402


def _done_row(task_id, text, **over):
    row = {c: "" for c in TASK_COLS}
    row.update(task_id=task_id, account_id="ACC-X", account_name="X", text=text,
               status="done", closed_by_update="closed earlier",
               created_at="2026-06-01T00:00:00+00:00",
               updated_at="2026-06-20T00:00:00+00:00")
    row.update(over)
    return row


def test_deadline_rephrase_keeps_done():
    existing = pd.DataFrame(
        [_done_row("ACC-X:slug-21",
                   "Update Acme Global data indicator sheet for Apr-Jun 2026 by 21 June")],
        columns=TASK_COLS)
    items = [{"text": "Update Acme Global data indicator sheet for Apr-Jun 2026 by 22 June",
              "status": "open", "deadline": "2026-06-22", "evidence": "", "closed_by": ""}]

    out = _process_tasks("ACC-X", "X", "SP", items, existing, "2026-06-25T00:00:00+00:00")
    rows = [r for r in out if "Acme" in r["text"]]

    assert len(rows) == 1, "rephrased close must not spawn a second (open) row"
    assert rows[0]["status"] == "done", "the human/earlier close must survive the rephrase"
    assert rows[0]["task_id"] == "ACC-X:slug-21", "the prior row's id is reused, not a new one"


def test_distinct_month_not_merged():
    existing = pd.DataFrame([_done_row("ACC-X:may", "submit May 2026 data")], columns=TASK_COLS)
    items = [{"text": "submit June 2026 data", "status": "open"}]

    out = _process_tasks("ACC-X", "X", "SP", items, existing, "2026-06-25T00:00:00+00:00")
    june = [r for r in out if r["text"] == "submit June 2026 data"]

    assert june, "a genuinely new task must not be suppressed"
    assert june[0]["status"] == "open", "distinct-period task must stay open, not merge into the close"


def test_owner_override_survives_reconcile():
    # A human transferred this task to VG; the account PoC is SP. The next reconcile
    # re-emits the same (open) task — the effective owner must stay VG, not snap to SP.
    row = {c: "" for c in TASK_COLS}
    row.update(task_id="ACC-X:slug", account_id="ACC-X", text="Send the report",
               status="open", owner="VG", owner_override="VG",
               created_at="2026-06-01T00:00:00+00:00", updated_at="2026-06-20T00:00:00+00:00")
    existing = pd.DataFrame([row], columns=TASK_COLS)
    items = [{"text": "Send the report", "status": "open"}]

    out = _process_tasks("ACC-X", "X", "SP", items, existing, "2026-06-25T00:00:00+00:00")

    assert len(out) == 1
    assert out[0]["owner"] == "VG", "human transfer must survive re-reconcile"
    assert out[0]["owner_override"] == "VG"


def test_no_override_uses_poc():
    out = _process_tasks("ACC-X", "X", "SP", [{"text": "new task", "status": "open"}],
                         pd.DataFrame(columns=TASK_COLS), "2026-06-25T00:00:00+00:00")
    assert out[0]["owner"] == "SP" and out[0]["owner_override"] == ""


def test_dedup_tasks_prefers_done():
    df = pd.DataFrame([
        {**{c: "" for c in TASK_COLS}, "task_id": "ACC-X:dup", "text": "t", "status": "open"},
        {**{c: "" for c in TASK_COLS}, "task_id": "ACC-X:dup", "text": "t", "status": "done"},
        {**{c: "" for c in TASK_COLS}, "task_id": "ACC-X:solo", "text": "u", "status": "open"},
    ], columns=TASK_COLS)

    out = dedup_tasks(df)

    assert len(out) == 2, "collided task_id collapses to one row"
    dup = out[out["task_id"] == "ACC-X:dup"]
    assert len(dup) == 1 and dup.iloc[0]["status"] == "done", "done wins the collision"


def _open_row(task_id, text, **over):
    row = {c: "" for c in TASK_COLS}
    row.update(task_id=task_id, account_id="ACC-X", account_name="X", text=text, status="open",
               created_at="2026-06-01T00:00:00+00:00", updated_at="2026-06-01T00:00:00+00:00")
    row.update(over)
    return row


def test_trivial_open_task_never_emitted():
    # #12: self-referential / data-entry tasks must not become rows; a real action does.
    existing = pd.DataFrame(columns=TASK_COLS)
    items = [{"text": "Create notes from the meeting", "status": "open"},
             {"text": "Update the CRM with the latest", "status": "open"},
             {"text": "Log the call notes", "status": "open"},
             {"text": "Send the FY27 proposal to Example Foundation", "status": "open"},
             # real deliverables that must NOT be mistaken for note-taking (regression):
             {"text": "Update the utilization summary and finalise the quarterly report", "status": "open"},
             {"text": "Send the annual report to Acme Trust", "status": "open"}]
    out = _process_tasks("ACC-X", "X", "SP", items, existing, "2026-06-25T00:00:00+00:00")
    texts = [r["text"] for r in out]
    assert "Send the FY27 proposal to Example Foundation" in texts
    assert "Update the utilization summary and finalise the quarterly report" in texts, "real report task kept"
    assert "Send the annual report to Acme Trust" in texts
    assert not any(t.lower().startswith(("create notes", "log the call", "update the crm"))
                   for t in texts), "trivial note-taking tasks dropped"


def test_reworded_open_task_reuses_prior_row():
    # #12: a reworded still-open task (deadline slip) must reuse the prior row, not duplicate.
    existing = pd.DataFrame([_open_row("ACC-X:old", "Send proposal to Example Foundation by 21 June")],
                            columns=TASK_COLS)
    items = [{"text": "Send proposal to Example Foundation by 25 June", "status": "open", "deadline": "2026-06-25"}]
    out = _process_tasks("ACC-X", "X", "SP", items, existing, "2026-06-25T00:00:00+00:00")
    infy = [r for r in out if "Example Foundation" in r["text"]]
    assert len(infy) == 1, "reworded open task must not spawn a duplicate"
    assert infy[0]["task_id"] == "ACC-X:old", "prior row id reused"


def test_cap_keeps_all_tasks_on_a_busy_dated_account():
    # A real busy grant with 8 DATED open deliverables — the cap must NOT shed any of them.
    existing = pd.DataFrame(
        [_open_row(f"ACC-X:d{i}", f"Deliverable {i}", deadline="2026-09-30",
                   created_at="2026-01-01T00:00:00+00:00") for i in range(8)],
        columns=TASK_COLS)
    out = _process_tasks("ACC-X", "X", "SP", [], existing, "2026-07-22T00:00:00+00:00")
    assert len([r for r in out if r["status"] == "open"]) == 8, "dated tasks are never shed"


def test_cap_trims_only_undated_and_old_pile():
    existing = pd.DataFrame(
        [_open_row(f"ACC-X:o{i}", f"vague item {i}", created_at="2026-01-01T00:00:00+00:00")
         for i in range(8)], columns=TASK_COLS)
    out = _process_tasks("ACC-X", "X", "SP", [], existing, "2026-07-22T00:00:00+00:00")
    assert len([r for r in out if r["status"] == "open"]) == reconcile.TASK_OPEN_CAP


def test_cap_leaves_recent_undated_alone():
    # 8 undated but RECENT tasks — not old enough to shed, so all kept.
    existing = pd.DataFrame(
        [_open_row(f"ACC-X:r{i}", f"fresh item {i}", created_at="2026-07-15T00:00:00+00:00")
         for i in range(8)], columns=TASK_COLS)
    out = _process_tasks("ACC-X", "X", "SP", [], existing, "2026-07-22T00:00:00+00:00")
    assert len([r for r in out if r["status"] == "open"]) == 8, "recent undated tasks aren't shed"


def test_lingering_trivial_open_auto_retired():
    # A trivial OPEN task already on the books, not re-mentioned this run → dropped (not carried).
    existing = pd.DataFrame([_open_row("ACC-X:triv", "Log the meeting notes in the CRM")],
                            columns=TASK_COLS)
    out = _process_tasks("ACC-X", "X", "SP", [], existing, "2026-06-25T00:00:00+00:00")
    assert not any("Log the meeting" in r["text"] for r in out), "lingering trivial open retired"
