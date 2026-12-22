"""The Committed sheet shows next year's renewal for grants ending in the viewed year (FR call,
21 Dec 2026). The state is grant_renewals.renewal_state, the same one needs_renewal and the
Renewal not started flag use.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import shutil
import subprocess
import tempfile

import pytest

import giving_history
import grant_renewals

from tests.conftest import USER  # noqa: E402

ROOT = pathlib.Path(__file__).parent.parent
TODAY = dt.date.today()


def _g(gid, **kw):
    return {"grant_id": gid, "status": "Signed", "end_date": "2027-03-31", "entity": "AF India", **kw}


def test_renewal_state_is_the_one_rule():
    gs = [_g("G-1"), _g("G-2", no_renewal="1"), _g("G-3"), _g("G-4", end_date=""),
          _g("G-5", status="Sent"), _g("G-R", status="Sent", renews_grant_id="G-3", end_date="")]
    r = grant_renewals.renewals_by_id(gs)
    st = {g["grant_id"]: grant_renewals.renewal_state(g, r) for g in gs}
    assert st == {"G-1": "not_started", "G-2": "not_renewing", "G-3": "started", "G-4": "", "G-5": "", "G-R": ""}
    assert grant_renewals.renewed_ids(gs) == {"G-3"}


def test_needs_renewal_is_not_started_inside_the_window():
    soon = (TODAY + dt.timedelta(days=30)).isoformat()
    far = (TODAY + dt.timedelta(days=400)).isoformat()
    assert grant_renewals.needs_renewal(_g("G-1", end_date=soon), set(), TODAY)
    assert not grant_renewals.needs_renewal(_g("G-1", end_date=far), set(), TODAY), "outside the 180 days"
    assert not grant_renewals.needs_renewal(_g("G-1", end_date=soon, no_renewal="1"), set(), TODAY)
    assert not grant_renewals.needs_renewal(_g("G-1", end_date=soon), {"G-1"}, TODAY)


def test_brief_names_the_year_it_ends_and_the_renewal():
    gs = [_g("G-3"), _g("G-R", status="Sent", renews_grant_id="G-3", end_date="")]
    b = grant_renewals.renewal_brief(gs[0], grant_renewals.renewals_by_id(gs))
    assert b == {"state": "started", "end_date": "2027-03-31", "end_year": 27, "renewal_id": "G-R", "renewal_status": "Sent", "renewal_name": ""}
    usa = grant_renewals.renewal_brief(_g("G-U", entity="AF USA", end_date="2027-03-31"), {})
    assert usa["end_year"] == 27 and usa["state"] == "not_started"
    assert grant_renewals.renewal_brief(_g("G-X", status="Sent"), {}) is None


def test_giving_history_carries_it_for_committed_grants(crm_full):
    import webdb
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation",
                              "created_by": "t", "created_at": now})
    for gid, kw in (("GR-A", {"status": "Signed", "end_date": "2027-03-31"}),
                    ("GR-B", {"status": "Sent", "renews_grant_id": "GR-A"})):
        webdb.insert("grants", {"grant_id": gid, "account": "Acme Trust", "grant_name": gid, "entity": "AF India",
                                "created_by": "t", "created_at": now, **kw})
    out = giving_history.getGivingHistory(USER, ["ACC-ACME"])["grants"]
    assert out["GR-A"]["renewal"]["state"] == "started" and out["GR-A"]["renewal"]["renewal_id"] == "GR-B"
    assert "renewal" not in out["GR-B"] and "stage_since" in out["GR-B"]


node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _js(body: str):
    src = ("function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');}\n"
           + "function _shDate(d){return d;}\n"
           + "function _gfBucket(s){return /^(approved|signed)$/i.test(s||'')?'committed':'';}\n"
           + (ROOT / "apps_script" / "modules" / "committed_renewal.js").read_text() + "\n" + body)
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@node
def test_the_column_shows_only_grants_ending_in_the_viewed_year():
    got = _js("""
      var GX={'G-1':{renewal:{state:'not_started',end_year:27}},'G-2':{renewal:{state:'started',end_year:27,renewal_id:'G-R',renewal_status:'Sent'}},
              'G-3':{renewal:{state:'not_started',end_year:28}},'G-4':{stage_since:'2026-01-01'},
              'G-5':{renewal:{state:'not_started',end_year:27,end_date:'2099-03-31'}}};
      var col=_crCol({yrs:[26,27,28],labs:['FY26','FY27','FY28']},GX,{grants:GX},'…');
      var g=function(id){return col.g({k:'grant',id:id});};
      console.log(JSON.stringify({h:col.h, g1:g('G-1'), g2:g('G-2'), g3:g('G-3'), g4:g('G-4'), g5:g('G-5'), a5:col.a({gs:[{id:'G-5'}]}), two:col.a({gs:[{id:'G-2'},{id:'G-2'}]}),
        acct:col.a({gs:[{id:'G-1'},{id:'G-2'},{id:'G-3'}]}), one:col.a({gs:[{id:'G-2'}]}), none:col.a({gs:[{id:'G-3'}]}),
        person:col.g({k:'grant',id:'G-1',ind:true}), pacct:col.a({gs:[{id:'G-1',ind:true},{id:'G-2',ind:true}]}),
        loading:_crCol({yrs:[26,27,28],labs:['','','']},{},false,'…').a({gs:[]})}));
    """)
    assert got["h"] == "Renewal"
    assert "Due from " in got["g5"] and "Due from " in got["a5"], "not yet inside the 180 days"
    assert ">Renewal started (2)<" in got["two"]
    assert "Renewal required" in got["g1"] and "text-amber-700" in got["g1"]
    assert ">Renewal started ↗<" in got["g2"] and "at: Sent" in got["g2"] and 'href="#grant/G-R"' in got["g2"]
    assert got["g3"] == "" and got["g4"] == "", "ends next year / not committed: nothing"
    assert "1 of 2 renewal required" in got["acct"]
    assert "Due to renew" in got["person"] and "Renewal required" not in got["person"], "one label for individuals"
    assert "1 of 2 due to renew" in got["pacct"]
    assert ">Renewal started ↗<" in got["one"] and got["none"] == ""
    assert got["loading"] == "…"


@node
def test_the_renewal_field_is_marked_and_links_the_grant_that_renews_it():
    got = _js("""
      var b=function(x){return Object.assign({grant_id:'G-1',account_id:'ACC-EXAMPLE',entity:'AF India',end_date:'2027-03-31',renewal_id:'',renewal_name:'',renewal_status:''},x);};
      var on=b({state:'started',renewal_id:'G-R',renewal_name:'Labs FY28',renewal_status:'In conversation'});
      var g=function(id,x){return Object.assign({grant_id:id,grant_name:id,entity:'AF India',status:'Sent',end_date:'2028-03-31',renews_grant_id:''},x);};
      var all=[g('G-1',{status:'Signed',end_date:'2027-03-31'}),g('OK'),g('USA',{entity:'AF USA'}),g('EARLIER',{end_date:'2026-03-31'}),
               g('TAKEN',{renews_grant_id:'G-9'}),g('DEAD',{status:'Rejected'})];
      console.log(JSON.stringify({on:_crField(on,false,true), ro:_crField(on,false,false), no:_crField(b({state:'not_renewing'}),false,true),
        unset:_crField(b({state:'not_started',soon:true}),false,true),
        later:_crField(b({state:'not_started',end_date:'2099-03-31'}),false,true), opts:_crOptions(b({state:'not_started'}),all), optsOn:_crOptions(on,all)}));
    """)
    assert ">Renewal grant created<" in got["on"] and 'href="#grant/G-R"' in got["on"] and "Labs FY28 ↗" in got["on"]
    assert "· In conversation<" in got["on"], "and the stage it has reached"
    assert "_crOpen" in got["on"] and "_crOpen" not in got["ro"], "a viewer cannot change it"
    assert ">No renewal needed<" in got["no"] and "href" not in got["no"]
    assert ">Renewal required<" in got["unset"] and "bg-rose-100" in got["unset"]
    assert "Due from " in got["later"] and "bg-zinc-100" in got["later"], "before the 180 days it says when it falls due"
    assert 'value="req" selected' in got["opts"] and 'value="new"' in got["opts"] and 'value="id:OK"' in got["opts"] and 'value="no"' in got["opts"]
    for bad in ("USA", "EARLIER", "TAKEN", "DEAD", "G-1"):
        assert f'id:{bad}"' not in got["opts"], bad
    assert 'value="keep" selected' in got["optsOn"] and 'value="new"' not in got["optsOn"]


def test_an_af_usa_mirror_grant_has_its_own_state_and_raises_no_flag():
    """Akshay, 21 Dec 2026: rely on the code, not a Not renewing mark, and say so on screen."""
    soon = (TODAY + dt.timedelta(days=30)).isoformat()
    m = _g("G-M", account_id=grant_renewals.MIRROR_ACCOUNT, end_date=soon)
    assert grant_renewals.renewal_state(m, set()) == grant_renewals.MIRROR == "mirror"
    assert not grant_renewals.needs_renewal(m, set(), TODAY), "no Renewal not started flag"
    assert grant_renewals.renewal_state({**m, "entity": "AF USA"}, set()) == "not_started", \
        "AF USA's own grants on its account are not a mirror"
    assert grant_renewals.renewal_state(_g("G-N", account_id="ACC-EXAMPLE", end_date=soon), set()) == "not_started"


@node
def test_a_renewal_is_settled_once_won_or_not_needed():
    got = _js("""
      var b=function(st,rs){return {state:st,renewal_status:rs||''};};
      console.log(JSON.stringify([b('not_started'),b('started','In conversation'),b('started','Sent'),b('started','Rejected'),
        b('started','Approved'),b('started','Grant Complete / Ended'),b('not_renewing')].map(_crSettled)));
    """)
    assert got == [False, False, False, False, True, True, True]
