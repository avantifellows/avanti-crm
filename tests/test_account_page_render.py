"""The account page (apps_script/modules/account_page.js), rendered for real under node.

Since 18 Dec 2026 the page is one column, like the grant page: Issues and tasks first, then
Details (the old right rail), People, Asks and grants, Giving and the rest, each a collapsible
_gSec with a jump chip. No tabs, no KPI tiles, no rail. An individual's page puts Giving before
Asks and drops the sections that are empty for one person. Every grant opens its grant page.

The card helpers it reuses are stubbed (each returns a marker); modules/issues.js is loaded for
real, so the issue rows come from the same buckets as the counts on Giving.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import tempfile

import pytest

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"
PAGE = (MODS / "account_page.js").read_text()

# Helpers that live in Preview.html or other modules. Each stub returns a marker so the test can
# see where a card landed without running it.
_STUB_NAMES = (
    "_tasksCard _notesCard _acctMeetingsCard _eventsCard _reportingCard _acctCommsPlanCard _commsCard "
    "_feedCard _summaryCard _targetGiftsBlock _stageSelect _inlineSel _inlineSelKV _inlineArea _inlineGeo "
    "_engBadge _engRows _stageChip _archBadge statusPill _gbChips _gtypeCell _frTabBody _frCameVia "
    "_acctRoleChips _acctRoleCell _acctPeopleCard _unarchiveBtn _giftPlatform _giftTag _giftReceiptCell _donTarget "
    "_pendingSuffix aiBadge _boardOpts"
).split()

_PRELUDE = r"""
var CALLS=[];var VIEW='';var JUMPED=[];
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s).replace(/'/g,"\\'");}
function md(s){return esc(s);}
function money(v,c){return (c||'')+' '+Math.round(+v||0);}
function gnum(v){return +v||0;}
function _who(x){return x||'';}
function _arch(v){return v==='1';}
function _canEdit(){return !globalThis.READONLY;}
function _taskIsOpen(t){return t.status!=='done';}
function _gfBucket(s){return /sent|conversation|concept|final/i.test(s||'')?'pipeline':'';}
function _yLabel(e,y){return 'FY'+y;}
function _sortAmt(){return 0;}
function dotChip(l,v){return '<div>'+esc(l)+' '+v+'</div>';}
var _CULT_REASONS=['Ready to ask'];
var _SECS=[];
function _gSec(key,title,html,o){_SECS.push(key);return '<section id="gsec-'+key+'" data-title="'+esc(title)+'">'+html+'</section>';}
function _gSecStrip(){return '<div id="gsecStrip"></div>';}
function _gSecInit(){CALLS.push('init');}
function _gSecJump(k){JUMPED.push(k);}
function setView(h){VIEW=h;CALLS.push('setView');}
var window=globalThis;var setTimeout=function(f){f();};
var document={getElementById:function(id){return VIEW.indexOf('id="'+id+'"')>=0?{}:null;},querySelector:function(){return null;}};
"""


def _stubs() -> str:
    return "".join(f"function {n}(){{CALLS.push('{n}');return '[{n}]';}}\n" for n in _STUB_NAMES)


def _render(payload: dict, tab: str | None = None, readonly: bool = False) -> dict:
    js = (_PRELUDE + f"globalThis.READONLY={json.dumps(readonly)};\n" + _stubs() +
          (MODS / "issues.js").read_text() + "\n" + (MODS / "account_given.js").read_text() + "\n" + PAGE +
          f"\nwindow._dP={json.dumps(payload)};window._dTab={json.dumps(tab)};_drawDonor();"
          "process.stdout.write(JSON.stringify({view:VIEW,secs:_SECS,calls:CALLS,jumped:JUMPED}));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    out = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _grant(gid, name, status, **kw):
    g = {"grant_id": gid, "grant_name": name, "grant_code": "EXF-" + gid, "status": status,
         "entity": "AF India", "currency": "INR", "fy27_amount": "500000", "archived": ""}
    g.update(kw)
    return g


ORG = {
    "account": {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation", "type": "Foundation",
                "fr_poc": "RT", "location": "Mumbai", "archived": ""},
    "grants": [_grant("G1", "School labs", "Signed"), _grant("G2", "Girls in STEM", "Concept note")],
    "donations": {"rows": [], "totals_by_currency": [], "grants": [
        dict(_grant("G1", "School labs", "Signed"), flags=[
            {"severity": "red", "label": "Report overdue", "family": "reporting", "detail": "due 1 Dec", "rank": 3}])]},
    "contacts": [{"contact_id": "C-TEST01", "full_name": "Asha Example", "primary_email": "asha@example.org"},
                 {"contact_id": "C-TEST02", "full_name": "Ravi Test"}],
    "people": [], "todos": {"items": [{"text": "Send the Q3 report", "deadline": "2026-12-20", "status": "open"}]},
    "cleanup": [{"grant_id": "G2", "grant_name": "Girls in STEM", "missing": ["grant code"]}],
    "target_gifts": [], "archived_grants": [], "reporting": [{"x": 1}], "meetings": [], "events": [],
    "comms": [], "notes": [], "kb": {}, "feed": [], "derived_stage": "Committed",
}

IND = {
    "account": {"account_id": "ACC-EXAMPLE2", "account_name": "Test Donor", "type": "Individual", "archived": ""},
    "grants": [], "donations": {"rows": [{"donation_id": "D1", "date": "2026-11-01", "amount": "100",
                                           "currency": "USD", "kind": ""}],
                                "totals_by_currency": [{"display": "USD 100"}], "total_rows": 1, "grants": []},
    "contacts": [{"contact_id": "C-TEST03", "full_name": "Test Donor"}], "people": [],
    "todos": {"items": []}, "target_gifts": [], "archived_grants": [], "reporting": [], "meetings": [],
    "events": [], "comms": [], "notes": [], "kb": {}, "feed": [],
}


def test_org_sections_issues_first_then_details():
    r = _render(ORG)
    assert r["secs"][:5] == ["atasks", "adetails", "apeople", "agrants", "agiving"], r["secs"]
    for k in ("areporting", "ameetings", "acomms", "anotes", "asummary", "aactivity"):
        assert k in r["secs"], k
    assert r["secs"][-2:] == ["asummary", "aactivity"]
    assert len(r["secs"]) == len(set(r["secs"]))
    assert r["calls"].index("setView") < r["calls"].index("init"), "_gSecInit runs after setView"


def test_no_rail_no_tabs_no_kpi_tiles():
    v = _render(ORG)["view"]
    assert "data-fit-rail" not in v and "_dTabSet(" not in v and "lg:grid-cols-5" not in v
    assert 'id="gMain"' in v, "_gSecInit hooks the collapse handles on #gMain"


def test_every_grant_opens_its_grant_page():
    v = _render(ORG)["view"]
    for gid in ("G1", "G2"):
        assert v.count(f"go('grant','{gid}')") >= 2, gid   # the name link and the Open grant button
    assert v.count("Open grant →") == 2


def test_issues_list_flags_and_cleanup_with_their_grant():
    v = _render(ORG)["view"]
    sec = v[v.index('id="gsec-atasks"'):v.index('id="gsec-adetails"')]
    assert "Report overdue" in sec and "Missing on the grant: grant code" in sec
    assert "Issues · 2" in sec and "Fix on the grant" in sec
    assert "[_tasksCard]" in sec, "the task card (id dTasks) sits in the same section"


def test_actions_sit_in_their_sections():
    v = _render(ORG)["view"]
    grants = v[v.index('id="gsec-agrants"'):v.index('id="gsec-agiving"')]
    assert "_addAskFor(" in grants and "+ Add ask" in grants
    people = v[v.index('id="gsec-apeople"'):v.index('id="gsec-agrants"')]
    assert "_addContactFor(" in people and "_openAssignContact(" in people
    assert "[_acctPeopleCard]" in people, "tags with notes, the thank-you list and How to reach them"
    giving = v[v.index('id="gsec-agiving"'):]
    assert "_openGivingPage(" in giving[:giving.index("</section>")]
    header = v[:v.index('id="gsecStrip"')]
    assert "_addContactFor(" not in header and "_grantQuickCreate(" not in header


def test_details_holds_the_old_rail_fields():
    v = _render(ORG)["view"]
    det = v[v.index('id="gsec-adetails"'):v.index('id="gsec-apeople"')]
    for label in ("Stage", "Priority", "Engagement", "FR POC", "Board POC", "Type", "Giving vehicle",
                  "Location", "FC / NFC", "Institution", "Introduced by", "Funder interests"):
        assert label in det, label


def test_individual_giving_before_asks_and_empty_sections_dropped():
    r = _render(IND, readonly=True)
    s = r["secs"]
    assert s.index("agiving") < s.index("agrants"), s
    for k in ("apeople", "areporting", "acomms"):
        assert k not in s, k
    assert "Giving vehicle" not in r["view"]


def test_individual_people_section_shows_for_an_editor_so_a_contact_can_be_added():
    # People holds "+ Contact" and "Assign existing". Hidden on an individual with no contacts, it
    # left an editor no way to add the first contact from the account page.
    for contacts in ([], IND["contacts"]):
        r = _render(dict(IND, contacts=contacts))
        assert "apeople" in r["secs"], contacts
        people = r["view"][r["view"].index('id="gsec-apeople"'):]
        assert "_addContactFor(_curAcct)" in people and "_openAssignContact(_curAcct)" in people
    assert "apeople" not in _render(dict(IND, contacts=[]), readonly=True)["secs"]


def test_old_tab_names_jump_to_their_section():
    assert _render(ORG, "comms")["jumped"] == ["acomms"]
    assert _render(ORG, "giving")["jumped"] == ["agrants"]
    assert _render(ORG, "overview")["jumped"] == []


def test_task_card_keeps_the_id_task_done_redraws_on():
    assert "_tasksCard(p.todos,a.account_name,true,'dTasks')" in PAGE
    keys = re.findall(r"_gSec\('([a-z]+)'", PAGE)
    assert all(k.startswith("a") for k in keys), "account keys must not share collapse state with the grant page"


# --- "Given" (FR call, 21 Dec 2026): gifts, else Granted, else Not given yet -----------------
def test_given_uses_gifts_when_an_india_account_has_them():
    p = json.loads(json.dumps(ORG))
    p["donations"]["totals_by_currency"] = [{"display": "INR 250000"}]
    p["donations"]["rows"] = [{"donation_id": "D9", "date": "2026-10-01", "amount": "250000", "currency": "INR", "kind": ""}]
    v = _render(p)["view"]
    assert "Given INR 250000" in v and "granted = given" not in v and "Granted" not in v


def test_given_falls_back_to_granted_with_no_gifts():
    v = _render(ORG)["view"]
    assert "Granted INR 500000" in v and "no gifts recorded yet" in v and "Committed by its grants" in v


def test_given_says_not_given_yet_with_nothing():
    p = json.loads(json.dumps(ORG))
    p["grants"] = [_grant("G2", "Girls in STEM", "Concept note")]
    v = _render(p)["view"]
    assert "Not given yet" in v and "Given —" not in v
