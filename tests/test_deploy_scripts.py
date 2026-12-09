"""A deploy script must ship its OWN checkout, not the caller's working directory.

Both deploy scripts rsync relative paths — `./*.py`, `apps_script/`, `vm/`, `data/sources/`,
`docs/help/` — so `./` is whatever directory the shell is standing in when the script runs,
not where the script lives. Neither anchored itself, which quietly defeats the one rule that
governs shipping here: deploy from a clean `origin/main` checkout.

It bit on 2026-09-09. The deploy was invoked as `/tmp/<clean-origin-main-worktree>/deploy.sh`
from inside a feature working tree, and shipped the working tree — the banner said so
("shipping claude/… @ …" rather than the merge commit), which is the only reason it was
noticed. It was harmless that time because the two trees happened to be identical.

Every other script in the repo (run_local, pull_snapshot, run_pipeline, run_local_pipeline)
already does this, so the deploy pair were the odd ones out.
"""
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ANCHOR = 'cd "$(dirname "$0")"'
SCRIPTS = ["deploy.sh", "deploy-staging.sh", "run_local.sh", "pull_snapshot.sh",
           "run_pipeline.sh", "run_local_pipeline.sh"]


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_anchors_itself_to_its_own_directory(name):
    src = (ROOT / name).read_text()
    assert ANCHOR in src, (
        f"{name} rsyncs/reads relative paths but never cds to its own directory, so it "
        f"acts on the caller's cwd instead of its own checkout")


@pytest.mark.parametrize("name", ["deploy.sh", "deploy-staging.sh"])
def test_the_anchor_comes_before_the_first_rsync(name):
    """Ordering is the whole point — an anchor after the first copy protects nothing."""
    lines = (ROOT / name).read_text().splitlines()
    anchor = next(i for i, l in enumerate(lines) if ANCHOR in l)
    first_rsync = next(i for i, l in enumerate(lines) if l.strip().startswith("rsync "))
    assert anchor < first_rsync, f"{name}: cd is at line {anchor + 1}, after the rsync at " \
                                 f"line {first_rsync + 1}"
