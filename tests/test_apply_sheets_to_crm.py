"""Tests for scripts/apply_sheets_to_crm.py.

Money phrase: the script prints the money phrase it expects for a grant create, the operator
confirms that exact text, and --apply refuses to write if the bridge's phrase differs. So the
script's copy must build the same string as agent_rpc's create path."""
import importlib.util
from pathlib import Path

import agent_rpc

_spec = importlib.util.spec_from_file_location(
    "apply_sheets_to_crm", Path(__file__).resolve().parent.parent / "scripts" / "apply_sheets_to_crm.py")
apply_sheets = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(apply_sheets)


def _bridge_phrase(values: dict) -> str:
    """What agent_rpc's saveRecord create path builds (see _router), minus validation."""
    return agent_rpc._money_phrase(
        "Grants", f"(new) {values.get('grant_name') or ''}".strip(), {"currency": values.get("currency") or ""},
        [{"field": k, "old": "", "new": str(v)} for k, v in values.items()
         if k in agent_rpc.FIELDS["Grants"] and str(v).strip() and str(v).strip() != "0"])


def test_phrase_matches_bridge_without_amounts():
    v = {"account": "Acme Trust", "grant_name": "Cultivation", "grant_code": "ACM-CUL", "status": "Qualified lead",
         "grant_type": "Foundation", "entity": "AF India", "currency": "INR", "notes": "x"}
    assert apply_sheets.money_phrase(v) == _bridge_phrase(v)
    assert "_amount" not in apply_sheets.money_phrase(v)


def test_phrase_matches_bridge_with_amounts():
    v = {"account": "Sample Giving", "grant_name": "Girls research", "entity": "AF USA", "currency": "USD",
         "fy26_amount": "50000", "fy27_amount": "0", "fy27_carry": ""}
    assert apply_sheets.money_phrase(v) == _bridge_phrase(v)
    assert "fy26_amount (blank) -> 50000 USD" in apply_sheets.money_phrase(v)
    assert "fy27_amount" not in apply_sheets.money_phrase(v)


def _fake_rpc(old_status, calls):
    def rpc(method, args):
        calls.append((method, args))
        if method == "agentPatch" and not args[3]:   # preview
            return {"diff": [{"field": "status", "old": old_status, "new": args[2]["status"]},
                             {"field": "rejection_reason", "old": "", "new": args[2]["rejection_reason"]}],
                    "if_unchanged": "fp"}
        return {"ok": True}
    return rpc


_ROW = {"action": "change grant field", "grant_id": "GR-1"}
_V = {"set": {"status": "Deprioritized", "rejection_reason": "Not relevant"}, "expect": {"status": "Qualified lead"}}


def test_change_grant_field_writes_when_value_is_as_reviewed(monkeypatch):
    calls = []
    monkeypatch.setattr(apply_sheets, "rpc", _fake_rpc("Qualified lead", calls))
    entry = apply_sheets.apply_row(_ROW, _V)
    assert calls[-1] == ("agentPatch", ["Grants", "GR-1", _V["set"], True, "fp"])
    assert entry["before"] == {"status": "Qualified lead", "rejection_reason": ""}


def test_change_grant_field_refuses_when_changed_since_dry_run(monkeypatch):
    calls = []
    monkeypatch.setattr(apply_sheets, "rpc", _fake_rpc("In conversation", calls))
    try:
        apply_sheets.apply_row(_ROW, _V)
        raise AssertionError("should have refused")
    except apply_sheets.RpcError as e:
        assert "not the value the plan expected" in str(e)
    assert all(not c[1][3] for c in calls)   # only the preview went out


def test_new_contact_creates_through_saverecord_and_logs_the_id(monkeypatch):
    calls = []
    monkeypatch.setattr(apply_sheets, "rpc", lambda m, a: calls.append((m, a)) or {"id": "C-1"})
    v = {"full_name": "Test Donor", "account": "Sample Awards for social innovation"}
    entry = apply_sheets.apply_row({"action": "new contact"}, v)
    assert calls == [("saveRecord", [{"table": "Contacts", "values": v}])]
    assert entry["created"] == "C-1" and entry["table"] == "Contacts"
