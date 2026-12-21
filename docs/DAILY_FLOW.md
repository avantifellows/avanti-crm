# The daily flow, end to end — what happens every night, in plain English

This is the narrated version of the nightly pipeline: what comes *in*, how donor records get *created* and *enriched*, where the AI is used (and the exact words we send it), and what comes *out*. It is written to be readable without knowing the code. If you only read one doc to understand the system, read this one.

- For the **module map** (every script, one line each) see [SCRIPTS.md](SCRIPTS.md).
- For just the **prompts** as a reference table see [LLM_PROMPTS.md](LLM_PROMPTS.md).
- For the **ingest phase** in code-level depth see [scripts/ingest.md](scripts/ingest.md).

> **What "the AI" means here.** Two models do the thinking. **Claude** (Anthropic) does the structured reasoning — reading a donor's history and deciding what's a task vs. an update, parsing a teammate's reply into an action. **Gemini** (Google, with web search) does the research and narrative writing — looking a company up online, writing the plain-English relationship summary. Everything the model returns is **JSON or markdown that we parse defensively**: if it returns junk, we fall back to a safe default rather than crash. No model output is ever trusted blindly — human edits in the web app always win.

---

## A worked example we'll follow all the way through

To make this concrete, we'll track one imaginary donor — **Acme Foundation** — through the whole night. Wherever the AI is involved you'll see the *exact prompt* we send and a *sample of what comes back*. (Sample outputs are illustrative — formatted exactly as the real ones, with invented content.)

Setting the scene, here's the raw material that exists when the pipeline starts at 06:00 IST:

- An **email** yesterday: `jane@example.org` wrote to two Avanti staff, subject *"Re: Acme FY26 education grant — revised budget"*.
- A **Discord channel** `#fr-acme-foundation` where the FR team has been chatting: *"sent the revised budget to Jane today, waiting on their board sign-off"*, *"board meets the 14th"*.
- Acme is **already an account** in the CRM (someone added it months ago), owned by FR POC "SK".

---

## Stage 0 — Wake up and pull state

The pipeline runs as a nightly batch job (06:00 IST). It is **stateless**: it owns no live database. The first thing it does is pull the entire current state — every data table, every durable correction the team has made — from a cloud bucket (GCS) onto local disk. At the very end it pushes everything back. In between, every step reads and writes plain files. This is why any single step can be run on a laptop and behaves identically.

> **Run it locally, fully offline.** `./run_local_pipeline.sh` runs the whole thing against a snapshot with **no creds**: the LLM steps replay from a recorded cache (`AVANTI_FAKE_LLM`), Drive is a fixture (`AVANTI_FAKE_DRIVE`), and Gmail/Calendar/Discord/GCS are skipped. The derived layer (timeline, tasks, summaries) is written straight into the snapshot the local app reads — so the whole derived story works off-VM. Capture/refresh the LLM cache once with `AVANTI_FAKE_LLM=record` (with creds). See [STAGING-STRATEGY.md](STAGING-STRATEGY.md).

---

## Stage 1 — Ingestion: pull in yesterday's raw activity

This is the only stage that reaches out to the outside world. Three independent sources, each pulled **incrementally** (only what's new since last night). Full detail in [scripts/ingest.md](scripts/ingest.md); the essentials:

| Source | What we pull | The privacy rule |
|---|---|---|
| **Gmail** (~9 staff inboxes) | Subject lines, senders, recipients, snippet, date — **never message bodies** | A message is kept only if **3+ distinct people** are on it (From/To/Cc). A private 1:1 between two people is dropped entirely, with two exceptions that are the organisation talking rather than a person: a 1:1 with an **external organisation's** address (a donor or partner replying), and anything from or to a **shared team mailbox** (`ceos@avantifellows.org`, e.g. event thank-you notes). |
| **Discord** (~84 fundraising channels) | The actual messages in each `#fr-…` / donor channel, with @mentions resolved to names | Bot/empty messages skipped |

**No AI runs in this stage.** Discord ingestion just stores the raw messages (a per-channel file) plus light metadata (channel name, message count, last-seen time). The thinking happens later.

*In our example:* Jane's email and the `#fr-acme-foundation` messages now sit in local files, waiting to be connected to the Acme account.

---

## Stage 2 — Source & matching: load the donor records, connect activity to them

### 2a. Pull accounts & contacts *from the CRM* (the source of truth)

**The web CRM (a SQLite database) is the source of truth for accounts, contacts, and grants** — the team creates and edits them in the web app. The pipeline does **not** build them; it *reads* them. Step 3 (`webdb.export_canonical_to_parquet`) projects the canonical CRM tables into the pipeline's working files (`accounts.parquet` / `contacts.parquet`), re-deriving each account's grant rollups (committed status, FY amounts, cost centres) from the CRM's grants. The old CSV-rebuild — and the static `donor_budget.csv` / `master_contacts.csv` / `af_usa_budget.csv` — are **retired**.

Why this matters: a donor someone adds in the web app today is visible to tonight's pipeline (matching, timeline, summaries). Acme already exists in the CRM, so it flows straight through.

**Anything the pipeline *discovers* flows back to the CRM through people, not direct writes.** The pipeline runs as a separate nightly job and never writes the canonical database directly (only the web app does). So a new email-sender contact (2d) or an individual-gift account (2e) is surfaced as a **discovery** — a triage item the team accepts in the web app, which then makes it canonical. This keeps one writer and an auditable trail.

### 2b. The first AI touchpoint — fill in a company's legal name & email domain

To connect an email to the right donor, we need to know each donor's **email domain** (e.g. Acme → `acmefoundation.org`). The team can fill this in the CRM, but many accounts leave it blank. So after sourcing accounts from the CRM, we first try to infer a domain from the account's linked contacts; for whatever's still **blank**, we hand Claude those accounts and ask it to fill them — **conservatively** (return nothing rather than guess). It only ever fills blanks — a domain or legal name set in the CRM is never overwritten.

**Model:** `claude-sonnet-4-6` · **Source:** [`build_model.py`](../build_model.py)

**Prompt (verbatim):**
```
For each entry below, fill in:
- legal_name: the full legal/official name of the entity (e.g. "Sample Capital Management LLC", "Sample Consulting Group", "Sample General Insurance Company Limited"). For Individual type, just the person's likely full name. If you cannot determine confidently, return null.
- domain: the official email domain for that entity (e.g. "apollo.com", "bcg.com", "tataaig.com"). For Individual type, return null. If unsure, return null.

Be conservative. Better to return null than guess wrong. Context: these are donors or fundraising prospects for Avanti Fellows, an Indian education non-profit. Many of these are Indian/India-based entities or Indian subsidiaries of multinationals.

Output ONLY a JSON array of objects with keys: account_id, legal_name, domain. No preamble, no code fences.
```

**Sample output (illustrative):**
```json
[
  {"account_id": "ACC-00231", "legal_name": "Acme Foundation", "domain": "acmefoundation.org"},
  {"account_id": "ACC-00232", "legal_name": "Sample Insurance General Insurance Company Limited", "domain": "tataaig.com"},
  {"account_id": "ACC-00233", "legal_name": null, "domain": null}
]
```
The last row shows the conservative behavior — the model wasn't sure, so it returned nulls instead of inventing a domain. Acme now has `domain = acmefoundation.org` on its account record.

### 2c. Match every email to the right donor — *no AI, four rules in order*

Now we connect each pulled email to accounts. This is **deliberately rule-based, not AI** — it's auditable and fast, and every match records *why* it matched (`match_reasons`). For each email we look at the sender + all recipients and apply, in order of trust:

1. **Human-set link** (`donor_links.json`) — someone explicitly told us "this address belongs to Acme". Highest trust.
2. **Known contact email** — the address is already a contact on an account.
3. **Email domain** — the address's domain (`acmefoundation.org`) maps to an account's domain. (Generic domains like gmail.com are excluded.)
4. **Donor name in the *subject line*** — the subject contains the donor's distinctive name. (We check the subject only, never the body — a body that lists ten past sponsors was wrongly attaching unrelated mail to all ten.) The name is cut to its first three words after dropping any parenthetical and company suffixes, and a name that ends up as an everyday word is blocked (`link_profiles.NAME_BLOCKLIST`, plus org config `name_blocklist`). That includes the bookkeeping buckets, the catch-all account for unrestricted gifts and the anonymous-gift buckets: their names reduce to "Unrestricted" and "Anonymous", and a prize mailing about "unrestricted prize funding" was being filed on the catch-all account.

An email can match more than one account (e.g. an intro thread). The result is written to the `emails` table with the matched account IDs and the reasons.

*In our example:* Jane's address `jane@example.org` matches Acme by **rule 3 (domain)**, and the subject *"Acme FY26 education grant"* also matches by **rule 4 (name)**. `match_reasons` = `domain:acmefoundation.org; name:Acme`.

### 2d. Grow the contact list from email senders — *no AI*

Anyone who appeared in a kept email in the last 90 days and **isn't already a contact** is picked up automatically. We skip obvious noise (`no-reply@`, `notifications@`, `billing@`, etc.). Because the CRM is the source of truth, the pipeline doesn't write these straight into it — instead each new person is added to the run's working contacts and **surfaced as a discovery** for the team to accept in the web app (which then makes it canonical). A separate step tags them to an account by email domain so the brief/matching for *this* run already benefit.

**Where the name comes from.** The person's name is read off the message header — `From` for a
sender, and the `To`/`Cc` display name for anyone else on the thread. Only when the header carried no
name at all do we fall back to reading it out of the email address, and that fallback is deliberately
timid (`contact_hygiene.name_from_email`): it drops bare initials and trailing digits, and returns
**nothing** rather than invent a name, because a blank leaves the row for a human to fix. Until
2026-08 the pull threw the `To`/`Cc` display names away and the fallback kept initials, which is how
~20 contacts ended up named 'H Hegde' (H is the initial *of* a first name, not a first name) and
'92 Harmanpreet'.

*In our example:* Jane wasn't a contact yet → she appears as a discovery ("Jane Doe, acmefoundation.org"), tagged to Acme by domain. Once SK accepts her in the web app, she's a permanent contact.

### 2e. Individual donors become their own accounts — *no AI*

Separately (in the nightly reconcile of donations), **every individual gift with a named donor** gets its own "Individual" account + contact — deduped by email then name, excluding internal staff and sub-₹100 test gifts. (Acme is an organisation, so this doesn't apply to it; this is how a one-off ₹5,000 personal donor shows up as a record.)

---

## Stage 3 — Build the unified timeline (L3) — *no AI*

Everything that happened to a donor lives in different places (Discord messages, emails, notes). This step merges them into **one chronological, account-keyed timeline** called `account_events`. One row per message, sorted by time.

- **Discord** messages are attached to an account by the channel→account mapping — an explicit
  human tag if one exists, otherwise a fuzzy match **on the channel name** (the `…-fr-…`
  convention). A channel that resolves to nothing — a team or shared channel like
  `#fundraising-core`, which discusses many donors — has its messages **dropped, and the
  dropped channels are named in the run log**. We deliberately do *not* guess the account
  from message text: until 2026-09-22 the matcher also returned the first account whose name
  appeared anywhere in a channel's messages, which filed 18% of the whole Discord timeline
  onto one donor (Sample Finance) and fed reconcile tasks built from other donors' conversations.
  The email side learned this earlier and matches names in subject lines only (Stage 2c rule 4).
- **Emails** are attached using the matches from Stage 2c.
- **Notes** (source `web`): what the team types on an account or contact page, including the
  call write-ups and WhatsApp logs Claude records there. A contact's note goes on the contact's
  account, prefixed `[note on <name>]`. Notes written by a job rather than a person (the
  `email-scan` "Last email …" stubs) are left out, as are notes older than 180 days, and each
  note is cut at 2,000 characters. Until 18 Dec 2026 notes never reached this timeline: a call's
  next steps showed as open in the AI summary (which reads notes) and no task was ever made.
- **WhatsApp** (source `whatsapp`): chats with CRM contacts, pushed from a team member's Mac.
  WhatsApp has no API, so the Mac reads its own WhatsApp desktop database read-only
  (`scripts/whatsapp_push.sh` → `scripts/whatsapp_export.py`) and keeps only the 1:1 chats and
  small groups (≤10 members) that match a CRM contact on an account: the chat's saved name is
  the contact's full name, or a group's title names them (`Asha <> Avanti`). Who counts comes
  from `targets.json`, which this step writes beside the database each night
  (`/data/whatsapp_exports/`); the Mac copies it down and copies `messages-<owner>.jsonl` back.
  A contact id in org config `whatsapp_exclude` is never a target and is dropped here too.
  Nothing from WhatsApp goes in git.

*In our example*, Acme's timeline now reads (oldest first), each line tagged with its source:
```
[2026-05-28 · discord · Priya] sent the revised budget to Jane today, waiting on their board sign-off
[2026-05-29 · discord · Priya] board meets the 14th
[2026-06-01 · email · Jane Doe] Re: Acme FY26 education grant — revised budget — Thanks, will take this to our board…
```
This merged timeline is the raw material the next stage reasons over.

---

## Stage 4 — The core AI step: reconcile tasks & updates (L4)

This is the heart of the system. For each donor with recent activity, Claude reads the **whole timeline above** plus the **list of tasks we already knew were open** (its own, and since Dec 2026 the open tasks the team made by hand on that account, so a note's next step that someone already turned into a task is not raised twice), and returns two things in a single pass:

A donor whose timeline has no new event since its last reconcile is **carried forward** rather
than asked again (`reconcile_state.parquet`: the newest event seen + when); a quiet donor is
still re-read once a week (`REFRESH_DAYS`). Before Nov 2026 every active donor was re-asked
nightly — 15 minutes of calls producing the same answer.

- **Updates** — material developments worth recording (a proposal sent, an amount committed, a meeting held, a blocker).
- **Tasks** — the current to-do list for that donor, each marked `open` or `done`.

The clever part is the **auto-close**: if an update completes a known task, the model marks that task `done` *and records the exact update that closed it* (`closed_by_update`) — an auditable trail. Three safety rules protect the team's work:

1. **A task a human already marked done is never reopened.** The model only fills gaps and adds new asks.
2. **Tasks the model forgets to mention are kept, not dropped** — open work never silently vanishes.
3. **A close needs a proof that says it was done.** The code checks the model's `closed_by` quote: a request, a promise ("will"), a question, work in progress, "not received yet", "still open", "pending", the model hedging ("doesn't confirm"), or an invitation offered as attendance keeps the task open (`_not_completion` in `reconcile.py`). Each hold is logged as `HELD auto-close`, and every run prints `completion guard: HELD N`. Added 18 Dec 2026, after a backfill in which about half of the closes of open tasks rested on such a quote.

**Model:** **Gemini** `gemini-2.5-flash` via the GCE metadata service account
(`llm_utils.llm_complete`), retried on a transient provider error and finally retried on
the sibling model `gemini-2.5-flash-lite` · **Source:** [`reconcile.py`](../reconcile.py)

> **Why it is not Claude-only any more.** This step was gated on `ANTHROPIC_API_KEY`, and
> prod does not have one (it is OPTIONAL in `vm/vm_secrets.py`; the VM has a Vertex-enabled
> metadata SA instead). So from **2026-07-14 to 2026-09-22** the nightly log read
> `[7f] Reconcile donor tasks from timeline (L4) — SKIPPED (no ANTHROPIC_API_KEY)` while
> `account_events` kept arriving and `account_updates` stayed frozen at 4,476 rows — 70 days
> with no donor tasks or updates generated, and nothing alerted because an optional step's
> failure leaves the run's exit code at 0.
>
> The Claude fallback that used to sit behind Gemini was removed on 2026-09-22. It had
> been justified as "the web app has an Anthropic key but no Vertex creds", which stopped
> being true once the host got Gemini via the metadata SA — and prod holds no Anthropic
> key at all. The dead branch made a Gemini 503 report itself as
> `No LLM configured (set ANTHROPIC_API_KEY...)`, pointing an operator at the wrong thing.

**System prompt (verbatim):**
```
You reconcile a donor's status from a chronological activity log (Discord, email, and web notes) for Avanti Fellows, an Indian education non-profit. The log is for ONE donor or prospect.

You are given: (1) the current list of known OPEN tasks for this donor, and (2) the recent activity log, oldest first.

Produce TWO lists.

UPDATES — material developments worth recording: a meeting held, a proposal/MoU/budget sent or signed, an amount committed/received/discussed, a decision made, a blocker raised, a status change. Skip pleasantries, scheduling noise, FYIs, and file uploads with no context.

TASKS — the current action items (what Avanti must do next for this donor):
- Mark a task "done" ONLY when the log shows it was completed (a reply sent, money received, document shared, an explicit resolved/closed/done). When you mark a task done, set "closed_by" to the short update/quote that proves completion.
- These are NOT completion, so the task stays "open": a request or ask ("X requested the report", "asked for access"), a promise or plan ("will send", "going to share", "agreed to send"), a question ("is it done?"), work in progress ("working on the note", "drafting"), partial progress ("two points are still open"), anything not yet received, still pending or awaited, and an invitation sent when the task is to attend or join. A "closed_by" quote must itself say the thing was done; if you have to infer or guess that it was, it was not.
- When unsure, keep the task "open". A wrongly closed task hides real work; a task left open costs one click to close.
- Keep a task "open" if it is still pending.
- Add any new action item the log reveals that is not already listed.
- Do NOT invent tasks from pleasantries, scheduling noise, or FYIs.

For EVERY item, name the donor-side CONTACT (the external person it concerns) when identifiable from the log; otherwise use "".

Output ONLY a JSON object, no preamble, no code fences:
{
  "updates": [{"text": "<=16 words", "contact": "<name or empty>", "ts": "<YYYY-MM-DD>", "evidence": "<short quote/date, <=12 words>"}],
  "tasks": [{"text": "<short imperative action, <=14 words>", "contact": "<name or empty>", "status": "open|done", "deadline": "<YYYY-MM-DD or empty>", "evidence": "<short quote/date, <=12 words>", "closed_by": "<the update/quote that closed it, empty if open>"}]
}
```

**What we actually send (the user message), for Acme:**
```
Donor: Acme Foundation

Current known OPEN tasks:
[{"text": "Send revised FY26 budget to Acme", "status": "open"}]

Activity log (oldest first):
[2026-05-28 · discord · Priya] sent the revised budget to Jane today, waiting on their board sign-off
[2026-05-29 · discord · Priya] board meets the 14th
[2026-06-01 · email · Jane Doe] Re: Acme FY26 education grant — revised budget — Thanks, will take this to our board…
```

**Sample output (illustrative):**
```json
{
  "updates": [
    {"text": "Revised FY26 budget sent to Acme; awaiting board sign-off", "contact": "Jane Doe", "ts": "2026-05-28", "evidence": "sent the revised budget to Jane"},
    {"text": "Acme board meets June 14 to decide", "contact": "Jane Doe", "ts": "2026-05-29", "evidence": "board meets the 14th"}
  ],
  "tasks": [
    {"text": "Send revised FY26 budget to Acme", "contact": "Jane Doe", "status": "done", "deadline": "", "evidence": "sent the revised budget", "closed_by": "Revised FY26 budget sent to Acme"},
    {"text": "Follow up after Acme board meeting", "contact": "Jane Doe", "status": "open", "deadline": "2026-06-14", "evidence": "board meets the 14th", "closed_by": ""}
  ]
}
```
Read what happened: the "send budget" task we already had is now **auto-closed** (the model saw "sent the revised budget" and recorded it as the proof), and a **new open task** — follow up after the June 14 board meeting — was created with the right deadline. Both updates and both tasks are tagged to contact Jane Doe and inherit Acme's owner "SK". These land in `account_tasks` and `account_updates`, which power the Needs list and the activity feed in the web app and the nightly digest.

Every row this step writes has `source = discord-reconcile`, whichever channel the task came
from (a note, an email, WhatsApp or Discord). The column says the nightly step made it, not
where the conversation happened; the `evidence` quote is the only trace of the channel.

### Stage 4a — Catching up after a new source is added (a one-off backfill)

A nightly run only reads accounts with an event in the last `RECONCILE_DAYS` (14), and skips
any account whose timeline has not moved since its last read (`REFRESH_DAYS`). So when a new
source joins the timeline (notes and WhatsApp did on 18 Dec 2026), whatever it says about an
account that has since gone quiet is never read. Catching up takes one wider run by hand.
This is how it was done on 18 Dec 2026; follow the same order.

1. **Build the timeline into a scratch file, not the live one.** Call the pieces of
   `account_events.run_build()` and write the result under `/tmp`, then point
   `datastore.path("account_events")` at it for the run. The live parquet stays as the
   nightly run left it.
2. **Widen the window, and turn the skip off.** `AVANTI_RECONCILE_DAYS=90` and
   `reconcile.REFRESH_DAYS = 0`. Going past 90 days buys nothing: each account's history is
   cut at `TIMELINE_DAYS` (90), so an account with no event in 90 days has nothing to read.
3. **Dry run, recording every answer.** `AVANTI_FAKE_LLM=record` with `AVANTI_LLM_CACHE` set
   to a file under `/tmp`, and `reconcile.run(dry_run=True)`. Expect about 4 accounts a minute.
4. **Read more than the dry-run report.** `_report_dry_run` lists the tasks a run would
   *make*. A run also changes tasks that were **already open**: it closes some (the model's
   auto-close) and the per-account cap sheds old undated ones. On 18 Dec 2026 the report
   showed 59 new tasks and nothing of the 24 closes and 6 sheds the same run made, about half
   of those closes on weak proof (which led to the completion guard above). Before asking for
   a go, compare the run's output with the current `account_tasks` for previously open rows
   too, not only new `task_id`s.
5. **Real run by replay.** Same scratch timeline, `AVANTI_FAKE_LLM=replay` and the same
   cache, so the run writes exactly what was approved. If an account's inputs changed in
   between, its cache lookup misses and it gets no new tasks (the stub is empty); nothing is
   invented. Back up `account_tasks`, `account_updates` and `reconcile_state` first. If only
   part of the output was approved (for example the new tasks but not the closes), build the
   file to publish from the backup plus the approved rows.
6. **Publish straight away, or not at all.** A web edit to a task pulls `account_tasks` from
   GCS, changes it and pushes it back (`webdb._account_tasks_writeback`), so a local file
   left unpushed is overwritten by the next edit anyone makes. Push the three files to GCS,
   check each upload's MD5, and call `/admin/refresh`, as pipeline steps 9 and 9b do. Then
   check the rows on prod (`account_tasks` by `created_at`), not the file you wrote.
7. Delete the scratch timeline and the answer cache afterwards: they hold donors' messages.

---

### Stage 4b — The AI summaries (`summaries.py`, nightly chain step `summaries`)

One AI summary per account, contact and active grant, written after the pipeline in the nightly
chain (up to 150 a night; records whose messages or notes changed first). The account summary
carries where things stand, the open items, next moves and the relationship **concern**, which is
what Giving shows as **Donor:** and Tasks lists under **Concern**. See
[MODULES.md → AI summaries](MODULES.md) and the Learn page `docs/help/ai-summaries.md`.

*Retired in Dec 2026, replaced by the summaries:* step 7g (`concerns.py`, the per-donor concern
read), step 7h (`briefs.py`, the "Where things stand" status brief), the account half of step 8b
(the `summary` / `action_items` overlay), the daily dossier refresh and the `donor_enrich` task.

### 5b. External research on the organisation (Gemini + web search)

For a deeper dive, Gemini searches the web for the org's giving posture (CSR focus, recent grants, their foundation arm, key people) and combines it with our own internal comms/donation history into a fuller briefing.

**Model:** Gemini + Google Search grounding · **Source:** [`research_accounts.py`](../research_accounts.py)

**Prompt (verbatim, `{…}` are filled at runtime):**
```
You are briefing a fundraiser at an education nonprofit (Avanti Fellows) on one donor/prospect. Combine EXTERNAL web research with the INTERNAL context provided below.
Organization: {name}
{legal}{domain}
Use web search for recent, factual CSR / philanthropy / giving information. Then write an internal-facing briefing grounded in BOTH the web findings and the internal context.

== Internal context (our own comms + donations; may be empty) ==
{internal}

Return ONLY JSON, no prose:
{
 "csr_focus": ["funding/giving theme they support", ...],
 "recent_giving": ["YYYY-MM — grant / pledge / CSR announcement", ...],
 "csr_mandate": "e.g. India 2% CSR pool size, foundation endowment — or empty string",
 "foundation_arm": "name of their philanthropic/CSR arm, or empty string",
 "key_people": ["CSR / foundation lead — title", ...],
 "confidence": "high | medium | low",
 "summary": "4-6 sentences: who they are, giving posture, our relationship/history (from internal context), how it maps to Avanti. Bold key facts with **…**. Fact-grounded — do not invent.",
 "next_steps": ["concrete follow-up action implied by the internal context", ...]
}
If little is found, use empty arrays/strings and confidence "low". Do not invent facts.
```

**Sample output (illustrative):**
```json
{
  "csr_focus": ["K-12 education access", "STEM scholarships for girls"],
  "recent_giving": ["2025-11 — ₹2 Cr pledged to rural school infrastructure"],
  "csr_mandate": "India 2% CSR; estimated annual pool ~₹15 Cr",
  "foundation_arm": "Acme Foundation (the philanthropic arm of Acme Industries)",
  "key_people": ["Jane Doe — Head of CSR"],
  "confidence": "medium",
  "summary": "**Acme Foundation** is the CSR arm of Acme Industries, focused on **K-12 education access** and STEM scholarships. They committed **₹2 Cr to rural school infrastructure in late 2025**. Internally, we have a live FY26 education-grant proposal with their board (meets **June 14**). Their education focus maps directly to Avanti's work, making this a high-fit renewal.",
  "next_steps": ["Send Jane the impact deck from last year's pilot ahead of the board meeting"]
}
```

> **A note on the LinkedIn/title enricher** ([`enrich_contacts.py`](../enrich_contacts.py)): a separate tool fills a contact's job title + LinkedIn URL via a Gemini web lookup. It is **manual, not part of the nightly run** (one search per contact), so it isn't in this flow.

### 5c. Two small Gemini helpers

- **Free-form instructions** — when a teammate types a plain-English instruction in the web app ("dismiss the Acme reminder", "add note to Acme: board deferred"), Gemini turns it into a structured action (note / dismiss / reminder). Prompt: see `_INSTR_SYSTEM` in [`webdata.py`](../webdata.py).
- ~~**Todo phrasing**~~ — retired Sept 2026 with step 8c (`webdata.run_todos`) and the `todos` table: Gemini wrote a ≤10-word "what they want us to do" line on each unanswered-email todo, for rows no view rendered. Tasks come from `server.getTodos` only.

---

## Stage 6 — Delivery: push it back to where the team works

- **Web CRM** re-imports all the derived tables — the Accounts list, each donor's Needs/tasks, the activity feed, the summaries, reporting timelines.
- **No automated Discord messages.** The nightly team "Today's priorities" post, the per-POC priority DMs, and the pipeline-failure DM were all **removed** (July 2026, FIX-PLAN PR-D1) — the CRM makes no scheduled Discord writes. The team browses everything in the web app; the message composers (`priorities.py`, `owner_summary.py`) are kept for a future *on-demand* custom-message feature that posts to a specific thread only when a human triggers it (`server._post_discord_channel`). The pipeline's own failure signal moves to a non-Discord channel (PR-4A).
- **The Monday overdue email** (`overdue_digest.py`, chain step `overdue_digest`, Monday runs only): each person with an open task or report past its due date gets one email from the CRM listing it, with a link to the Tasks page's Overdue tab in Grid mode. It is an email, not Discord, so PR-D1's no-scheduled-Discord rule holds. See [MODULES.md](MODULES.md) → Tasks.
- **Open questions** — anything the pipeline couldn't resolve (an email it couldn't match, a brand-new channel it doesn't recognise) is filed as a **task in the web app** for the team to triage. This is rule-based detection, not AI.

*In our example*, Acme's new open task ("follow up after the June 14 board meeting") shows up for owner "SK" at the top of their Needs list in the CRM — not as a push.

### 6b. Cash-flow figures → read-only cashflows *(no AI)*

The monthly cash-flow figures are ingested as the read-only **cashflows** table (`build_model.run_build_finance`, live sheet with a CSV fallback).

Grants and grant reporting are **not** sheet-synced — they're DB-managed (created and edited in the web app; the grant page is the source of truth, reporting deadlines added there). The old `syncGrantsFromSheet` / `syncGrantReporting` cash-flow-sheet sync was **removed 2026-07**.

---

## Stage 7 — Triage in the web app (closing the loop)

When the pipeline can't resolve something on its own — an email from an address it can't place, a brand-new `-fr` Discord channel it doesn't recognise — it doesn't guess. It surfaces the item in the team's **one unified task list in the web CRM** (`getTodos`), alongside their AI to-dos, report deadlines, and follow-ups — tagged to a likely owner and shown with a suggested donor match. These "tagging" tasks are resolved in place: *link it to an existing donor*, *create a new donor*, or *ignore it*. (Earlier this was a numbered-reply loop in `#fundraising-crm-bot`; that has been **retired** — the bot no longer processes replies, and its only AI step, a Claude reply-parser, is gone.)

When the team resolves a tagging task in the web app (`server.resolveTagging`), the choice is written to a **durable store** (`channel_links.json` / `donor_links.json` / `ignore_list.json`) so the correction **survives every future rebuild** — make it once, it stays applied. This is how a non-technical team teaches the system permanently without touching code; it now happens entirely in the web app rather than over Discord.

---

## The whole night on one page

```
0  Pull state from cloud
1  INGEST      Gmail · Discord               (incremental; privacy-filtered; no AI)
2  SOURCE      read accounts/contacts FROM the CRM (export, no AI) — CRM is source of truth
   2b  AI ▸ Claude fills BLANK legal_name + domain on CRM accounts
   2c  match emails → accounts (4 rules, no AI)
   2d  grow contacts from email senders → surfaced as discoveries (no AI)
   2e  individual gifts → Individual accounts (no AI)
3  TIMELINE    merge Discord + email into one per-donor log (L3, no AI)
4  RECONCILE   AI ▸ Claude → tasks + updates, with auto-close (L4)   ← the core step
5  ENRICH      AI ▸ Gemini relationship summary + actions
               AI ▸ Gemini + web research briefing
6  DELIVER     web re-import · file web triage tasks   (no automated Discord — PR-D1)
               Mondays: overdue email to each owner (overdue_digest)
7  TRIAGE      team resolves unmatched items in the web app → durable corrections (no AI)
9  Push state back to cloud
```

**Where the AI is, and where it deliberately isn't:** AI reads history and writes structure/prose (Stages 2b, 4, 5). The plumbing that *creates and connects records* — sourcing accounts from the CRM, matching emails, growing contacts, making individual accounts, detecting and resolving triage items — is **rule-based on purpose**: it's auditable, cheap, and predictable. And every AI output is overridable by a human edit in the web app, which always wins (the CRM is the source of truth).

---

## When a deploy lands during the day (or the night)

A deploy restarts the web app, which is down for 20 seconds to 3 minutes while it starts. Since
December 2026 the CRM **pauses** for the whole deploy instead of showing errors: `deploy.sh` raises a
flag on the VM before it copies code and clears it after the health gate, the server refuses web and
connector **saves** while the flag is up (reads keep working), and every open tab shows *Updating the
CRM*, then reloads by itself onto the new version (`deploy_pause.py`; Learn page *When the CRM is
updating*). The pause covers what people do in the browser and through the connector. It does **not**
stop the cron jobs: they write the database directly, not through the RPC, and keep running through a
deploy as before.

---

*Prompts are quoted from source; if they drift, the linked file is the source of truth. See [SCRIPTS.md](SCRIPTS.md) for the module map, [LLM_PROMPTS.md](LLM_PROMPTS.md) for the prompt reference, and [../README.md](../README.md) for architecture & deployment.*
