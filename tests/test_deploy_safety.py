"""deploy.sh's code backup and health gate, run for real against a fake VM.

Both broke on the 2026-11-10 prod deploy of 42f4b6a:

- the backup was one `rm -rf .prev && cp -a … && sqlite3 … || true` line. `rm -rf` failed
  ("Directory not empty"), the `|| true` hid it, no copy was taken, and the rollback the
  script then printed would have moved a half-deleted tree over prod;
- the health gate said "the unit is not running — the deploy IS broken" while the unit was
  only starting (it served ~3 min later on its own).

These tests cut the two blocks out of deploy.sh by their marker comments and execute them
with `ssh`/`sudo` replaced by local shims, so they exercise the shipped text, not a copy.
"""
import os
import pathlib
import subprocess
import textwrap

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEPLOY = (ROOT / "deploy.sh").read_text()


def _block(start, end):
    s = DEPLOY.index(start)
    e = DEPLOY.index(end, s)
    return DEPLOY[s:DEPLOY.index("\n", e) + 1]


BACKUP = _block("# --- safety net", "ROLLBACK=")
GATE = _block("# --- health gate", "# --- end health gate")


def _shims(tmp):
    b = tmp / "bin"
    b.mkdir()
    (b / "fakessh").write_text(textwrap.dedent("""\
        #!/usr/bin/env bash
        while [ $# -gt 0 ] && [[ "$1" != *@* ]]; do shift; done; shift
        exec bash -c "$*"
        """))
    (b / "sudo").write_text(textwrap.dedent("""\
        #!/usr/bin/env bash
        if [ "${FAIL_RM:-}" = 1 ] && [ "$1" = rm ] && [ "$2" = -rf ] && [[ "$3" == *.prev ]]; then
          echo "rm: cannot remove '$3/venv/google': Directory not empty" >&2; exit 1; fi
        if [ "${FAIL_CP:-}" = 1 ] && [ "$1" = cp ]; then mkdir -p "$4"; exit 1; fi
        if [ "$1" = sqlite3 ]; then [ "${FAIL_DB:-}" = 1 ] && exit 1; exit 0; fi
        if [ "$1" = systemctl ]; then exit 0; fi
        exec "$@"
        """))
    for f in b.iterdir():
        f.chmod(0o755)
    return b


def _backup(tmp, **env):
    b = _shims(tmp)
    opt = tmp / "opt"
    (opt / "avanti-crm/venv").mkdir(parents=True)
    (opt / "avanti-crm/server.py").write_text("v1")
    (opt / "avanti-crm.prev/venv").mkdir(parents=True)          # last deploy's copy
    script = tmp / "run.sh"
    script.write_text(
        "set -euo pipefail\n"
        f'REMOTE={opt}/avanti-crm; SSH={b}/fakessh; RUSER=u; IP=h; COMMIT=abc1234\n'
        + BACKUP
        + 'echo v2-broken > "$REMOTE/server.py"\n'
        + 'eval "$ROLLBACK"\n'
    )
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}", **env})
    return r, opt


def test_backup_then_rollback_restores_the_old_code(tmp_path):
    r, opt = _backup(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (opt / "avanti-crm/server.py").read_text() == "v1"
    assert not (opt / "avanti-crm.prev.ok").exists()            # consumed by the rollback
    assert any(p.name.startswith("avanti-crm.failed-") for p in opt.iterdir())


def test_undeletable_prev_is_moved_aside_and_backup_still_completes(tmp_path):
    r, opt = _backup(tmp_path, FAIL_RM="1", FAIL_DB="1")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "moving it aside" in r.stdout
    assert "DB snapshot" in r.stdout and "FAILED" in r.stdout   # loud, but not fatal
    assert any(p.name.startswith("avanti-crm.prev.stale-") for p in opt.iterdir())
    assert (opt / "avanti-crm/server.py").read_text() == "v1"


def test_failed_copy_aborts_before_shipping_and_leaves_no_marker(tmp_path):
    r, opt = _backup(tmp_path, FAIL_CP="1")
    assert r.returncode == 1
    assert "stopping BEFORE anything was shipped" in r.stdout
    assert (opt / "avanti-crm/server.py").read_text() == "v1"   # rsync stand-in never ran
    assert not (opt / "avanti-crm.prev.ok").exists()


def test_rollback_refuses_without_the_complete_marker(tmp_path):
    b = _shims(tmp_path)
    opt = tmp_path / "opt"
    (opt / "avanti-crm").mkdir(parents=True)
    (opt / "avanti-crm/server.py").write_text("live")
    (opt / "avanti-crm.prev").mkdir()                            # half-deleted, no marker
    rb = DEPLOY[DEPLOY.index("ROLLBACK="):]
    rb = rb[:rb.index("\n")]
    script = tmp_path / "rb.sh"
    script.write_text(f'REMOTE={opt}/avanti-crm; PREV_OK=$REMOTE.prev.ok; SSH={b}/fakessh; '
                      f'RUSER=u; IP=h\n{rb}\neval "$ROLLBACK"\n')
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                       env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"})
    assert r.returncode == 1 and "refusing" in r.stdout
    assert (opt / "avanti-crm/server.py").read_text() == "live"


def _gate(tmp, *plan):
    """Run the gate with a scripted probe: each 'state@secs' holds until that elapsed time."""
    body = GATE[:GATE.index("probe() {")] + GATE[GATE.index("\n}\n", GATE.index("probe() {")) + 3:]
    script = tmp / "gate.sh"
    script.write_text(
        "set -euo pipefail\nSSH=ssh; RUSER=u; IP=h; ROLLBACK='<rollback>'\n"
        f"PLAN=({' '.join(plan)})\n"
        "sleep() { SECONDS=$((SECONDS + $1)); }\n"
        "probe() { local el=$((SECONDS - gate_start)) p; for p in \"${PLAN[@]}\"; do\n"
        "  if [ \"$el\" -lt \"${p##*@}\" ]; then [ \"${p%@*}\" = ssh ] && return 255\n"
        "    echo \"${p%@*}\" | tr _ ' '; return 0; fi; done; }\n"
        + body)
    return subprocess.run(["bash", str(script)], capture_output=True, text=True)


def test_gate_waits_through_a_slow_start_like_2026_11_10(tmp_path):
    r = _gate(tmp_path, "ssh@40", "activating_start_0_down@60",
              "active_running_0_down@185", "active_running_0_up@9999")
    assert r.returncode == 0, r.stdout
    assert "NOT treated as dead" in r.stdout and "still starting" in r.stdout
    assert "healthy after" in r.stdout


@pytest.mark.parametrize("plan,why", [
    (["failed_failed_1_down@9999"], "the unit is failed"),
    (["activating_auto-restart_1_down@30", "activating_auto-restart_3_down@9999"], "crash loop"),
])
def test_gate_calls_a_dead_unit_broken_at_once(tmp_path, plan, why):
    r = _gate(tmp_path, *plan)
    assert r.returncode == 1 and "deploy IS broken" in r.stdout and why in r.stdout


def test_gate_gives_up_on_a_unit_that_never_answers(tmp_path):
    r = _gate(tmp_path, "active_running_0_down@99999")
    assert r.returncode == 1 and "treat it as stuck" in r.stdout
