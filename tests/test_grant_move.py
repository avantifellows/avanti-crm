"""Moving a grant to another account and changing a won grant's code (grant_move.py,
modules/grant_move.js): the grant page without its Edit form, 22 Dec 2026. Held here:
  - a move carries the grant's tasks, linked gifts, reports, meetings, comms items, donor files and
    switch-offs, logs every old value, and leaves the old account's other records alone;
  - a gift is never left tied to a grant on another account: it moves, or the move is refused;
  - a refusal lists every reason and writes nothing;
  - what was confirmed is what is written; viewers are refused; archived grants are refused;
  - no other write path changes a grant's account on its own.
Fake data only.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

import grant_move as gm
from apierrors import UserError
from tests.conftest import USER

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODS = ROOT / "apps_script" / "modules"
VIEWER = "viewer@example.org"
SRC, DST = "Example Foundation", "Acme Trust"


def _add(table, **kw):
    import webdb
    webdb.insert(table, kw)


def _gift(did, gid="GR-MV", acc="ACC-SRC", name=SRC, **kw):
    _add("donations", **{"donation_id": did, "grant_id": gid, "account_id": acc, "account_name": name, "donor_name": name,
                         "entity": "AF India", "currency": "INR", "amount": "250000", "date": "2026-06-01",
                         "tag_type": "Institution", "source": "bank", "tag_source": "importer", **kw})


@pytest.fixture
def grant(crm_full):
    import flag_suppressions as fs
    import webdb
    now = webdb.now_iso()
    with webdb._conn() as c:                      # the fixture's own account may use one of the names
        c.execute("DELETE FROM accounts WHERE account_name IN (?,?)", (SRC, DST))
    _add("accounts", account_id="ACC-SRC", account_name=SRC, type="Foundation", fr_poc="AS", fc_nfc="FC", created_at=now)
    _add("accounts", account_id="ACC-DST", account_name=DST, type="Corporate", fr_poc="RV", fc_nfc="NFC", created_at=now)
    for gid, code, name, acc in (("GR-MV", "EXF-MV", "Labs", SRC), ("GR-STAY", "EXF-STAY", "Schools", SRC)):
        _add("grants", grant_id=gid, grant_code=code, grant_name=name, account=acc, status="Signed", entity="AF India",
             currency="INR", fy27_amount="1000000", created_by="t", created_at=now)
    _add("tasks", task_id="T-NAME", title="By name", account=SRC, grant="Labs", status="Open", created_at=now)
    _add("tasks", task_id="T-ID", title="By id, closed", account=SRC, grant="GR-MV", status="Done", created_at=now)
    _add("tasks", task_id="T-OTHER", title="The other grant's", account=SRC, grant="Schools", status="Open", created_at=now)
    _gift("DON-MV")
    _gift("DON-OWN", gid="")                      # the account's own gift: not this grant's
    _add("reporting_timelines", reporting_id="RT-1", grant_id="GR-MV", account_id="ACC-SRC", report_type="Annual", status="open")
    _add("grant_meetings", meeting_id="MT-1", grant_id="GR-MV", account_id="ACC-SRC", status="Scheduled", title="Review")
    _add("comms_engagements", engagement_id="CE-1", grant_id="GR-MV", account_id="ACC-SRC", account=SRC, title="Visit")
    _add("donor_files", file_id="F-1", grant_id="GR-MV", acc_id="ACC-SRC", donor=SRC, name="MoU.pdf")
    fs.dontFlag(USER, "GR-MV", "DOC-MOU", "", "Board letter, no MoU")
    return "GR-MV"


def _one(table, key, rid):
    import webdb
    return webdb.one(table, key, rid)


def _move(gid="GR-MV", to="ACC-DST"):
    return gm.moveGrant(USER, gid, to, gm.getGrantMove(USER, gid, to)["if_unchanged"])


def _snapshot():
    import webdb
    return {t: webdb.rows(t) for t in ("grants", "tasks", "donations", "reporting_timelines", "grant_meetings",
                                       "comms_engagements", "donor_files", "flag_suppressions", "changelog")}


# --- the move ---------------------------------------------------------------------------------------

def test_the_preview_says_what_moves_and_writes_nothing(grant):
    before = _snapshot()
    m = gm.getGrantMove(USER, grant, "ACC-DST")
    assert _snapshot() == before
    assert (m["grant"]["code"], m["from"]["name"], m["to"]["name"], m["blocks"]) == ("EXF-MV", SRC, DST, [])
    said = " | ".join(m["moves"])
    for words in ("2 tasks", "1 gift linked to it (₹2.5L)", "1 report", "1 meeting", "1 comms item", "1 donor file",
                  "1 switched-off flag"):
        assert words in said, (words, said)
    assert any("EXF-MV" in x and "Budget app" in x for x in m["stays"])
    after = " | ".join(m["after"])
    assert "FR POC: Alex Sample → Ravi Ops" in after and "FC / NFC: FC → NFC" in after


def test_a_move_carries_what_hangs_off_the_grant_and_nothing_else(grant):
    r = _move()
    assert r["account"] == DST and "2 tasks, 1 gift" in r["carried"]
    assert _one("grants", "grant_id", grant)["account"] == DST
    assert _one("grants", "grant_id", grant)["grant_code"] == "EXF-MV"
    assert [_one("tasks", "task_id", t)["account"] for t in ("T-NAME", "T-ID", "T-OTHER")] == [DST, DST, SRC]
    d = _one("donations", "donation_id", "DON-MV")
    assert (d["grant_id"], d["account_id"], d["account_name"], d["donor_name"], d["tag_source"], d["tagged_by"]) == \
        (grant, "ACC-DST", DST, DST, "manual_ui", USER)
    assert _one("donations", "donation_id", "DON-OWN")["account_id"] == "ACC-SRC"
    assert _one("reporting_timelines", "reporting_id", "RT-1")["account_id"] == "ACC-DST"
    assert _one("grant_meetings", "meeting_id", "MT-1")["account_id"] == "ACC-DST"
    ce, f = _one("comms_engagements", "engagement_id", "CE-1"), _one("donor_files", "file_id", "F-1")
    assert (ce["account_id"], ce["account"], f["acc_id"], f["donor"]) == ("ACC-DST", DST, "ACC-DST", DST)
    import webdb
    assert webdb.rows("flag_suppressions", "grant_id=?", (grant,))[0]["account_id"] == "ACC-DST"
    assert _one("grants", "grant_id", "GR-STAY")["account"] == SRC


def test_the_page_and_the_gift_rule_agree_after_a_move(grant):
    """The rule that matters most: no gift tied to a grant on another account."""
    import donation_grants
    import flag_tasks
    import webdb
    _move()
    g = _one("grants", "grant_id", grant)
    assert {t["task_id"] for t in flag_tasks.tasks_of(g)} == {"T-NAME", "T-ID"}
    for d in webdb.rows("donations", "grant_id=?", (grant,)):
        donation_grants.setDonationGrant(USER, d["donation_id"], grant)      # raises when the accounts differ


def test_every_change_is_logged_with_its_old_value_and_reads_as_one_event(grant):
    import webdb
    _move()
    rows = {(r["table_name"], r["row_id"], r["field"]): r for r in webdb.rows("changelog", "action IN ('move','move-cascade')")}
    assert (rows[("grants", grant, "account")]["old"], rows[("grants", grant, "account")]["new"]) == (SRC, DST)
    assert (rows[("tasks", "T-NAME", "account")]["old"], rows[("donations", "DON-MV", "account_id")]["old"]) == (SRC, "ACC-SRC")
    assert rows[("donations", "DON-MV", "tag_source")]["old"] == "importer"
    assert ("reporting_timelines", "RT-1", "account_id") in rows and ("donor_files", "F-1", "donor") in rows
    import server
    ev = server.RPC["getGrantLog"](USER, grant)["events"]
    moved = [e for e in ev if "Moved" in e["text"]]
    assert [e["text"] for e in moved] == [f"Moved from {SRC} to {DST}"] and "2 tasks" in moved[0]["note"]
    assert not [e for e in ev if "ACC-" in json.dumps(e)], "no account id on the page"


def test_a_task_deleted_before_the_move_stays_in_the_log(grant):
    import server
    import webdb
    webdb.log_change("tasks", "T-GONE", "add", USER, [{"field": "title", "new": "Old call"}, {"field": "account", "new": SRC},
                                                      {"field": "grant", "new": "Labs"}])
    has = lambda: any("Old call" in e["text"] for e in server.RPC["getGrantLog"](USER, grant)["events"])  # noqa: E731
    assert has()
    _move()
    assert has()


def test_a_payer_with_their_own_name_keeps_it_and_the_contact_must_be_on_the_new_account(grant):
    _add("contacts", contact_id="C-BOTH", full_name="Asha Example", account=f"{SRC}, {DST}")
    _add("contacts", contact_id="C-SRC", full_name="Meera Sample", account=SRC)
    _gift("DON-MV2", donor_name="Asha Example", contact_id="C-BOTH")
    _gift("DON-MV3", contact_id="C-SRC")
    _move()
    assert (_one("donations", "donation_id", "DON-MV2")["donor_name"], _one("donations", "donation_id", "DON-MV2")["contact_id"]) == \
        ("Asha Example", "C-BOTH")
    assert _one("donations", "donation_id", "DON-MV3")["contact_id"] == ""


# --- what refuses it ---------------------------------------------------------------------------------

def _refused(match, gid="GR-MV", to="ACC-DST"):
    """The preview lists the reason, and the move writes nothing even with the preview's fingerprint."""
    m = gm.getGrantMove(USER, gid, to)
    assert any(match in b for b in m["blocks"]), m["blocks"]
    before = _snapshot()
    with pytest.raises(UserError, match="cannot move yet"):
        gm.moveGrant(USER, gid, to, m["if_unchanged"])
    assert _snapshot() == before


def _set(table, key, rid, **f):
    import webdb
    webdb.update_fields(table, key, rid, f)


@pytest.mark.parametrize("col", ["receipt_no", "receipt_link", "ack_receipt_no", "ack_receipt_sent_at"])
def test_a_gift_with_a_receipt_stops_the_move(grant, col):
    _set("donations", "donation_id", "DON-MV", **{col: "X-1"})
    _refused("already has a receipt made out to Example Foundation")


def test_a_gift_on_a_third_account_stops_the_move(grant):
    _add("accounts", account_id="ACC-3", account_name="Sample Corp", type="Corporate")
    _gift("DON-3RD", acc="ACC-3", name="Sample Corp")
    _refused("on a third account")


def test_a_renewal_link_either_way_stops_the_move(grant):
    _set("grants", "grant_id", "GR-MV", renews_grant_id="GR-STAY")
    _refused("It renews “Schools”")
    _refused("“Labs” renews it", gid="GR-STAY")


def test_names_that_would_mix_two_grants_tasks_stop_the_move(grant):
    _add("grants", grant_id="GR-TWIN", grant_code="ACM-LAB", grant_name="Labs", account=DST, status="Sent")
    _refused("already has a grant called “Labs”")
    _set("grants", "grant_id", "GR-TWIN", account=SRC)
    _refused("has another grant called “Labs”")


def test_archived_and_same_account_are_refused(grant):
    _refused("already on Example Foundation", to="ACC-SRC")
    _set("accounts", "account_id", "ACC-DST", archived="1")
    _refused("Acme Trust is archived")
    _set("accounts", "account_id", "ACC-DST", archived="")
    _set("grants", "grant_id", grant, archived="1")
    _refused("This grant is archived")


def test_two_accounts_of_one_name_and_a_corpus_interest_grant_are_refused(grant):
    _set("grants", "grant_id", grant, grant_type="Corpus interest")
    _refused("has no corpus gift")
    _add("accounts", account_id="ACC-DST2", account_name=DST, type="Corporate")
    _refused("Two accounts are called Acme Trust")


def test_the_afusa_transfer_grant_stays_put(grant):
    import org_config
    with org_config.override(afusa_transfer_grant_code="EXF-MV"):
        _refused("nightly import")


def test_what_was_confirmed_is_what_is_written(grant):
    m = gm.getGrantMove(USER, grant, "ACC-DST")
    _gift("DON-LATE")                                         # linked while the dialog was open
    with pytest.raises(UserError, match="changed since you opened"):
        gm.moveGrant(USER, grant, "ACC-DST", m["if_unchanged"])
    assert _one("grants", "grant_id", grant)["account"] == SRC


def test_viewers_are_refused(grant, monkeypatch):
    import server
    monkeypatch.setattr(server, "_is_editor", lambda u: u != VIEWER)
    fp = gm.getGrantMove(USER, grant, "ACC-DST")["if_unchanged"]
    for call in (lambda: gm.getGrantMove(VIEWER, grant, "ACC-DST"), lambda: gm.moveGrant(VIEWER, grant, "ACC-DST", fp),
                 lambda: gm.getGrantCodeChange(VIEWER, grant, "EXF-X"),
                 lambda: gm.changeGrantCode(VIEWER, grant, "EXF-X", "EXF-MV")):
        with pytest.raises(PermissionError):
            call()
    assert not {"getGrantMove", "moveGrant", "getGrantCodeChange", "changeGrantCode"} & set(server._READ_OK)
    g = _one("grants", "grant_id", grant)
    assert (g["account"], g["grant_code"]) == (SRC, "EXF-MV")


# --- the other write paths ---------------------------------------------------------------------------

def test_a_form_save_cannot_change_the_account(grant):
    import server
    cfg = server.getFormConfig(USER, "Grants", grant)
    values = {f["name"]: f["value"] for f in cfg["fields"] if not f.get("auto")}
    with pytest.raises(UserError, match="Move to another account"):
        server.saveRecord(USER, {"table": "Grants", "id": grant, "values": {**values, "account": DST}})
    with pytest.raises(UserError, match="Move to another account"):
        server.saveRecord(USER, {"table": "Grants", "id": grant, "values": {**values, "account": ""}})
    assert _one("grants", "grant_id", grant)["account"] == SRC
    # A payload that leaves the account out keeps it. It used to blank it, cutting the grant loose.
    left_out = {k: v for k, v in values.items() if k != "account"}
    assert server.saveRecord(USER, {"table": "Grants", "id": grant, "values": left_out})["ok"]
    assert _one("grants", "grant_id", grant)["account"] == SRC
    with pytest.raises(ValueError, match="not inline-editable"):
        server.setInlineField(USER, "grant", grant, "account", DST)


def test_the_connector_carries_the_same_things_or_refuses(grant):
    import agent_rpc
    patch = {"account": DST, "grant_name": "Labs 2027"}
    pre = agent_rpc.agentPatch(USER, "Grants", grant, patch)
    assert any("1 gift" in x for x in pre["move"]["moves"]) and "account" in pre["money_confirmation"]
    out = agent_rpc.agentPatch(USER, "Grants", grant, patch, True, pre["if_unchanged"], pre["money_confirmation"])
    assert "1 gift" in out["moved_with_it"]
    assert _one("donations", "donation_id", "DON-MV")["account_id"] == "ACC-DST"
    t = _one("tasks", "task_id", "T-NAME")
    assert (t["account"], t["grant"]) == (DST, "Labs 2027")
    _set("donations", "donation_id", "DON-MV", receipt_no="X-1")
    with pytest.raises(UserError, match="has a receipt"):
        agent_rpc.agentPatch(USER, "Grants", grant, {"account": SRC})


# --- the code -----------------------------------------------------------------------------------------

def test_changing_the_code_logs_the_old_one(grant):
    import webdb
    c = gm.getGrantCodeChange(USER, grant, " EXF-NEW ")
    assert (c["old"], c["new"]) == ("EXF-MV", "EXF-NEW") and c["notes"]
    assert _one("grants", "grant_id", grant)["grant_code"] == "EXF-MV", "the preview writes nothing"
    gm.changeGrantCode(USER, grant, c["new"], c["old"])
    assert _one("grants", "grant_id", grant)["grant_code"] == "EXF-NEW"
    r = webdb.rows("changelog", "row_id=? AND field='grant_code'", (grant,))[-1]
    assert (r["old"], r["new"], r["user"]) == ("EXF-MV", "EXF-NEW", USER)


def test_the_confirmation_says_what_the_budget_app_will_stop_matching(grant, monkeypatch):
    monkeypatch.setattr(gm, "_in_budget_app", lambda code: code == "EXF-MV")
    c = gm.getGrantCodeChange(USER, grant, "EXF-NEW")
    assert c["in_budget_app"] and "holds this grant as EXF-MV" in c["notes"][0]
    monkeypatch.setattr(gm, "_in_budget_app", lambda code: code == "EXF-NEW")
    assert "already has EXF-NEW" in gm.getGrantCodeChange(USER, grant, "EXF-NEW")["notes"][0]


@pytest.mark.parametrize("code,match", [("exf-stay", "already used by Schools"), ("", "required"),
                                        ("GR-1234abcd", "required"), ("EXF-MV", "already this grant's code")])
def test_a_bad_code_is_refused(grant, code, match):
    for call in (lambda: gm.getGrantCodeChange(USER, grant, code), lambda: gm.changeGrantCode(USER, grant, code, "EXF-MV")):
        with pytest.raises(UserError, match=match):
            call()
    assert _one("grants", "grant_id", grant)["grant_code"] == "EXF-MV"


def test_an_archived_holder_gives_the_code_up_and_an_archived_grant_takes_none(grant):
    _set("grants", "grant_id", "GR-STAY", archived="1")
    c = gm.getGrantCodeChange(USER, grant, "EXF-STAY")
    assert any("archived grant “Schools”" in n for n in c["notes"])
    gm.changeGrantCode(USER, grant, "EXF-STAY", "EXF-MV")
    assert _one("grants", "grant_id", "GR-STAY")["grant_code"] == "GR-STAY"
    with pytest.raises(UserError, match="archived"):
        gm.changeGrantCode(USER, "GR-STAY", "EXF-BACK", "GR-STAY")


def test_a_code_changed_meanwhile_is_not_overwritten(grant):
    _set("grants", "grant_id", grant, grant_code="EXF-SOMEONE")
    with pytest.raises(UserError, match="someone changed it"):
        gm.changeGrantCode(USER, grant, "EXF-NEW", "EXF-MV")
    assert _one("grants", "grant_id", grant)["grant_code"] == "EXF-SOMEONE"


# --- the page -------------------------------------------------------------------------------------------

@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_dialogs_say_it_all_and_viewers_get_no_controls():
    js = r"""
var window=globalThis,CAN=true;function _canEdit(){return CAN;}function _arch(v){return !!v;}
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}function aesc(s){return esc(s);}
""" + (MODS / "grant_move.js").read_text() + r"""
var m={grant:{name:'<b>Labs',code:'EXF-MV'},from:{name:'Example Foundation'},to:{name:'Acme Trust'},moves:['2 tasks'],stays:['The code'],after:['Stages'],blocks:[]};
var p={grant:{grant_id:'GR-MV',grant_code:'EXF-MV'},account_id:'ACC-SRC',account_name:'Example Foundation'},o={};
o.go=_gMoveHtml(m);o.stop=_gMoveHtml(Object.assign({},m,{blocks:['It renews X']}));o.none=_gMoveHtml(Object.assign({},m,{moves:[]}));
o.code=_gCodeHtml({grant:{name:'Labs'},old:'EXF-MV',new:'EXF-N',notes:['Why']});
o.row=_gAccountRow(p)+_gCodeLink(p.grant);CAN=false;o.view=_gAccountRow(p)+_gCodeLink(p.grant);
CAN=true;p.grant.archived='1';o.arch=_gAccountRow(p)+_gCodeLink(p.grant);process.stdout.write(JSON.stringify(o));"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    o = json.loads(out.stdout)
    for words in ("&lt;b>Labs".replace(">", "&gt;"), "EXF-MV", "Example Foundation", "Acme Trust", "2 tasks", "The code", "Stages", "data-yes"):
        assert words in o["go"], words
    assert "It renews X" in o["stop"] and "data-yes" not in o["stop"] and "2 tasks" not in o["stop"]
    assert "Nothing else hangs off this grant" in o["none"]
    assert all(w in o["code"] for w in ("The Budget app joins on this code", "EXF-MV", "EXF-N", "Why", "data-yes"))
    assert "data-move-grant" in o["row"] and "data-change-code" in o["row"]
    for k in ("view", "arch"):
        assert "Example Foundation" in o[k] and "data-move-grant" not in o[k] and "data-change-code" not in o[k], k
