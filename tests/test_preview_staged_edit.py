"""Staging a Donor Files row, then saving it.

Every control used to write the moment it was touched, so a half-finished classification was
already in the database: pick a Type and the Sub-type still belonged to the old one until you
reached it. The AF USA ops lead asked for an explicit Save, and for the Sub-type list to be narrowed by the Type
chosen first. The staging functions are run for real here — `node --check` cannot catch a wrong
key or a stale read.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile

import pytest

from conftest import preview_js

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_WANT = ("var _DF_SUBTYPES=", "var _DF_SUBTYPES_BY_TYPE=", "function _dfSubOpts(",
         "function _dfStaged(", "function _dfVal(", "function _dfDirty(", "function _dfStage(")

_STUB = """
var esc=function(s){return String(s==null?'':s);};
var window=this;
// The file's idiom is `window.ME && ME.lists` — a bare global read, so bind both.
var ME={lists:{}}; window.ME=ME;
var _repainted=[];
function _dfRepaintRow(id){_repainted.push(id);}
window._dfRows=[{file_id:'F1', type_section:'Financials', sub_type:'Audited financials',
                 fy:'FY 2025-26', fy_to:'', review_status:'Unreviewed', notes:''}];
"""


def _run(js: str) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(_STUB + preview_js(*_WANT) + "\n" + js)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}"
    return json.loads(r.stdout)


def test_editing_stages_and_does_not_write():
    """The whole point: nothing reaches the database until Save."""
    got = _run("""
      _dfStage('F1','review_status','Reviewed');
      console.log(JSON.stringify({
        staged:_dfStaged('F1'), dirty:_dfDirty('F1'),
        row_untouched:window._dfRows[0].review_status,
        shown:_dfVal(window._dfRows[0],'review_status')}));""")
    assert got["staged"] == {"review_status": "Reviewed"}
    assert got["dirty"] is True
    assert got["row_untouched"] == "Unreviewed", "the row itself must not change before Save"
    assert got["shown"] == "Reviewed", "but the control shows what you picked"


def test_setting_a_value_back_to_the_original_is_not_a_change():
    """Otherwise Save stays lit after you undo your own edit."""
    got = _run("""
      _dfStage('F1','review_status','Reviewed');
      _dfStage('F1','review_status','Unreviewed');
      console.log(JSON.stringify({dirty:_dfDirty('F1'), staged:_dfStaged('F1')}));""")
    assert got["dirty"] is False and got["staged"] == {}


def test_the_subtype_list_is_narrowed_by_the_type():
    got = _run("""console.log(JSON.stringify({
        agreement:_dfSubOpts('Agreement / Grant Letter',''),
        dd:_dfSubOpts('Due Diligence',''),
        uc:_dfSubOpts('Utilization Certificate','')}));""")
    assert got["agreement"] == ["", "MoU", "Grant / sanction letter"]
    assert "Organisation information form" in got["dd"] and "MoU" not in got["dd"]
    assert got["uc"] == ["", "Utilization Certificate"]


def test_a_files_current_subtype_is_always_offered():
    """357 rows hold a pairing this map would not propose. A dropdown must never silently drop
    what a file already says."""
    got = _run("""console.log(JSON.stringify({
        opts:_dfSubOpts('Meeting Notes','Budget')}));""")
    assert "Budget" in got["opts"], "off-map, but it is what the file says"


def test_changing_the_type_clears_a_subtype_the_new_type_does_not_offer():
    """`Financials + Audited financials` → switch to Agreement, and 'Audited financials' is no
    longer a claim anyone made."""
    got = _run("""
      _dfStage('F1','type_section','Agreement / Grant Letter');
      console.log(JSON.stringify({staged:_dfStaged('F1')}));""")
    assert got["staged"]["type_section"] == "Agreement / Grant Letter"
    assert got["staged"]["sub_type"] == "", "the stale sub-type is cleared, not carried over"


def test_a_subtype_that_survives_the_new_type_is_kept():
    got = _run("""
      window._dfRows[0].sub_type='Budget';
      _dfStage('F1','type_section','Proposal & Budget');
      console.log(JSON.stringify({staged:_dfStaged('F1')}));""")
    assert "sub_type" not in got["staged"], "Budget is valid for Proposal & Budget — leave it alone"


def test_an_unknown_type_offers_the_full_list():
    """Not having an opinion about a Type must not empty its Sub-type list."""
    got = _run("""console.log(JSON.stringify({n:_dfSubOpts('Research','').length}));""")
    assert got["n"] > 5


def test_the_span_stages_like_any_other_field():
    got = _run("""
      _dfStage('F1','fy_to','FY 2027-28');
      console.log(JSON.stringify({staged:_dfStaged('F1'), dirty:_dfDirty('F1')}));""")
    assert got["staged"] == {"fy_to": "FY 2027-28"} and got["dirty"] is True


# ---- the period picker follows the entity ----------------------------------------------
def _run_fy(js: str) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(_STUB + preview_js("var _DF_FYS=", "var _DF_CYS=", "function _dfFyOpts(") + "\n" + js)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}"
    return json.loads(r.stdout)


def test_an_af_usa_file_is_filed_by_calendar_year():
    """AF USA books on the calendar year, so offering it only fiscal years meant an AF USA file
    could only be given a period it does not have."""
    got = _run_fy("""console.log(JSON.stringify({
        usa:_dfFyOpts('','AF USA'), india:_dfFyOpts('','AF India')}));""")
    assert all(x == "" or x.startswith("CY ") for x in got["usa"])
    assert "CY 2026" in got["usa"] and "FY 2026-27" not in got["usa"]
    assert all(x == "" or x.startswith("FY ") for x in got["india"])


def test_an_unknown_entity_still_offers_fiscal_years():
    """AF India is the default; only AF USA is the calendar-year exception. A file with no grant
    on a split account must not silently become CY."""
    for ent in ("", "Unknown"):
        got = _run_fy("console.log(JSON.stringify({o:_dfFyOpts('',%s)}));" % json.dumps(ent))
        assert "FY 2026-27" in got["o"] and "CY 2026" not in got["o"]


def test_the_value_a_file_already_has_is_never_dropped():
    """123 files already hold a CY value the FY-only list never offered — and one holds CY 2042,
    from the unanchored year parser. Both must stay selectable."""
    got = _run_fy("""console.log(JSON.stringify({
        odd_cy:_dfFyOpts('CY 2042','AF USA'), fy_on_usa:_dfFyOpts('FY 2021-22','AF USA')}));""")
    assert "CY 2042" in got["odd_cy"]
    assert "FY 2021-22" in got["fy_on_usa"], "an AF USA file mis-filed as FY keeps its value visible"


# ---- attaching a grant ------------------------------------------------------------------
def _run_grants(js: str) -> dict:
    stub = _STUB + """
window._dfGrants={'Acme Inc.':[{id:'ACM-1',label:'FY 2025-26 · Acme CoE'},
                                {id:'ADB-2',label:'FY 2026-27 · Adobe Scholarships'}],
                  'Other Donor':[{id:'OTH-1',label:'FY 2025-26 · Something'}]};
"""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(stub + preview_js("function _dfGrantOpts(") + "\n" + js)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}"
    return json.loads(r.stdout)


def test_a_file_can_only_be_attached_to_its_own_donors_grants():
    """A file with no grant had no control at all in the tree — there was no way to give it one.
    Now it gets a picker, and the picker only offers grants that donor actually has: typing a code
    by hand is how a document ends up on the wrong grant."""
    got = _run_grants("""console.log(JSON.stringify({
        adobe:_dfGrantOpts('Acme Inc.','').map(function(o){return o.value;}),
        other:_dfGrantOpts('Other Donor','').map(function(o){return o.value;})}));""")
    assert "ACM-1" in got["adobe"] and "ADB-2" in got["adobe"]
    assert "OTH-1" not in got["adobe"], "another donor's grant must never be offered"
    assert "ACM-1" not in got["other"]


def test_the_placeholders_stay_selectable():
    """"Needs a grant" and "No grant in the CRM" are real states, not junk."""
    got = _run_grants("""console.log(JSON.stringify({
        v:_dfGrantOpts('Acme Inc.','?NO-GRANT-IN-CRM?').map(function(o){return o.value;})}));""")
    assert "?NEEDS-GRANT?" in got["v"] and "?NO-GRANT-IN-CRM?" in got["v"]


def test_an_unknown_current_grant_is_kept():
    """Never silently drop what a file already says — the same rule as the sub-type picker."""
    got = _run_grants("""console.log(JSON.stringify({
        v:_dfGrantOpts('Acme Inc.','LEGACY-CODE').map(function(o){return o.value;})}));""")
    assert "LEGACY-CODE" in got["v"]


def test_a_donor_with_no_grants_still_offers_the_states():
    got = _run_grants("""console.log(JSON.stringify({
        v:_dfGrantOpts('Nobody','').map(function(o){return o.value;})}));""")
    assert got["v"] == ["", "(donor-level)", "?NEEDS-GRANT?", "?NO-GRANT-IN-CRM?"]


def test_a_multi_grant_document_can_be_filed_at_donor_level():
    """A report covering two of a donor's projects belongs to neither. It files donor-level and
    KEEPS its Type, so the tree reads Donor-level → Report / Update."""
    got = _run_grants("""console.log(JSON.stringify({
        v:_dfGrantOpts('Acme Inc.','').map(function(o){return o.value;}),
        label:_dfGrantOpts('Acme Inc.','').filter(function(o){return o.value==='(donor-level)';})[0].label}));""")
    assert "(donor-level)" in got["v"]
    assert "several" in got["label"].lower() or "not grant-specific" in got["label"].lower()
