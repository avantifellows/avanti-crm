"""PR-4A — every VM cron CHAIN must leave a machine-readable failure signal.

Uses guard.sh's PIPELINE_SELFTEST=fail hook (which fails before any real work /
GCP creds) to exercise the ERR trap → logs/<name>_last_status.json, without a
Discord write and without a healthcheck URL (so no network). All three chains
(nightly/money/checks) share the guard, so all three are covered here.
"""
import json
import os
import subprocess

import pytest

CHAINS_DIR = os.path.join(os.path.dirname(__file__), "..", "vm", "cron", "chains")


@pytest.mark.parametrize("chain", ["nightly.sh", "money.sh", "checks.sh"])
def test_failure_writes_status_file(tmp_path, chain):
    status = tmp_path / "status.json"
    env = dict(os.environ, PIPELINE_SELFTEST="fail",
               PIPELINE_STATUS_FILE=str(status))
    # No healthcheck URLs set → the dead-man ping is a no-op (no network in tests).
    for k in ("PIPELINE_HEALTHCHECK_URL", "MONEY_HEALTHCHECK_URL", "CHECKS_HEALTHCHECK_URL"):
        env.pop(k, None)
    r = subprocess.run(["bash", os.path.join(CHAINS_DIR, chain)],
                       env=env, capture_output=True, text=True)
    assert r.returncode != 0, r.stdout + r.stderr
    assert status.exists(), "no status file written on failure"
    data = json.loads(status.read_text())
    assert data["ok"] is False
    assert data["exit_code"] != 0
    assert data["step"] == "selftest"
    assert data["at"].endswith("Z")


def test_failure_inside_run_step_is_trapped(tmp_path):
    """A task that fails MID-CHAIN (inside run_step, a shell function) must still
    trip the ERR trap. Guards against the errtrace regression: without `set -E`
    the trap isn't inherited into functions, so a real task failure exits silently
    with no status file / dead-man ping — while the selftest path (top-level) still
    passes, hiding the break. Names the failed step, too."""
    status = tmp_path / "status.json"
    harness = tmp_path / "harness.sh"
    guard = os.path.join(CHAINS_DIR, "..", "guard.sh")
    harness.write_text(
        "#!/usr/bin/env bash\nset -e; set -o pipefail\n"
        "CHAIN=money\n"
        f"PIPELINE_STATUS_FILE={status}\n"
        f". {guard}\n"
        "run_step step_a true\n"
        "run_step step_b false\n"   # fails inside the function
        "chain_ok\n"
    )
    r = subprocess.run(["bash", str(harness)],
                       env={k: v for k, v in os.environ.items()
                            if not k.endswith("_HEALTHCHECK_URL")},
                       capture_output=True, text=True)
    assert r.returncode != 0, r.stdout + r.stderr
    assert status.exists(), "ERR trap did not fire inside run_step (set -E missing?)"
    data = json.loads(status.read_text())
    assert data["ok"] is False
    assert data["step"] == "step_b", data
