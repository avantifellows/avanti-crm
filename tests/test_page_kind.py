"""Which kind of record a page is (22 Dec 2026): page_kind.js draws the Grant / Account / Contact
label above the name and sets the browser tab's title, search_results.js puts the same label on
each top-search result, and the grant header names its account once. Run for real under node."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests import test_account_page_render as account_page
from tests import test_grant_page_shell as grant_page

MODS = grant_page.MODS
PREVIEW = grant_page.PREVIEW
KIND_JS = (MODS / "page_kind.js").read_text()

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

# A window whose hashchange can be fired, a title, and an h1 whose in-place name can be edited.
_DOM = r"""
var window=globalThis,L=[],OBS=[],NAME=null;
window.addEventListener=function(t,f){if(t==='hashchange')L.push(f);};
window.MutationObserver=function(cb){this.observe=function(){OBS.push(cb);};this.disconnect=function(){OBS=OBS.filter(function(x){return x!==cb;});};};
var location={hash:'#dash'};
var H1={querySelector:function(){return NAME;}};
var document={title:'Avanti CRM',querySelector:function(){return H1;}};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function nav(h){location.hash=h;L.forEach(function(f){f();});}
"""


def _node(body: str, src: str = KIND_JS):
    out = subprocess.run(["node", "-e", f"{_DOM}\n{src}\nvar OUT=[];{body};process.stdout.write(JSON.stringify(OUT));"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_each_kind_has_its_own_word_and_colour():
    out = _node("['grant','account','contact','other'].forEach(function(k){OUT.push(_pageKind(k));})")
    assert [re.sub(r"<[^>]+>", "", h) for h in out] == ["Grant", "Account", "Contact", ""]
    assert len({re.search(r"background:(#\w+)", h).group(1) for h in out[:3]}) == 3


def test_the_tab_names_the_record_and_its_type():
    out = _node("""
      nav('#grant/G1');_pageTitle('grant','Scholarships');OUT.push(document.title);
      nav('#donor/A1');OUT.push(document.title);_pageTitle('account','Example Foundation');OUT.push(document.title);
      nav('#contact/C1');_pageTitle('contact','Meera Sample');OUT.push(document.title);
      nav('#giving');OUT.push(document.title);
      nav('#grant/G2');_pageTitle('grant','');OUT.push(document.title);""")
    assert out == ["Scholarships (Grant)", "Avanti CRM", "Example Foundation (Account)", "Meera Sample (Contact)",
                   "Avanti CRM", "Grant"]


def test_a_late_answer_does_not_name_the_page_the_reader_moved_to():
    assert _node("nav('#grant/G1');nav('#giving');_pageTitle('grant','Scholarships');OUT.push(document.title)") == ["Avanti CRM"]


def test_a_page_drawn_before_the_listener_runs_keeps_its_title():
    # A cached page can draw inside route(), which listens for hashchange first.
    assert _node("nav('#grant/G1');_pageTitle('grant','Scholarships');location.hash='#donor/A1';"
                 "_pageTitle('account','Example Foundation');nav('#donor/A1');OUT.push(document.title)") == ["Example Foundation (Account)"]


def test_renaming_in_place_renames_the_tab():
    out = _node("""
      NAME={textContent:'Scholarships'};nav('#grant/G1');_pageTitle('grant','Scholarships');
      NAME=null;OBS.forEach(function(f){f();});OUT.push(document.title);
      NAME={textContent:'Girls in STEM'};OBS.forEach(function(f){f();});OUT.push(document.title);
      nav('#giving');OUT.push(OBS.length);OUT.push(document.title);""")
    assert out == ["Scholarships (Grant)", "Girls in STEM (Grant)", 0, "Avanti CRM"]


def _grant_header(monkeypatch, **kw) -> str:
    monkeypatch.setattr(grant_page, "_SRC", grant_page._SRC + "location={hash:''};" + KIND_JS)
    h = grant_page._render(grant_page._payload(**kw))
    return h[:h.index('id="gsec-')]


def test_the_grant_header_says_grant_and_names_its_account_once(monkeypatch):
    head = _grant_header(monkeypatch)
    assert head.index('data-kind="grant"') < head.index("<h1")
    assert head.count("Example Foundation") == 1
    assert head.index("Example Foundation") < head.index("<h1"), "beside the label, above the name"
    assert "Open account →" in head and head.count("go(\\'donor\\'".replace("\\", "")) == 2


def test_a_grant_whose_account_is_not_in_the_crm_shows_the_name_without_a_link(monkeypatch):
    p = grant_page._payload()["grant"] | {"account": "Acme Trust"}
    head = _grant_header(monkeypatch, grant=p, account_id="", account_name="")
    assert "in Acme Trust" in head and "Open account" not in head and "go('donor'" not in head


# The account harness has no window events or hash, and runs as a file, where a function is not a global.
KIND_JS_STUBBED = ("globalThis.addEventListener=globalThis.addEventListener||function(){};"
                   "globalThis.location=globalThis.location||{hash:''};\n" + KIND_JS + "\nglobalThis._pageKind=_pageKind;\n")


def test_the_account_page_says_account_above_the_name(monkeypatch):
    monkeypatch.setattr(account_page, "PAGE", KIND_JS_STUBBED + account_page.PAGE)
    view = account_page._render(account_page.ORG)["view"]
    assert view.index('data-kind="account"') < view.index("<h1")
    assert 'data-kind="grant"' not in view


def test_the_contact_page_says_contact_above_the_name():
    src = (MODS / "contact_page.js").read_text()
    head = src[src.index("function header("):]
    assert head.index("_pageKind('contact')") < head.index("<h1")
    # the tab title is set after the page is drawn, and again after a rename (which does not redraw)
    assert src.index("setView(h)") < src.index("_pageTitle('contact',c.full_name)")
    assert "_pageTitle('contact',r.value)" in src


def test_every_search_result_carries_its_type():
    src = KIND_JS + (MODS / "search_results.js").read_text()
    html = _node("""var B={classList:{remove:function(){}}};
      _uRender(B,[{label:'Pages',items:[{label:'Giving',sub:'Page',go:"go('dash')"}]},
        {label:'Accounts',kind:'account',items:[{label:'Example Foundation',sub:'Foundation',go:"go('donor','A')"}]},
        {label:'Grants',kind:'grant',items:[{label:'Example Foundation',sub:'EXF-ORG',archived:true,go:"go('grant','G')"}]},
        {label:'Contacts',kind:'contact',items:[{label:'Meera Sample',sub:'',go:"go('contact','C')"}]}],'exa');
      OUT.push(B.innerHTML);""", src)[0]
    rows = html.split("<a ")[1:]
    assert [re.findall(r'data-kind="(\w+)"', r) for r in rows] == [[], ["account"], ["grant"], ["contact"]]
    assert "Archived" in rows[2]
    for kind in ("account", "grant", "contact"):
        assert f"kind:'{kind}'" in PREVIEW[PREVIEW.index("function _uSearch("):], kind
