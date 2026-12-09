---
name: crm-cloud-deploy
description: Deploy the CRM, restart prod, or touch Google Cloud (Secret Manager, the VM) from a Claude Code CLOUD session, where there is no gcloud login and port 22 is blocked. Signs gcloud in as the CRM owner, reaches the VM over an IAP tunnel, and runs the normal deploy-staging.sh / deploy.sh. Use whenever a cloud session needs to ship, restart, read logs on the VM, or create secrets. This is the standard way going forward (the CRM owner, 27 Nov 2026).
---

# Deploying the CRM from a cloud session

A Claude Code cloud container starts with **no Google login**, **no SSH client**, and
**outbound port 22 blocked** (only HTTPS through the session's proxy). Google's IAP tunnel
runs SSH over HTTPS, so once gcloud is signed in as the CRM owner the container can reach
`avanti-crm-vm` and run the repo's own deploy scripts unchanged. Worked out 27 Nov 2026
shipping #720–#722; this is how deploys from a cloud session are done from now on.

The usual ship order still holds (CLAUDE.md "Ship discipline"): tests → staging → PR →
**the CRM owner merges** (or says "merge") → prod. This skill only replaces *where* it runs from.

## 1. Sign gcloud in as the CRM owner (once per container)

The container sets `CLOUDSDK_AUTH_ACCESS_TOKEN`, which overrides any login and makes every
call fail `UNAUTHENTICATED`. **Start every gcloud command with
`unset CLOUDSDK_AUTH_ACCESS_TOKEN;`** (shell state does not persist between Bash calls).

`gcloud auth login --no-launch-browser` waits for a code on stdin, and a backgrounded process
started inside an ordinary Bash call is killed when that call ends (the first attempt on
27 Nov lost its code that way; a code only works for the run that printed its link). So
feed it through a FIFO from a **`run_in_background`** Bash call:

```bash
# call 1 (normal):
SP=<scratchpad>; rm -f $SP/gauth.fifo $SP/gauth.log; mkfifo $SP/gauth.fifo
# call 2 (run_in_background: true):
SP=<scratchpad>; exec 3<>$SP/gauth.fifo; unset CLOUDSDK_AUTH_ACCESS_TOKEN; gcloud auth login --no-launch-browser --quiet <&3 > $SP/gauth.log 2>&1; echo "exit $?" >> $SP/gauth.log
# call 3: read the link and give it to the CRM owner
sleep 5; grep -o "https://accounts.google.com[^ ]*" $SP/gauth.log
# after he pastes the code:
printf '%s\n' '<code>' > $SP/gauth.fifo; sleep 8; tail -3 $SP/gauth.log; unset CLOUDSDK_AUTH_ACCESS_TOKEN; gcloud auth list
```

Tell him plainly what it grants: his full Google Cloud access, from this container only,
until `gcloud auth revoke` or the container is reclaimed. Then
`gcloud config set project avantifellows`.

## 2. Reach the VM over IAP

`$VM_USER` below is the CRM owner's Linux login on the VM; ask them for it and `export VM_USER=…`
in each Bash call (shell state does not persist).

```bash
apt-get update -qq && apt-get install -y -qq openssh-client rsync   # neither is preinstalled
unset CLOUDSDK_AUTH_ACCESS_TOKEN
gcloud compute ssh $VM_USER@avanti-crm-vm --zone asia-south1-a --tunnel-through-iap --quiet --command hostname
```
The first `gcloud compute ssh` makes `~/.ssh/google_compute_engine` (the key deploy.sh uses)
and adds it to the VM. Then an alias so plain `ssh`/`rsync` (and therefore deploy.sh) go
through the tunnel:

```
# ~/.ssh/config
Host avanti-crm-iap
  HostKeyAlias avanti-crm-vm
  ProxyCommand gcloud compute start-iap-tunnel avanti-crm-vm 22 --listen-on-stdin --zone asia-south1-a --project avantifellows --verbosity=error
  IdentityFile ~/.ssh/google_compute_engine
  StrictHostKeyChecking accept-new
  ControlMaster auto
  ControlPath ~/.ssh/cm-%r@%h
  ControlPersist 10m
```
(ControlMaster reuses one tunnel for deploy.sh's dozens of ssh/rsync calls.)
Check: `unset CLOUDSDK_AUTH_ACCESS_TOKEN; ssh $VM_USER@avanti-crm-iap hostname`.

## 3. Deploy: the normal scripts, with `DEPLOY_IP=avanti-crm-iap`

deploy.sh needs a clean checkout of the branch it ships, so use a worktree of `main`:
```bash
git fetch -q origin main && git branch -f main origin/main
git worktree prune; git worktree add <scratchpad>/deploy-main main
cd <scratchpad>/deploy-main
unset CLOUDSDK_AUTH_ACCESS_TOKEN; DEPLOY_IP=avanti-crm-iap ./deploy-staging.sh --refresh-db   # then verify
unset CLOUDSDK_AUTH_ACCESS_TOKEN; DEPLOY_IP=avanti-crm-iap ./deploy.sh                       # prod, after the merge
```
Everything in the scripts still applies: dirty/behind checks, code + DB backup, health gate,
the printed rollback command. Verify staging through the tunnel
(`ssh $VM_USER@avanti-crm-iap 'curl -s localhost:8081/…'`) and prod at
`https://crm.avantifellows.org/healthz` plus the pages you changed.

**If the rsync/scp step hangs** (it did on 27 Nov 2026: short ssh commands went through the
tunnel, but any upload over ~20 KB stalled), don't push files up the tunnel at all. Let the VM
pull the branch from GitHub with its deploy key and run the script against itself:
```bash
ssh -o ControlMaster=no -o ControlPath=none $VM_USER@avanti-crm-iap 'set -e
  d=$HOME/avanti-crm-deploy/src-branch; [ -d $d/.git ] || git clone -q git@github-avanti-crm:avantifellows/avanti-crm.git $d
  cd $d; git fetch -q origin <branch>; git checkout -q -B branch FETCH_HEAD; git log -1 --oneline
  DEPLOY_IP=127.0.0.1 ./deploy-staging.sh'
```
This is for staging (a pushed branch). Prod ships merged `main`, and the VM already does that
for itself: the Deploy button, or `vm/deploy_from_vm.sh prod` over ssh. The VM has no `npx`, so
the Tailwind build is skipped and the page loads the Play CDN CSS. That is fine for staging.

A restart without a code change (e.g. to load a new secret):
`ssh $VM_USER@avanti-crm-iap 'sudo systemctl restart avanti-crm'`, then wait for `/healthz`.

## 4. Secrets (Secret Manager → env, loaded at service start)

`vm/vm_secrets.py` maps each secret to an env var; the VM reads them as its service account
`<PROJECT_NUMBER>-compute (the default Compute Engine service account)`, which needs `secretAccessor` **on each
new secret**, and the service must restart to load it. Never print a secret's value unless
a person has to paste it somewhere (e.g. Razorpay's dashboard). Pipe it straight in:
`… | gcloud secrets create <name> --project avantifellows --replication-policy=automatic --data-file=-`.

Granting IAM (`add-iam-policy-binding`) is blocked by the session's permission check until
The CRM owner explicitly asks for it in chat; ask, don't work around it.

Stripe webhook endpoints can be created by API with the key in secret `avanti-crm-stripe`
(`api_key`); the response's `secret` (whsec_…) goes straight into
`avanti-stripe-webhook-secret`. Razorpay has no API for this: the CRM owner adds the webhook in
its dashboard. Leave the older Stripe endpoint for avantifellowsusa.org alone.

## 5. Finish

- Report what shipped (commit), the health result, and anything not verified.
- `git worktree remove <scratchpad>/deploy-main`.
- When the work is done, offer to sign out: `gcloud auth revoke owner@example.org`.

## Not for

The CRM owner's own laptop (just `./deploy.sh`), or the CRM's **Settings & cleanup → Deploy**
button (the CRM owner only, from the browser). Both remain fine; this is for cloud sessions.
