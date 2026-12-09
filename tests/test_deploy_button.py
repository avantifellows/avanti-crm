"""The admin Deploy page (deploy_button.py): who may deploy, what it asks systemd to do, and
what it reports. systemd, sudo and git are faked: no command really runs."""
import os
import subprocess
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import webdb  # noqa: E402
import server  # noqa: E402
import deploy_button as db_  # noqa: E402
import org_config  # noqa: E402
from apierrors import UserError  # noqa: E402

ADMIN = "deployer@example.org"


@pytest.fixture
def env(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    state = tmp_path / "state"
    for t in db_.TARGETS:
        (state / f"src-{t}" / ".git").mkdir(parents=True)
    unit = tmp_path / "unit"
    unit.write_text("[Service]")
    monkeypatch.setenv("AVANTI_DEPLOY_STATE", str(state))
    monkeypatch.setattr(db_, "UNIT_FILE", unit)
    monkeypatch.setattr(server, "_is_admin", lambda u: u == ADMIN)
    monkeypatch.setattr(server, "_is_prod", lambda: True)
    fake = Fake()
    monkeypatch.setattr(db_, "_run", fake)
    with org_config.override(deployers=[ADMIN]):
        yield state, fake


class Fake:
    def __init__(self):
        self.calls, self.active = [], "inactive"

    def __call__(self, cmd, timeout=15):
        self.calls.append(cmd)
        if cmd[:2] == ["systemctl", "show"]:
            out = f"ActiveState={self.active}\nResult=success\nExecMainStartTimestamp=\nExecMainExitTimestamp=\n"
        elif cmd[:2] == ["git", "ls-remote"]:
            out = "0b4b2ffc5c273f55b12942eb0a12e334d93d64e6\trefs/heads/main\n"
        else:
            out = ""
        return subprocess.CompletedProcess(cmd, 0, out, "")


def test_only_a_listed_deployer_on_prod_may_deploy(env, monkeypatch):
    with pytest.raises(PermissionError):
        db_.startDeploy("someone@example.org", "prod")
    monkeypatch.setattr(server, "_is_admin", lambda u: True)          # another admin
    with pytest.raises(PermissionError, match="listed deployers"):
        db_.startDeploy("other.admin@example.org", "prod")
    with pytest.raises(PermissionError):
        db_.getDeployStatus("other.admin@example.org")
    monkeypatch.setattr(server, "_is_admin", lambda u: u == ADMIN)
    with pytest.raises(PermissionError):
        db_.getDeployStatus("someone@example.org")
    monkeypatch.setattr(server, "_is_prod", lambda: False)   # staging bypasses login
    with pytest.raises(PermissionError):
        db_.startDeploy(ADMIN, "staging")
    assert db_.getDeployStatus(ADMIN)["not_prod"] is True


def test_start_asks_systemd_for_the_target_unit_and_records_who(env):
    state, fake = env
    with pytest.raises(ValueError):
        db_.startDeploy(ADMIN, "main")
    out = db_.startDeploy(ADMIN, "staging")
    assert out["started"] is True
    assert ["sudo", "-n", "systemctl", "start", "--no-block", "avanti-crm-deploy@staging.service"] in fake.calls
    assert (state / "staging.request").read_text().startswith(ADMIN)


def test_a_second_click_while_running_starts_nothing(env):
    _, fake = env
    fake.active = "activating"
    out = db_.startDeploy(ADMIN, "prod")
    assert out["already_running"] is True
    assert not any(c[:2] == ["sudo", "-n"] for c in fake.calls)


def test_status_reports_main_live_commit_and_log(env):
    state, _ = env
    (state / "prod.deployed").write_text("0b4b2ff|Merge pull request #720|2026-11-27T11:00:00Z\n")
    (state / "prod.log").write_text("line 1\n✓ deploy done\n")
    s = db_.getDeployStatus(ADMIN)
    assert s["ready"] is True and s["main"] == {"sha": "0b4b2ff"}
    p = s["targets"]["prod"]
    assert p["deployed"]["sha"] == "0b4b2ff" and "deploy done" in p["log"] and p["running"] is False
    assert s["targets"]["staging"]["deployed"] == {}


def test_not_set_up_yet_is_said_plainly(env, tmp_path, monkeypatch):
    monkeypatch.setattr(db_, "UNIT_FILE", tmp_path / "missing")
    assert db_.getDeployStatus(ADMIN)["ready"] is False
    with pytest.raises(UserError, match="deploy_button_setup"):
        db_.startDeploy(ADMIN, "prod")


def test_rpcs_registered_and_kept_from_the_connector():
    import agent_rpc
    assert {"getDeployStatus", "startDeploy"} <= set(server.RPC)
    import agent_permissions
    assert agent_permissions.GROUP_OF["getDeployStatus"] == "admin_settings" and "startDeploy" in agent_rpc.NEVER


def test_vm_job_script_parses_and_rolls_back_only_after_its_own_backup():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for f in ("vm/deploy_from_vm.sh", "vm/deploy_button_setup.sh"):
        assert subprocess.run(["bash", "-n", os.path.join(here, f)]).returncode == 0
    body = open(os.path.join(here, "vm/deploy_from_vm.sh")).read()
    assert 'grep -q "✓ code backup complete" "$log"' in body and "DEPLOY_IP=127.0.0.1 ./deploy.sh" in body
    deploy = open(os.path.join(here, "deploy.sh")).read()
    assert 'echo "✓ code backup complete' in deploy and 'echo "✓ deploy done"' in deploy   # the markers it greps


def test_no_deployers_configured_means_nobody(env):
    """Deployers are private org config; empty (a fork, a fresh install) is nobody, admins included."""
    with org_config.override(deployers=[]):
        assert not db_.may_deploy(ADMIN)
        with pytest.raises(PermissionError):
            db_.startDeploy(ADMIN, "prod")
    assert db_.may_deploy(ADMIN) and not db_.may_deploy("")
