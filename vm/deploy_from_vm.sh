#!/usr/bin/env bash
# The CRM's Deploy button (deploy_button.py) runs this on the VM, through the systemd unit
# avanti-crm-deploy@<target>.service:   deploy_from_vm.sh prod | staging
#
# It ships the latest `main` from GitHub with the SAME scripts a person runs from a laptop:
# deploy.sh (prod) or deploy-staging.sh --refresh-db (staging), pointed at this box with
# DEPLOY_IP=127.0.0.1. So every safety step is the usual one: the dirty / behind checks, the
# code backup to /opt/avanti-crm.prev, the DB snapshot, the health gate. Only merged code can
# ship: the checkout is reset to origin/main every time, with a read-only GitHub deploy key.
#
# One thing a laptop deploy does not do: when a PROD deploy fails AFTER this run took its code
# backup, the code is rolled back automatically (never the DB). Nobody is watching a button's
# deploy, and a broken prod would also take down the page that shows its log.
#
# Output goes to ~/avanti-crm-deploy/<target>.log (the Deploy page shows it) and the journal.
# One-time setup: vm/deploy_button_setup.sh.   Everything is in a function so that deploy.sh
# replacing this file on disk mid-run cannot change what bash is executing.
set -uo pipefail

main() {
  local target="${1:-prod}"
  case "$target" in prod|staging) ;; *) echo "usage: $0 prod|staging"; return 2 ;; esac
  local state="$HOME/avanti-crm-deploy" src="$HOME/avanti-crm-deploy/src-$target"
  local log="$state/$target.log"
  mkdir -p "$state"
  exec > >(tee "$log") 2>&1

  echo "== $(date '+%Y-%m-%d %H:%M:%S %Z') · deploy of main to $target"
  [ -f "$state/$target.request" ] && echo "== requested by $(cat "$state/$target.request")"

  echo "→ fetching main from GitHub"
  if [ ! -d "$src/.git" ]; then
    git clone -q git@github-avanti-crm:avantifellows/avanti-crm.git "$src" || { echo "✗ could not clone (deploy key missing? run vm/deploy_button_setup.sh)"; return 1; }
  fi
  git -C "$src" fetch -q origin main || { echo "✗ git fetch failed — nothing was shipped"; return 1; }
  git -C "$src" checkout -q -B main origin/main && git -C "$src" reset -q --hard origin/main && git -C "$src" clean -fdq
  git -C "$src" branch -q --set-upstream-to=origin/main main
  echo "→ main is at $(git -C "$src" log -1 --pretty='%h %s')"

  cd "$src" || return 1
  local rc
  if [ "$target" = prod ]; then
    DEPLOY_IP=127.0.0.1 ./deploy.sh; rc=$?
  else
    DEPLOY_IP=127.0.0.1 ./deploy-staging.sh --refresh-db; rc=$?
  fi

  if [ "$rc" -eq 0 ]; then
    echo "$(git log -1 --pretty='%h|%s')|$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$state/$target.deployed"
    echo "== ✓ $target is now on $(git log -1 --pretty='%h %s')"
    return 0
  fi

  # Roll back prod's code only when THIS run took the backup (its marker line is in this log)
  # and did not finish. An early stop (dirty tree, fetch, backup failure) shipped nothing, and
  # an older .prev must not be put back over a working prod.
  if [ "$target" = prod ] && grep -q "✓ code backup complete" "$log" && ! grep -q "✓ deploy done" "$log"; then
    echo "→ deploy failed after shipping — rolling the CODE back to the previous version (DB untouched)"
    if sudo test -f /opt/avanti-crm.prev.ok && sudo test -d /opt/avanti-crm.prev; then
      sudo rm -f /opt/avanti-crm.prev.ok \
        && sudo mv /opt/avanti-crm "/opt/avanti-crm.failed-$(date +%Y%m%d-%H%M%S)" \
        && sudo mv /opt/avanti-crm.prev /opt/avanti-crm \
        && sudo systemctl restart avanti-crm \
        && echo "✓ rolled back; prod is restarting on the previous code"
    else
      echo "✗ no complete backup to roll back to — look at the VM: sudo journalctl -u avanti-crm -n 80"
    fi
  fi
  echo "== ✗ deploy to $target FAILED (exit $rc)"
  return "$rc"
}

main "$@"; exit $?
