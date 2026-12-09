"""Nightly connector health check: the alerting logic + the Stripe FC probe's failure
branches. Every probe is monkeypatched — no network here (the live API calls are what
the cron run exercises)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import connector_health as ch  # noqa: E402
import stripe_fc  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _fc(monkeypatch, *, status="active", refresh="succeeded", last_pull="fresh"):
    """Link one account and stub the live Stripe read behind account_status()."""
    stripe_fc.save_accounts("u@x", [{"id": "fca_1", "institution_name": "Chase",
                                     "last4": "2194"}])
    if last_pull == "fresh":
        webdb.config_set(stripe_fc.LAST_PULL_KEY, webdb.now_iso(), "system")
    elif last_pull:
        webdb.config_set(stripe_fc.LAST_PULL_KEY, last_pull, "system")
    monkeypatch.setattr(stripe_fc, "_get", lambda p: {
        "status": status, "institution_name": "Chase", "last4": "2194",
        "transaction_refresh": {"status": refresh}})


def test_fc_healthy(db, monkeypatch):
    _fc(monkeypatch)
    assert ch.probe_stripe_fc()["ok"] is True


def test_fc_flags_failing_refresh_on_active_account(db, monkeypatch):
    """The 2026-07-29 incident: consent intact, account 'active', but Chase is failing
    the transaction refresh → no new credits. Must alert."""
    _fc(monkeypatch, refresh="failed")
    r = ch.probe_stripe_fc()
    assert r["ok"] is False
    assert "refresh is FAILING" in r["detail"] and "2194" in r["detail"]
    assert "never recorded" in r["detail"]


def test_fc_one_failed_retry_after_recent_success_is_not_down(db, monkeypatch):
    """Nov 2026 false alarm: the 01:00 refresh succeeded, a second pull an hour later got a
    failed refresh, and Stripe reports only that latest attempt. Not a dead feed."""
    _fc(monkeypatch, refresh="failed")
    stripe_fc.record_refresh_ok("fca_1")
    assert ch.probe_stripe_fc()["ok"] is True


def test_fc_flags_failing_refresh_when_last_success_is_old(db, monkeypatch):
    _fc(monkeypatch, refresh="failed")
    webdb.config_set(stripe_fc.REFRESH_OK_KEY, '{"fca_1": "2026-07-01 01:00"}', "system")
    r = ch.probe_stripe_fc()
    assert r["ok"] is False and "refresh is FAILING" in r["detail"]


def test_fc_flags_lost_consent(db, monkeypatch):
    _fc(monkeypatch, status="inactive")
    r = ch.probe_stripe_fc()
    assert r["ok"] is False and "lost consent" in r["detail"]


def test_fc_flags_stale_pull(db, monkeypatch):
    """Link healthy but the nightly bank_pull stopped running."""
    _fc(monkeypatch, last_pull="2026-07-01 01:00")
    r = ch.probe_stripe_fc()
    assert r["ok"] is False and "last pull" in r["detail"]


def test_fc_flags_no_linked_account(db, monkeypatch):
    r = ch.probe_stripe_fc()
    assert r["ok"] is False and "no bank account linked" in r["detail"]


def test_check_reports_crashed_probe_as_down(db, monkeypatch):
    def boom():
        raise RuntimeError("kaboom")
    monkeypatch.setattr(ch, "PROBES", [boom])
    r = ch.check()[0]
    assert r["ok"] is False and "probe crashed" in r["detail"]


def test_no_email_when_all_healthy(db, monkeypatch):
    monkeypatch.setattr(ch, "PROBES", [lambda: {"name": "X", "ok": True, "detail": "fine"}])
    sent = []
    monkeypatch.setattr("email_common.send_gmail",
                        lambda *a, **k: sent.append(k) or {"id": "1"})
    out = ch.run_and_alert()
    assert out["failing"] == 0 and sent == []


def test_emails_the_owner_when_a_connector_fails(db, monkeypatch):
    monkeypatch.setattr(ch, "PROBES", [
        lambda: {"name": "Stripe FC (Chase bank)", "ok": False, "detail": "refresh FAILING"},
        lambda: {"name": "Razorpay (AF India)", "ok": True, "detail": "API auth OK"}])
    sent = {}
    monkeypatch.setattr("email_common.send_gmail",
                        lambda *a, **k: sent.update(k, args=a) or {"id": "1"})
    out = ch.run_and_alert()
    assert out["failing"] == 1
    assert sent["to"] == ch.ALERT_TO
    assert "Stripe FC" in sent["subject"]
    assert "refresh FAILING" in sent["html_body"]
    # the healthy one is named as context but not alerted on
    assert "Razorpay (AF India)" in sent["html_body"]


def test_dry_never_emails(db, monkeypatch):
    monkeypatch.setattr(ch, "PROBES", [lambda: {"name": "X", "ok": False, "detail": "down"}])
    sent = []
    monkeypatch.setattr("email_common.send_gmail", lambda *a, **k: sent.append(k))
    out = ch.run_and_alert(dry=True)
    assert out["failing"] == 1 and sent == []


def test_result_persisted_for_later_inspection(db, monkeypatch):
    monkeypatch.setattr(ch, "PROBES", [lambda: {"name": "X", "ok": False, "detail": "down"}])
    ch.run_and_alert(dry=True)
    import json
    saved = json.loads(webdb.config_get(ch.LAST_KEY))
    assert saved["failing"] == 1 and saved["results"][0]["name"] == "X"


def test_token_slug_matches_server_for_non_primary_domain():
    """The receipts mailbox is NOT on the primary domain, so the token file is
    namespaced — getting this wrong means the alert email can't authenticate."""
    import server
    assert ch._token_slug("receipts@example.org") == "receipts_example"
    assert ch._token_slug("receipts@example.org") == server._token_slug("receipts@example.org")
    assert ch._token_slug("jane.doe@avantifellows.org") == server._token_slug("jane.doe@avantifellows.org")


def _golden(monkeypatch, built_at):
    """Stub the bucket read: build.json as refresh.sh publishes it."""
    import json
    monkeypatch.setenv("AVANTI_GOLDEN_BUILD_JSON", "gs://example-private-data/golden/output/build.json")
    from google.cloud import storage

    class Blob:
        def download_as_text(self):
            return json.dumps({"built_at": built_at, "rows": 241256})

    class Client:
        def bucket(self, name):
            assert name == "example-private-data"
            return type("B", (), {"blob": lambda self, p: Blob()})()

    monkeypatch.setattr(storage, "Client", Client)


def test_golden_fresh(monkeypatch):
    from datetime import datetime, timedelta, timezone
    _golden(monkeypatch, (datetime.now(timezone.utc) - timedelta(hours=20)).isoformat())
    r = ch.probe_golden_build()
    assert r["ok"] is True and "241,256 rows" in r["detail"]


def test_golden_flags_stale_build(monkeypatch):
    """The 2026-10-18 → 11-02 gap: the Mac never ran the refresh, so no failure alert fired."""
    from datetime import datetime, timedelta, timezone
    _golden(monkeypatch, (datetime.now(timezone.utc) - timedelta(days=8)).isoformat())
    r = ch.probe_golden_build()
    assert r["ok"] is False
    assert "8.0d ago" in r["detail"] and "gcloud auth login" in r["detail"]


def test_golden_flags_missing_stamp(monkeypatch):
    _golden(monkeypatch, "")
    r = ch.probe_golden_build()
    assert r["ok"] is False and "unparseable built_at" in r["detail"]


def _broken_mailbox(*a, **k):
    raise RuntimeError("invalid_grant: token for receipts@example.org revoked")


def test_a_failed_alert_email_falls_back_to_a_discord_dm(db, monkeypatch):
    monkeypatch.setattr(ch, "PROBES", [lambda: {"name": "Gmail tokens", "ok": False, "detail": "crm@ revoked"}])
    monkeypatch.setattr("email_common.send_gmail", _broken_mailbox)
    webdb.insert("team", {"team_id": "T1", "name": "Alex Sample", "email": ch.ALERT_TO.upper(), "discord_id": "42"})
    dms = []
    monkeypatch.setattr("email_sync.send_dm", lambda did, text: dms.append((did, text)) or True)
    out = ch.run_and_alert()
    assert "invalid_grant" in out["emailed"]["error"] and out["dm"] == {"to": "42", "sent": True}
    assert dms[0][0] == "42" and "Gmail tokens: crm@ revoked" in dms[0][1] and "Emailing this alert failed" in dms[0][1]


def test_no_email_and_no_discord_is_loud(db, monkeypatch):
    monkeypatch.setattr(ch, "PROBES", [lambda: {"name": "X", "ok": False, "detail": "down"}])
    monkeypatch.setattr("email_common.send_gmail", _broken_mailbox)
    with pytest.raises(RuntimeError, match="no team.discord_id"):
        ch.run_and_alert()


def _cron_times(minute: str, hour: str) -> list[int]:
    """Minutes of the day a crontab line fires (the forms vm/cron/crontab uses)."""
    def field(f, top):
        if f == "*":
            return list(range(top))
        if f.startswith("*/"):
            return list(range(0, top, int(f[2:])))
        return [int(x) for x in f.split(",")]
    return sorted(h * 60 + m for h in field(hour, 24) for m in field(minute, 60))


def test_every_job_window_covers_its_longest_cron_gap():
    """A window shorter than the longest gap between runs alarms on a healthy job: committed_pickup
    (15 h overnight gap, 10 h window) was reported "not run for 14h" every morning."""
    from pathlib import Path
    lines = (Path(__file__).resolve().parent.parent / "vm/cron/crontab").read_text().splitlines()
    assert set(ch.JOB_SCRIPTS) == set(ch.JOB_WINDOWS_H)
    for job, script in ch.JOB_SCRIPTS.items():
        line = next((l for l in lines if not l.startswith("#") and script in l), None)
        assert line, f"{job}: {script} is not in the crontab"
        minute, hour = line.split()[:2]
        t = _cron_times(minute, hour)
        gap = max([b - a for a, b in zip(t, t[1:])] + [t[0] + 1440 - t[-1]])
        assert ch.JOB_WINDOWS_H[job] * 60 > gap, f"{job}: window {ch.JOB_WINDOWS_H[job]}h, longest gap {gap / 60:.1f}h"


def test_golden_unconfigured_is_skipped(monkeypatch):
    monkeypatch.delenv("AVANTI_GOLDEN_BUILD_JSON", raising=False)
    r = ch.probe_golden_build()
    assert r["ok"] is True and "not configured" in r["detail"]
