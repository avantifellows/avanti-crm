"""Smoke tests: import every pipeline module and verify it doesn't crash
at startup. Catches syntax errors, broken imports, eager I/O on module load.

These intentionally avoid network and require no secrets — they set dummy
env vars before importing modules that read them at module level.
"""

import importlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _set_dummy_env():
    os.environ.setdefault("DISCORD_BOT_TOKEN", "test-discord-token")
    os.environ.setdefault("ANTHROPIC_API_KEY", "")


def test_pipeline_modules_import():
    _set_dummy_env()
    modules = [
        "llm_utils",
        "datastore",
        "gcs_sync",
        "cleanup",
        "build_model",
        "link_profiles",
        "ingest",
        "discord_io",
        "channel_match",
        "formatting",
        "gmail_pull",
        "historical_backfill",
        "discord_in",
        "contact_personal",
        "authorize_me",
        "search",
        "open_questions",
        "webdata",
        "ignore_list",
        "donor_links",
        "channel_links",
        "owner_summary",
        "bot",
    ]
    failures = []
    for m in modules:
        try:
            importlib.import_module(m)
        except SystemExit as e:
            failures.append(f"{m}: SystemExit({e})")
        except Exception as e:
            failures.append(f"{m}: {type(e).__name__}: {e}")
    assert not failures, "Module imports failed:\n" + "\n".join(failures)


def test_required_env_missing_exits():
    from llm_utils import required_env
    os.environ.pop("DEFINITELY_NOT_SET", None)
    try:
        required_env("DEFINITELY_NOT_SET")
        raise AssertionError("expected SystemExit")
    except SystemExit as e:
        assert "DEFINITELY_NOT_SET" in str(e)


def test_required_env_present_returns_value():
    from llm_utils import required_env
    os.environ["TEST_X"] = "hello"
    try:
        assert required_env("TEST_X") == "hello"
    finally:
        os.environ.pop("TEST_X", None)
