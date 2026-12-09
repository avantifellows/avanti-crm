"""A nightly pull must not delete the dumps of earlier pulls in the same month.

The batch key used to be YYYYMM, so every --since-last-run pull (window = last ~2 days) deleted the
whole month's gmail_<label>_<YYYYMM>_p*.json and rewrote them with only its window: mail from earlier
in the month dropped out of emails.parquet. The key is now the pull's start day.
"""
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gmail_pull


class _Empty:
    """Gmail service stub whose thread search returns nothing."""
    def users(self): return self
    def threads(self): return self
    def list(self, **kw): return self
    def execute(self): return {}


def test_nightly_pull_keeps_earlier_dumps(tmp_path, monkeypatch):
    monkeypatch.setattr(gmail_pull, "DATA_DIR", str(tmp_path))
    earlier = [tmp_path / "gmail_alice_202610_p01.json", tmp_path / "gmail_alice_20261003_p01.json"]
    for f in earlier:
        f.write_text('{"threads": []}')
    rerun = tmp_path / "gmail_alice_20261010_p01.json"
    rerun.write_text('{"threads": []}')
    gmail_pull.pull(_Empty(), "alice", datetime(2026, 10, 10), datetime(2026, 10, 12), 3)
    assert all(f.exists() for f in earlier)          # other days' dumps survive
    assert not rerun.exists()                        # a re-run of the same window replaces its own
