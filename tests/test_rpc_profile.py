"""The profiler that measures slow pages on prod's data must never run a write, and only an
admin may use it."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import rpc_profile  # noqa: E402
import server  # noqa: E402


def test_only_admins_profile_and_only_reads(monkeypatch):
    monkeypatch.setattr(server, "_is_admin", lambda u: u == "boss@x")
    with pytest.raises(PermissionError):
        rpc_profile.profileRpc("someone@x", "getHelp")
    with pytest.raises(ValueError):
        rpc_profile.profileRpc("boss@x", "skipReceipt", ["DON-1"])
    out = rpc_profile.profileRpc("boss@x", "getHelp")
    assert out["method"] == "getHelp" and out["ms"] >= 0 and out["top"]
    assert "profileRpc" in server.RPC


def test_slow_calls_are_logged(monkeypatch, capsys):
    monkeypatch.setattr(rpc_profile, "SLOW_MS", 0)
    assert rpc_profile.timed("m", "u", lambda user, x: x + 1, 1) == 2
    assert "[slow-rpc] method=m" in capsys.readouterr().err
