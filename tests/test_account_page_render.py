"""The account page (apps_script/modules/account_page.js), rendered for real under node.

Since PR 8 of the grant page redesign (21 Dec 2026) it is drawn like the grant page: every box
open (box.js), the "On this page" rail beside them. Needs attention comes first, grouped by grant
(account_issues.js, from grant_view.getAccountIssues), then Tasks, Details, People, Grants,
Giving and the rest. An individual's page puts Giving before Grants and drops the boxes that
are empty for one person. Every grant opens its grant page; every issue opens its grant AT the box
where it is fixed.

The card helpers it reuses are stubbed (each returns a marker). box.js, ui_table.js,
account_issues.js and issues.js are loaded for real; the rail (page_rail.js) is stubbed to record
the boxes it was given.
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
PAGE = (MODS / "corpus.js").read_text() + "\n" + (MODS / "account_page.js").read_text()

# Helpers that live in Preview.html or other modules. Each stub returns a marker so the test can
# see where a card landed without running it.
_STUB_NAMES = (
    "_taskOpen _addTaskFor _routeKeep _notesCard _acctMeetingsCard _eventsCard _reportingCard _acctCommsPlanCard _commsCard "
    "_feedCard _summaryCard _stageSelect _inlineSel _inlineSelKV _inlineArea _inlineGeo "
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
function _pgShell(b){_SECS=_boxList().map(function(x){return x.key;});return '<div id="gMain">'+b+'</div>';}
function _pgInit(){CALLS.push('init');if(window._goBox)JUMPED.push(window._goBox);window._goBox='';}
function _pgJump(k){JUMPED.push(k);}
function setView(h){VIEW=h;CALLS.push('setView');}
var window=globalThis;var setTimeout=function(f){f();};
var document={getElementById:function(){return null;},querySelector:function(){return null;},
  createElement:function(){return {};},head:{appendChild:function(){}}};
var GBOXES=[['documents','Documents','delivery'],['reporting','Reporting','delivery'],['budget','Budget and utilisation','money']];
"""

_REAL = ("gift_link.js", "issues.js", "account_given.js", "box.js", "ui_table.js", "account_issues.js", "task_list.js", "donor_renewal.js")


def _stubs() -> str:
    return "".join(f"function {n}(){{CALLS.push('{n}');return '[{n}]';}}\n" for n in _STUB_NAMES)


def _render(payload: dict, tab: str | None = None, readonly: bool = False) -> dict:
    js = (_PRELUDE + f"globalThis.READONLY={json.dumps(readonly)};\n" + _stubs() +
          "".join((MODS / m).read_text() + "\n" for m in _REAL) + PAGE +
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


def _flag(code, family, sev, label, box, detail=""):
    return {"code": code, "family": family, "severity": sev, "rank": 3 if sev == "red" else 2,
            "label": label, "detail": detail, "page_box": box}


ISSUES = {
    "total": 3, "counts": {"docs": 1, "overdue": 1, "other": 1},
    "groups": [{"grant_id": "G1", "grant_name": "School labs", "status": "Signed", "red": 1, "amber": 1,
                "issues": [_flag("REP-OVERDUE", "reporting", "red", "Report overdue", "reporting", "due 1 Dec"),
                           _flag("DOC-MOU", "docs", "amber", "No MoU", "documents")]}],
    "account": {"red": 0, "amber": 1, "issues": [
        _flag("CONCERN", "concern", "amber", "Test Donor asked for an update", "ai",
              "No reply in 3 weeks — an AI read")]},
    "clear": [],
    "switched_off": [{"grant_id": "G1", "grant_name": "School labs", "code": "DOC-BUDGET",
                      "label": "No budget document", "page_box": "documents", "kind": "dont_flag",
                      "source": "grant", "note": "Sent by email to Test Donor", "by_name": "Alex Sample",
                      "at": "2026-12-20T10:00:00"}],
}

ORG = {
    "account": {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation", "type": "Foundation",
                "fr_poc": "RT", "board_poc": "AE", "location": "Mumbai", "archived": ""},
    "grants": [_grant("G1", "School labs", "Signed"), _grant("G2", "Girls in STEM", "Concept note")],
    "donations": {"rows": [], "totals_by_currency": [], "grants": []},
    "contacts": [{"contact_id": "C-TEST01", "full_name": "Asha Example", "primary_email": "asha@example.org"},
                 {"contact_id": "C-TEST02", "full_name": "Ravi Test"}],
    "people": [], "todos": {"items": [{"text": "Send the Q3 report", "deadline": "2026-12-20", "status": "open"}]},
    "issues": ISSUES,
    "archived_grants": [], "reporting": [{"x": 1}], "meetings": [], "events": [],
    "comms": [], "notes": [], "kb": {}, "feed": [], "derived_stage": "Committed",
}

IND = {
    "account": {"account_id": "ACC-EXAMPLE2", "account_name": "Test Donor", "type": "Individual", "archived": ""},
    "grants": [], "donations": {"rows": [{"donation_id": "D1", "date": "2026-11-01", "amount": "100",
                                           "currency": "USD", "kind": ""}],
                                "totals_by_currency": [{"display": "USD 100"}], "total_rows": 1, "grants": []},
    "contacts": [{"contact_id": "C-TEST03", "full_name": "Test Donor"}], "people": [],
    "todos": {"items": []}, "issues": {"total": 0, "groups": [], "account": {"issues": []}, "clear": [],
                                        "switched_off": []},
    "archived_grants": [], "reporting": [], "meetings": [],
    "renewal": {"no_renewal": "", "rows": [{"entity": "AF USA", "currency": "USD", "state": "Committed",
        "last_date": "2026-11-01", "last_amount": 100, "year": 27, "expected": 100, "set": False,
        "around": "2027-11-01", "recurring": False}]},
    "events": [], "comms": [], "notes": [], "kb": {}, "feed": [],
}


def _box(v, key):
    start = v.index(f'id="gsec-{key}"')
    return v[start:v.index("</section>", start)]


def _plain(s):
    return s.replace("&quot;", '"')


def test_org_boxes_needs_attention_first_then_tasks_and_details():
    r = _render(ORG)
    assert r["secs"][:6] == ["attention", "tasks", "details", "people", "grants", "giving"], r["secs"]
    for k in ("reporting", "meetings", "comms", "notes", "summary", "activity"):
        assert k in r["secs"], k
    assert r["secs"][-2:] == ["summary", "activity"]
    assert len(r["secs"]) == len(set(r["secs"]))
    assert r["calls"].index("setView") < r["calls"].index("init"), "_pgInit runs after setView"


def test_every_box_is_open_no_chip_strip_no_tabs_no_tiles():
    v = _render(ORG)["view"]
    assert "gsecStrip" not in v and "gsec-closed" not in v and "_gSec" not in PAGE
    assert "data-fit-rail" not in v and "_dTabSet(" not in v and "lg:grid-cols-5" not in v
    assert 'id="gMain"' in v


def test_every_grant_opens_its_grant_page():
    grants = _box(_render(ORG)["view"], "grants")
    for gid in ("G1", "G2"):
        assert grants.count(f"go(\\'grant\\',\\'{gid}\\')") + grants.count(f"go('grant','{gid}')") >= 2, gid
    assert grants.count("Open grant →") == 2
    assert "modern uit" in grants and 'data-label="FY27 available"' in grants, "ui_table: cards on a phone"


def test_issues_are_grouped_by_grant_and_open_the_grant_at_its_box():
    v = _render(ORG)["view"]
    att = _plain(_box(v, "attention"))
    assert "School labs" in att and "Report overdue" in att and "No MoU" in att
    assert """go('grant',"G1","#reporting")""" in att, "opens the grant at Reporting"
    assert """go('grant',"G1","#documents")""" in att, "opens the grant at Documents"
    assert "Reporting →" in att and "Documents →" in att
    assert "1 red" in att and "1 amber" in att
    # The old flat list and its link to the top of the grant are gone.
    assert "Fix on the grant" not in v and "Missing on the grant" not in v


def test_the_ai_concern_shows_once_under_whole_account():
    att = _box(_render(ORG)["view"], "attention")
    assert att.count("Test Donor asked for an update") == 1
    assert att.index("Whole account") > att.index("School labs"), "the account-wide group comes last"
    assert "_pgJump('summary')" in att, "a concern opens this page's Summary, where it is resolved"


def test_switched_off_flags_are_listed_with_their_note():
    att = _box(_render(ORG)["view"], "attention")
    assert "1 flag not flagged on purpose" in att and "Sent by email to Test Donor" in att and "Alex Sample" in att


def test_the_grants_table_shows_each_grants_open_flags():
    grants = _box(_render(ORG)["view"], "grants")
    assert "● 2" in grants and "text-rose-700" in grants


def test_board_poc_sits_beside_fr_poc():
    v = _render(ORG)["view"]
    head = v[:v.index('id="gMain"')]
    assert head.index("FR POC RT") < head.index("Board POC AE")
    det = _box(v, "details")
    assert det.index("FR POC") < det.index("Board POC")


def test_actions_sit_in_their_boxes():
    v = _render(ORG)["view"]
    grants = _box(v, "grants")
    assert "_grantQuickCreate(" in grants and "+ Add grant" in grants
    assert ">Grants<" in v and not re.search(r"\basks?\b", grants, re.I), "Asks became Grants (Akshay, 22 Dec 2026)"
    people = v[v.index('id="gsec-people"'):v.index('id="gsec-grants"')]
    assert "_addContactFor(" in people and "_openAssignContact(" in people
    assert "[_acctPeopleCard]" in people, "tags with notes, the thank-you list and How to reach them"
    assert "_openGivingPage(" in _box(v, "giving")
    header = v[:v.index('id="gMain"')]
    assert "_addContactFor(" not in header and "_grantQuickCreate(" not in header
    assert 'data-tl="dTasks"' in _box(v, "tasks"), "the account's task list (task_list.js) has its own box"


def test_the_header_has_an_edit_account_button_for_an_editor():
    # The header Edit went in the one-column rebuild (#47) and nobody could find the full form
    # (Akshay, 21 Dec 2026). It is a bordered button in the header's action row, before Merge.
    for page in (ORG, IND):
        v = _render(page)["view"]
        header = v[:v.index('id="gMain"')]
        assert "data-edit-account" in header and ">Edit account</button>" in header
        btn = header[header.index("data-edit-account"):]
        assert "openForm('Accounts','" + page["account"]["account_id"] + "'" in btn
        assert header.index("data-edit-account") < header.index("mergeAccountInto(")
    ro = _render(ORG, readonly=True)["view"]
    assert "data-edit-account" not in ro, "a read-only user cannot save the form"


def test_details_holds_the_old_rail_fields():
    det = _box(_render(ORG)["view"], "details")
    for label in ("Stage", "Priority", "Engagement", "FR POC", "Board POC", "Type", "Giving vehicle",
                  "Location", "FC / NFC", "Institution", "Introduced by", "Funder interests"):
        assert label in det, label


def test_individual_giving_before_asks_and_empty_boxes_dropped():
    r = _render(IND, readonly=True)
    s = r["secs"]
    assert s.index("giving") < s.index("grants"), s
    for k in ("people", "reporting", "comms", "attention"):
        assert k not in s, k
    assert "Giving vehicle" not in r["view"]


def test_individual_people_box_shows_for_an_editor_so_a_contact_can_be_added():
    # People holds "+ Contact" and "Assign existing". Hidden on an individual with no contacts, it
    # left an editor no way to add the first contact from the account page.
    for contacts in ([], IND["contacts"]):
        r = _render(dict(IND, contacts=contacts))
        assert "people" in r["secs"], contacts
        people = r["view"][r["view"].index('id="gsec-people"'):]
        assert "_addContactFor(_curAcct)" in people and "_openAssignContact(_curAcct)" in people
    assert "people" not in _render(dict(IND, contacts=[]), readonly=True)["secs"]


def test_old_tab_names_and_keys_jump_to_their_box():
    assert _render(ORG, "comms")["jumped"] == ["comms"]
    assert _render(ORG, "giving")["jumped"] == ["grants"]
    assert _render(ORG, "anotes")["jumped"] == ["notes"]
    assert _render(ORG, "overview")["jumped"] == []


def test_tasks_box_lists_the_accounts_own_tasks_and_points_at_the_grants():
    """Cleanup PR: the account page lists tasks tied to no live grant, through task_list.js; a
    grant's tasks are on its grant page, and one line names each grant with its count."""
    p = json.loads(json.dumps(ORG))
    p["todos"]["items"] = [
        {"store": "account_tasks", "task_id": "AT-1", "text": "Call Test Donor", "status": "open"},
        {"store": "tasks", "task_id": "T-1", "text": "Chase the MoU", "grant": "School labs", "status": "Open"},
        {"store": "reporting", "task_id": "R-1", "text": "Q3 report", "grant_id": "G1", "status": "open"},
        {"store": "tasks", "task_id": "T-2", "text": "Thank-you call", "grant": "", "status": "Open"},
        {"store": "tasks", "task_id": "T-3", "text": "Old grant task", "grant": "A grant since archived", "status": "Open"}]
    tasks = _box(_render(p)["view"], "tasks")
    for t in ("Call Test Donor", "Thank-you call", "Old grant task"):
        assert t in tasks, t
    assert "Chase the MoU" not in tasks and "Q3 report" not in tasks
    assert "3 open" in tasks and "+ Task on this account" in tasks
    assert "On grant pages:" in tasks and "School labs</a> · 2" in tasks and "go('grant','G1','#tasks')" in tasks
    assert 'aria-label="Mark done"' in tasks       # the reconcile's account task ticks here too


def test_grants_table_shows_received_and_pending_from_the_money_summary():
    p = json.loads(json.dumps(ORG))
    p["grants"][0]["money"] = {"currency": "INR", "received": 200000, "pending": 300000, "approx": True}
    grants = _box(_render(p)["view"], "grants")
    assert "<th" in grants and "Received" in grants and "Pending" in grants
    assert "INR 200000" in grants and "INR 300000" in grants and "≈" in grants
    assert grants.count("text-zinc-300\">—") >= 2 or grants.count('text-zinc-300">—') >= 2   # G2 has no money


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


def test_get_todos_carries_a_manual_tasks_grant(crm_full):
    """The account page splits its own tasks from its grants' by this field, so getTodos must send
    it (a manual task stores its grant by name, as the Tasks form does)."""
    import server
    import webdb
    now = webdb.now_iso()
    for tid, grant in (("T-G", "FY27"), ("T-A", "")):
        webdb.insert("tasks", {"task_id": tid, "title": "Example task " + tid, "account": "Example Foundation",
                               "grant": grant, "assignee": "AS", "deadline": "", "status": "Open",
                               "created_by": "test", "created_at": now})
    got = {t["task_id"]: t for t in server.getTodos(crm_full.user)["items"] if t["store"] == "tasks"}
    assert got["T-G"]["grant"] == "FY27" and got["T-A"]["grant"] == ""


# --- Which grant a gift pays (gift_link.js, 22 Dec 2026) ---------------------------------------
def _gift_page(gift=None, grants=None, readonly=False):
    p = json.loads(json.dumps(IND))
    p["donations"]["rows"] = [{"donation_id": "D9", "date": "2026-12-07", "amount": "500000", "currency": "INR",
                               "entity": "AF India", "tag_type": "Individual", "kind": "", **(gift or {})}]
    p["grants"] = grants if grants is not None else [
        _grant("OLD", "Org-wide", "Grant Complete / Ended", start_date="2025-04-01", end_date="2026-03-31"),
        _grant("NEW", "Org-wide FY27", "Approved", start_date="2026-04-01", end_date="2027-03-31")]
    return _render(p, readonly=readonly)["view"]


def test_an_unlinked_gift_offers_the_accounts_grants():
    assert "<th>Grant</th>" in _gift_page() and "Link to a grant" in _gift_page()
    assert "Link to a grant" not in _gift_page(readonly=True)


def test_a_linked_gift_names_its_grant():
    v = _gift_page({"grant_id": "NEW"})
    assert "Link to a grant" not in v and "_glMenu(this" in v, "it can still be changed"
    assert "go(\'grant\',\'NEW\')" in v or "go('grant','NEW')" in v


def test_no_link_where_none_would_be_accepted():
    assert "Link to a grant" not in _gift_page({"entity": "AF USA"}), "the other entity's gift"
    assert "Link to a grant" not in _gift_page({"tag_type": "Corpus"}), "a corpus gift belongs to no grant"
    assert "<th>Grant</th>" not in _gift_page(grants=[]), "no grants: no column"


def test_grants_offered_put_the_one_covering_the_date_first():
    js = ("function _arch(v){return v==='1';}" + (MODS / "gift_link.js").read_text() +
          "var g=[{grant_id:'OLD',start_date:'2025-04-01',end_date:'2026-03-31'},{grant_id:'GONE',archived:'1'},"
          "{grant_id:'US',entity:'AF USA'},{grant_id:'NEW',start_date:'2026-04-01',end_date:'2027-03-31'}];"
          "process.stdout.write(JSON.stringify(_glGrants({date:'2026-12-07',entity:'AF India'},g).map(function(x){return [x.g.grant_id,x.fits];})));")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert json.loads(out.stdout) == [["NEW", True], ["OLD", False]], out.stderr
