# Avanti CRM

A donor-pipeline CRM for a nonprofit's fundraising team, built and run by
[Avanti Fellows](https://avantifellows.org). It assembles a picture of every donor relationship out of
the work the team is *already doing* — the emails they send, the Discord channels they chat in, the
donations that land in the bank — and hands it back in one place: a **web app** they can read and
edit, plus short **Discord digests**.

Nobody has to "update the CRM." A job runs every morning, reads the latest activity, lets AI turn it
into per-donor **timelines, to-do lists and plain-English summaries**, and posts what changed. The
team's job is to *correct and decide*, and the system remembers every correction.

**This repository is the code only. No data ships with it:** no donors, contacts, grants, money,
staff lists or screenshots of real records. Everything that is specific to the organisation running
it lives in that organisation's own database and bucket (see [Org config](#org-config)). It is
published under the [MIT license](LICENSE).

> **Run it in five minutes:** [Quick start](#quick-start) below.
>
> **Working on the code (or an AI session)?** Read [CLAUDE.md](CLAUDE.md) first, then
> [CONTRIBUTING.md](CONTRIBUTING.md). The one rule that matters most: **no personal data ever enters
> this repo**, not even in a test.
>
> **Docs:** [The daily flow, end to end](docs/DAILY_FLOW.md) · [The modules, explained](docs/MODULES.md) ·
> [Donor engagement score](docs/ENGAGEMENT.md) · [UI design language](docs/DESIGN.md) ·
> [Scripts index](docs/SCRIPTS.md) · [LLM prompts](docs/LLM_PROMPTS.md) ·
> [The ingest step](docs/scripts/ingest.md) · [Privacy](PRIVACY.md) · [Security](SECURITY.md)

## Quick start

Python 3.11+ and SQLite. No cloud account, API key or real data is needed: the fakes stand in for
the LLM and Google Drive, and the app starts from an empty database.

```bash
git clone https://github.com/avantifellows/avanti-crm.git && cd avanti-crm
./run_local.sh            # makes ./venv, installs requirements.txt, serves http://localhost:8080
```

`run_local.sh` runs the app in **local mode**: no login (it serves loopback only and acts as
`AVANTI_DEV_USER`, default `dev@example.org`, who is also the break-glass admin so the empty database
is editable), no Discord bot, no Litestream, no bucket, `AVANTI_FAKE_LLM=1` (LLM calls replay from
`tests/fixtures/llm_cache.json`) and `AVANTI_FAKE_DRIVE=1` (Drive returns a fixture tree). The
database is `data/local/crm.sqlite`, created on first boot; delete it to start over. Add an account,
a contact and a grant from the web app to see the shape of it.

The nightly pipeline runs offline the same way: `./run_local_pipeline.sh`.

Tests: `AVANTI_FAKE_LLM=1 AVANTI_FAKE_DRIVE=1 ./venv/bin/python -m pytest -q -n 4`
(install `requirements-dev.txt` first).

## Org config

The code knows nothing about any particular organisation. Values that name real people or
funders — admin and deployer emails, receipt CC lists, bank counterparties, donor Drive folders,
funder-type fixes, the bot's allowed Discord users — are **org config**: one JSON object kept in the
deployment's bucket at `gs://$AVANTI_GCS_BUCKET/config/org_config.json`, copied into the database's
`app_config` table (`org:<key>`) on boot, and read in code with `org_config.get(key, default)`. Every
key has a neutral default, so the app runs without any of it. `python3 org_config.py --reload`
overwrites the database copy from the bucket after an edit. Images that show real data (Learn-page
screenshots, photos on the public fundraiser page) are served from the same bucket under
`config/assets/` (`private_assets.py`); the repo carries placeholders or nothing.

## Maintainer

Maintained by Akshay Saxena at Avanti Fellows. Report security issues privately — see
[SECURITY.md](SECURITY.md).

---

## The one idea that explains everything: the web app is the source of truth

There is one rule that makes the whole system make sense:

> **The team owns the donor list. The robot owns the activity around it.**

Accounts, contacts, and grants are **created and edited by people, in the web app** — that's the master record (a database called `crm.sqlite`). The nightly job never overwrites it. What the job *does* is **read** that master record and wrap it in everything it can derive from raw activity: which emails belong to which donor, what got done this week, what's still open, a summary of where each relationship stands.

Anything the job *can't* figure out on its own (an email from an address it doesn't recognise, a brand-new Discord channel) it doesn't guess — it files a **triage task in the web app** for a human to resolve. The answer is saved permanently, so the same question never comes back.

*(Two things were retired and you'll see them mentioned as "gone" in the code: the old Google-Sheets / CSV way of building the donor list — the web app replaced it — and the old habit of asking those triage questions over Discord — the web app replaced that too.)*

---

## Table of contents

- [How it fits together (the four parts)](#how-it-fits-together-the-four-parts)
- [What happens every night](#what-happens-every-night)
- [How the team works it (one task list)](#how-the-team-works-it-one-task-list)
- [The things the system tracks (entity model)](#the-things-the-system-tracks-entity-model)
- [Where the data lives](#where-the-data-lives)
- [The code, at a glance](#the-code-at-a-glance)
- [Deployment](#deployment)
- [Local development](#local-development)
- [Testing](#testing)
- [Configuration & secrets](#configuration--secrets)
- [Cost](#cost)
- [License](#license)

---

## How it fits together (the four parts)

Think of it as four small programs that never talk to each other directly. Instead they pass work through a **shared folder in the cloud** (a Google Cloud Storage bucket). One writes files; the others read them. That's it — no live API between them, which keeps everything simple, cheap, and easy to debug (you can run any piece on a laptop and it behaves exactly as it does in the cloud).

```mermaid
flowchart TB
    subgraph SRC[Where the raw activity comes from]
        GM["Gmail<br/>~9 staff inboxes (read-only)"]
        DC["Discord<br/>~84 fundraising channels"]
        UP["Donations<br/>Chase / Stripe / Benevity / Razorpay"]
    end

    subgraph GCP[Running in Google Cloud]
        WEB[["Web app (always on)<br/>the team's screen + the master database"]]
        JOB[["Nightly job (~15 min, 6 AM IST)<br/>reads activity, runs the AI, writes results"]]
        BOT[["Discord bot (always on)<br/>/donor + /contact lookups"]]
        AUTH[["Sign-in helper<br/>each staffer grants inbox access"]]
        STATE[("Shared cloud folder<br/>(the hand-off point)")]
    end

    AN["Claude + Gemini<br/>(the AI)"]
    USR["Fundraising team<br/>(in their browser)"]

    USR <-->|"view, edit, upload donations"| WEB
    WEB -->|"master records + edits"| STATE
    GM --> JOB
    DC -->|"channel history"| JOB
    UP -->|"uploaded in the web app"| WEB
    JOB <-->|"read activity / write results"| STATE
    JOB --> AN
    JOB -->|"digests + DMs"| DC
    AUTH -->|"inbox token"| STATE
    STATE -->|"derived results"| WEB
```

| The part | What it is | What it does |
|------|------------|--------------|
| **Web app** | An always-on server (`server.py`) the team uses in their browser | The team's main screen *and* the master database. Donors, contacts, grants, donations, tasks, the activity feed all live here. **Edits here are the source of truth.** |
| **Nightly job** | A batch program (`pipeline.py`) that wakes once a day | Does all the heavy lifting — reads the master records + raw activity, runs the AI, writes the results back to the shared folder, posts the digests. Remembers nothing between runs. |
| **Discord bot** | An always-on listener (`bot.py`) | Answers read-only `/donor` and `/contact` lookups in Discord, and quietly captures fundraising-channel messages so the job can summarise them. |
| **Sign-in helper** | Built into the web app (`server.py` `/auth`) | Lets each staff member grant the system read-access to their own Gmail inbox, so no master key to all mailboxes is needed. (The old standalone `auth_server/` is retired → `archive/cloud-run/` (now in GCS, `local-state/repo-scrub-2026-12b/`); Zoho Mail was retired in Oct 2026.) |

---

## What happens every night

The nightly job runs about 40 small steps in order. Each step reads some files and writes some files; if one step fails, the rest still run. Here's the shape of it — **[the full, plain-English version with examples and AI prompts is in DAILY_FLOW.md](docs/DAILY_FLOW.md)**.

| Phase | In one sentence |
|-------|-----------------|
| **1 · Take in** | Pull the last little while of Gmail (only messages with 3+ people on them — private 1:1s are dropped for privacy) and the new Discord messages. |
| **2 · Load the donors** | **Read** accounts & contacts from the web app's master database (not rebuilt from spreadsheets anymore); have AI fill in any blank company domains so emails can be matched. |
| **3 · Connect activity** | Figure out which emails belong to which donor (by domain, name, or a human-set link), and notice new people worth adding. |
| **4 · Make sense of it** | The core AI step: read each donor's whole timeline and produce a **to-do list** and an **updates feed**, automatically ticking off a task when the timeline shows it was done. |
| **5 · Write the story** | AI writes each donor a short relationship summary; deeper web research on bigger orgs; file anything unclear as a triage task. |
| **6 · Deliver** | Refresh the web app, post the Discord digests, DM each fundraiser their own open items. |

Two AI models do the thinking: **Claude** reads history and produces structure (the to-dos and updates), **Gemini** writes the prose summaries and does web research. Everything they return is checked and can be overridden by a human — the web app always wins.

---

## How the team works it (one task list)

There's no separate "triage flow" to learn. Everything the team needs to act on shows up in **one unified task list in the web app** (`getTodos`), per owner. That list blends four kinds of item:

| Task kind | Where it comes from | What you do |
|-----------|---------------------|-------------|
| **To-dos** | the AI's per-donor to-do list (the L4 reconcile) | mark done / add your own — the job respects a human "done" and never re-opens it |
| **Reporting** | a grant's report deadline | surfaces 2 weeks ahead; mark done when filed |
| **Follow-ups** | tracked open questions | resolve when handled |
| **Tagging** | an email or `-fr` Discord channel the job couldn't place | pick **link to a donor** / **new donor** / **ignore** (with a suggested match) — `resolveTagging` |

The **tagging** tasks are how the system gets taught: that one decision is written to a permanent list (`channel_links.json` / `donor_links.json` / `ignore_list.json`) the nightly job honours forever after. Make the call once; it sticks. Separately, a **discoveries** panel lists brand-new accounts/contacts the job auto-added from activity, for the team to keep or dismiss.

```mermaid
flowchart LR
    R["AI to-dos (L4)"] --> T
    G["report deadlines"] --> T
    Q["open follow-ups"] --> T
    X["unplaced email / channel"] --> T["One task list<br/>in the web app (per owner)"]
    T -->|"tagging task: link / new / ignore"| KEEP[("permanent answer lists<br/>honoured every run")]
```

*(Tagging used to be done by replying to a Discord bot with numbered messages — that loop is retired; it's all tasks in the web app now.)*

---

## The things the system tracks (entity model)

- **Accounts** — a donor: a company, foundation, or individual. Created/edited in the web app. Each carries its owner (which fundraiser), its **priority** (H/M/L), its **location** (normalised to *City, State*), its grant totals, its email domain.
- **Grants** — one row per grant, tagged **AF India** (reported in ₹) or **AF USA** (reported in $). Money is **never added across the two** — they're separate entities in separate currencies. Grants are created and edited only in the web app. Each grant moves through one **funnel**: **Proposal → Approved → Signed**, with **Rejected** as the dead-end. A grant is "live" while it's anything but Rejected. The **Signed** stage carries a link to the signed **MoU**.
- **Cultivation stage** — a relationship being cultivated *before* there's a grant is **not a separate table** — it's a field on the account (`accounts.stage` ∈ Prospect / On hold / Nurture). The account's funnel **position** (Contact → Cultivation → Pipeline → Committed → Lapsed) is **derived** at read time from its stage + grants; adding a live grant moves it to Pipeline/Committed automatically, and a later rejected grant re-surfaces the stored stage for re-chasing. The **Opportunities** view lists everything in cultivation.
- **Contacts** — the people at those donors. One person can sit on **several accounts** (e.g. an advisor who introduces multiple donors). Contacts carry their own priority, location, last-contact date, and the **events** they've attended.
- **Individual donors become accounts automatically** — every individual gift with a real name gets its own account + contact (deduped, skipping staff and tiny test gifts). This is how a one-off ₹5,000 personal donor shows up as a proper record, with **FY26 + FY27 giving** visible.
- **Cost-centre budgets** — the programme budget (from budget.avantifellows.org) held in a `cost_centre_budgets` table and tied to grants by their cost-centre tag, so the team can toggle funders and see which centres are still **unfunded**.
- **Reporting timelines** — scheduled report obligations on a grant (or on an account, for individual gifts). The system surfaces each as a task **2 weeks before its deadline**.
- **Archived** — accounts/contacts/grants can be hidden ("archived") but are never deleted; the **Bin** view restores them.

---

## Where the data lives

Everything the team owns lives in the web app's database (`crm.sqlite`). Everything the job derives lives as `.parquet` files (think: efficient spreadsheets) in the shared cloud folder. A single helper module, **`datastore.py`**, is the one place that knows where each table lives — so moving to a bigger database later (BigQuery) is a change to that one file and nothing else.

```
crm.sqlite                the master record (accounts, contacts, grants, tasks) — web-owned
data/tables/*.parquet     everything the nightly job derives (activity, summaries, timelines…)
data/gmail_*.json        raw mail pulled in (kept 30 days, then deleted)
```

A handful of small permanent lists in the project root remember the team's triage decisions so they survive every run: `channel_links.json`, `donor_links.json`, `ignore_list.json`.

---

## The code, at a glance

The full file-by-file index is in **[docs/SCRIPTS.md](docs/SCRIPTS.md)**; every AI call is catalogued in **[docs/LLM_PROMPTS.md](docs/LLM_PROMPTS.md)**. The codebase is a handful of grouped modules rather than one file per step:

- **Take in** — `gmail_pull` · `ingest` (Discord). Donations are uploaded in the web app and imported by the per-platform scripts (`stripe_api_import`, `chase_*_import`, `benevity_csv_import`, `razorpay_api_import`, …).
- **Load & enrich the donors** — `webdb.export_canonical_to_parquet` (web app → the job's working files) · `build_model.run_enrich_accounts` (fill blank domains/legal names).
- **Connect activity** — `link_profiles` (match emails to donors, grow the contact list, build the per-donor briefs/dossiers) · `research_accounts` (web research).
- **Make sense of it** — `account_events` (build the unified timeline) · `reconcile` (the AI to-do/updates step).
- **Web app** — `server.py` + `webdb.py` + `webdata.py` + `apps_script/Preview.html`. Donors/contacts/grants/tasks; the **grant funnel** (Sent→Final→Approved→Signed, with Rejected/Closed ends) with bulk stage-moves + MoU link; the **cultivation stage** on the account (`getOpportunities`/`saveProspect` write `accounts.stage`; the funnel position is derived by `_account_stage`); **Cost-centre funding** (`getCostCentreFunding`, toggle funders → unfunded centres); inline-editable **priority/status** dropdowns (`setInlineField`); editable, pinned AI **summary** + editable/deletable **notes**; **Institutions** (umbrella entities that group accounts + contacts and roll up giving — e.g. a foundation + its employees' workplace gifts; see [docs/MODULES.md](docs/MODULES.md#institutions)), **Duplicates** detection + merge, the **Bin** (restore archived), and the donor rule (`ensure_individual_accounts`: every individual gift → its own account; de-anonymizes emailed gifts; un-absorbs workplace giving from employer accounts).
- **Deliver** — `notify` (digests, DMs, alerts) · `discord_in` (channel→donor matching) · `bot.py`.
- **Plumbing** — `pipeline.py` (the step runner) · `datastore.py` · `gcs_sync.py` · `llm_utils.py` · `constants.py`.

---

## Deployment

Avanti runs everything on **one small VM**: the web app (systemd unit `avanti-crm`, uvicorn on
`:8080` behind a reverse proxy), the Discord bot and the nightly pipeline (cron). The database is
`/data/crm.sqlite`, continuously replicated to the bucket by Litestream.

```bash
./deploy-staging.sh    # 1. deploy to the staging instance (:8081) and verify there first
./deploy.sh            # 2. then prod: backs up /data, restarts, health-gates /healthz
```

- **`./deploy.sh`** rsyncs the code, `vm/` and `data/sources/` to the VM, backs up `/data`, restarts
  the service and rolls the **code** back if `/healthz` fails (the DB is never rolled back). It
  installs from `requirements.lock`. Deploy only a clean checkout of merged `main`; never hand-edit
  files on the VM. The VM name, zone and login are set at the top of the deploy scripts; change them
  for your own host.
- **Staging** is a second uvicorn on `:8081` with its own database and `AVANTI_ENV=staging`: the same
  Google sign-in as prod at its own hostname, nothing outside written to, memory-capped. See [docs/STAGING-STRATEGY.md](docs/STAGING-STRATEGY.md).
- **Nightly:** a cron on the VM runs `pipeline.py`. It is stateless: pulls state from the bucket,
  runs, pushes back.
- **Secrets** live in the VM's secret store (`vm/vm_secrets.py`), never in the repo.

---

## Local development

See [Quick start](#quick-start). With real credentials (a maintainer's machine), the nightly job can
also run against local files:

```bash
./run_pipeline.sh                 # full nightly job against local files
python pipeline.py --list         # print the step plan without running
python pipeline.py --only 3,6     # run just a couple of steps
```

Leaving `AVANTI_GCS_BUCKET` unset runs everything on local files (no cloud sync). With creds,
reading Gmail needs either a `service_account.json` (Workspace-wide; see
[SETUP_GMAIL.md](SETUP_GMAIL.md)) or per-user tokens from the sign-in helper.

---

## Testing

```bash
source venv/bin/activate
python -m pytest tests/ -q
```

| Test | Covers |
|------|--------|
| `test_smoke.py` | Every pipeline module imports cleanly; required-env behaviour |
| `test_matching.py` | Email / channel → donor matching |
| `test_inbox_linking.py` | Triage question numbers are stable and never reused |
| `test_build_finance.py` · `test_llm_utils.py` · `test_page_rpcs.py` · `test_web_actions.py` | Finance tables, shared utils, web-app endpoints |

---

## Configuration & secrets

**Env vars:** `DISCORD_BOT_TOKEN`, `ANTHROPIC_API_KEY`, `AVANTI_GCS_BUCKET` (turns cloud sync on/off), `CRM_BOT_CHANNEL_ID`, and per-owner Discord IDs (e.g. `<INITIALS>_DISCORD_ID`).

**Credential files (never committed — they're git-ignored):** `service_account.json`, `credentials.json`, `client_secret_*.json`, `tokens/`, `.env`. Gmail access is per-user: each staff member grants read-only access to their own inbox via the sign-in helper; no admin-level impersonation. See [PRIVACY.md](PRIVACY.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Cost

Roughly **under $10/month** for a daily refresh across the whole portfolio:

| Component | Approx |
|-----------|--------|
| Compute Engine VM (`e2-medium`, 4 GB since 2026-11-21 — web + bot + cron + staging + MCP connectors) | ~$25–30/mo |
| Cloud storage (GCS + Litestream replication) | ~$0.10/mo |
| AI (Claude + Gemini) | ~$3–8/mo |

---

## Data credits

City locations are stored against the **GeoNames** gazetteer (`data/sources/geonames_*`), used
under the [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/)
licence — © [GeoNames](https://www.geonames.org/). The shipped files are a trimmed subset built
by `scripts/build_gazetteer.py`; see [gazetteer.py](gazetteer.py).

---

## License

[MIT](LICENSE) © 2026 Avanti Fellows. The GeoNames data above keeps its own CC BY 4.0 licence.
