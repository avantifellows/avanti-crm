"""Details by stage (field_stages.py) and Documents with Not needed (grant_documents.py), grant page
redesign PR 7. The rule that matters most: hiding a field is display only. A hidden field keeps its
value through an inline edit and through a full-record saveRecord edit.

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
    ("Concept note", "cultivation"), ("Approved", "committed"), ("Signed", "committed"),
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


def test_no_field_of_the_grants_own_is_read_only_but_the_code():
    """The page has no Edit form, so a `view` field could not be corrected anywhere. Before 22 Dec 2026
    an ended grant's term, cost centres and entity were view, and only the form reached them."""
    for f in FS.FIELDS:
        views = [s for s in FS.STAGES if f["modes"][s] == FS.VIEW]
        assert not views or f.get("scope") == "account" or f["key"] == "grant_code", (f["key"], views)


# The create form's fields that Details does not draw, and where the page edits them.
_ELSEWHERE = {
    "account": "_gMoveOpen(", "grant_name": "'grant_name'", "status": "statusMenu(", "notes": "'notes'",
}


def test_every_form_field_edits_somewhere_on_the_page():
    """What the Edit grant form could change, the page can (Akshay, 22 Dec 2026). A field added to the
    form's SCHEMA must get a place on the page, or this fails."""
    import server
    from flag_rules_docs import DOCUMENTS
    drawn = {c for f in FS.FIELDS for c in f["cols"]} | {c for _, c in DOCUMENTS}
    page = "".join((MODS / f).read_text() for f in ("grant_page.js", "grant_move.js", "grant_money.js", "grant_budget.js"))
    allowed = server._INLINE_EDIT["grant"][2]
    for f in server.SCHEMA["Grants"]["fields"]:
        n = f["name"]
        if f.get("auto"):
            continue
        if n in _ELSEWHERE:
            assert _ELSEWHERE[n] in page, n
        else:
            assert n in drawn or server._gg.is_money_field(n) or f"'{n}'" in page, f"{n} edits nowhere on the grant page"
            assert n in allowed, f"{n} has no single-field save"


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
    assert FS.missing(_g(status="Rejected"), "lost", "") == []   # no fields-to-fill out of the funnel


def test_a_renewal_in_conversation_shows_its_link_and_term():
    """It used to start at Renewal due, a pipeline status, where both show (22 Dec 2026)."""
    where = lambda **k: {f["key"]: f["where"] for f in FS.layout(_g(status="In conversation", **k))["fields"]}  # noqa: E731
    new, ren = where(), where(renews_grant_id="GR-OLD")
    assert new["renewal"] == new["term"] == "" and ren["renewal"] == ren["term"] == "details"
    assert {k for k in ren if ren[k] != new[k]} == {"renewal", "term"}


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
    """Hiding is display only. Committed hides the pipeline dates (not on the form); Lost hides
    FC/NFC, Ops POC and the money terms (on the form). Both kinds survive."""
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

    # 2. A form save sends every form field (saveRecord on edit is full-record): hidden ones come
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
    """The box edits through the inline single-field writers, never a
    saveRecord of its own (a partial values dict would blank every field it leaves out)."""
    from pathlib import Path
    import re
    for f in ("grant_details.js", "grant_documents.js"):
        src = (Path(__file__).resolve().parent.parent / "apps_script" / "modules" / f).read_text()
        assert not re.search(r"""runF?\(\s*['"]saveRecord""", src), f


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


def test_a_switch_off_on_one_document_never_covers_another():
    import flag_decisions as D
    assert D.covers("DOC-NEEDED", "mou_link", "DOC-MOU", "mou_link")
    assert not D.covers("DOC-NEEDED", "mou_link", "DOC-BUDGET", "budget_link")
    assert D.covers("DOC-MOU", "", "DOC-MOU", "mou_link")
    assert not D.covers("DOC-MOU", "", "DOC-BUDGET", "budget_link"), "the bug a shared key had"
    assert D.covers("DOC-MOU", "", "DOC-NEEDED", "mou_link") and not D.covers("DOC-MOU", "", "DOC-NEEDED", "proposal_link")
    assert D.covers("DOC-NEEDED", "", "DOC-BUDGET", "budget_link"), "a blank DOC-NEEDED row covers every document"
    assert not D.covers("FIELDS-STAGE", "", "DOC-MOU", "mou_link")


def test_a_whole_flag_dont_flag_on_the_mou_shows_on_its_row(crm_full):
    import webdb

    import flag_suppressions as fsup
    _seed(webdb)
    fsup.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "Agreement is a board letter")
    v = grant_documents.view(webdb.one("grants", "grant_id", "GR-EXF"))
    rows = {r["col"]: r for r in v["rows"]}
    assert rows["mou_link"]["state"] == "not_needed" and rows["mou_link"]["off"]["kind"] == "dont_flag"
    assert rows["budget_link"]["state"] == "missing"


# --- the two boxes, run for real under node -------------------------------------------------------

import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402

MODS = Path(__file__).resolve().parent.parent / "apps_script" / "modules"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
_JS = r"""
var window=globalThis;window.ME={lists:{},all_people:[],can_admin:false};var CAN=true;function _canEdit(){return CAN;}function _arch(v){return !!v;}
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s).replace(/'/g,"\\'");}
function _who(e){return {'fr@example.org':'Asha Example','board@example.org':'Test Board'}[e]||'';}
function _cellAttr(){return '';}
function _inlineText(k,i,f,v,ph){return '<i data-f="'+f+'">'+esc(v||ph||'')+'</i>';}
function _inlineSelKV(k,i,f,v){return '<i data-f="'+f+'">'+esc(v)+'</i>';}
function _inlineDate(k,i,f,v){return '<i data-f="'+f+'">'+esc(v||'')+'</i>';}var _inlineDateCell=_inlineDate;
function dotChip(l,v){return '<div data-l="'+esc(l)+'">'+esc(l)+': '+v+'</div>';}
function _ccDisplay(i,v){return '<i data-f="cost_centre">'+esc(v||'')+'</i>';}function _grantRenewalCard(){return '<div id="gRenew"></div>';}
"""


def _node(expr: str, p: dict):
    src = _JS + "".join((MODS / f).read_text() + "\n" for f in ("ui_table.js", "grant_move.js", "grant_details.js", "grant_documents.js"))
    js = src + f"\nvar P={json.dumps(p)};process.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _page(**g):
    grant = _g(**g)
    return {"grant": grant, "account_id": "ACC-EXAMPLE", "fr_poc": "fr@example.org", "board_poc": "board@example.org",
            "details": FS.layout(grant, fr_poc="fr@example.org", board_poc="board@example.org"),
            "documents": grant_documents.view(grant, {}), "flags": {}}


def _split(h):
    i = h.find("data-show-all")
    return (h, "") if i < 0 else (h[:i], h[i:])


@needs_node
@pytest.mark.parametrize("status,shown,hidden", [
    ("Concept note", ["Likelihood", "Submission deadline", "Donor type"], ["Decision date", "Term", "Cost centres"]),
    ("Sent", ["Likelihood", "Decision date", "Term", "FC / NFC"], ["Submission deadline", "Cost centres"]),
    ("Signed", ["Term", "FC / NFC", "Cost centres", "Line-item adherence", "Board POC"], ["Likelihood", "Submission deadline"]),
    ("Grant Complete / Ended", ["Term", "Cost centres"], ["Likelihood", "Decision date"]),
    ("Rejected", ["Rejection or pass reason", "Donor type"], ["Term", "FC / NFC", "Cost centres"]),
])
def test_details_draws_each_stage_and_lists_the_rest_under_show_all(status, shown, hidden):
    h = _node("_gDetailsHtml(P,_gOpts(P.grant))", _page(status=status))
    main, rest = _split(h)
    for lab in shown:
        assert f'data-l="{lab}"' in main, (status, lab)
    for lab in hidden:
        assert f'data-l="{lab}"' not in main and f'data-l="{lab}"' in rest, (status, lab)
    assert 'data-l="Status"' not in h, "status shows once, in the header"


@needs_node
@pytest.mark.parametrize("status", ["Concept note", "Sent", "Signed", "Grant Complete / Ended", "Rejected", ""])
def test_every_grant_field_in_details_has_an_editor_at_every_stage(status):
    p = _page(status=status, grant_flexibility="Restricted")
    h = "".join(_node(f"{x}", p) for x in ("_gDetailsHtml(P,_gOpts(P.grant))", "_gMovedRow(P,_gOpts(P.grant),'meetings')",
                                          "_gDocumentsHtml(P,_gOpts(P.grant))"))
    for f in FS.FIELDS:
        if f.get("scope") == "account" or f["key"] in ("renewal", "budget_app"):
            continue
        if f["key"] == "grant_code" and "data-change-code" in h:
            continue
        for c in f["cols"]:
            assert f'data-f="{c}"' in h, (status, c)


@needs_node
def test_details_view_mode_is_read_only_and_moved_fields_draw_in_their_box():
    p = _page(status="Signed", comms_cadence="Quarterly", mou_status="Draft")
    h = _node("_gDetailsHtml(P,_gOpts(P.grant))", p)
    assert 'data-l="Grant code"' in h and 'data-f="grant_code"' not in h, "the code is read-only once won"
    assert 'data-f="board_poc"' not in h and "Test Board" in h, "Board POC is the account's, read-only"
    assert 'data-l="Meeting cadence"' not in _split(h)[0] and 'data-l="MoU status"' not in _split(h)[0]
    assert 'data-f="comms_cadence"' in _node("_gMovedRow(P,_gOpts(P.grant),'meetings')", p)
    assert 'data-f="mou_status"' in _node("_gDocumentsHtml(P,_gOpts(P.grant))", p)
    # Before Signed nothing moves to Documents.
    assert 'data-f="mou_status"' not in _node("_gDocumentsHtml(P,_gOpts(P.grant))", _page(status="Sent"))


@needs_node
@pytest.mark.parametrize("flex,text,drawn", [
    ("Restricted", "Place: only the CoE at the example school.", True),
    ("Restricted", "", True),      # blank still shows, so someone fills it in
    ("Flexible", "", True),
    ("", "Any centre", True),      # a text is never hidden
    ("", "", False),
    (" ", "", False),
])
def test_what_the_money_can_be_used_for_shows_once_flexibility_is_set(flex, text, drawn):
    h = _node("_gDetailsHtml(P,_gOpts(P.grant))",
              _page(status="Signed", grant_flexibility=flex, flexibility_description=text))
    assert ('data-f="flexibility_description"' in h) is drawn
    assert ('data-l="What it can be used for"' in h) is drawn
    assert text in h


def test_the_edit_form_calls_the_description_the_same_thing(crm_full):
    import server
    f = next(f for f in server.SCHEMA["Grants"]["fields"] if f["name"] == "flexibility_description")
    assert f["label"] == "What it can be used for"


@needs_node
def test_documents_box_rows_and_the_not_needed_note():
    p = _page(mou_link="https://example.org/mou")
    off = {"source": "grant", "kind": "not_needed", "note": "An internal transfer", "by": "fr@example.org",
           "by_name": "Asha Example", "at": "2026-12-20T10:00:00", "id": "FS-1", "item": "proposal_link"}
    rows = p["documents"]["rows"]
    next(r for r in rows if r["col"] == "proposal_link").update(state="not_needed", off=off)
    h = _node("_gDocumentsHtml(P,_gOpts(P.grant))", p)
    assert h.count("data-doc=") == 6
    assert 'data-doc="mou_link" data-state="have"' in h and 'data-doc="kpi_link" data-state="optional"' in h
    assert "\u201cAn internal transfer\u201d · Asha Example, 2026-12-20 · " in h or "“An internal transfer” · Asha Example, 2026-12-20 · " in h
    assert "_flagUndo(" in h and "Needed again" in h and "Not needed…" in h
    assert "Not needed…" not in _node("(CAN=false,_gDocumentsHtml(P,_gOpts(P.grant)))", p), "viewers see no buttons"
    # A switched-off flag a row already shows is not drawn again as a grey line.
    p["flags"] = {"documents": [{"code": "DOC-MOU", "item": "proposal_link", "switched_off": off},
                                {"code": "DOC-BUDGET", "item": "budget_link", "open": True}]}
    assert [r["code"] for r in _node("_gDocResults(P)", p)] == ["DOC-BUDGET"]


def test_get_grant_page_sends_details_and_documents(crm_full):
    import webdb

    import flag_suppressions as fsup
    import grant_view
    _seed(webdb)
    fsup.setNotNeeded(USER, "GR-EXF", "DOC-NEEDED", "mou_link", "Board letter, no MoU")
    p = grant_view.getGrantPage(USER, "GR-EXF")
    assert p["details"]["stage"] == "committed"
    assert {f["key"]: f["where"] for f in p["details"]["fields"]}["comms_cadence"] == "meetings"
    assert p["documents"]["title"] == "Documents · 0 of 3 needed"
    mou = next(r for r in p["documents"]["rows"] if r["col"] == "mou_link")
    assert mou["state"] == "not_needed" and mou["off"]["by_name"]
    # Today's "No MoU" is off with the same note, so the box is not red for it.
    assert not any(r["open"] for r in p["flags"]["documents"] if r["code"] == "DOC-MOU")
