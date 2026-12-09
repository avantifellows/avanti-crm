"""RPC failures must be LOUD and non-leaky (PR-3B):
- an exception → HTTP 500 + a generic message with a ref (not the raw exception
  text, which leaked SQLite errors / file paths / column names), full traceback
  to the server log.
- a read-only denial → HTTP 403 (not a silent 200).
The google.script.run shim routes any body with `.error` to the toast regardless
of status, so these status changes don't break the SPA.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402

client = TestClient(server.app)


def test_exception_is_500_generic_with_ref(monkeypatch):
    secret = "RAW-SECRET-/data/crm.sqlite-column-xyz"

    def boom(user, *a):
        raise RuntimeError(secret)

    monkeypatch.setitem(server.RPC, "boom", boom)
    monkeypatch.setattr(server, "_rpc_allowed", lambda m, u: True)

    r = client.post("/api/rpc", json={"method": "boom", "args": []})
    assert r.status_code == 500
    body = r.json()
    assert "ref" in body["error"].lower()
    # the raw exception text must NOT reach the client
    assert secret not in body["error"]
    assert "RuntimeError" not in body["error"]


def test_denial_is_403(monkeypatch):
    monkeypatch.setattr(server, "_rpc_allowed", lambda m, u: False)
    monkeypatch.setitem(server.RPC, "boom", lambda user, *a: "ok")
    r = client.post("/api/rpc", json={"method": "boom", "args": []})
    assert r.status_code == 403
    assert "error" in r.json()


def test_unknown_method_is_400():
    r = client.post("/api/rpc", json={"method": "definitely_not_a_method", "args": []})
    assert r.status_code == 400
