"""A reporting obligation says which teams it needs input from (the FR team, 2026-10-05).

Program → the grant's Ops PoC co-owns the report task, so it reaches Ops in the same lead
window as the FR owner. Finance → a label on the task; the FR owner asks finance."""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="crm_repin_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
webdb.ensure_schema()
import apierrors  # noqa: E402
import reporting_inputs  # noqa: E402
import server  # noqa: E402

SOON = (date.today() + timedelta(days=5)).isoformat()


def _seed():
    if not webdb.one("accounts", "account_id", "ACC-IN"):
        webdb.insert("accounts", {"account_id": "ACC-IN", "account_name": "InputCo", "fr_poc": "FR"})
        webdb.insert("grants", {"grant_id": "G-IN", "account": "InputCo", "grant_name": "Grant In",
                                "ops_poc": "OP"})


def _item(rid):
    return next(i for i in server._reporting_items() if i["reporting_id"] == rid)


def test_no_inputs_ticked_leaves_the_task_as_it_was():
    _seed()
    rid = server.addReporting("u@x", "grant", "G-IN", "Progress Report", "", SOON)["id"]
    it = _item(rid)
    assert it["owner"] == "FR" and "needs" not in it["text"]


def test_program_update_puts_ops_on_the_task(monkeypatch):
    _seed()
    rid = server.addReporting("u@x", "grant", "G-IN", "Progress Report", "", SOON)["id"]
    reporting_inputs.setReportingInputs("u@x", rid, True, False)
    it = _item(rid)
    assert it["owner"] == "FR,OP"
    assert it["text"].endswith("· needs Program input")
    # and it reaches Ops' own task list, not only the FR owner's
    monkeypatch.setattr(server, "_my_initials", lambda u: "OP")
    assert any(t["task_id"] == rid for t in server.getMyTasks("ops@x"))


def test_financial_update_is_a_label_for_the_fr_owner():
    _seed()
    rid = server.addReporting("u@x", "grant", "G-IN", "Utilisation Certificate", "", SOON)["id"]
    reporting_inputs.setReportingInputs("u@x", rid, True, True)
    it = _item(rid)
    assert it["owner"] == "FR,OP" and it["text"].endswith("· needs Program + Finance input")
    reporting_inputs.setReportingInputs("u@x", rid, False, True)
    it = _item(rid)
    assert it["owner"] == "FR" and it["text"].endswith("· needs Finance input")


def test_flags_are_text_and_cleared_with_blank_not_zero():
    _seed()
    rid = server.addReporting("u@x", "grant", "G-IN", "Progress Report", "", SOON)["id"]
    reporting_inputs.setReportingInputs("u@x", rid, True, True)
    reporting_inputs.setReportingInputs("u@x", rid, False, False)
    r = webdb.one("reporting_timelines", "reporting_id", rid)
    assert r["needs_program"] == "" and r["needs_finance"] == ""


def test_a_series_is_set_in_one_call():
    _seed()
    res = server.addReportingSeries("u@x", "grant", "G-IN", "Quarterly update", "",
                                    "quarterly", SOON, 4, "")
    out = reporting_inputs.setReportingInputs("u@x", res["series_id"], True, False, True)
    assert out["updated"] == 4
    rows = webdb.rows("reporting_timelines", "series_id=?", (res["series_id"],))
    assert all(r["needs_program"] == "1" for r in rows)


def test_an_unknown_row_is_refused_with_a_readable_error():
    with pytest.raises(apierrors.UserError):
        reporting_inputs.setReportingInputs("u@x", "REP-nope", True, False)


def test_the_rpc_is_registered():
    assert server.RPC["setReportingInputs"] is server.reporting_inputs.setReportingInputs


@pytest.mark.parametrize("rtype,uc", [
    ("UC", True), ("Audited UC", True), ("Quarterly Company Certified UC", True),
    ("Utilization Certificate (Audited)", True), ("Utilisation certificate", True),
    ("Finance / Utilization Reports", True), ("Interim Financial report", True),
    ("Program Update Reports", False),
    ("Quarterly Report", False), ("Success Stories", False)])
def test_what_counts_as_a_utilisation_certificate(rtype, uc):
    assert reporting_inputs.is_uc(rtype) is uc


def test_a_new_uc_needs_finance_by_default_and_a_series_too():
    _seed()
    rid = server.addReporting("u@x", "grant", "G-IN", "Audited UC", "", SOON)["id"]
    assert webdb.one("reporting_timelines", "reporting_id", rid)["needs_finance"] == "1"
    assert _item(rid)["text"].endswith("· needs Finance input")
    res = server.addReportingSeries("u@x", "grant", "G-IN", "Utilization Certificate (Company Certified)",
                                    "", "quarterly", SOON, 2, "")
    rows = webdb.rows("reporting_timelines", "series_id=?", (res["series_id"],))
    assert [r["needs_finance"] for r in rows] == ["1", "1"]
    # a non-UC starts unticked, and an explicit untick on a UC sticks
    other = server.addReporting("u@x", "grant", "G-IN", "Progress Report", "", SOON)["id"]
    assert (webdb.one("reporting_timelines", "reporting_id", other)["needs_finance"] or "") == ""
    reporting_inputs.setReportingInputs("u@x", rid, False, False)
    assert webdb.one("reporting_timelines", "reporting_id", rid)["needs_finance"] == ""
