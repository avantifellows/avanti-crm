"""The grant page's activity log (grant_log.py, inline_log.py, modules/grant_log.js), 22 Dec 2026.

Akshay: "activity log of all notes, removal of flags etc are missing from the grant page". Held here:
  - notes added, edited and deleted, flags off and back on, tasks added, closed and reopened, field
    edits in both log shapes, documents, reports, meetings, payouts, gifts and renewals all show,
    newest first, by name and in plain words;
  - no email address, team id or column name reaches the page, invites included;
  - another grant's or another account's rows stay out;
  - an old inline edit, logged without its previous value, never claims one;
  - inline edits now log the old value, in the shape every other reader expects.
Fake data only.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

import flag_suppressions as fs
import flag_tasks
from apierrors import UserError
from tests.conftest import USER

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODS = ROOT / "apps_script" / "modules"
RAVI = "ravi@avantifellows.org"
OLD = "2026-09-01 10:00"


@pytest.fixture
def grant(crm_full):
    import webdb
    for gid, code, name in (("GR-EXF", "EXF-ORG", "Example Labs"), ("GR-NEXT", "EXF-NEXT", "Example Labs Two")):
        webdb.insert("grants", {"grant_id": gid, "grant_code": code, "account": "Example Foundation",
                                "grant_name": name, "status": "Signed", "entity": "AF India", "grant_type": "Foundation",
                                "currency": "INR", "fy27_amount": "1000000", "created_by": USER, "created_at": OLD})
    return "GR-EXF"


def _row(ts, table, row_id, action, field="", old="", new="", user=USER, source="web"):
    import webdb
    with webdb._conn() as c:
        c.execute('INSERT INTO changelog (ts,"user",table_name,row_id,action,field,old,new,source) '
                  "VALUES (?,?,?,?,?,?,?,?,?)", (ts, user, table, row_id, action, field, old, new, source))


def _log(gid="GR-EXF"):
    import server
    return server.RPC["getGrantLog"](USER, gid)["events"]


def _texts(kind=None, gid="GR-EXF"):
    return [e["text"] for e in _log(gid) if kind in (None, e["kind"])]


def _one(start, gid="GR-EXF"):
    hit = [e for e in _log(gid) if e["text"].startswith(start)]
    assert len(hit) == 1, (start, [e["text"] for e in _log(gid)])
    return hit[0]


def test_notes_added_edited_and_deleted_with_their_words(grant):
    import server
    for v in ("Met the programme head", "Met the programme head\nSend the deck", "Call in January", ""):
        server.setInlineField(USER, "grant", grant, "notes", v)
    notes = [e for e in _log() if e["kind"] == "note"][::-1]
    # One minute, one person: still four events, oldest first here.
    assert [e["text"] for e in notes] == ["Notes written", "Notes added to", "Notes edited", "Notes deleted"]
    assert [e["note"] for e in notes] == ["Met the programme head", "Send the deck", "Call in January", ""]
    assert notes[2]["was"].endswith("Send the deck") and notes[3]["was"] == "Call in January"
    assert {e["who"] for e in notes} == {"Alex Sample"}


def test_a_note_reads_added_only_when_the_log_knows_there_was_none(grant):
    _row(OLD, "grants", "GR-EXF", "add", "grant_name", "", "Example Labs")
    _row("2026-09-02 10:00", "grants", "GR-EXF", "inline-edit", "", "", "notes=First")
    assert _one("Notes")["text"] == "Notes added"


def test_flags_off_and_back_on_with_the_note_and_the_name(grant):
    r = fs.dontFlag(USER, grant, "DOC-MOU", note="Signed in the US")
    fs.setNotNeeded(USER, grant, "DOC-NEEDED", "kpi_link", "The donor sets no KPIs")
    fs.liftSuppression(USER, r["suppression"]["suppression_id"], "The India MoU is due after all")
    off = _one("Flag switched off")
    assert off["note"] == "Signed in the US" and off["who"] == "Alex Sample" and "DOC-MOU" not in off["text"]
    assert _one("Flag back on")["note"] == "The India MoU is due after all"
    assert _one("Marked not needed")["text"] == "Marked not needed: KPIs"


def test_an_edited_switch_off_is_one_new_line_not_a_lift(grant):
    fs.dontFlag(USER, grant, "DOC-MOU", note="First reason")
    fs.dontFlag(USER, grant, "DOC-MOU", note="Better reason")
    flags = [e for e in _log() if e["kind"] == "flag"]
    assert sorted(e["note"] for e in flags) == ["Better reason", "First reason"]
    assert not [e for e in flags if "back on" in e["text"]]


def test_a_whole_account_concern_says_so(grant):
    fs.account_switch_off(USER, "ACC-EXAMPLE", "CONCERN", "Settled on the phone")
    assert "(for the whole account)" in _one("Flag switched off")["text"]


def test_tasks_added_closed_with_a_note_reopened_and_deleted(grant):
    import server
    tid = flag_tasks.addFlagTask(USER, grant, "DOC-MOU", title="Get the MoU", due="2027-01-03")["task_id"]
    flag_tasks.closeTask(USER, tid, "not_needed", "The donor dropped the ask")
    flag_tasks.set_status(USER, tid, "Open")
    flag_tasks.set_status(USER, tid, "Done")
    added = _one("Task added: Get the MoU")
    assert "for Alex Sample" in added["note"] and "due 3 Jan 2027" in added["note"] and "from the flag" in added["note"]
    assert _one("Task closed: Get the MoU")["note"] == "Not needed: The donor dropped the ask"
    _one("Task reopened: Get the MoU")
    _one("Task done: Get the MoU")
    server.RPC["bulkTaskAction"](USER, "delete", [{"store": "tasks", "id": tid}])
    assert _one("Task deleted")["text"] == "Task deleted: Get the MoU", "a deleted task keeps its history"


def test_the_flag_check_is_not_a_person(grant):
    import webdb
    webdb.insert("tasks", {"task_id": "TASK-1", "title": "Get the MoU", "account": "Example Foundation",
                           "grant": "Example Labs", "assignee": "AS", "status": "Done", "created_by": USER, "created_at": OLD})
    _row("2026-09-05 10:00", "tasks", "TASK-1", "flag-sync-close", "close_note", "", "MoU link added by Alex Sample",
         user=flag_tasks.SYNC_USER)
    e = _one("Task closed")
    assert e["who"] == "Automatic check" and e["note"].startswith("MoU link added")
    assert _one("Task added")["ts"] == OLD, "an add that was not logged comes from the task's own record"


def test_field_edits_in_both_log_shapes(grant):
    _row("2026-09-02 10:00", "grants", "GR-EXF", "edit", "status", "Sent", "Signed")
    _row("2026-09-03 10:00", "grants", "GR-EXF", "inline-edit", "", "", "fy27_amount=2500000")
    _row("2026-09-04 10:00", "grants", "GR-EXF", "edit", "ops_poc", "", "RV")
    _row("2026-09-04 10:00", "grants", "GR-EXF", "edit", "end_date", "2027-03-31", "2028-03-31")
    _row("2026-09-05 10:00", "grants", "GR-EXF", "inline-edit", "mou_link", "", "https://example.org/mou", source="agent")
    _row("2026-09-06 10:00", "grants", "GR-EXF", "bulk-status", "", "", "Approved", user=RAVI)
    _one("Status: Sent → Signed")
    assert _one("FY27 amount")["text"] == "FY27 amount set to ₹25.0L", "no old value was logged, so none is claimed"
    many = _one("2 fields changed")
    assert many["lines"] == ["Ops POC set to Ravi Ops", "End date: 31 Mar 2027 → 31 Mar 2028"]
    doc = _one("MoU / grant letter link added")
    assert doc["link"] == "https://example.org/mou" and doc["agent"] and doc["kind"] == "document"
    assert _one("Status set to Approved")["who"] == "Ravi Ops"


def test_renewals_from_both_sides(grant):
    import grant_renewals
    grant_renewals.setRenews(USER, "GR-NEXT", "GR-EXF")
    assert _texts("renewal") == ["Example Labs Two set as this grant's renewal"]
    assert _texts("renewal", "GR-NEXT") == ["Set as the renewal of Example Labs"]
    grant_renewals.setRenews(USER, "GR-NEXT", "")
    assert _texts("renewal")[0] == "Example Labs Two is no longer this grant's renewal"
    grant_renewals.setNoRenewal(USER, "GR-EXF", True)
    assert "Renewal set to No renewal needed" in _texts("renewal")


def test_reports_meetings_payouts_and_gifts(grant):
    import server
    import webdb
    rid = server.addReporting(USER, "grant", grant, "Annual", "", "2027-01-31")["id"]
    _one("Report added: Annual, due 31 Jan 2027")
    server.deleteReporting(USER, rid)
    _one("Report deleted: Annual, due 31 Jan 2027")
    server.addReportingSeries(USER, "grant", grant, "Quarterly", "", "quarterly", "2027-01-31", 3)
    _one("Reports added: Quarterly, 3 dates")
    d = {"disb_id": "DISB-1", "grant_id": grant, "due_date": "2027-02-01", "amount": "500000", "currency": "INR"}
    import grant_disbursements
    grant_disbursements.ensure_table()
    webdb.insert("grant_disbursements", {**d, "created_by": USER, "created_at": OLD})
    _row(OLD, "grant_disbursements", "DISB-1", "create", f"{grant}.amount", "", "500000")
    _row("2026-09-06 10:00", "grant_disbursements", "DISB-1", "edit", "due_date", "2027-01-01", "2027-02-01")
    assert _one("Payout added")["text"] == "Payout added: ₹5.0L"
    assert _one("Payout ₹5.0L due 1 Feb 2027")["text"].endswith("Due date: 1 Jan 2027 → 1 Feb 2027")
    server.saveMeeting(USER, {"grant_id": grant, "scheduled_on": "2027-01-10", "title": "Quarterly review"})
    assert _one("Meeting added")["text"] == "Meeting added: Quarterly review, 10 Jan 2027"
    _row("2026-09-07 10:00", "donations", "DON-1", "edit", "grant_id", "", grant)
    assert _one("Gift linked")["kind"] == "money"
    webdb.insert("grant_meetings", {"meeting_id": "gcal:EV1", "grant_id": grant, "scheduled_on": "2027-01-12",
                                    "status": "scheduled", "source": "crm-invite", "title": "Site visit",
                                    "created_by": USER, "created_at": "2026-09-08 10:00"})
    _row("2026-09-08 10:00", "grant_meetings", "EV1", "invite", "", "", "a@example.org,b@example.org")
    assert _one("Calendar invite sent")["text"] == "Calendar invite sent to 2 people: Site visit, 12 Jan 2027"
    assert not [t for t in _texts("meeting") if "added: Site visit" in t], "the invite is the add"


def test_no_email_team_id_or_column_name_reaches_the_page(grant):
    import webdb
    tid = webdb.one("team", "initials", "RV").get("team_id") or "RV"
    _row("2026-09-02 10:00", "grants", "GR-EXF", "edit", "ops_poc", tid, "AS")
    _row("2026-09-02 11:00", "grants", "GR-EXF", "edit", "line_item_adherence", "", "Yes", user="gone@example.org")
    fs.dontFlag(USER, grant, "DOC-MOU", note="Signed in the US")
    seen = json.dumps(_log(), ensure_ascii=False)
    assert "@" not in seen
    assert not re.search(r"\bTM-|ops_poc|line_item_adherence|DOC-MOU", seen)
    assert "Ops POC: Ravi Ops → Alex Sample" in seen and '"gone"' in seen


def test_other_grants_and_accounts_stay_out(grant):
    import webdb
    webdb.insert("tasks", {"task_id": "TASK-ELSE", "title": "Another donor's task", "account": "Neha Example",
                           "grant": "Example Labs", "assignee": "AS", "status": "Open", "created_by": USER, "created_at": OLD})
    _row("2026-09-02 10:00", "tasks", "TASK-ELSE", "add", "grant", "", "Example Labs")
    _row("2026-09-02 10:00", "tasks", "TASK-GONE", "add", "grant", "", "Example Labs")     # deleted, same grant name
    _row("2026-09-02 10:00", "tasks", "TASK-GONE", "add", "account", "", "Neha Example")
    _row("2026-09-02 10:00", "grants", "GR-NEXT", "edit", "status", "Sent", "Signed")
    fs.dontFlag(USER, "GR-NEXT", "DOC-MOU", note="Not this one")
    assert _texts() == ["Grant added"]


def test_newest_first_capped_and_a_missing_grant_is_an_error(grant, monkeypatch):
    import grant_log
    import server
    for i in range(5):
        _row(f"2026-09-0{i + 2} 10:00", "grants", "GR-EXF", "edit", "status", f"S{i}", f"S{i + 1}")
    monkeypatch.setattr(grant_log, "LIMIT", 3)
    got = server.RPC["getGrantLog"](USER, grant)
    assert [e["ts"] for e in got["events"]] == ["2026-09-06 10:00", "2026-09-05 10:00", "2026-09-04 10:00"]
    assert got["total"] == 6
    with pytest.raises(UserError):
        server.RPC["getGrantLog"](USER, "GR-NOPE")
    assert "getGrantLog" in server._READ_OK


def test_inline_and_bulk_edits_log_the_old_value_in_the_old_shape(grant):
    import server
    import webdb
    server.setInlineField(USER, "grant", grant, "notes", "First")
    server.setInlineField(USER, "grant", grant, "notes", "")
    server.bulkSetGrantStatus(USER, [grant], "Signed", "https://example.org/mou")
    rows = webdb.rows("changelog", "row_id=?", (grant,))
    assert [(r["action"], r["field"], r["old"], r["new"]) for r in rows] == [
        ("inline-edit", "", "", "notes=First"), ("inline-edit", "", "First", "notes="),
        ("bulk-status", "", "Signed", "Signed"), ("bulk-status", "mou_link", "", "https://example.org/mou")]


# --- the box ------------------------------------------------------------------------------------

_JS = r"""
var window=globalThis,EL={html:'',getAttribute:function(){return 'GR-EXF';}},CALL=null;
Object.defineProperty(EL,'innerHTML',{set:function(h){EL.html=h;},get:function(){return EL.html;}});
var document={getElementById:function(id){return id==='gLog'?EL:id==='glogCss'?{}:null;}};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function aesc(s){return esc(s).replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
function runF(m,a,ok,bad){CALL={m:m,a:a,ok:ok,bad:bad};}
"""


def _node(expr: str):
    src = _JS + (MODS / "fmt.js").read_text() + (MODS / "grant_log.js").read_text()
    out = subprocess.run(["node", "-e", src + f"\nprocess.stdout.write(JSON.stringify({expr}));"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _event(i=0, **kw):
    return {"ts": "2026-12-20 10:00", "who": "Asha Example", "kind": "edit", "text": f"Change {i}", "note": "",
            "was": "", "lines": [], "link": "", "agent": False, **kw}


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@needs_node
def test_the_box_shows_the_latest_few_and_the_rest_on_ask():
    p = json.dumps({"events": [_event(i) for i in range(12)], "total": 12})
    shut, opened = _node(f"[_gLogList('GR-EXF',{p}),_gLogList('GR-EXF',{p},true)]")
    assert shut.count("Change ") == 8 and "Show all 12" in shut and "20 Dec 2026" in shut and "Asha Example" in shut
    assert opened.count("Change ") == 12 and "Show the latest 8" in opened
    assert "Nothing logged" in _node("_gLogList('GR-EXF',{events:[]})")


@needs_node
def test_the_box_escapes_what_people_typed():
    e = _event(note="<img src=x>", link='https://example.org/"onmouseover="x')
    h = _node(f"_gLogList('GR-EXF',{json.dumps({'events': [e], 'total': 1})})")
    assert "<img" not in h and '"onmouseover=' not in h


@needs_node
def test_a_failed_load_is_said_in_the_box():
    h = _node("(_gLogLoad('GR-EXF'),CALL.bad({message:'no such table'}),[CALL.m,EL.html])")
    assert h[0] == "getGrantLog" and "Could not load the activity log: no such table" in h[1] and "Try again" in h[1]
