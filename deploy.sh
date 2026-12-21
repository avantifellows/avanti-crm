#!/usr/bin/env bash
# Deploy the CRM to the e2-medium VM (avanti-crm-vm, asia-south1-a; 4 GB since 2026-11-21):
# rsync code → install deps in the venv → restart the systemd service.
set -euo pipefail

# Deploy THIS checkout — the one the script lives in — never whatever directory the caller
# happens to be standing in. The rsync below copies `./`, and without this line that `./` was
# the caller's cwd: running a clean `origin/main` worktree's deploy.sh from somewhere else
# silently shipped the somewhere else. On 2026-09-09 exactly that happened — the deploy was
# invoked as /tmp/<clean-worktree>/deploy.sh and announced a feature branch, because the shell
# was still in the working tree. It was harmless only because the two trees were identical.
# Every other script here (run_local, pull_snapshot, run_pipeline) already anchors this way.
cd "$(dirname "$0")"
# Pause the CRM while this deploy runs (scripts/deploy_pause.sh): pause_up below, before any code
# is copied; cleared on ANY exit — done, a failed gate, an early refusal, Ctrl-C.
. ./scripts/deploy_pause.sh
trap pause_down EXIT
trap 'exit 130' INT TERM HUP

VM=avanti-crm-vm
ZONE=asia-south1-a
RUSER="${DEPLOY_USER:-akshay}"   # second operator: DEPLOY_USER=<vm-user> ./deploy.sh (see the internal runbook, not in this repo)
REMOTE=/opt/avanti-crm
KEY="$HOME/.ssh/google_compute_engine"

# The VM's address is the RESERVED static IP `avanti-crm-ip`, so it is a fact, not a guess —
# it survives a VM restart. Kept here as the last resort because gcloud stops answering every
# ~16h: the org's Google Cloud session control forces a re-auth, and `gcloud compute instances
# describe` then dies with "Reauthentication failed. cannot prompt during non-interactive
# execution". That used to hard-block a deploy mid-task until someone typed DEPLOY_IP by hand.
# The address itself is kept out of the repo: one line in ~/.config/avanti-crm/vm_ip (or
# AVANTI_VM_IP in the environment). It is the static IP `avanti-crm-ip`, so it never changes.
IP_FILE="$HOME/.config/avanti-crm/vm_ip"
STATIC_IP="${AVANTI_VM_IP:-$(tr -d '[:space:]' < "$IP_FILE" 2>/dev/null || true)}"
# Order: an explicit DEPLOY_IP wins; then ask gcloud (so a genuinely changed address is picked
# up); then the reserved address, out loud so it is never a silent assumption.
# `|| true` matters: under `set -e` a failing gcloud inside the assignment kills the script
# THERE, before any fallback below can run — silently, with no output at all. Tested by
# running with gcloud off the PATH.
IP="${DEPLOY_IP:-}"
if [ -z "$IP" ]; then
  IP="$(gcloud compute instances describe "$VM" --zone "$ZONE" \
        --format='value(networkInterfaces[0].accessConfigs[0].natIP)' 2>/dev/null || true)"
fi
if [ -z "$IP" ]; then
  IP="$STATIC_IP"
  [ -n "$IP" ] && echo "· gcloud could not resolve the IP (auth lapses ~16h) — using the reserved address from $IP_FILE"
fi
if [ -z "$IP" ]; then
  echo "✗ no VM address: set DEPLOY_IP, sign gcloud in, or put the reserved IP in $IP_FILE" >&2
  exit 1
fi
# Shared deploy trees (two operators, see "Becoming a second operator" in the internal runbook): the trees are
# group-owned by crmdeploy, but on Linux only a file's OWNER may set its mtime/mode/group — so a
# plain `rsync -a` from operator B dies on operator A's files ("failed to set times ... Operation
# not permitted", code 23, first hit 2026-11-02). Don't touch perms/group/dir-times in transit;
# the remote step below re-normalises group + g+w with sudo after every deploy instead.
RSYNC_SHARED="--no-perms --no-group --omit-dir-times"
SSH="ssh -i $KEY -o StrictHostKeyChecking=accept-new"
echo "→ deploying to $RUSER@$IP:$REMOTE"

# --- what are we actually shipping? -----------------------------------------------------
# rsync copies the WORKING TREE (./), not origin/main. On 2026-09-08 a merged PR was
# deployed from an un-pulled checkout: the deploy succeeded, the health gate passed, and
# prod came up on the pre-merge code — the FY27 opening balances silently didn't land and
# it read as "the change doesn't work". Nothing in the output said which commit went out.
# So: say it, and refuse the two states that are almost always a mistake.
#
# ALLOW_DIRTY=1 skips both refusals (a deliberate hotfix from an un-pushed tree). It still
# prints what it is shipping — the point is that it can't be silent, not that it can't happen.
BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo '?')"
SUBJECT="$(git log -1 --pretty=%s 2>/dev/null || echo '?')"
echo "→ shipping $BRANCH @ $COMMIT — $SUBJECT"

if [ "${ALLOW_DIRTY:-}" != "1" ] && [ -n "$(git status --porcelain 2>/dev/null)" ]; then
  echo "✗ working tree is dirty — prod would get uncommitted changes nobody can review or revert."
  git status --short | sed 's/^/    /'
  echo "  Commit or stash first, or ALLOW_DIRTY=1 ./deploy.sh to ship it anyway."
  exit 1
fi

# Behind the remote = the merge you are trying to ship is probably not in this tree.
# `git fetch` so the comparison is against the real remote, not a stale ref; a fetch
# failure is not fatal (deploy from a plane), it just downgrades the check to a warning.
#
# Behind, clean and NOT diverged => sync it here instead of sending the operator away.
# That is the everyday case when the PR was merged from somewhere else (a remote/web
# session, the other laptop): this checkout still sits on the pre-merge commit, and the
# old behaviour — refuse and print "git pull" — cost a round trip every time, or worse,
# got answered with ALLOW_DIRTY=1 and shipped the stale tree anyway.
# A fast-forward is the only sync that cannot lose work, so that is the only one done
# automatically: a diverged or dirty tree still refuses. NO_PULL=1 restores refuse-only.
if git fetch -q origin "$BRANCH" 2>/dev/null; then
  BEHIND="$(git rev-list --count "HEAD..origin/$BRANCH" 2>/dev/null || echo 0)"
  AHEAD="$(git rev-list --count "origin/$BRANCH..HEAD" 2>/dev/null || echo 0)"
  if [ "${BEHIND:-0}" -gt 0 ] && [ "${AHEAD:-0}" -eq 0 ] && [ "${NO_PULL:-}" != "1" ] \
     && [ -z "$(git status --porcelain 2>/dev/null)" ]; then
    echo "· $BRANCH is $BEHIND commit(s) behind origin/$BRANCH — fast-forwarding first:"
    git log --oneline "HEAD..origin/$BRANCH" | sed 's/^/    /'
    if ! git merge --ff-only "origin/$BRANCH" >/dev/null; then
      echo "✗ fast-forward failed — sync this tree by hand, then re-run."
      exit 1
    fi
    BEHIND=0
    COMMIT="$(git rev-parse --short HEAD)"
    SUBJECT="$(git log -1 --pretty=%s)"
    echo "→ now shipping $BRANCH @ $COMMIT — $SUBJECT"
  fi
  if [ "${ALLOW_DIRTY:-}" != "1" ] && [ "${BEHIND:-0}" -gt 0 ]; then
    echo "✗ $BRANCH is $BEHIND commit(s) BEHIND origin/$BRANCH — this tree is missing:"
    git log --oneline "HEAD..origin/$BRANCH" | sed 's/^/    /'
    if [ "${AHEAD:-0}" -gt 0 ]; then
      echo "  …and $AHEAD commit(s) ahead: the branch has DIVERGED, so it cannot be"
      echo "  fast-forwarded automatically. Rebase or merge it yourself, then re-run."
    else
      echo "  It was not fast-forwarded automatically (NO_PULL=1, or the tree is dirty)."
      echo "  git pull   (then re-run)."
    fi
    echo "  Or ALLOW_DIRTY=1 ./deploy.sh to ship this tree as-is."
    exit 1
  fi
  [ "${AHEAD:-0}" -gt 0 ] && echo "· note: $AHEAD commit(s) ahead of origin/$BRANCH — shipping code that is not pushed"
else
  echo "· note: could not fetch origin/$BRANCH — shipping $COMMIT without checking it is current"
fi

# --- safety net: copy current prod code before touching anything ------------------------
# The code copy IS the rollback, so it is fatal: no complete copy, no deploy.
#
# It used to be one `rm -rf .prev && cp -a … && sqlite3 VACUUM INTO … || true` line, and the
# `|| true` covered all three. On 2026-11-10 the `rm -rf` died ("Directory not empty" inside
# .prev/venv/…/site-packages/google), so neither the code copy nor the DB snapshot was taken,
# the deploy carried on, and the rollback it then printed would have moved a HALF-DELETED tree
# over prod. So now:
#   - a .prev that will not delete is moved aside (renamed, so the fault is kept for
#     diagnosis) instead of blocking every deploy after it;
#   - `cp -a` failing aborts the deploy before rsync touches prod;
#   - $PREV_OK is written only after the copy completes, and removed first, so its presence
#     means exactly "$REMOTE.prev is a complete copy". The rollback refuses without it. It
#     lives OUTSIDE the tree on purpose: inside, a rolled-back tree would carry the marker
#     into the next copy, and a copy that died halfway could already contain it.
#   - only the DB snapshot stays best-effort (Litestream is the real DB backup), and it says
#     so out loud when it fails.
PREV_OK="$REMOTE.prev.ok"
echo "→ backing up current prod code to $REMOTE.prev"
if ! $SSH "$RUSER@$IP" "bash -s" <<EOF
set -euo pipefail
sudo rm -f '$PREV_OK'
if [ -e '$REMOTE.prev' ] && ! sudo rm -rf '$REMOTE.prev'; then
  stale="$REMOTE.prev.stale-\$(date +%Y%m%d-%H%M%S)"
  echo "! could not delete the old $REMOTE.prev (rm error above) — moving it aside to \$stale"
  sudo mv '$REMOTE.prev' "\$stale"
fi
sudo cp -a '$REMOTE' '$REMOTE.prev'
echo "complete copy of $REMOTE taken \$(date "+%Y-%m-%d %H:%M:%S %Z") before deploying $COMMIT" | sudo tee '$PREV_OK' >/dev/null
for d in $REMOTE.prev.stale-*; do
  if [ -e "\$d" ]; then
    echo "! leftover \$d (a .prev that would not delete; holds a full venv) — investigate, then sudo rm -rf it"
  fi
done
EOF
then
  echo "✗ could not take a complete copy of $REMOTE — stopping BEFORE anything was shipped."
  echo "  Prod is untouched. Without that copy there is no code rollback, so this is fatal."
  exit 1
fi
echo "✓ code backup complete ($REMOTE.prev, marker $PREV_OK)"
if ! $SSH "$RUSER@$IP" "sudo sqlite3 /data/crm.sqlite \"VACUUM INTO '/data/crm.pre-deploy-\$(date +%Y%m%d-%H%M%S).sqlite'\""; then
  echo "! DB snapshot (VACUUM INTO /data/crm.pre-deploy-*.sqlite) FAILED — continuing; Litestream is the DB backup."
fi

# The ONLY rollback this script prints. Code, never the DB. It refuses unless $PREV_OK says
# .prev is complete, and it moves the failed tree aside instead of `rm -rf`-ing it: a rename
# cannot half-finish, and `rm -rf $REMOTE` failing midway the way .prev's did would leave prod
# with no tree at all.
ROLLBACK="$SSH $RUSER@$IP 'sudo test -f $PREV_OK && sudo test -d $REMOTE.prev || { echo \"refusing: $REMOTE.prev is not a complete backup (no $PREV_OK)\"; exit 1; }; sudo rm -f $PREV_OK && sudo mv $REMOTE $REMOTE.failed-\$(date +%Y%m%d-%H%M%S) && sudo mv $REMOTE.prev $REMOTE && sudo systemctl restart avanti-crm'"
# Rotate: keep only the newest 6 pre-*.sqlite backups. These 80MB snapshots were
# never pruned — 152 of them (9.2G) filled the 20G disk on 2026-07-07 and failed a
# deploy mid-rsync. Litestream + the live DB are the real recovery; these are short-term.
$SSH "$RUSER@$IP" "sudo bash -c 'ls -t /data/crm.pre-*.sqlite 2>/dev/null | tail -n +7 | xargs -r rm -f'" || true

pause_up "$REMOTE" "$COMMIT"   # from here until the health gate passes, open tabs show "Updating the CRM"

# code only — no data, no secrets, no venv (those live on the box / in Secret Manager).
# Root *.py sync WITH --delete so a script removed from the repo is removed from the VM
# too. Orphaned modules used to linger and get run by cron — the retired Discord digest
# poster (notify.py) ran for weeks after its repo delete because rsync never pruned it.
# Anchored to the TOP level (/*.py include, /* exclude) so venv/, logs/, tokens/, data/,
# vm/, apps_script/ are never descended into or deleted.
rsync -az $RSYNC_SHARED --delete --include='/*.py' --exclude='/*' -e "$SSH" ./ "$RUSER@$IP:$REMOTE/"
# non-.py root files — explicit list, no --delete
rsync -az $RSYNC_SHARED -e "$SSH" \
  requirements.txt requirements.lock litestream.yml \
  "$RUSER@$IP:$REMOTE/"
$SSH "$RUSER@$IP" "mkdir -p $REMOTE/apps_script $REMOTE/vm $REMOTE/data/sources $REMOTE/docs/help"
rsync -az $RSYNC_SHARED -e "$SSH" apps_script/Preview.html "$RUSER@$IP:$REMOTE/apps_script/"
# Page modules inlined into Preview.html by server._index_html. --delete so a removed module stops loading.
rsync -az $RSYNC_SHARED --delete -e "$SSH" apps_script/modules/ "$RUSER@$IP:$REMOTE/apps_script/modules/"
# Compiled Tailwind (scripts/build_css.sh), inlined by server._index_html in place of the Play CDN.
# Built from THIS checkout's page + modules on every deploy. If the build fails, the remote copy is
# REMOVED rather than left stale (a stale build would lack any class added since): the server
# then falls back to the CDN, so the page still renders, and this says so loudly.
if ./scripts/build_css.sh; then
  rsync -az $RSYNC_SHARED -e "$SSH" apps_script/tailwind.build.css "$RUSER@$IP:$REMOTE/apps_script/"
else
  echo "⚠️  Tailwind build FAILED — removing the remote CSS; the page falls back to the Play CDN" >&2
  $SSH "$RUSER@$IP" "rm -f $REMOTE/apps_script/tailwind.build.css"
fi
rsync -az $RSYNC_SHARED -e "$SSH" vm/ "$RUSER@$IP:$REMOTE/vm/"
# Donor Files cron toolkit — the hourly incremental sync (refresh_live.py) + its
# classifier deps. Only the .py (no manifests/data/logs): reorg/*.py + reorg/file-dumps/*.py.
$SSH "$RUSER@$IP" "mkdir -p $REMOTE/reorg/file-dumps"
rsync -az $RSYNC_SHARED -e "$SSH" --include='*.py' --exclude='*' reorg/ "$RUSER@$IP:$REMOTE/reorg/"
rsync -az $RSYNC_SHARED -e "$SSH" --include='*.py' --exclude='*' reorg/file-dumps/ "$RUSER@$IP:$REMOTE/reorg/file-dumps/"
# source reference data (cost-centre budgets CSV — placeholder until an API exists)
rsync -az $RSYNC_SHARED -e "$SSH" data/sources/ "$RUSER@$IP:$REMOTE/data/sources/"
# user-facing help docs (markdown + images) served by getHelp / /help-img
rsync -az $RSYNC_SHARED --delete -e "$SSH" docs/help/ "$RUSER@$IP:$REMOTE/docs/help/"

# Apply the systemd unit too. rsync only lands it in $REMOTE/vm/; systemd reads
# from /etc/systemd/system/, so without this cp + daemon-reload every unit change
# (e.g. MemoryMax) was silently inert until someone hand-edited the VM. Idempotent:
# cp + daemon-reload every deploy so the live unit always matches the repo.
$SSH "$RUSER@$IP" "cd $REMOTE && umask 002 && \
  python3 -m venv venv 2>/dev/null || true && \
  ./venv/bin/pip install -q -r requirements.lock && \
  sudo chmod +x vm/run.sh vm/cron/*.sh vm/cron/tasks/*.sh vm/cron/chains/*.sh && \
  sudo chgrp -R crmdeploy $REMOTE && sudo chmod -R g+w $REMOTE && sudo find $REMOTE -type d -exec chmod g+s {} + && \
    sudo cp vm/avanti-crm.service /etc/systemd/system/avanti-crm.service && \
  sudo systemctl daemon-reload && \
  (sudo systemctl restart avanti-crm && echo '✓ service restarted (unit synced + daemon-reloaded)' \
     || (echo '✗ restart failed'; exit 1))"

# --- health gate --------------------------------------------------------------------------
# Poll the real /healthz (read+write DB probe). Fail loud + print the rollback if prod does
# not come back, so a broken deploy can't pass silently — but never call a deploy broken
# while it is only STARTING. Those need opposite reactions, and this gate used to confuse them.
#
# Startup is slow on this 1 GB box and getting slower: ~2.5 min on 2026-08-11, ~3 min on
# 2026-11-10 (unit start 07:17:34 → litestream snapshot, the pre-app ensure_schema in
# vm/run.sh, the app's own startup → "[startup] serving after 44.3s" at 07:20:39). On that
# deploy the gate printed "the avanti-crm unit is not running — the deploy IS broken" while
# the unit was merely starting, and prod then came up on its own. The old check was
# `ssh … systemctl is-active --quiet` with stderr thrown away, so THREE different things all
# read as "dead": a unit genuinely failed; a unit in `activating` (is-active is non-zero for
# anything but `active`, including systemd's auto-restart after a crash); and the ssh itself
# failing on a box swapping hard through startup.
#
# Now each round is ONE ssh that reads the unit's real state plus /healthz, and the gate
# tells them apart and says which it saw:
#   healthz ok                          → healthy (and how many crash-restarts it took)
#   failed / inactive                   → BROKEN, at once: systemd has given up
#   activating (auto-restart), 3+ times → BROKEN: crash loop
#   active / activating                 → still starting; keep waiting
#   ssh did not answer                  → unknown, not dead; keep waiting
# The window is time-based (DEPLOY_HEALTH_TIMEOUT, default 8 min ≈ 2.5× the slowest start
# measured), not a round count, so slow ssh round-trips can't silently stretch or shrink it.
HEALTH_TIMEOUT="${DEPLOY_HEALTH_TIMEOUT:-480}"
probe() {   # prints "<ActiveState> <SubState> <NRestarts> <up|down>"; non-zero if ssh failed
  $SSH -o ConnectTimeout=10 "$RUSER@$IP" 'eval "$(systemctl show avanti-crm -p ActiveState -p SubState -p NRestarts)"; if curl -fsS --connect-timeout 2 --max-time 4 http://localhost:8080/healthz 2>/dev/null | grep -q "\"ok\": *true"; then h=up; else h=down; fi; echo "$ActiveState $SubState ${NRestarts:-0} $h"'
}
broken() {
  echo "✗ deploy IS broken after ~$((SECONDS - gate_start))s: $1"
  echo "  Logs:      $SSH $RUSER@$IP 'sudo journalctl -u avanti-crm -n 60 --no-pager'"
  echo "  Roll back the CODE (never the DB):"
  echo "    $ROLLBACK"
  exit 1
}
echo "→ health check (waits up to ${HEALTH_TIMEOUT}s; startup takes ~3 min on this box)"
ok=""; last_phase=""; last_print=0
gate_start=$SECONDS
sleep 3                                          # let uvicorn bind before the first probe
while :; do
  el=$((SECONDS - gate_start))
  if out="$(probe 2>/dev/null)" && [ -n "$out" ]; then
    read -r st sub nr h <<<"$out"
    # NRestarts counts systemd's AUTOMATIC restarts and is reset by any explicit start or
    # restart (systemd >= 235), so after the deploy's `systemctl restart` it counts crashes
    # since this deploy and nothing older.
    crashes="${nr:-0}"
    if [ "$h" = "up" ]; then
      ok=1
      echo "✓ healthy after ~${el}s (unit $st/$sub)"
      [ "$crashes" -gt 0 ] && echo "! …but it crashed and was auto-restarted $crashes time(s) on the way up — read the journal."
      break
    fi
    case "$st" in
      failed|inactive)
        broken "the unit is $st ($sub) — it is not running and systemd is not restarting it." ;;
      activating)
        if [ "$sub" = "auto-restart" ]; then
          [ "$crashes" -ge 3 ] && broken "crash loop — the unit has crashed $crashes times since the deploy."
          phase="unit CRASHED and systemd is restarting it (activating/auto-restart, $crashes restart(s) so far)"
        else
          phase="unit activating ($sub) — still starting"
        fi ;;
      *)  phase="unit $st ($sub), /healthz not answering yet — still starting" ;;
    esac
  else
    phase="no answer over ssh (VM busy starting?) — unit state unknown, NOT treated as dead"
  fi
  if [ "$phase" != "$last_phase" ] || [ $((el - last_print)) -ge 30 ]; then
    echo "  … ~${el}s: $phase"
    last_phase="$phase"; last_print=$el
  fi
  [ "$el" -ge "$HEALTH_TIMEOUT" ] && break
  sleep 3
done
if [ -z "$ok" ]; then
  echo "✗ no healthy /healthz after ~${HEALTH_TIMEOUT}s. Last seen: $last_phase"
  echo "  That is well past the slowest start measured (~3 min) — treat it as stuck, not as 'nearly there'."
  echo "  Look first:  $SSH $RUSER@$IP 'systemctl status avanti-crm --no-pager; curl -s localhost:8080/healthz; echo; sudo journalctl -u avanti-crm -n 60 --no-pager'"
  echo "  Roll back the CODE (never the DB) only once you have looked:"
  echo "    $ROLLBACK"
  exit 1
fi
# --- end health gate ----------------------------------------------------------------------
pause_down   # open tabs reload onto the new version
echo "✓ deploy done"
