# Staging strategy — making local a faithful mirror of prod

**Date:** 2026-06-17 · **Status:** ✅ BUILT & LIVE (2026-06-21, PRs #107–#108).
Offline fakes (`AVANTI_FAKE_LLM`, `AVANTI_FAKE_DRIVE`) + `run_local.sh` /
`run_local_pipeline.sh`; same-machine staging instance `avanti-crm-staging` on `:8081`
(own `/data/crm.staging.sqlite`, `AVANTI_ENV=staging` ⇒ nothing outside is written to, the same
Google sign-in as prod since 2026-12-22, memory-capped 512M) shipped via `deploy-staging.sh`. **Source problem:**
`CRM-RISK-FINDINGS.md` H10 + the "why does new code wire straight into prod?" question.

---

## The problem, stated precisely
New features that touch external services (Gmail/Drive/Gemini/GCS, the nightly pull) get
wired to prod because **prod is the only place they can actually run.** "Local" today is not a
smaller copy of prod — it is a *degraded mode* with the integrations switched **off**:

- `run_local.sh` `unset`s `WEB_OAUTH_CLIENT_JSON`, `AVANTI_GCS_BUCKET`; sets `AVANTI_RUN_BOT=0`,
  `AVANTI_LITESTREAM=0`. → no auth, no GCS, no Discord, no replication.
- `pull_snapshot.sh` pulls **only** canonical SQLite; the parquet derived layers (todos,
  activity, summaries, emails) exist only after a VM nightly run → no derived data locally.
- External services are credential-gated singletons with **no fakes / emulators / record-replay**
  → can't run offline at all.
- Config is **binary** (real-service-in-prod / nothing-locally), not **redirectable** to a
  staging instance of each service. Even with creds, local would hit prod resources.

So the goal isn't "add a staging server." It's: **make every integration point either
redirectable to an isolated staging instance, or replaceable by a faithful fake** — so a
feature can be exercised end-to-end before it touches prod.

## Design principle
Two independent axes, applied per integration:
1. **Redirect** — point the integration at a *separate staging resource* (own bucket, own DB,
   own OAuth client, own Discord server). Same code path, isolated blast radius.
2. **Fake** — replace the integration with a deterministic local double (recorded fixtures /
   replay) when no isolated instance is worth standing up (LLM, Drive reads).

Prefer **redirect** for stateful infra you own (GCS, DB, Discord), **fake** for metered/external
APIs (Gemini, Anthropic, Stripe/Razorpay) and read-heavy Drive.

---

## Per-integration plan

| Integration | Today | Staging approach | Effort |
|---|---|---|---|
| **Canonical DB** | one `/data/crm.sqlite` | local file from `pull_snapshot.sh` (already works) | 🟢 done |
| **Derived parquet** | only from VM nightly | **run the pipeline locally** into a local `tables/` dir (see §Pipeline) | 🟡 med |
| **GCS bucket** | one prod bucket (replica+tokens+parquet) | staging **reuses prod bucket READ-ONLY** (data tokens + parquet); no writes | 🟢 low |
| **OAuth (web login)** | one prod client | same client, with staging's own redirect URI (see "Who gets in") | 🟢 low |
| **Gmail / Calendar pull** | live API, per-user tokens | **record-replay**: capture a few real pulls to fixtures, replay offline; `EmailEngine` is already injectable | 🟡 med |
| **Gemini (Vertex)** | live, needs SA json | **fake client** with recorded responses keyed by prompt hash; gate behind `AVANTI_FAKE_LLM=1` | 🟡 med |
| **Anthropic (reconcile/build_model)** | live, `ANTHROPIC_API_KEY` | same record-replay harness as Gemini | 🟡 med |
| **Google Drive (donor-KB, photos, reports)** | live SA, global `_DRIVE_SVC` | **fake Drive svc** returning a fixture tree (no staging Drive) | 🟡 med |
| **Discord (bot + push)** | live, `DISCORD_BOT_TOKEN` | **fake / off** on staging (no bot; push gated by `SKIP_DISCORD`/`PUSH_DISCORD`) | 🟢 low |
| **Stripe / Razorpay** | live keys | provider **test-mode keys** (both have sandbox APIs) | 🟢 low |
| **Litestream** | prod only | off locally (fine) | 🟢 n/a |

## The pipeline (the crux — H9 + the nightly-pull problem)
The nightly pull is the thing most often wired straight to prod. Two changes make it
locally-runnable:
1. **Decouple from the web process.** Today the derived refresh rides inside uvicorn at
   07:30 IST (`server.py:6159`). Make it a standalone entrypoint (`python -m pipeline`) that
   takes its targets from env — already mostly true (`vm/cron/tasks/pipeline.sh`), just not
   wired for local.
2. **Local pipeline run** against the snapshot + fakes: `AVANTI_DATASTORE=sqlite`,
   `AVANTI_FAKE_LLM=1`, fixture Gmail/Drive, output to a local `tables/`. Then the app reads
   real derived parquet locally → derived features (todos/activity/summaries) finally work
   off-VM. This *is* the staging story for the whole derived layer.

## Config model
One switch, three modes (replaces the binary on/off):
```
AVANTI_ENV = prod | staging | local
```
- `prod` — real everything (today).
- `staging` — **same-machine staging** (decided, see below): second process + own SQLite, on
  the prod VM. Reuses prod data tokens read-only; **GCS is read-only in staging**.
- `local` — snapshot DB + local parquet + all fakes (`AVANTI_FAKE_LLM`, fixture
  Gmail/Drive); zero external calls. The default for `run_local.sh`.

`AVANTI_ENV` derives the per-service env vars (DB path, bucket access, OAuth, Discord) so a
dev sets one variable, not fifteen. Fixes the `.env.example`-documents-1-of-40 problem (M14).
**Hard rule:** `AVANTI_ENV=staging` ⇒ nothing outside the VM is changed (GCS, Drive, Calendar,
mail, payments: "What staging can touch" below) and DB writes go ONLY to `/data/crm.staging.sqlite`. The tonight `export_sqlite` guard (H1) enforces
the DB half.

## Same-machine staging (decided — collapses old Phases 3+4)
A second instance on the prod VM, deployed-to-first:
- **Process:** second uvicorn on `:8081`, systemd unit `avanti-crm-staging`, code in
  `/opt/avanti-crm-staging`. **No Discord bot, no Litestream** (avoid double side-effects + save
  memory).
- **DB:** own file `/data/crm.staging.sqlite` — a `VACUUM INTO` copy of prod, refreshed on
  demand. `AVANTI_SQLITE_PATH` points here; never `/data/crm.sqlite`.
- **Tokens:** **reuse prod data tokens** (Gmail/Calendar) — they're stored creds in GCS, read
  read-only, no redirect needed. ✅
- **Login:** the same Google sign-in, team allowlist and roles as prod ("Who gets in" below).
- **Deploy flow:** `deploy-staging.sh` → rsync to `/opt/avanti-crm-staging`, restart
  `avanti-crm-staging`, run the health gate against `:8081`. Verify at
  `https://staging-crm.avantifellows.org`, or through an SSH tunnel to the VM's `localhost:8081`,
  then `deploy.sh` to prod. This makes staging the **deploy target** (old Phase 4) with no second VM.

- **Deploy pause:** `deploy-staging.sh` pauses staging exactly as `deploy.sh` pauses prod
  (`scripts/deploy_pause.sh`, flag `/opt/avanti-crm-staging.deploying`, raised before `--refresh-db`
  and lifted after the `:8081` health gate). So staging is where the pause is checked before prod:
  open staging through the tunnel, run `./deploy-staging.sh` in another terminal, and the open tab
  shows *Updating the CRM*, then *The CRM is restarting*, then reloads by itself. To look at the
  cover without a deploy, raise the flag by hand on the VM (JSON `{"since": <now>, "until": <now+300>}`
  in that file); it lifts itself at `until`. See MODULES.md, "Deploy pause".

**Caveats (must respect):**
1. **Same VM = shared blast radius.** (Resized to e2-medium, 4 GB, on 2026-11-21; the rest of this caveat describes the e2-micro era.) e2-micro ≈ 1GB RAM already running prod uvicorn + bot +
   Litestream. A staging process + any local pipeline run can OOM and take *prod* down. Mitigate:
   staging runs lean (no bot/Litestream), pipeline staging job off-hours or memory-capped; watch
   memory. If it proves tight, this is the trigger to consider a small separate VM after all.
2. **Isolation is load-bearing.** Staging must write only to `crm.staging.sqlite` and never to
   prod GCS. Enforced by the `AVANTI_ENV=staging` GCS-read-only rule, `staging.guard_outbound()` and
   the H1 export guard.

### Who gets in (`staging.py`, 2026-12-22)
Staging holds a copy of the real donor data and has its own hostname, so it is gated like prod:
- **Google sign-in on every page and RPC**, checked against the active team and re-checked every
  minute. Staging's team table is as old as its last refresh, so the check also reads the **live**
  team table (`AVANTI_TEAM_DB_PATH`, read-only): someone switched off on the live CRM loses staging
  within a minute. If that table can't be read, nobody but the break-glass admins is let in. Roles come
  from staging's own copy, so a role change on the live CRM arrives with the next refresh.
- **The live CRM's public pages need sign-in here** (giving, donor portal, policies). Without a session,
  only `/login`, `/oauth/start`, `/oauth/callback`, `/healthz`, `/api/deploy-state` and the two
  signature-checked payment webhooks answer. The agent, budget and `/admin/*` routes are closed.
- **It fails closed.** Without `WEB_OAUTH_CLIENT_JSON`, `AVANTI_SESSION_SECRET` or
  `AVANTI_TEAM_DB_PATH` it does not boot. `AVANTI_ENV=staging` is never open mode.
- **Its own session:** the cookie is `crm_staging_session`, signed with a key derived for staging, and
  `AVANTI_WEB_BASE_URL` is staging's. Signing in or out of one never touches the other.
- **Without sign-in, from the VM only.** `AVANTI_LOOPBACK_BYPASS=1` in `vm/run_staging.sh` lets
  the maintainer's SSH tunnel and `curl localhost:8081` on the VM act as `AVANTI_DEV_USER` (else the
  first owner). It needs a loopback peer, **no** proxy header, and a localhost `Host`; a request
  through Cloudflare fails the last two. Delete that line to require sign-in there too.

### What staging can touch
The process holds prod's credentials, because it reads mail, Drive and the bucket. So
`staging.guard_outbound()` wraps every HTTP library the app uses and lets it **read** only: anything but
GET/HEAD/OPTIONS raises `Blocked`, which the page shows as *This is staging, so nothing is sent to or
changed in …*. The exceptions are Google token refresh, asking a model (Vertex, Anthropic) and a
BigQuery `SELECT`. The guard does not see Google's gRPC clients; the app uses one only to read secrets.

| Outside | On staging |
|---|---|
| Email (receipts, digests, Mailchimp) | never sent |
| Discord | refused, reads too; no bot, no bot token |
| Google Calendar invites, Contacts, Tasks | refused |
| Drive (receipt PDFs, folders, photos) | read-only |
| GCS bucket | read-only |
| Connecting a Google account (`/auth`), revoking one | off: it would change the live CRM's tokens |
| Stripe, Razorpay | sandbox keys only |
| Agent, budget and admin tokens | not loaded |

### On screen
Every page has an orange strip: *STAGING, not the live CRM*, when the data was copied, and a link to the
live CRM. The date is the time on `/data/crm.staging.sqlite.refreshed`, which `--refresh-db` touches.
Every response carries `X-Robots-Tag: noindex`.

### The hostname
`staging-crm.avantifellows.org` goes through the VM's Cloudflare tunnel to `localhost:8081`, as
`crm.avantifellows.org` goes to `:8080`. There is no Cloudflare Access app on either: the app's own
sign-in is the gate, so **the hostname may exist only while this sign-in is deployed**. To add it, in
this order:
1. Deploy to staging, then on the VM check that a proxied request is refused:
   `curl -s -o /dev/null -w '%{http_code}\n' -H 'cf-connecting-ip: 203.0.113.9' localhost:8081/api/budget/grants`
   prints `401`.
2. Google Cloud console → the CRM's OAuth client → add the redirect URI
   `https://staging-crm.avantifellows.org/oauth/callback`.
3. `/etc/cloudflared/config.yml`: add `hostname: staging-crm.avantifellows.org` →
   `service: http://localhost:8081` above the final `http_status:404` rule, then restart cloudflared
   (the live CRM drops for a few seconds).
4. DNS: a proxied CNAME `staging-crm` → `<tunnel id>.cfargotunnel.com`.

To take it down, remove 4, then 3.

---

## Phased build (later)
**Phase 1 — local derived layer (highest value, no new infra).**
Decouple the pipeline entrypoint; add `AVANTI_FAKE_LLM` + a recorded-LLM fake; run the pipeline
locally into local parquet. Outcome: todos/activity/summaries/dossiers run off-VM with no creds.

**Phase 2 — fakes for the rest of the read paths.**
Fixture Gmail/Calendar pull (record-replay) and a fake Drive service. Outcome: the entire
donor-KB / dossier / email branch (H10's untested surface) runs and gets tests locally.

**Phase 3 — same-machine staging instance + deploy-to-staging-first.**
Second uvicorn `:8081` + `avanti-crm-staging` unit + `/data/crm.staging.sqlite` + a
`deploy-staging.sh` that ships there and runs the health gate before prod. Reuses prod data
tokens read-only (login was bypassed until 2026-12-22). This is both the isolated env AND the
deploy target (collapses the old Phases 3+4) with no second VM. Closes H7.

Phases 1–2 are mostly code + fixtures (cheap, no cloud cost). Phase 3 is config + a second
systemd unit (no new infra). Most of the "wires-into-prod" pain dies after Phase 1.

## Decisions (resolved 2026-06-17)
1. **Staging location** — ✅ **same-machine** (second port + own SQLite on the prod VM), not a
   second VM. Reuse prod **data tokens** read-only; **login bypassed** via `AVANTI_DEV_USER`.
   Watch the e2-micro memory caveat; a separate VM is the fallback only if it proves too tight.
2. **LLM fakes** — ✅ **record-replay**, keyed by prompt hash, with a refresh script (faithful
   over hand-written fixtures).
3. **Staging data** — ✅ **anonymised subset** when the snapshot *leaves the VM* (dev laptops /
   anything shared). *Refinement:* the same-machine staging instance, reached only by the team
   behind the same access as prod, may use a full `VACUUM INTO` copy — it's no new PII exposure
   (same disk, same access). Anonymise on egress, not on-box. Confirmed 2026-12-22: real donor
   data on staging is fine behind the same sign-in as prod.
4. **Staging Drive/Discord** — ✅ **fakes are enough**; do not stand up real staging Drive or
   Discord instances. (Discord push already gated by `SKIP_DISCORD`/`PUSH_DISCORD`.)

## How this connects to the rest
- Kills the root cause behind **H10** (untested LLM/Drive/financial paths) and the
  "wires-into-prod" habit.
- Phase 4 closes **H7** (no staging deploy target) — `deploy.sh`'s health gate (tonight) then
  runs against staging before prod.
- Decoupling the pipeline is also **H9** (nightly job coupled to the web process).
- Independent of tonight's hardening — that ships first and stands alone.

## Testing the giving pages against the Stripe + Razorpay sandboxes

Staging never touches the live payment accounts: `vm/run_staging.sh` swaps in the
**sandbox** keys and webhook secrets from five optional secrets, and the giving pages
(`giving._key`, `giving_india._keys`) refuse a live key anywhere but prod. With a test key
set, staging's other Stripe/Razorpay tools (the import buttons) also run against the sandbox.

**One-time setup** (each dashboard switched to **Test mode**):

| Secret | Where it comes from |
|---|---|
| `avanti-stripe-test-key` | Stripe → Developers → API keys → secret key `sk_test_…` |
| `avanti-stripe-test-publishable-key` | the same page's publishable key `pk_test_…` (for the in-page form) |
| `avanti-stripe-test-webhook-secret` | the `whsec_…` that `stripe listen` prints (below) |
| `avanti-razorpay-test-key-id` / `-secret` | Razorpay → Account & Settings → API keys (Test) `rzp_test_…` |
| `avanti-razorpay-test-webhook-secret` | the secret you type when adding the test webhook (below) |

Create each with `gcloud secrets create <name> --data-file=-`, grant the VM service account
`secretAccessor` **per secret**, then `./deploy-staging.sh`. In Razorpay test mode, turn on
Payment Links and Subscriptions.

**Webhooks have to reach staging.** The two webhook paths answer without sign-in (they check the
signature), so with the hostname up, point each test-mode webhook at
`https://staging-crm.avantifellows.org/give/webhook` or `/give/india/webhook`. Without it:
- **Stripe:** on the VM, `stripe listen --forward-to localhost:8081/give/webhook
  --events charge.pending,charge.succeeded,charge.failed,charge.refunded,refund.failed,refund.updated,checkout.session.completed`. It prints the
  `whsec_…` to store above (stable for that login).
- **Razorpay** has no forwarder, so give it a public URL for the session:
  `cloudflared tunnel --url http://localhost:8081` prints a `https://….trycloudflare.com`
  address. Add a **test-mode** webhook at `<that address>/give/india/webhook` for
  `payment_link.paid`, `subscription.charged`, `refund.processed`, `refund.failed`. The address changes on
  every run; update the webhook each time.

**Run through it** (signed in to staging; its giving pages are not public):
1. `/give`: one-time with card `4242 4242 4242 4242`, then one with a test bank account
   (ACH); a monthly gift. Each should appear on Giving within seconds, attached to an
   Individual account, monthly notes reading `giving page: monthly · sub_…`.
2. `/give/india`: one-time with UPI `success@razorpay` (and `failure@razorpay` to see the
   failed path), then a monthly gift. Check the gift, its account, and the stored PAN
   (`listDonationPans`, admin).
3. Open the donor's `/donor/<token>` page: both monthly gifts listed under **Recurring
   gifts**; **Cancel** each and confirm the subscription shows cancelled in both dashboards.
4. Refund one gift in each dashboard; the row should become `Reimbursement`. Then refund a `/give`
   gift made with card `4000 0000 0000 5126`: Stripe fails that refund a few minutes later, and the
   row should go back to its old tag.

What the sandboxes can't show: a renewal (neither can jump ahead a month — renewals use the
same webhook as the first payment, so watch the first live one) and the embed on the main sites,
which loads from prod.
