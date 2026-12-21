"""Details by stage (field_stages.py) and Documents with Not needed (grant_documents.py), grant page
redesign PR 7. The rule that matters most: hiding a field is display only. A hidden field keeps its
value through an inline edit and through a full-record saveRecord edit from the Edit form.

Fake data only: Example Foundation, EXF-ORG, Test Donor.
"""
from __future__ import annotations

import pytest

import field_stages as FS
import flag_engine
import grant_documents
from tests.conftest import USER


def _g(**kw):
    g = {"grant_id": "GR-EXF", "account": "Example Foundation", "status": "Signed", "entity": "AF India",
         "grant_code": "EXF-ORG", "start_date": "2026-04-01", "end_date": "2027-03-31"}
    g.update(kw)
    return g


# --- the table ------------------------------------------------------------------------------

@pytest.mark.parametrize("status,stage", [
    ("Qualified lead", "cultivation"), ("Concept note", "cultivation"), ("Sent", "pipeline"),
    ("Renewal due", "pipeline"), ("Approved", "committed"), ("Signed", "committed"),
    ("Grant Complete / Ended", "ended"), ("Rejected", "lost"), ("Deprioritized", "lost"),
    ("On hold", "lost"), ("", "")])
def test_stage_of_uses_the_funnel_bucket(status, stage):
    assert FS.stage_of(status) == stage


def test_every_field_has_a_mode_for_every_stage():
    for f in FS.FIELDS:
        assert set(f["modes"]) == set(FS.STAGES), f["key"]
        assert set(f["modes"].values()) <= {FS.SHOW, FS.VIEW, FS.MOVE, FS.HIDE}, f["key"]
        if FS.MOVE in f["modes"].values():
            assert f.get("box"), f"{f['key']} moves, so it names the box it moves to"
    assert "status" not in FS.BY_KEY, "status shows once, in the header"


def test_board_4_choices():
    m = FS.mode
    assert [m("likelihood", s) for s in FS.STAGES] == ["show", "show", "hide", "hide", "hide"]
    assert m("app_deadline", "cultivation") == "show" and m("app_deadline", "pipeline") == "hide"
    assert m("decision_date", "pipeline") == "show" and m("decision_date", "committed") == "hide"
    assert m("rejection_reason", "lost") == "show" and m("rejection_reason", "committed") == "hide"
    assert m("grant_code", "pipeline") == "show" and m("grant_code", "committed") == "view"
    assert m("cost_centre", "committed") == "move" and FS.BY_KEY["cost_centre"]["box"] == "budget"
    assert m("comms_cadence", "committed") == "move" and FS.BY_KEY["comms_cadence"]["box"] == "meetings"
    assert m("mou_status", "committed") == "move" and FS.BY_KEY["mou_status"]["box"] == "documents"
    # A blank status hides nothing.
    assert all(m(f["key"], "") == "show" for f in FS.FIELDS)


def test_board_poc_shows_at_every_stage_and_is_read_only():
    f = FS.BY_KEY["board_poc"]
    assert f["scope"] == "account" and f["readonly"]
    assert all(FS.mode("board_poc", s) != "hide" for s in FS.STAGES)


def test_af_usa_hides_the_budget_app_fields_at_every_stage():
    for key in FS.AF_INDIA_ONLY:
        for st in FS.STAGES:
            assert FS.mode(key, st, "AF USA") == "hide", (key, st)
    assert FS.mode("cost_centre", "committed", "AF India") == "move"


def test_core_lists_and_missing():
    assert FS.missing(_g(fc_nfc="FC", cost_centre="X", grant_flexibility="Restricted",
                         line_item_adherence="Yes", utilisation="Full utilisation"),
                      "committed", "AS") == []
    miss = FS.missing(_g(start_date=""), "committed", "")
    assert miss[:3] == ["term", "fr_poc", "fc_nfc"]
    assert FS.missing(_g(entity="AF USA", fc_nfc="FC"), "committed", "AS") == []
    assert FS.missing(_g(status="Sent", fy28_amount="1,00,000"), "pipeline", "AS") == []
    assert FS.missing(_g(status="Sent"), "pipeline", "AS") == ["amount_ahead"]
    assert "renews" in FS.missing(_g(status="Renewal due", fy27_amount="5"), "pipeline", "AS")
    assert FS.missing(_g(status="Rejected"), "lost", "") == []   # no fields-to-fill out of the funnel


def test_layout_lists_every_field_so_show_all_needs_no_second_call():
    out = FS.layout(_g(likelihood="High", app_deadline="2026-01-10"), fr_poc="AS", board_poc="")
    assert out["stage"] == "committed" and out["stage_label"] == "Committed"
    keys = [f["key"] for f in out["fields"]]
    assert keys == [f["key"] for f in FS.FIELDS]
    by = {f["key"]: f for f in out["fields"]}
    assert by["likelihood"]["mode"] == "hide" and not by["likelihood"]["blank"]
    assert by["board_poc"]["blank"] and by["board_poc"]["readonly"]
    assert by["fc_nfc"]["core"] and by["fc_nfc"]["blank"]
    assert {m["key"] for m in out["missing"]} >= {"fc_nfc", "cost_centre"}


# --- hiding is display only, through the real write paths ------------------------------------

def _seed(webdb, status="Signed"):
    webdb.insert("grants", {"grant_id": "GR-EXF", "grant_code": "EXF-ORG", "account": "Example Foundation",
                            "grant_name": "Example Labs", "status": status, "entity": "AF India",
                            "grant_type": "Foundation", "currency": "INR", "fy27_amount": "1000000",
                            "likelihood": "High", "app_deadline": "2026-01-10", "decision_date": "2026-02-01",
                            "start_date": "2026-04-01", "end_date": "2027-03-31", "fc_nfc": "FC",
                            "ops_poc": "Ravi Test", "line_item_adherence": "Yes",
                            "created_by": "t", "created_at": webdb.now_iso()})


def _hidden_cols(g):
    out = FS.layout(g)
    return [c for f in out["fields"] if f["mode"] == "hide" for c in FS.BY_KEY[f["key"]]["cols"]]


@pytest.mark.parametrize("status", ["Signed", "Rejected"])
def test_a_hidden_field_keeps_its_value_through_every_edit(crm_full, status):
    """Hiding is display only. Committed hides the pipeline dates (not on the Edit form);
    Lost hides FC/NFC, Ops POC and the money terms (on the Edit form). Both kinds survive."""
    import server
    import webdb
    _seed(webdb, status)
    g0 = webdb.one("grants", "grant_id", "GR-EXF")
    hidden = {c: g0[c] for c in _hidden_cols(g0) if str(g0.get(c) or "")}
    assert len(hidden) >= 3, f"the test needs hidden fields with values at {status}"

    # 1. An inline edit (what Details' cells call) writes that one field only.
    server.setInlineField(USER, "grant", "GR-EXF", "grant_type", "CSR")
    g = webdb.one("grants", "grant_id", "GR-EXF")
    assert {c: g[c] for c in hidden} == hidden and g["grant_type"] == "CSR"

    # 2. The Edit form sends every form field (saveRecord on edit is full-record): hidden ones come
    # back with their stored values; columns not on the form are never written.
    cfg = server.getFormConfig(USER, "Grants", "GR-EXF")
    values = {f["name"]: f["value"] for f in cfg["fields"] if not f.get("auto")}
    on_form = {c for c in hidden if c in values}
    assert all(values[c] == hidden[c] for c in on_form), "the form carries the hidden fields"
    values["notes"] = "Edited from the form"
    out = server.saveRecord(USER, {"table": "Grants", "id": "GR-EXF", "values": values})
    assert not (out or {}).get("error"), out
    g = webdb.one("grants", "grant_id", "GR-EXF")
    assert {c: g[c] for c in hidden} == hidden and g["notes"] == "Edited from the form"


def test_grant_details_js_never_sends_a_partial_record():
    """The box edits through the inline single-field writers and the full Edit form, never a
    saveRecord of its own (a partial values dict would blank every field it leaves out)."""
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "apps_script" / "modules" / "grant_details.js").read_text()
    assert "saveRecord" not in src


# --- Documents ----------------------------------------------------------------------------------

def _docs(g, snap=None):
    return grant_documents.view(g, snap if snap is not None else {})


def test_documents_count_the_needed_ones():
    v = _docs(_g(mou_link="https://example.org/mou", folder_link="https://example.org/f"))
    st = {r["col"]: r["state"] for r in v["rows"]}
    assert st == {"mou_link": "have", "proposal_link": "missing", "budget_link": "missing",
                  "reports_link": "missing", "kpi_link": "optional", "folder_link": "optional"}
    assert (v["have"], v["needed"], v["title"]) == (1, 4, "Documents · 1 of 4 needed")


def test_not_needed_needs_a_note_and_shows_it_and_clears_no_mou(crm_full):
    import webdb

    import flag_suppressions as fsup
    from apierrors import UserError
    _seed(webdb)
    with pytest.raises(UserError, match="note is required"):
        fsup.setNotNeeded(USER, "GR-EXF", "DOC-NEEDED", "proposal_link", "  ")
    fsup.setNotNeeded(USER, "GR-EXF", "DOC-NEEDED", "proposal_link", "An internal transfer")
    fsup.setNotNeeded(USER, "GR-EXF", "DOC-NEEDED", "mou_link", "Board letter, no MoU")
    g = webdb.one("grants", "grant_id", "GR-EXF")
    v = grant_documents.view(g, who=lambda e: "Alex Sample")
    rows = {r["col"]: r for r in v["rows"]}
    assert rows["proposal_link"]["state"] == "not_needed"
    off = rows["proposal_link"]["off"]
    assert (off["note"], off["by"], off["by_name"]) == ("An internal transfer", USER, "Alex Sample")
    assert off["id"].startswith("FS-") and off["at"]
    assert (v["have"], v["needed"]) == (0, 2)
    # The same Not needed covers today's DOC-MOU, so "No MoU" leaves the counts now.
    ctx = flag_engine.context()
    res = {r["code"]: r for r in flag_engine.run(g, ctx)}
    assert res["DOC-MOU"]["state"] == "fired" and res["DOC-MOU"]["switched_off"]["note"] == "Board letter, no MoU"
    assert not flag_engine.is_open(res["DOC-MOU"]) and flag_engine.is_open(res["DOC-BUDGET"])


def test_an_admin_default_marks_a_document_not_needed_for_a_kind(crm_full):
    import webdb

    import flag_suppressions as fsup
    _seed(webdb)
    fsup.setFlagDefault(USER, "AF India", "DOC-NEEDED", "Reports go to the board, not the donor",
                        item="reports_link")
    v = grant_documents.view(webdb.one("grants", "grant_id", "GR-EXF"))
    row = next(r for r in v["rows"] if r["col"] == "reports_link")
    assert row["state"] == "not_needed" and row["off"]["source"] == "default"
    assert row["off"]["default_for"] == "AF India"
