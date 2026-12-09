#!/usr/bin/env bash
# One-time setup for the CRM's Deploy button. Run ON the VM as the deploy user (the one deploy.sh logs in as), after a normal deploy
# has put this file there, e.g. from Cloud Shell or a laptop:
#   gcloud compute ssh <vm-user>@avanti-crm-vm --zone asia-south1-a --command 'bash /opt/avanti-crm/vm/deploy_button_setup.sh'
# Safe to run again: each step checks before it changes anything.
#
#  1. a read-only GitHub DEPLOY KEY for this box, so it can fetch main (the repo is private).
#     The first run prints the public key: add it at
#     https://github.com/avantifellows/avanti-crm/settings/keys  (Allow write access: OFF),
#     then run this script again.
#  2. an SSH key deploy.sh uses to reach THIS box (it always deploys over ssh; here to 127.0.0.1)
#  3. the systemd unit avanti-crm-deploy@.service
#  4. a checkout of main per target (prod, staging) under ~/avanti-crm-deploy/
set -euo pipefail
state="$HOME/avanti-crm-deploy"
mkdir -p "$state" ~/.ssh && chmod 700 ~/.ssh

echo "→ 1. GitHub deploy key"
[ -f ~/.ssh/avanti_crm_github ] || ssh-keygen -q -t ed25519 -N '' -C "avanti-crm-vm deploy button (read-only)" -f ~/.ssh/avanti_crm_github
if ! grep -q '^Host github-avanti-crm$' ~/.ssh/config 2>/dev/null; then
  cat >> ~/.ssh/config <<'EOF'

Host github-avanti-crm
  HostName github.com
  User git
  IdentityFile ~/.ssh/avanti_crm_github
  IdentitiesOnly yes
  StrictHostKeyChecking accept-new
EOF
fi
chmod 600 ~/.ssh/config

echo "→ 2. SSH key for deploy.sh to reach this box"
[ -f ~/.ssh/google_compute_engine ] || ssh-keygen -q -t ed25519 -N '' -C "avanti-crm-vm deploy to self" -f ~/.ssh/google_compute_engine
touch ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys
grep -qF "$(cut -d' ' -f2 ~/.ssh/google_compute_engine.pub)" ~/.ssh/authorized_keys || cat ~/.ssh/google_compute_engine.pub >> ~/.ssh/authorized_keys
ssh -i ~/.ssh/google_compute_engine -o BatchMode=yes -o StrictHostKeyChecking=accept-new "$USER@127.0.0.1" true \
  && echo "  ✓ ssh to self works" || { echo "  ✗ ssh to 127.0.0.1 failed"; exit 1; }

echo "→ 3. systemd unit"
sudo cp /opt/avanti-crm/vm/avanti-crm-deploy@.service /etc/systemd/system/avanti-crm-deploy@.service
sudo chmod +x /opt/avanti-crm/vm/deploy_from_vm.sh
sudo systemctl daemon-reload
echo "  ✓ avanti-crm-deploy@.service installed"

echo "→ 4. GitHub access + checkouts"
if ! git ls-remote git@github-avanti-crm:avantifellows/avanti-crm.git main >/dev/null 2>&1; then
  echo
  echo "  ✗ GitHub does not accept this box's key yet. Add this as a deploy key, write access OFF:"
  echo "    https://github.com/avantifellows/avanti-crm/settings/keys"
  echo
  cat ~/.ssh/avanti_crm_github.pub
  echo
  echo "  Then run this script again."
  exit 1
fi
for t in prod staging; do
  [ -d "$state/src-$t/.git" ] || git clone -q git@github-avanti-crm:avantifellows/avanti-crm.git "$state/src-$t"
done
echo "  ✓ GitHub reachable; checkouts in $state"
echo "✓ Deploy button ready. Admins: CRM → Settings & cleanup → Deploy."
