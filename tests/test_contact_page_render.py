"""The contact page (apps_script/modules/contact_page.js), rendered for real under node.

Since Dec 2026 there is no Edit button: every field the contact form has is edited where it is
shown, and saved one at a time through contact_edit.setContactField. These check what the page
draws (for an editor, an admin, a viewer) and what a changed box sends. The save itself is tested
in test_contact_edit.py. The page's other cards are stubbed: each returns a marker.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

import server

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"
_CARDS = ("_mlCard _engBreakdown _summaryCard _notesCard _tasksCard _feedCard _contactFeed _eventsCard "
          "_ensureMailCatalog _mlRefresh _cdupLine _engBadge busy go").split()

_PRELUDE = r"""
var window=globalThis,VIEW='',SENT=[],ASKED=[],TOASTS=[],ON={},ELS={ctMeta:{},ctAcct:{}},ANSWER=null,FAIL=null;
var location={hash:'#contact/C-TEST01'},scrollY=0;function scrollTo(){}
var setTimeout=function(f){f();},clearTimeout=function(){};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function aesc(s){return esc(s).replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
function md(s){return esc(s);}
function _who(x){return x;}
function _arch(v){return v==='1';}
function _archBadge(v){return _arch(v)?'[ARCHIVED]':'';}
function _boardOpts(){return [{value:'TM-B',label:'Board Example'}];}
function _canEdit(){return CFG.edit;}
function _toast(m){TOASTS.push(m);}
function _confirm(m,yes){ASKED.push(m);if(CFG.yes)yes();}
function setView(h){VIEW=h;}
var ME={all_people:[{value:'TM-A',label:'Asha Example'}],lists:{},can_admin:false};
var document={activeElement:null,head:{appendChild:function(){}},
  createElement:function(){return {};},
  getElementById:function(id){
    if(id==='ctPage')return {contains:function(){return false;},querySelectorAll:function(){return [];},
      addEventListener:function(t,f){ON[t]=f;}};
    return ELS[id]||null;}};
function runF(m,a,ok,bad){SENT.push([m,a]);if(CFG.leave)location.hash='#contact/C-OTHER';var r=CFG.answers?CFG.answers[SENT.filter(function(x){return x[0]!=='getContactFull';}).length-1]:{ok:true,value:a[2]};
  if(r&&r.error)bad(new Error(r.error));else ok(r);}
function run(m,a,ok){if(m==='getContactFull'){SENT.push([m,a]);ok(CFG.payload);}else if(m==='getContactPhone'){SENT.push([m,a]);}else runF(m,a,ok,function(){});}
// A box as the page's change handler sees it.
function box(f,was,value,tag){
  var err={hidden:true,textContent:''};
  return {id:'ct-'+f,tagName:tag||'INPUT',value:value,disabled:false,dataset:{f:f,was:was},err:err,
    hasAttribute:function(a){return a==='data-was'||a==='data-f';},
    closest:function(){return {querySelector:function(){return err;}};},classList:{toggle:function(){}}};
}
"""


def _page(contact: dict | None = None, *, edit=True, admin=False, change=None, **extra) -> dict:
    """Render the page, then optionally change one box: change=(field, was, value)."""
    c = {"contact_id": "C-TEST01", "full_name": "Test Donor", "primary_email": "test@example.org", **(contact or {})}
    cfg = {"edit": edit, "yes": extra.pop("yes", False), "answers": extra.pop("answers", None), "leave": extra.pop("leave", False),
           "payload": {"contact": c, "accounts": extra.pop("accounts", []), **extra}}
    js = (f"var CFG={json.dumps(cfg)};\n" + _PRELUDE + f"ME.can_admin={json.dumps(admin)};\n" +
          "".join(f"function {n}(){{return '[{n}]';}}\n" for n in _CARDS) +
          (MODS / "ea_links.js").read_text() + (MODS / "contact_page.js").read_text() +
          "\nrenderContactDetail('C-TEST01');var B=null;")
    if change:
        js += f"B=box.apply(null,{json.dumps(list(change))});ON.change({{target:B}});"
    js += ("console.log(JSON.stringify({html:VIEW,sent:SENT,asked:ASKED,toasts:TOASTS,"
           "box:B&&{value:B.value,was:B.dataset.was,err:B.err.textContent}}));")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def test_every_field_of_the_form_is_edited_on_the_page():
    html = _page(admin=True)["html"]
    fields = [f["name"] for f in server.SCHEMA["Contacts"]["fields"] if not f.get("auto")]
    assert len(fields) > 15
    missing = [f for f in fields if ('data-act="name"' if f == "full_name" else f'id="ct-{f}"') not in html]
    assert missing == []


def test_no_edit_button_and_the_buttons_it_does_have():
    html = _page()["html"]
    assert "openForm" not in html and ">Edit<" not in html
    assert ">Archive</button>" in html and ">Merge…</button>" in html and ">Mark for outreach</button>" in html
    archived = _page({"archived": "1"})["html"]
    assert ">Unarchive</button>" in archived and "[ARCHIVED]" in archived


def test_a_viewer_sees_values_and_no_controls():
    html = _page({"job_title": "Director", "notes": "Met in Pune", "owner": "TM-A", "goes_by": "Tess"},
                 edit=False, accounts=[{"id": "ACC-EXAMPLE", "name": "Example Foundation"}])["html"]
    for tag in ("<input", "<select", "<textarea", "<button"):
        assert tag not in html
    for value in ("Director", "Met in Pune", "Asha Example", "Tess", "Example Foundation"):
        assert value in html


def test_phone_is_asked_for_only_for_an_admin():
    off, on = _page(), _page(admin=True)
    assert "phone" not in off["html"].lower() and not [s for s in off["sent"] if "Phone" in s[0]]
    assert 'id="ct-phone"' in on["html"] and ["getContactPhone", ["C-TEST01"]] in on["sent"]


def test_rare_fields_wait_behind_a_button_until_they_hold_something():
    html = _page()["html"]
    assert "Show 5 more fields: goes by, talking point, travels to, Avanti alum, EA to" in html
    html = _page({"goes_by": "Tess", "avanti_alum": "1"})["html"]
    assert "Show 3 more fields: talking point, travels to, EA to" in html
    assert html.index('id="ct-goes_by"') < html.index('id="ctMore"') < html.index('id="ct-travels_to"')


def test_values_are_escaped_and_only_a_web_address_becomes_a_link():
    html = _page({"full_name": "<b>O'Example</b>", "job_title": '"><img src=x>', "linkedin": "javascript:alert(1)"})["html"]
    assert "<b>O" not in html and "<img" not in html and 'href="javascript' not in html
    viewer = _page({"linkedin": "javascript:alert(1)"}, edit=False)["html"]
    assert 'href="javascript' not in viewer


def test_a_changed_box_saves_that_one_field():
    r = _page(change=("job_title", "", "Director"), answers=[{"ok": True, "value": "Director"}])
    assert ["setContactField", ["C-TEST01", "job_title", "Director", False]] in r["sent"]
    assert r["box"] == {"value": "Director", "was": "Director", "err": ""} and r["toasts"] == ["Role saved"]
    assert [s for s in _page(change=("job_title", "Director", "Director "))["sent"] if s[0] == "setContactField"] == []


def test_a_question_puts_the_old_value_back_until_the_answer_is_yes():
    ask = {"ok": False, "needs_confirm": True, "message": "Save it here too?"}
    no = _page(change=("primary_email", "a@example.org", "b@example.org"), answers=[ask])
    assert no["asked"] == ["Save it here too?"] and no["box"]["value"] == "a@example.org"
    yes = _page(change=("primary_email", "a@example.org", "b@example.org"), yes=True,
                answers=[ask, {"ok": True, "value": "b@example.org", "emails": 2}])
    assert ["setContactField", ["C-TEST01", "primary_email", "b@example.org", True]] in yes["sent"]
    assert yes["box"]["was"] == "b@example.org" and yes["toasts"] == ["Email saved. 2 emails filed under the account."]


def test_a_refused_save_keeps_the_words_and_says_why():
    r = _page(change=("linkedin", "", "example.com/x"), answers=[{"error": "That is not a LinkedIn link."}])
    assert r["box"]["value"] == "example.com/x" and r["box"]["was"] == ""
    assert r["box"]["err"].startswith("Not saved: That is not a LinkedIn link.") and r["toasts"] == []


def test_an_answer_that_arrives_after_leaving_changes_nothing_on_the_new_page():
    ask = {"ok": False, "needs_confirm": True, "message": "Save it here too?"}
    r = _page(change=("primary_email", "a@example.org", "b@example.org"), leave=True, yes=True, answers=[ask])
    assert r["asked"] == [] and r["toasts"] == ["Email was not saved. Save it here too?"]
    r = _page(change=("job_title", "", "Director"), leave=True, answers=[{"ok": True, "value": "Director"}])
    assert r["box"]["was"] == "" and r["toasts"] == ["Role saved"]
