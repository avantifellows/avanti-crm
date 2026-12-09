"""The CRM's Deploy page: an admin ships the latest `main` to staging or prod from the browser.

The web app only STARTS a job; the VM does the deploy, with the same scripts a person runs from
a laptop (vm/deploy_from_vm.sh → deploy.sh / deploy-staging.sh, aimed at 127.0.0.1). The job is
the systemd unit avanti-crm-deploy@<target>.service, separate from avanti-crm itself, so it
survives the restart it causes. Only merged code ships: the job resets its checkout to
origin/main using a read-only GitHub deploy key. A prod deploy that fails after shipping rolls
the code back by itself.

  getDeployStatus  per target: running or not, last result, what is live, what main is at,
                   and the last run's log
  startDeploy      start a deploy of main to "staging" or "prod"

Only the people in org config `deployers` (who must also be admins), and only on the production server: staging runs with the login bypassed, so a
button there would let anyone who can reach it deploy. One-time VM setup:
vm/deploy_button_setup.sh. The internal runbook (not in this repo) has the details.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import webdb
from apierrors import Forbidden, UserError

TARGETS = ("staging", "prod")
UNIT = "avanti-crm-deploy@{}.service"
UNIT_FILE = Path("/etc/systemd/system/avanti-crm-deploy@.service")
REMOTE = "git@github-avanti-crm:avantifellows/avanti-crm.git"


def _deployers() -> set:
    """Who may deploy (27 Nov 2026: the owner only). Private org config `deployers`; must also be
    an admin. Empty (tests, a fork) = nobody can deploy from the browser."""
    import org_config
    return {e.strip().lower() for e in (org_config.get("deployers", []) or []) if isinstance(e, str) and e.strip()}


def _state_dir() -> Path:
    return Path(os.environ.get("AVANTI_DEPLOY_STATE") or (Path.home() / "avanti-crm-deploy"))


def may_deploy(user: str) -> bool:
    """An admin listed in `deployers` (the Deploy page shows only for them; webBootstrap can_deploy)."""
    import server  # late: server imports this module
    return bool(user) and server._is_admin(user) and user.strip().lower() in _deployers()


def _require_admin(user: str, prod_only: bool = True) -> None:
    import server  # late: server imports this module
    if not may_deploy(user):
        raise Forbidden("Only the CRM's listed deployers can deploy")
    if prod_only and not server._is_prod():
        raise Forbidden("Deploys start from the production CRM only")


def _run(cmd: list[str], timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _unit_state(target: str) -> dict:
    """systemd's view of the deploy job: active (activating = running), result, times."""
    try:
        out = _run(["systemctl", "show", UNIT.format(target), "-p", "ActiveState", "-p", "Result",
                    "-p", "ExecMainStartTimestamp", "-p", "ExecMainExitTimestamp"]).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    kv = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    return {"active": kv.get("ActiveState", ""), "result": kv.get("Result", ""),
            "started": kv.get("ExecMainStartTimestamp", ""), "ended": kv.get("ExecMainExitTimestamp", "")}


def _main_head() -> dict:
    """The commit main is at on GitHub (via the deploy key), or {} if it can't be read."""
    try:
        r = _run(["git", "ls-remote", REMOTE, "refs/heads/main"], timeout=12)
    except (OSError, subprocess.SubprocessError):
        return {}
    sha = (r.stdout.split() or [""])[0]
    return {"sha": sha[:7]} if r.returncode == 0 and sha else {}


def _tail(p: Path, n: int = 150) -> str:
    try:
        return "\n".join(p.read_text(errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def _deployed(p: Path) -> dict:
    """What the last successful button deploy shipped: <sha>|<subject>|<utc time>."""
    try:
        sha, subject, at = p.read_text().strip().split("|", 2)
    except (OSError, ValueError):
        return {}
    return {"sha": sha, "subject": subject, "at": at}


def getDeployStatus(user):
    _require_admin(user, prod_only=False)
    import server
    if not server._is_prod():
        return {"ready": False, "not_prod": True, "main": {}, "targets": {t: {} for t in TARGETS}}
    d = _state_dir()
    out = {"ready": UNIT_FILE.exists() and all((d / f"src-{t}" / ".git").exists() for t in TARGETS),
           "main": _main_head(), "targets": {}}
    for t in TARGETS:
        st = _unit_state(t)
        out["targets"][t] = {**st, "running": st.get("active") in ("activating", "active", "reloading"),
                             "deployed": _deployed(d / f"{t}.deployed"), "log": _tail(d / f"{t}.log")}
    return out


def startDeploy(user, target):
    """Start a deploy of main to `target`. A second click while one runs changes nothing."""
    _require_admin(user)
    if target not in TARGETS:
        raise UserError(f"Target must be one of {', '.join(TARGETS)}")
    if not UNIT_FILE.exists():
        raise UserError("The Deploy button isn't set up on this server yet: run "
                           "vm/deploy_button_setup.sh on the VM (see the internal runbook)")
    if _unit_state(target).get("active") in ("activating", "active"):
        return {"started": False, "already_running": True, **getDeployStatus(user)}
    d = _state_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{target}.request").write_text(f"{user} at {webdb.now_iso()}\n")
    r = _run(["sudo", "-n", "systemctl", "start", "--no-block", UNIT.format(target)])
    if r.returncode != 0:
        raise UserError(f"Could not start the deploy: {(r.stderr or r.stdout).strip()[:300]}")
    webdb.log("deploys", target, "deploy", f"started a deploy of main to {target}", user)
    return {"started": True, **getDeployStatus(user)}
