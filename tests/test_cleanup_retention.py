"""cleanup.py: raw message data goes once past retention, on the VM and in GCS."""
import json
from datetime import datetime, timedelta, timezone

import cleanup
import gcs_sync


def _dump(path, *days_ago):
    now = datetime.now(timezone.utc)
    msgs = [{"id": str(d), "date": (now - timedelta(days=d)).isoformat()} for d in days_ago]
    path.write_text(json.dumps({"threads": [{"id": "t", "messages": msgs}]}))


def test_gmail_dumps_go_by_their_newest_message_and_leave_gcs_too(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    d = tmp_path / "data"
    _dump(d / "gmail_owner_20260801_p01.json", 200, 120)       # day batch, all old: goes
    _dump(d / "gmail_owner_202604_p01.json", 210)              # month batch, old: goes
    _dump(d / "gmail_owner_202608_p01.json", 100, 20)          # old name, a recent message: stays
    _dump(d / "gmail_ravi_20261120_p01.json", 3)                # recent: stays
    (d / "gmail_bad_20260101_p01.json").write_text("{not json")  # unreadable: kept, said
    old = (datetime.now(timezone.utc) - timedelta(days=40)).strftime("%Y-%m-%d")
    new = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%d")
    (d / f"discord_raw_{old}.parquet").write_text("x")
    (d / f"discord_raw_{new}.parquet").write_text("x")
    remote = {"data/gmail_owner_20260801_p01.json", "data/gmail_owner_202604_p01.json",
              f"data/discord_raw_{old}.parquet", "data/gmail_gone_20250101_p01.json"}  # last: GCS only
    deleted = []
    monkeypatch.setattr(gcs_sync, "list_names", lambda pre: {n for n in remote if n.startswith(pre)})
    monkeypatch.setattr(gcs_sync, "delete", lambda names: deleted.extend(names) or len(names))

    want = sorted(["data/gmail_owner_20260801_p01.json", "data/gmail_owner_202604_p01.json",
                   f"data/discord_raw_{old}.parquet"])
    r = cleanup.main(dry_run=True)
    assert sorted(r["expired"]) == want and not deleted
    assert (d / "gmail_owner_202604_p01.json").exists()         # a dry run changes nothing

    cleanup.main()
    assert sorted(deleted) == want
    left = sorted(p.name for p in d.iterdir())
    assert left == sorted(["gmail_owner_202608_p01.json", "gmail_ravi_20261120_p01.json",
                           "gmail_bad_20260101_p01.json", f"discord_raw_{new}.parquet"])


def test_staging_never_deletes_from_gcs(monkeypatch):
    monkeypatch.setattr(gcs_sync, "BUCKET", "some-bucket")
    monkeypatch.setenv("AVANTI_ENV", "staging")
    monkeypatch.setattr(gcs_sync, "_client", lambda: (_ for _ in ()).throw(AssertionError("touched GCS")))
    assert gcs_sync.delete(["data/x.json"]) == 0
