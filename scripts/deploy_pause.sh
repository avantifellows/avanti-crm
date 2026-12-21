# Sourced by deploy.sh and deploy-staging.sh: pause the CRM while a deploy goes out.
#
#   pause_up <remote tree> <commit>   raise <remote tree>.deploying on the VM
#   pause_down                        clear it (safe to call twice; the scripts trap it on EXIT)
#
# While the flag is up the running server refuses write RPCs and every open tab shows
# "Updating the CRM" (deploy_pause.py, apps_script/modules/deploy_pause.js); the tab reloads by
# itself once the new server answers and the flag is gone. The flag carries its own expiry, so a
# deploy that dies without clearing it (laptop lost its connection, kill -9) pauses the CRM for
# DEPLOY_PAUSE_MINUTES at most, never longer. Needs $SSH, $RUSER and $IP, as the scripts set them.
#
# Never fatal: a flag that can't be raised or cleared is said out loud and the deploy carries on.

PAUSE_MINUTES="${DEPLOY_PAUSE_MINUTES:-20}"
PAUSE_FLAG=""

pause_up() {
  local flag="$1.deploying" commit="${2:-?}"
  if $SSH "$RUSER@$IP" "bash -s" <<EOF
set -euo pipefail
now=\$(date +%s)
printf '{"since": %s, "until": %s, "commit": "%s"}\n' "\$now" "\$((now + $PAUSE_MINUTES * 60))" '$commit' | sudo tee '$flag' >/dev/null
sudo chmod 644 '$flag'
EOF
  then
    PAUSE_FLAG="$flag"
    echo "⏸ CRM paused for the deploy: open tabs show 'Updating the CRM', saves wait ($flag, lifts by itself after ${PAUSE_MINUTES} min)"
  else
    echo "! could not raise the pause flag $flag — open tabs will only notice the deploy when the server restarts"
  fi
}

pause_down() {
  [ -n "$PAUSE_FLAG" ] || return 0
  if $SSH "$RUSER@$IP" "sudo rm -f '$PAUSE_FLAG'"; then
    echo "▶ pause lifted ($PAUSE_FLAG)"
    PAUSE_FLAG=""
  else
    echo "! could not clear $PAUSE_FLAG — it lifts by itself within ${PAUSE_MINUTES} min of the deploy starting"
  fi
}
