"""The CRM pauses while a deploy goes out (deploy_pause.py, scripts/deploy_pause.sh,
apps_script/modules/deploy_pause.js).

On 21 Dec 2026 a large batch went to prod in one deploy, and for the minutes the service took to
restart, open tabs got errors or a half-loaded page with no explanation. Now every deploy raises a
flag on the VM: the server refuses saves while it is up and every open tab shows "Updating the
CRM", then reloads onto the new version. These tests cover the three parts, each for real: the
flag's rules in Python, the shell helper run against a fake VM, and the tab's logic under node.
"""
import json
import os
import pathlib
import shutil
import subprocess
import textwrap
import time

import pytest
from fastapi.testclient import TestClient

import deploy_pause
import server

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def flag(tmp_path, monkeypatch):
    p = tmp_path / "avanti-crm.deploying"
    monkeypatch.setenv("AVANTI_DEPLOY_FLAG", str(p))
    return p


def _raise(p, since=None, until=None):
    since = time.time() if since is None else since
    p.write_text(json.dumps({"since": since, "until": since + 1200 if until is None else until,
                             "commit": "abc1234"}))


# ------------------------------------------------------------------ the flag's rules
def test_no_flag_means_no_pause(flag):
    assert deploy_pause.state() == {"deploying": False}


def test_a_raised_flag_pauses_until_its_expiry(flag):
    _raise(flag)
    s = deploy_pause.state()
    assert s["deploying"] and s["until"] - s["since"] == 1200
    assert deploy_pause.state(now=time.time() + 1300) == {"deploying": False, "expired": True}


def test_a_stuck_flag_cannot_lock_anyone_out(flag):
    """A flag that says 'until next year' is still ignored after an hour."""
    _raise(flag, until=time.time() + 365 * 86400)
    assert deploy_pause.state()["deploying"]
    assert not deploy_pause.state(now=time.time() + deploy_pause.MAX_AGE + 5)["deploying"]


def test_an_unreadable_flag_still_pauses_but_only_briefly(flag, capsys):
    flag.write_text("not json")
    assert deploy_pause.state()["deploying"]
    assert "unreadable flag" in capsys.readouterr().out
    assert not deploy_pause.state(now=time.time() + deploy_pause.DEFAULT_TTL + 5)["deploying"]


def test_flag_sits_beside_the_tree_it_pauses(monkeypatch):
    """/opt/avanti-crm → /opt/avanti-crm.deploying; staging's tree gets its own."""
    monkeypatch.delenv("AVANTI_DEPLOY_FLAG", raising=False)
    here = pathlib.Path(deploy_pause.__file__).resolve().parent
    assert deploy_pause.flag_path() == here.parent / (here.name + ".deploying")


# ------------------------------------------------------------------ the server while paused
@pytest.fixture
def rpcs(monkeypatch):
    monkeypatch.setitem(server.RPC, "zzRead", lambda user: "read ok")
    monkeypatch.setitem(server.RPC, "zzWrite", lambda user, v: f"saved {v}")
    monkeypatch.setattr(server, "_READ_OK", server._READ_OK | {"zzRead"})
    return TestClient(server.app)


def test_state_endpoint_reports_the_flag_and_this_boot(flag, rpcs):
    r = rpcs.get("/api/deploy-state")
    assert r.status_code == 200 and r.json() == {"deploying": False, "boot": deploy_pause.BOOT}
    assert r.headers["cache-control"] == "no-store"
    _raise(flag)
    assert rpcs.get("/api/deploy-state").json()["deploying"] is True


def test_state_endpoint_needs_no_login_so_polling_is_not_activity():
    assert server._is_public("/api/deploy-state")


def test_saves_are_refused_while_paused_and_reads_still_work(flag, rpcs):
    assert rpcs.post("/api/rpc", json={"method": "zzWrite", "args": ["x"]}).json() == {"result": "saved x"}
    _raise(flag)
    r = rpcs.post("/api/rpc", json={"method": "zzWrite", "args": ["x"]})
    assert r.status_code == 503 and r.json()["updating"] is True
    assert "not saved" in r.json()["error"]
    assert rpcs.post("/api/rpc", json={"method": "zzRead", "args": []}).json() == {"result": "read ok"}
    # The Deploy page keeps polling its own log through the deploy.
    assert "getDeployStatus" in deploy_pause.ALSO_OK and "getDeployStatus" not in server._READ_OK
    flag.unlink()
    assert rpcs.post("/api/rpc", json={"method": "zzWrite", "args": ["y"]}).json() == {"result": "saved y"}


def test_connector_saves_are_paused_too(flag, rpcs):
    _raise(flag)
    r = rpcs.post("/api/agent/rpc", json={"method": "zzWrite", "args": ["x"]})
    assert r.status_code == 503 and r.json()["updating"] is True


def test_an_expired_flag_lets_saves_through(flag, rpcs):
    _raise(flag, since=time.time() - 3000, until=time.time() - 10)
    assert rpcs.post("/api/rpc", json={"method": "zzWrite", "args": ["x"]}).json() == {"result": "saved x"}


# ------------------------------------------------------------------ the deploy scripts
def _shims(tmp):
    b = tmp / "bin"
    b.mkdir()
    (b / "fakessh").write_text(textwrap.dedent("""\
        #!/usr/bin/env bash
        [ "${SSH_DOWN:-}" = 1 ] && exit 255
        while [ $# -gt 0 ] && [[ "$1" != *@* ]]; do shift; done; shift
        if [ $# -eq 0 ]; then exec bash; fi
        exec bash -c "$*"
        """))
    (b / "sudo").write_text('#!/usr/bin/env bash\nexec "$@"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    return b


def _run(tmp, body, **env):
    b = _shims(tmp)
    script = tmp / "deploy.sh"
    script.write_text(
        "set -euo pipefail\n"
        f"SSH={b}/fakessh; RUSER=u; IP=h; REMOTE={tmp}/avanti-crm\n"
        f". {ROOT}/scripts/deploy_pause.sh\n"
        "trap pause_down EXIT\ntrap 'exit 130' INT TERM HUP\n" + body)
    return subprocess.run(["bash", str(script)], capture_output=True, text=True,
                          env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}", **env})


def test_helper_raises_a_flag_with_its_own_expiry(tmp_path):
    r = _run(tmp_path, 'pause_up "$REMOTE" abc1234\ncat "$REMOTE.deploying"\ntrap - EXIT\n')
    assert r.returncode == 0, r.stderr
    d = json.loads((tmp_path / "avanti-crm.deploying").read_text())
    assert d["commit"] == "abc1234" and d["until"] - d["since"] == 20 * 60
    assert "CRM paused" in r.stdout


@pytest.mark.parametrize("ending", ["true", "exit 1", "false", "kill -INT $$"])
def test_flag_is_cleared_however_the_deploy_ends(tmp_path, ending):
    """Done, a failed health gate (exit 1), a command failing under set -e, Ctrl-C."""
    r = _run(tmp_path, f'pause_up "$REMOTE" abc1234\n{ending}\n')
    assert not (tmp_path / "avanti-crm.deploying").exists(), r.stdout + r.stderr
    assert "pause lifted" in r.stdout


def test_an_unreachable_vm_is_said_and_does_not_stop_the_deploy(tmp_path):
    r = _run(tmp_path, 'pause_up "$REMOTE" abc1234\necho carried-on\n', SSH_DOWN="1")
    assert r.returncode == 0 and "carried-on" in r.stdout
    assert "could not raise the pause flag" in r.stdout


def test_expiry_is_configurable(tmp_path):
    _run(tmp_path, 'pause_up "$REMOTE" x\ntrap - EXIT\n', DEPLOY_PAUSE_MINUTES="5")
    d = json.loads((tmp_path / "avanti-crm.deploying").read_text())
    assert d["until"] - d["since"] == 300


@pytest.mark.parametrize("name,done", [("deploy.sh", 'echo "✓ deploy done"'),
                                       ("deploy-staging.sh", 'echo "✓ staging deploy done')])
def test_both_scripts_pause_before_copying_and_lift_after_the_gate(name, done):
    lines = (ROOT / name).read_text().splitlines()
    find = lambda pred: next(i for i, l in enumerate(lines) if pred(l.strip()))  # noqa: E731
    source = find(lambda l: l == ". ./scripts/deploy_pause.sh")
    trap = find(lambda l: l == "trap pause_down EXIT")
    up = find(lambda l: l.startswith('pause_up "$REMOTE"'))
    first_rsync = find(lambda l: l.startswith("rsync "))
    down = find(lambda l: l.startswith("pause_down"))
    assert source < trap < up < first_rsync < down < find(lambda l: l.startswith(done))
    if name == "deploy-staging.sh":   # a save during --refresh-db would be lost with the old DB
        assert up < find(lambda l: l.startswith('if [ "${1:-}" = "--refresh-db" ]'))
    else:                             # after the code backup, so a refused deploy never pauses
        assert find(lambda l: l.startswith('echo "✓ code backup complete')) < up


# ------------------------------------------------------------------ the tab, under node
NODE_HARNESS = r"""
const fs=require('fs');
const src=fs.readFileSync(process.argv[2],'utf8');
const steps=JSON.parse(process.argv[3]);   // replies to /api/deploy-state, in order; "down" = no answer
const log=[]; let timers=[]; let step=0;
function el(tag){return {tagName:tag,style:{},attrs:{},children:[],textContent:'',innerHTML:'',
  setAttribute(k,v){this.attrs[k]=v;},getAttribute(k){return this.attrs[k]===undefined?null:this.attrs[k];},
  remove(){body.children=body.children.filter(c=>c!==this);},
  querySelector(s){this._q=this._q||{};return this._q[s]||(this._q[s]={textContent:'',onclick:null});}};}
const body=el('BODY'); body.appendChild=function(c){this.children.push(c);};
const fields=JSON.parse(process.argv[4]||'[]').map(f=>Object.assign({tagName:'INPUT',type:'text',
  placeholder:'',name:'',id:'',offsetParent:{},closest(){return null;}},f));
global.document={hidden:false,body,activeElement:null,createElement:el,
  querySelectorAll(){return fields;},addEventListener(){}};
global.window={addEventListener(){},fetch:null};
global.location={hash:process.argv[5]||'#dash',reload(){log.push('RELOAD');}};
global.navigator={onLine:true};
global.setTimeout=(f,ms)=>{timers.push(f);return timers.length;};
global.clearTimeout=()=>{timers=[];};
window.fetch=function(url){
  const r=steps[step++];
  if(r===undefined||r==='down')return Promise.reject(new Error('down'));
  return Promise.resolve({ok:true,status:200,json:()=>Promise.resolve(r)});};
global.fetch=window.fetch;
new Function('window',src)(window);
const said=c=>(c._q?Object.values(c._q).map(x=>x.textContent).join(' ').trim():'')||c.textContent||c.innerHTML;
const show=()=>{const c=body.children.map(c=>c.getAttribute('data-deploy-pause')+':'+said(c)).join('|');log.push(c||'-');};
(async()=>{for(let i=0;i<steps.length+1;i++){await new Promise(r=>setImmediate(r));await new Promise(r=>setImmediate(r));
  show(); if(log.includes('RELOAD'))break; const t=timers; timers=[]; t.forEach(f=>f());}
  console.log(JSON.stringify(log));})();
"""


def _tab(tmp, steps, fields=(), hash_="#dash"):
    if not shutil.which("node"):
        pytest.skip("node not installed")
    h = tmp / "harness.js"
    h.write_text(NODE_HARNESS)
    r = subprocess.run(["node", str(h), str(ROOT / "apps_script/modules/deploy_pause.js"),
                        json.dumps(list(steps)), json.dumps(list(fields)), hash_],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


UP, NEW = {"deploying": False, "boot": "b1"}, {"deploying": False, "boot": "b2"}
DEPLOYING = {"deploying": True, "boot": "b1"}


def test_tab_covers_itself_then_reloads_onto_the_new_version(tmp_path):
    log = _tab(tmp_path, [UP, DEPLOYING, "down", "down", {"deploying": True, "boot": "b2"}, NEW])
    assert log[0] == "-"
    assert log[1].startswith("cover:Updating the CRM")
    assert "RELOAD" in log


def test_tab_notices_a_restart_with_no_flag(tmp_path):
    """The Deploy button's automatic rollback restarts prod with no flag up."""
    log = _tab(tmp_path, [UP, "down", "down", NEW])
    assert log[1] == "-"                                   # one miss is a blip, not a restart
    assert log[2].startswith("cover:The CRM is restarting")
    assert "RELOAD" in log


def test_a_deploy_that_stopped_before_the_restart_just_uncovers(tmp_path):
    log = _tab(tmp_path, [UP, DEPLOYING, UP])
    assert log[1].startswith("cover:") and log[2] == "-" and "RELOAD" not in log


def test_an_open_edit_is_never_reloaded_away(tmp_path):
    log = _tab(tmp_path, [UP, DEPLOYING, NEW], fields=[{"value": "half a note", "defaultValue": ""}])
    assert "RELOAD" not in log
    assert any(e.startswith("updated:") and "The CRM has been updated" in e for e in log)


def test_a_typed_search_box_does_not_block_the_reload(tmp_path):
    log = _tab(tmp_path, [UP, DEPLOYING, NEW],
               fields=[{"value": "acme", "defaultValue": "", "placeholder": "Search accounts"}])
    assert "RELOAD" in log


def test_deploy_page_gets_a_bar_not_a_cover(tmp_path):
    log = _tab(tmp_path, [UP, DEPLOYING, DEPLOYING], hash_="#deploy")
    assert log[1].startswith("bar:Updating the CRM")
