"""The nightly reconcile step may auto-close a task only on a proof of completion.

On a backfill, about half of the model's closes of open tasks quoted something
that was not completion: a request, a promise, work in progress, "not received
yet", a question, its own doubt, or an invitation taken as attendance.
`_process_tasks` now keeps those open. A real completion still closes, and a
human (or earlier) close is never reopened. All donors here are fake.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import reconcile  # noqa: E402
from reconcile import TASK_COLS, _not_completion, _process_tasks  # noqa: E402

NOW = "2026-12-18T00:00:00+00:00"


def _row(task_id, text, status, **over):
    row = {c: "" for c in TASK_COLS}
    row.update(task_id=task_id, account_id="ACC-EXAMPLE", account_name="Example Foundation",
               text=text, status=status, created_at="2026-12-01T00:00:00+00:00",
               updated_at="2026-12-10T00:00:00+00:00")
    row.update(over)
    return row


def _run(items, existing_rows=()):
    existing = pd.DataFrame(list(existing_rows), columns=TASK_COLS)
    return _process_tasks("ACC-EXAMPLE", "Example Foundation", "SP", items, existing, NOW)


def _done(text, proof):
    return {"text": text, "contact": "Asha Example", "status": "done",
            "deadline": "", "evidence": "", "closed_by": proof}


# Each phrasing seen on the backfill, rewritten with fake people.
NOT_DONE = [
    ("Send summary of activities with invoices to Asha Example",
     "Asha Example requested summary of activities with invoices."),
    ("Request a re-share of the Example Foundation approach link",
     "Ravi Test requested access to the shared link"),
    ("Share details about Example Foundation's existing work",
     "Ravi Test asked Asha Example for details about existing work"),
    ("Send a follow-up note to Example Foundation",
     "team on our discussions and are working on the note to send"),
    ("Pull together the list for Asha Example",
     "Ravi Test: Asha and I will put"),
    ("Collect 2026 exam data from Ravi Test",
     "Ravi Test: We have the first set, the second set not received yet"),
    ("Follow up with Asha Example on the data timeline",
     "Ravi Test: No time line from anyone was received"),
    ("Answer Asha Example's questions on the new centre proposal",
     "Answers below in your order. Two points are still open"),
    ("Update the master document with 2026 exam data",
     "Asha Example: @Ravi Test is it done?"),
    ("Submit Q3 data to Example Foundation",
     "The log doesn't explicitly confirm completion for Q3 data, but Q4 was requested later."),
    ("Attend the Example Foundation gathering in the Bay Area",
     "Avanti sent invitations for two Bay Area gatherings"),
    ("Send the signed MoU to Acme Trust",
     "MoU signature pending with Acme Trust legal"),
]

DONE = [
    ("Send the revised budget to Asha Example", "Sent the revised budget to Asha Example."),
    ("Share minutes of the review call with Asha Example",
     "Minutes of Meeting from our review call shared with Asha"),
    ("Follow up on the Example Foundation grant decision", "Grant approved by the board."),
    ("Send the documents Asha Example asked for", "Sent Asha the documents she asked for."),
    ("Share the impact report", "Shared the impact report as requested."),
    ("Attend the Acme Trust leadership call", "Asha Example confirmed attendance; call held."),
    ("Find a meeting time with Asha Example",
     "Updated invitation: Example Foundation call @ Mon 14 Dec 5pm"),
]


@pytest.mark.parametrize("text,proof", NOT_DONE)
def test_non_completion_proof_keeps_an_open_task_open(text, proof, capsys):
    out = _run([_done(text, proof)], [_row("ACC-EXAMPLE:t", text, "open")])
    row = next(r for r in out if r["text"] == text)
    assert row["status"] == "open", f"closed on a non-completion proof: {proof!r}"
    assert row["closed_by_update"] == ""
    assert row["task_id"] == "ACC-EXAMPLE:t", "kept open on its own id, not a new row"
    assert row["_held_close"] is True
    assert "HELD auto-close" in capsys.readouterr().out, "a hold is logged"


@pytest.mark.parametrize("text,proof", NOT_DONE)
def test_non_completion_proof_on_a_new_task_makes_it_open(text, proof):
    out = _run([_done(text, proof)])
    assert [r["status"] for r in out if r["text"] == text] == ["open"]


@pytest.mark.parametrize("text,proof", DONE)
def test_real_completion_still_closes(text, proof):
    assert _not_completion(text, proof) == "", proof
    out = _run([_done(text, proof)], [_row("ACC-EXAMPLE:t", text, "open")])
    row = next(r for r in out if r["text"] == text)
    assert row["status"] == "done"
    assert row["closed_by_update"] == proof
    assert row["_held_close"] is False


@pytest.mark.parametrize("prior_status", ["done", "dismissed", "cancelled"])
def test_a_prior_human_close_is_never_reopened(prior_status):
    text, proof = NOT_DONE[0]
    prior = _row("ACC-EXAMPLE:t", text, prior_status, closed_by_update="closed by hand")
    out = _run([_done(text, proof)], [prior])
    row = next(r for r in out if r["text"] == text)
    assert row["status"] == prior_status, "the human close stays authoritative"
    assert row["closed_by_update"]
    assert row["_held_close"] is False


def test_a_prior_close_survives_a_rephrased_held_proof():
    """A held proof on a reworded task falls back to the rephrase match, which finds
    the prior close: the close stands rather than a second, open row appearing."""
    prior = _row("ACC-EXAMPLE:t", "Send the Q3 report to Asha Example by 21 Dec", "done",
                 closed_by_update="sent")
    out = _run([_done("Send the Q3 report to Asha Example by 22 Dec", "will send tomorrow")],
               [prior])
    assert [(r["task_id"], r["status"]) for r in out] == [("ACC-EXAMPLE:t", "done")]


def test_an_empty_proof_is_left_to_the_existing_policy():
    assert _not_completion("Send the budget", "") == ""


def test_the_nightly_run_logs_the_guard_count_and_writes_the_hold(tmp_path, monkeypatch, capsys):
    """run() prints the guard's total (0 included) so the nightly [7f] log shows it,
    and the held task is written open while a real completion is written done."""
    import json

    import datastore
    import llm_utils
    ev = pd.DataFrame([{
        "event_id": "discord:1", "account_id": "ACC-EXAMPLE",
        "ts": pd.Timestamp.now("UTC").isoformat(), "source": "discord",
        "channel": "#example-fr", "author": "Ravi Test",
        "content": "Asha requested the budget; minutes shared", "ref_id": "1", "mailbox": "",
    }])
    acc = pd.DataFrame([{"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation"}])
    ev.to_parquet(tmp_path / "account_events.parquet", index=False)
    acc.to_parquet(tmp_path / "accounts.parquet", index=False)
    monkeypatch.setattr(datastore, "path", lambda n: str(tmp_path / f"{n}.parquet"))
    monkeypatch.setattr(reconcile, "PATH", str(tmp_path / "account_tasks.parquet"))
    monkeypatch.setattr(reconcile, "UPDATES_PATH", str(tmp_path / "account_updates.parquet"))
    monkeypatch.setattr(reconcile, "team_open_tasks", lambda: {})
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    reply = json.dumps({"updates": [], "tasks": [
        _done("Send the budget to Asha Example", "Asha Example requested the budget"),
        _done("Share minutes with Asha Example", "Minutes shared with Asha Example"),
    ]})
    monkeypatch.setattr(llm_utils, "_llm_cached", lambda *a, **k: reply)

    reconcile.run()

    out = capsys.readouterr().out
    assert "completion guard: HELD 1 model close(s)" in out
    assert "1 auto-closed, 1 close(s) held" in out
    written = pd.read_parquet(tmp_path / "account_tasks.parquet")
    assert "_held_close" not in written.columns, "the counter is never stored"
    status = dict(zip(written["text"], written["status"]))
    assert status == {"Send the budget to Asha Example": "open",
                      "Share minutes with Asha Example": "done"}
