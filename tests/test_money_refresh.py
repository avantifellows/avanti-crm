"""Bank Recon's one refresh button runs every money API pull, as the 6-hourly money run does:
bank feed → Razorpay → Stripe → Fidelity grant reports → Chariot → reconcile. A failing step is reported, never hidden, and
doesn't stop the others."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import chariot_api_import  # noqa: E402
import fidelity_email_import  # noqa: E402
import money_refresh  # noqa: E402
import reconcile_only  # noqa: E402
import server  # noqa: E402


@pytest.fixture
def pulls(monkeypatch):
    calls = []
    monkeypatch.setattr(server, "_is_admin", lambda u: True)
    monkeypatch.setattr(server, "importStripeFC", lambda u: calls.append("bank") or {"inserted": 2})
    monkeypatch.setattr(server, "importRazorpayAPI", lambda u: calls.append("razorpay") or {"inserted": 1})
    monkeypatch.setattr(server, "importStripeAPI",
                        lambda u: calls.append("stripe") or {"inserted": 1, "pending": 1})
    monkeypatch.setattr(fidelity_email_import, "run", lambda: calls.append("fidelity") or {"inserted": 1})
    monkeypatch.setattr(chariot_api_import, "run", lambda: calls.append("chariot") or {"inserted": 0})
    monkeypatch.setattr(reconcile_only, "run", lambda: calls.append("reconcile") or {"linked": 3})
    return calls


def test_runs_every_pull_in_the_money_chain_order(pulls):
    res = money_refresh.refreshMoneyFeeds("admin@x")
    assert pulls == ["bank", "razorpay", "stripe", "fidelity", "chariot", "reconcile"]
    assert res["bank"] == {"inserted": 2} and res["stripe"]["pending"] == 1
    assert res["reconcile"] == {"linked": 3}


def test_a_failing_pull_is_reported_and_the_rest_still_run(pulls, monkeypatch):
    def boom(u):
        raise RuntimeError("razorpay keys missing")
    monkeypatch.setattr(server, "importRazorpayAPI", boom)
    res = money_refresh.refreshMoneyFeeds("admin@x")
    assert res["razorpay"] == {"error": "RuntimeError: razorpay keys missing"}
    assert pulls == ["bank", "stripe", "fidelity", "chariot", "reconcile"]


def test_admins_only(pulls, monkeypatch):
    monkeypatch.setattr(server, "_is_admin", lambda u: False)
    with pytest.raises(PermissionError):
        money_refresh.refreshMoneyFeeds("viewer@x")
    assert pulls == []


def test_registered_and_kept_off_the_claude_connector():
    assert server.RPC["refreshMoneyFeeds"] is money_refresh.refreshMoneyFeeds
    import agent_permissions
    assert agent_permissions.GROUP_OF["refreshMoneyFeeds"] == "money_admin"
