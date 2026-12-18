"""reconcile (L4) must run on whatever LLM the host has, and must be stubbable.

Why this exists: step 7f was gated on ANTHROPIC_API_KEY, which prod does not have
(it is OPTIONAL in vm/vm_secrets.py; the VM has a Vertex-enabled metadata SA). The
step therefore printed "SKIPPED (no ANTHROPIC_API_KEY)" every night from
2026-07-14 to 2026-09-22 — 70 days with `account_events` current and
`account_updates` frozen at 4,476 rows — and because an optional step's failure
leaves rc=0, nothing alerted.
"""
import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ["AVANTI_FAKE_LLM"] = "1"          # never reach the network

import pandas as pd  # noqa: E402

import llm_utils  # noqa: E402
import pipeline  # noqa: E402
import reconcile  # noqa: E402


def test_no_direct_anthropic_client():
    """reconcile used to construct Anthropic() itself, which bypassed
    AVANTI_FAKE_LLM entirely — it was only kept out of the network in tests by the
    api-key early return. Guard against that coming back."""
    src = open(reconcile.__file__).read()
    assert "from anthropic import" not in src
    assert "Anthropic()" not in src
    assert "llm_utils" in src


def test_pipeline_gate_accepts_gemini(monkeypatch):
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    assert pipeline._has_llm() is True


def test_pipeline_gate_false_without_gemini(monkeypatch):
    """No Anthropic branch any more — an Anthropic key alone must NOT open the gate,
    because llm_complete can no longer use one."""
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-be-ignored")
    assert pipeline._has_llm() is False


def test_run_skips_loudly_without_gemini(monkeypatch, capsys):
    """Gemini-only now: an Anthropic key must not make this step think it can run."""
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-be-ignored")
    reconcile.run()
    assert "Gemini not configured" in capsys.readouterr().out


def _seed(tmp_path, monkeypatch):
    """A one-account timeline, wired so run() reads/writes only under tmp_path."""
    import datastore
    ev = pd.DataFrame([{
        "event_id": "discord:1", "account_id": "ACC-X", "ts": pd.Timestamp.now("UTC").isoformat(),
        "source": "discord", "channel": "#x-fr-pc", "author": "someone",
        "content": "sent the revised budget, waiting on their board", "ref_id": "1", "mailbox": "",
    }])
    acc = pd.DataFrame([{"account_id": "ACC-X", "account_name": "Acme Foundation"}])
    ev.to_parquet(tmp_path / "account_events.parquet", index=False)
    acc.to_parquet(tmp_path / "accounts.parquet", index=False)
    monkeypatch.setattr(datastore, "path", lambda n: str(tmp_path / f"{n}.parquet"))
    monkeypatch.setattr(reconcile, "PATH", str(tmp_path / "account_tasks.parquet"))
    monkeypatch.setattr(reconcile, "UPDATES_PATH", str(tmp_path / "account_updates.parquet"))


def test_dry_run_writes_nothing(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    reconcile.run(dry_run=True)
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "Nothing was written" in out
    assert not (tmp_path / "account_tasks.parquet").exists()
    assert not (tmp_path / "account_updates.parquet").exists()


def test_real_run_writes_the_stores(tmp_path, monkeypatch):
    """Same seed, dry_run off: the stores are written (empty is fine — the point is
    that the write path still runs and the step is no longer gated out)."""
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    reconcile.run()
    assert (tmp_path / "account_tasks.parquet").exists()
    assert (tmp_path / "account_updates.parquet").exists()


def test_unparseable_reply_is_reported_not_swallowed(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    monkeypatch.setattr(llm_utils, "_llm_cached", lambda *a, **k: "not json at all")
    reconcile.run()
    out = capsys.readouterr().out
    assert "retrying once" in out and "unparseable on retry too" in out


def test_truncated_reply_is_retried_and_recovers(tmp_path, monkeypatch, capsys):
    """The 2500-token cut was probabilistic — re-measuring the four accounts it
    dropped on 2026-09-22 showed only one failed deterministically. So a retry of
    the SAME prompt usually succeeds, and losing a donor for a night is exactly
    the failure this step exists to prevent."""
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    calls = []

    def flaky(kind, parts, real_fn, stub):
        calls.append(parts[-1])
        # first ask truncates mid-object, retry returns valid JSON
        return ('{"updates": [{"text": "x", "contact": "", "ts": "2026-09-22",'
                if len(calls) == 1 else
                '{"updates": [], "tasks": []}')

    monkeypatch.setattr(llm_utils, "_llm_cached", flaky)
    reconcile.run()
    out = capsys.readouterr().out
    assert "retrying once" in out
    assert "unparseable on retry too" not in out
    assert calls == ["", "retry"], calls          # distinct cache keys


def test_output_budget_is_generous_and_overridable():
    """Observed largest complete reply was ~7.4k chars; 2500 tokens sat on the edge."""
    assert reconcile.MAX_OUTPUT_TOKENS >= 8000


def test_stub_reply_is_inert():
    """The fake-mode stub must produce no work, never invented work."""
    d = json.loads(reconcile._STUB_REPLY)
    assert d == {"updates": [], "tasks": []}


def test_one_bad_account_does_not_discard_the_run(tmp_path, monkeypatch, capsys):
    """The real failure: 48 accounts were reasoned over, account 49 raised, and because
    the stores are written only after the loop, ALL 48 were discarded — while the step
    being optional left the run's exit code at 0."""
    import pandas as pd
    import datastore
    ts = pd.Timestamp.now("UTC").isoformat()
    ev = pd.DataFrame([
        {"event_id": f"discord:{i}", "account_id": f"ACC-{i}", "ts": ts, "source": "discord",
         "channel": f"#a{i}-fr-pc", "author": "x", "content": "sent the budget",
         "ref_id": str(i), "mailbox": ""} for i in (1, 2)])
    acc = pd.DataFrame([{"account_id": "ACC-1", "account_name": "Good Co"},
                        {"account_id": "ACC-2", "account_name": "Boom Co"}])
    ev.to_parquet(tmp_path / "account_events.parquet", index=False)
    acc.to_parquet(tmp_path / "accounts.parquet", index=False)
    monkeypatch.setattr(datastore, "path", lambda n: str(tmp_path / f"{n}.parquet"))
    monkeypatch.setattr(reconcile, "PATH", str(tmp_path / "account_tasks.parquet"))
    monkeypatch.setattr(reconcile, "UPDATES_PATH", str(tmp_path / "account_updates.parquet"))
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)

    def boom_for_second(aid, aname, owner, events, et, eu, team_tasks=None):
        if aid == "ACC-2":
            raise RuntimeError("503 UNAVAILABLE")
        return ([], [{"update_id": "u1", "account_id": aid, "account_name": aname,
                      "contact": "", "owner": "", "text": "did a thing", "ts": ts,
                      "evidence": "", "source": "discord-reconcile", "created_at": ts}])

    monkeypatch.setattr(reconcile, "_reconcile_account", boom_for_second)
    reconcile.run()
    out = capsys.readouterr().out
    assert "FAILED" in out and "run continues" in out
    assert "1 account(s) FAILED" in out
    # the good account's work survived rather than being thrown away with the bad one
    assert (tmp_path / "account_updates.parquet").exists()
    saved = pd.read_parquet(tmp_path / "account_updates.parquet")
    assert "ACC-1" in set(saved["account_id"])


def test_an_account_with_no_new_events_is_not_asked_again(tmp_path, monkeypatch, capsys):
    """Every active account was re-sent to Gemini every night (15 min). With no new timeline
    event since the last run it is carried forward; a new event brings it back."""
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    asked = []
    reply = json.dumps({"updates": [], "tasks": [{"text": "Chase the board decision", "status": "open"}]})
    monkeypatch.setattr(llm_utils, "_llm_cached", lambda kind, parts, fn, stub: asked.append(parts[0]) or reply)
    reconcile.run()
    reconcile.run()
    assert asked == ["ACC-X"], "the second run had nothing new to read"
    assert "1 unchanged since the last run" in capsys.readouterr().out
    tasks = pd.read_parquet(tmp_path / "account_tasks.parquet")
    assert list(tasks["account_id"]) == ["ACC-X"], "the skipped account keeps its tasks"
    ev = pd.read_parquet(tmp_path / "account_events.parquet")
    later = ev.iloc[0].to_dict() | {"event_id": "discord:2", "ts": pd.Timestamp.now("UTC").isoformat(),
                                    "content": "board said yes"}
    pd.concat([ev, pd.DataFrame([later])]).to_parquet(tmp_path / "account_events.parquet", index=False)
    reconcile.run()
    assert asked == ["ACC-X", "ACC-X"]
