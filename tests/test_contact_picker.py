"""The contact pickers ("Assign existing" on an account, "Add contact" on an institution).

They used to wait for listContacts (the whole Contacts page, ~2.2 s / 3.7 MB on prod) before
drawing anything. Now they search on the server as you type via contact_picker.pickContacts.
The server side is tested against a real SQLite file; the dialog's JS runs under node against
a small DOM stub, to prove the frame and search box are live before any RPC answers.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

import webdb
import contact_picker

MOD = pathlib.Path(__file__).parent.parent / "apps_script" / "modules" / "contact_picker.js"


def _contact(cid, name, org="", email="", account="", archived=""):
    webdb.insert("contacts", {"contact_id": cid, "full_name": name, "organisation": org,
                              "primary_email": email, "account": account, "archived": archived})


@pytest.fixture(scope="module")
def seeded():
    webdb.ensure_schema()
    with webdb._conn() as c:
        c.execute("DELETE FROM contacts")
    _contact("C-1", "Asha Rao", "Acme Corp", "asha@acme.test", "Acme")
    _contact("C-2", "Bina Shah", "Acme Trust", "bina@sample.test", "")
    _contact("C-3", "Dev Iyer", "Acme Corp", "dev@acme-corp.test", "Acme, Acme Trust")
    _contact("C-4", "Deepa Nair", "Acme Corp", "deepa@acme.test", "", archived="1")
    _contact("C-5", "Arjun Mehta", "", "arjun@gmail.com", "Mehta Family")


def _ids(r):
    return [x["id"] for x in r["rows"]]


def test_leaves_out_archived_and_contacts_already_on_the_account(seeded):
    r = contact_picker.pickContacts("u", "", "Acme")
    assert "C-4" not in _ids(r)                      # archived
    assert "C-1" not in _ids(r) and "C-3" not in _ids(r)   # already on Acme (incl. a multi-account list)
    assert r["total"] == 2


def test_unassigned_come_first_then_by_name(seeded):
    assert _ids(contact_picker.pickContacts("u")) == ["C-2", "C-5", "C-1", "C-3"]


def test_every_word_must_match_somewhere_across_fields(seeded):
    assert _ids(contact_picker.pickContacts("u", "acme dev")) == ["C-3"]
    assert _ids(contact_picker.pickContacts("u", "ASHA@ACME")) == ["C-1"]
    assert _ids(contact_picker.pickContacts("u", "mehta family")) == ["C-5"]   # account field
    assert _ids(contact_picker.pickContacts("u", "acme nobody")) == []


def test_limit_caps_rows_but_total_counts_every_match(seeded):
    r = contact_picker.pickContacts("u", "", "", 2)
    assert len(r["rows"]) == 2 and r["total"] == 4
    assert set(r["rows"][0]) == {"id", "name", "org", "email", "account", "role"}   # slim rows only


def test_registered_as_an_editor_only_rpc():
    import server
    assert "pickContacts" in server.RPC
    assert "pickContacts" not in server._READ_OK


# ── the dialog, under node ─────────────────────────────────────────────────────────────────

_STUBS = r"""
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function aesc(s){return esc(s).replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
var CALLS=[], FOCUSED=null, els={};
function run(m,a,cb){CALLS.push({m:m,a:a,cb:cb});}
function route(){} function _toast(){}
function El(id){this.id=id;this.attrs={};this.dataset={};this.innerHTML='';this.style={};this.value='';}
El.prototype.setAttribute=function(k,v){this.attrs[k]=v;};
El.prototype.removeAttribute=function(k){delete this.attrs[k];};
El.prototype.focus=function(){FOCUSED=this.id;};
El.prototype.remove=function(){delete els[this.id];};
var document={createElement:function(){return new El('');},getElementById:function(id){return els[id]||null;},
  body:{appendChild:function(e){els[e.id]=e;(e.innerHTML.match(/id="[^"]+"/g)||[]).forEach(function(m){var id=m.slice(4,-1);els[id]=new El(id);});}}};
var OUT={}, window=globalThis;
"""


def _node(js: str) -> dict:
    src = _STUBS + MOD.read_text() + "\n" + js + "\n;setTimeout(function(){process.stdout.write(JSON.stringify(OUT));},400);"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@node
def test_dialog_frame_and_search_are_live_before_the_rpc_answers():
    got = _node("""
      _openAssignContact('Acme');
      OUT.open=!('hidden' in els.cpick.attrs);
      OUT.loading=els.cplist.innerHTML;
      OUT.wired=typeof els.cpq.oninput;
      OUT.focused=FOCUSED;
      OUT.calls=CALLS.map(function(c){return [c.m,c.a];});
      CALLS[0].cb({rows:[{id:'C-2',name:'Bina <b>',org:'Sample Co',email:'',account:''}],total:61});
      OUT.after=els.cplist.innerHTML;
    """)
    assert got["open"] and "loading" in got["loading"]
    assert got["wired"] == "function" and got["focused"] == "cpq"
    assert got["calls"] == [["pickContacts", ["", "Acme"]]]   # slim search, not listContacts
    assert "Bina &lt;b&gt;" in got["after"] and "unassigned" in got["after"]
    assert "+ 60 more" in got["after"]


@node
def test_typing_is_debounced_and_a_stale_answer_never_overwrites_a_newer_one():
    got = _node("""
      _openAssignContact('Acme');
      var first=CALLS[0];                 // the empty-query load, still in flight
      els.cpq.value='a'; els.cpq.oninput();
      els.cpq.value='as'; els.cpq.oninput();
      els.cpq.value='ash'; els.cpq.oninput();
      setTimeout(function(){
        OUT.queries=CALLS.slice(1).map(function(c){return c.a[0];});
        CALLS[CALLS.length-1].cb({rows:[{id:'C-1',name:'Asha',account:'X'}],total:1});
        first.cb({rows:[{id:'C-9',name:'Stale Sam',account:''}],total:1});   // arrives late
        OUT.html=els.cplist.innerHTML;
      },250);
    """)
    assert got["queries"] == ["ash"]                 # three keystrokes, one request
    assert "Asha" in got["html"] and "Stale Sam" not in got["html"]


@node
def test_institution_dialog_offers_create_for_the_typed_name():
    got = _node("""
      _addContactToInst('INST-1');
      OUT.calls=CALLS.map(function(c){return [c.m,c.a];});
      els.aciq.value='Zed New';
      CALLS[0].cb({rows:[],total:0});
      OUT.html=els.acilist.innerHTML;
    """)
    assert got["calls"] == [["pickContacts", ["", ""]]]
    assert "No match." in got["html"] and "Create “Zed New”" in got["html"]


@node
def test_assign_updates_the_account_page_in_place_without_a_reload():
    got = _node("""
      var ROUTED=0, DRAWN=0; route=function(){ROUTED++;}; window.scrollY=0; window.scrollTo=function(){};
      function _drawDonor(){DRAWN++;}
      window._dP={account:{account_name:'Acme'},contacts:[{contact_id:'C-1',full_name:'Asha'}]};
      _openAssignContact('Acme');
      CALLS[0].cb({rows:[{id:'C-2',name:'Bina',email:'b@t.test',role:'CFO',account:''}],total:1});
      _cpAssign('C-2');
      OUT.call=[CALLS[1].m,CALLS[1].a];
      CALLS[1].cb({ok:true,id:'C-2'});
      OUT.routed=ROUTED; OUT.drawn=DRAWN; OUT.hidden=('hidden' in els.cpick.attrs);
      OUT.contacts=window._dP.contacts.map(function(c){return [c.contact_id,c.full_name,c.job_title,c.primary_email];});
    """)
    assert got["call"] == ["assignContact", ["C-2", "Acme"]]
    assert got["routed"] == 0 and got["drawn"] == 1 and got["hidden"]
    assert got["contacts"] == [["C-1", "Asha", None, None], ["C-2", "Bina", "CFO", "b@t.test"]]


@node
def test_assign_refetches_in_place_when_the_contacts_emails_came_with_them():
    """email_rekey filed some of their mail under the account: the timeline changed, so the page
    refetches in place (_routeKeep) rather than redrawing the cached payload."""
    got = _node("""
      var ROUTED=0, KEPT=0, DRAWN=0, TOASTS=[]; route=function(){ROUTED++;}; function _routeKeep(){KEPT++;}
      function _drawDonor(){DRAWN++;} _toast=function(t){TOASTS.push(t);};
      window._dP={account:{account_name:'Acme'},contacts:[]};
      _openAssignContact('Acme');
      CALLS[0].cb({rows:[{id:'C-2',name:'Bina',email:'b@t.test',role:'CFO',account:''}],total:1});
      _cpAssign('C-2');
      CALLS[1].cb({ok:true,id:'C-2',emails:3});
      OUT.kept=KEPT; OUT.routed=ROUTED; OUT.drawn=DRAWN; OUT.toast=TOASTS[0];
    """)
    assert (got["kept"], got["routed"], got["drawn"]) == (1, 0, 0)
    assert got["toast"] == "Assigned Bina to Acme, with 3 of their emails"
