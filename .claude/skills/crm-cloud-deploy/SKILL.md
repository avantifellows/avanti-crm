---
name: crm-cloud-deploy
description: Deploy the CRM, restart prod, or touch Google Cloud (Secret Manager, the VM) from a Claude Code CLOUD session, where there is no gcloud login and port 22 is blocked. Signs gcloud in as the CRM owner, reaches the VM over an IAP tunnel, and runs the normal deploy-staging.sh / deploy.sh. Also sets up the cloud environment that makes this possible (IAP tunnel + discord.com allowed) and posts to Discord as a bot (af-akshay-task-bot included: token in project af-org-tool) with its token read from Secret Manager. Use whenever a cloud session needs to ship, restart, read logs on the VM, create secrets or post to Discord, and when a step fails with a proxy 403 on tunnel.cloudproxy.app or discord.com. This is the standard way going forward (the CRM owner, 27 Nov 2026).
---

# Deploying the CRM from a cloud session

A Claude Code cloud container starts with **no Google login**, **no SSH client**, and
**outbound port 22 blocked** (only HTTPS through the session's proxy). Google's IAP tunnel
runs SSH over HTTPS, so once gcloud is signed in as the CRM owner the container can reach
`avanti-crm-vm` and run the repo's own deploy scripts unchanged. Worked out 27 Nov 2026
shipping #720–#722; this is how deploys from a cloud session are done from now on.

The usual ship order still holds (CLAUDE.md "Ship discipline"): tests → staging → PR →
**the CRM owner merges** (or says "merge") → prod. This skill only replaces *where* it runs from.

## Trip-ups (10 Dec 2026): read before starting

Each of these cost a round trip once:

1. **Proxy 403 on `tunnel.cloudproxy.app` or `discord.com`** means the session is on the wrong
   cloud environment. Switch to `avanti-crm` (section 0); don't retry, and don't look for another host.
2. **The task bot's token is in project `af-org-tool`, secret `discord-admin-bot-token`**, not
   in `avantifellows` and not only in the laptop's `.env`. The `avantifellows` bot secrets are
   *other* bots (Avanti CRM, Avanti Org Reader). Before any post, run `--whoami` and check the
   name it prints is the bot you mean.
3. **Don't ask for a saved network secret** (`request_credential`) for Discord. The CRM owner
   declined that; tokens come from Secret Manager at use time (section 5).
4. **Commit and push only on an explicit ask** (CLAUDE.md). The session's permission check blocks
   a commit otherwise, even when a stop hook asks for one. Ask once in plain words, then wait.
5. **A staging run through the tunnel can print nothing and still have shipped.** Check on the VM
   (section 3) before re-running it, so you don't deploy twice.
6. **gcloud survives a worker restart** in the same container. Run `gcloud auth list` before
   sending the owner a new login link.

## 0. The cloud environment (once per session: check it)

The network allowlist blocks the hosts this skill needs until the session runs in the
**`avanti-crm`** cloud environment (personal, created 10 Dec 2026). Beyond package registries and
MCP servers it allows exactly:

| Host | Why |
|---|---|
| `tunnel.cloudproxy.app` | Google's IAP tunnel: SSH to the VM over HTTPS (section 2) |
| `discord.com` | Discord REST API for bot posts (section 5) |

- `get_environment` first. On **Default**, move this session with `switch_environment` to
  `avanti-crm`, copying its `switch_statement` exactly. Don't add these hosts to Default: every
  repo's sessions use it.
- No `avanti-crm` environment? Propose it with `create_environment`: name `avanti-crm`, scope
  personal, `allowed_hosts` the two above, `allow_package_managers` and `allow_mcp_servers` true,
  `repositories` `["avantifellows/avanti-crm"]`, `switch_session` `network_only`. The CRM owner
  approves it in the prompt.
- Symptom of a missing host: `[agent-proxy] … connect_rejected, HTTP 403` on that host, and for
  the tunnel `ConnectionCreationError: failed CONNECT via proxy status: 403`.
- **No tokens are stored on the environment.** The CRM owner chose not to save a network secret.
  Keys come from Secret Manager when they're used (section 5), which needs section 1's login.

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
This is for staging (a pushed branch). Its output can come back empty through the tunnel (10 Dec 2026: the run shipped but printed nothing), so verify on the VM, not from the log: `systemctl is-active avanti-crm-staging`, `curl -s localhost:8081/healthz`, and since a request made on the VM itself needs no sign-in on staging (no proxy headers, localhost), call the RPC you changed directly: `curl -s -H 'Content-Type: application/json' -X POST localhost:8081/api/rpc -d '{"method":"getPipeline","args":[0]}'`. Prod ships merged `main`, and the VM already does that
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

## 5. Discord as a bot (token from Secret Manager)

`discord_send.sh` in this folder reads a bot token from Secret Manager into a variable (never
printed) and posts through Discord's REST API. Needs `discord.com` (section 0) and section 1.

```bash
DISCORD_PROJECT=<project> DISCORD_SECRET=<secret> bash .claude/skills/crm-cloud-deploy/discord_send.sh --whoami     # which bot; read-only
DISCORD_PROJECT=<project> DISCORD_SECRET=<secret> bash .claude/skills/crm-cloud-deploy/discord_send.sh <channel_or_thread_id> "message"
```
It prints `SENT ok · msg_id=…` or `FAILED: HTTP <code> …` (403 = the bot can't see that
channel). `@`-mentions are not pinged (`allowed_mentions` is empty), so a pasted mention can't
page anyone by accident.

Bot tokens in Secret Manager (checked with `--whoami`, 10 Dec 2026). `DISCORD_PROJECT` defaults to
`avantifellows`:

| `DISCORD_PROJECT` | `DISCORD_SECRET` | Bot |
|---|---|---|
| `af-org-tool` | `discord-admin-bot-token` | **af-akshay-task-bot**, the CRM owner's task bot: use this for updates in threads |
| `avantifellows` | `avanti-discord-bot-token` | **Avanti CRM** (the CRM's own bot; the script's default) |
| `avantifellows` | `org-tool-discord-token` | **Avanti Org Reader** |

```bash
DISCORD_PROJECT=af-org-tool DISCORD_SECRET=discord-admin-bot-token \
  bash .claude/skills/crm-cloud-deploy/discord_send.sh <thread_id> "update"
```
A thread's id: list the server's active threads with the same token
(`GET /guilds/<guild>/threads/active`, then match on `name`), or Discord Developer Mode → Copy ID.
A cloud post is a plain message: it does not re-anchor the thread to this session (that is the
laptop bot's `send.py`). A thread already anchored stays anchored.

Posting is outward-facing: confirm the channel and the text unless the owner just asked for that
exact post.

## 6. Finish

- Report what shipped (commit), the health result, and anything not verified.
- `git worktree remove <scratchpad>/deploy-main`.
- When the work is done, offer to sign out: `gcloud auth revoke owner@example.org`.

## Not for

The CRM owner's own laptop (just `./deploy.sh`), or the CRM's **Settings & cleanup → Deploy**
button (the CRM owner only, from the browser). Both remain fine; this is for cloud sessions.
