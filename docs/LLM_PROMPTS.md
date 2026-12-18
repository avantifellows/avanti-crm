# LLM prompts

> For the prompts in *narrative* context — a plain-English, lay-reader walkthrough of the whole nightly flow with a worked example and sample outputs — see **[DAILY_FLOW.md](DAILY_FLOW.md)**. This file is the terse reference table.

Every place the CRM calls a language model, what it reads, what it returns, and the prompt verbatim. Models: **Claude** (Anthropic) for parsing/reasoning, **Gemini** for the per-account narrative + research. All Claude calls go through the `ANTHROPIC_API_KEY` secret; output is JSON or markdown and is parsed defensively (`llm_utils.strip_fences`).

The LLM surface was consolidated (2026-06): the unified L4 reconcile is now the single structured extractor, the team digest is templated (no LLM), and per-account research/narrative is consolidated. **Live touchpoints:**

| # | Touchpoint | Source | Model | Reads | Writes |
|---|-----------|--------|-------|-------|--------|
| 1 | Tasks + updates reconcile (L4) | [`reconcile.py`](../reconcile.py) | Gemini `gemini-2.5-flash` via `llm_utils.llm_complete` (retried; sibling fallback `gemini-2.5-flash-lite`) | account's L3 timeline (Discord + email + notes) + prior open tasks | `account_tasks.parquet` + `account_updates.parquet` |
| 1b | Donor concerns for Giving | [`concerns.py`](../concerns.py) | Gemini `gemini-2.5-flash` via `llm_utils.llm_complete` | each COMMITTED account's (`accounts.parquet` `n_committed_grants` > 0, from the canonical export) L3 timeline, last 90 days, newest 16k chars — **every** committed donor, not only recently active ones | `account_concerns.parquet` (level red/amber/none + headline + why + as_of + evidence) → Giving's CONCERN flag + Why column |
| 1c | Donor status brief (account page) | [`briefs.py`](../briefs.py) | **Gemini `gemini-2.5-pro`, thinking on** (fallback `gemini-2.5-flash` with thinking) | last night's brief + each live-grant account's L3 timeline, 90 days, newest 60k chars | `account_briefs.parquet` → the **Where things stand** card + the KB/report context |
| 2 | Account enrich | [`build_model.py`](../build_model.py) `run_enrich_accounts` | claude-sonnet-4-6 | CRM-sourced accounts with **blank** domain/legal name | fills blank `legal_name` + `domain` on `accounts` |
| 3 | Per-account narrative | [`webdata.py`](../webdata.py) `run_summaries` | gemini | account brief + recent emails + team notes | `summary` + `actions` on `accounts` (nightly) |
| 4 | Account research + intel | [`research_accounts.py`](../research_accounts.py) | gemini + web search | org name/domain + internal comms search (emails, untagged Discord) + donations | `research` table (CSR profile + summary + next_steps + candidate emails) |

**Retired** (logic absorbed elsewhere / feature removed):
- *Channel summary* (`ingest.py`) → ingest now writes channel metadata only; structured updates come from reconcile.
- *Action extract* (`discord_in.py` → `donor_log`) → reconcile extracts the same from the unified timeline.
- *Reply parse* (`discord_in.py`, claude-haiku-4-5) → the `#fundraising-crm-bot` numbered-reply loop is retired; triage is resolved in the web app (`server.resolveTagging`), no LLM.
- *Daily summary* + *Follow-up extract* (`notify.py`) → removed entirely. The morning Discord is now templated **"Today's priorities"** (top action items from the CRM task stores via `priorities.py`) + per-POC priority DMs; no LLM.
- *Per-account narrative* — NOT deleted: `enrich_donor_summaries.py` still runs nightly (the `donor_enrich` cron task) and writes canonical `accounts.summary` / `next_steps`. Since 21 Nov 2026 it is change-aware and also covers what `summarize_individuals.py` (deleted) did. The pipeline narrative (#3) writes the derived overlay, which wins on display where both exist.

---

## 1. Tasks + updates reconcile (L4) — `reconcile.py`
The Needs list **and** the updates feed, from one pass. Reads an account's unified L3 timeline (Discord + email + web notes) plus the prior open-task list, and returns two structured lists: material **updates** and current **tasks** (open/done). Every item is tagged with the donor-side **contact** when identifiable; the account's **owner** is joined in from `accounts`.

**Auditable auto-close:** when an update completes an open task (e.g. a "send proposal" task + a "proposal sent" update), the model marks the task `done` and sets `closed_by` to the proof — persisted as `closed_by_update`. **Explicit human closes win** — a task already `done` is never reopened; the model only fills gaps and opens new asks. **A model close needs a proof of completion** — `_not_completion()` keeps a task open when `closed_by` quotes a request, a promise, a question, work in progress, non-receipt or the model's own doubt (logged as `HELD auto-close`). The updates feed is bounded to 180 days (older facts still live in the L3 `account_events` timeline).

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

## 1b. Donor concerns for Giving — `concerns.py`
One call per account holding a committed grant. Reads raw `account_events` (not reconcile's
updates — reconcile skips accounts quiet for 14 days, which is exactly the donor with an open
problem). Output is validated by `concerns.parse`: an unknown level or a concern with no `why`
is rejected (the account keeps last night's row), and `evidence` is filtered to event ids the
model was shown. Calibrated on the 2026-09-22 snapshot: 49 committed accounts → 1 red (TATA
Motors), ~23 amber, 25 none.

```
You review one donor relationship for the co-CEOs of Avanti Fellows, an Indian education nonprofit. You get the recent internal Discord messages and emails about this donor, oldest first. Decide whether anything here needs a co-CEO's attention.

Flag only real issues, such as:
- the funder is unhappy (with results, communication, or the team)
- a compliance or audit demand: utilisation certificates, audited statements, documents, due diligence findings, data requests
- money held, delayed, cut, or at risk; spend running ahead of what was released
- programme delivery below what was committed: enrolment, results, a centre not running
- a report or deliverable that is late or slipping
- a grant likely to be reduced, paused or pulled

Levels:
- "red": the relationship, the money, or a hard deadline is at real risk now.
- "amber": a real issue that needs a nudge or a decision, but not yet at risk.
- "none": routine back-and-forth, or a problem that the messages show was resolved.

It must concern what THIS FUNDER expects of Avanti: their money, their compliance asks, the programme they fund, their reports, or the relationship. These are "none": routine scheduling, thank-yous, receipts, reports sent on time, mementos, visits and event logistics, Avanti's own internal staffing or handovers, and Avanti's own banking or KYC. A report that is merely due soon is "none" -- only a late or slipping one counts.

Examples that are "none": "Half-yearly report due 5 Oct, reminder sent"; "Bank asks Avanti to redo KYC"; "Donor wants a memento for the visit"; "Scholarship handover to the new team is pending"; "MoU comments going back and forth with legal". Examples that are "amber": "Funder wants a UC before releasing the next tranche"; "Centre has 30 students against 40 committed". Example that is "red": "Funder's board may drop education funding on 1 Oct".

Be conservative: when in doubt, "none". Judge what is still OPEN as of the latest message; if a later message shows it was resolved, it is "none".

Reply with JSON only:
{"level": "red"|"amber"|"none",
 "headline": "<= 8 words, e.g. Audited UC demanded; tranche held",
 "why": "1-2 plain sentences with who, what, dates and numbers. Empty if none.",
 "as_of": "YYYY-MM-DD of the latest message your verdict rests on",
 "evidence": ["event ids from the log that support it, at most 5"]}
```

## 1c. Donor status brief — `briefs.py`
The account page's **Where things stand** card, nightly (pipeline step 7h) for every account with
a live grant (`accounts.parquet` `n_grants` > 0) and events in the last 90 days, rebuilt only when
the account's latest event changed or the brief is 7 days old. **Model: `gemini-2.5-pro` with
thinking on** (`gemini_complete(..., thinking=-1, fallback="gemini-2.5-flash")`), the only CRM
call with thinking — chosen on a two-night Sample Finance trial (2026-09-24): Flash with thinking off
invented a renewal and mislabelled Avanti staff as funder contacts; Flash with thinking kept
internal production work as funder issues; Pro matched a hand-written brief (~30–50s, ~$0.05 a
call). Stateful: last night's open items go back in and each must come back open / resolved /
no_news; `briefs.merge` only retires an item on a dated, unhedged resolution, keeps anything the
reply forgets, marks 45-day-silent items stale, expires resolved ones after 21 days and filters
past dates in code.

```
You keep the donor brief that Avanti Fellows' co-CEOs read before any conversation with this funder. Avanti is an Indian education nonprofit (JEE/NEET coaching and Centres of Excellence in government schools). You get the last 90 days of internal Discord messages and emails about this donor, oldest first, and the brief's OPEN ITEMS from last time.

Write for a busy co-CEO: specific, dated, named, numbers kept, no filler, no generic praise. Only state what the messages support; never invent names, dates, amounts or attendance. Never say a grant is renewed, secured, expanded or at risk unless a message says so -- if a funder message mentions a next phase, renewal or expansion, name it and its date.

"needs_attention" items are FUNDER-FACING: something the funder asked for or is worried about, a commitment Avanti made to them that is late, or their money or programme at risk. Avanti's own production work (design edits, drafting a social post, internal handovers) is not an item. A pattern counts too (e.g. reports repeatedly late, same-day asks overloading the team) when the messages show it more than once. A funder's concern about results or outcomes (scores, enrolment, a weak centre) is ALWAYS an item, and stays open until a message shows the funder considers it addressed -- a meeting being scheduled does not close it.

For EVERY prior open item decide, from the messages:
- "resolved": a message clearly shows it was done, answered or no longer applies. Give resolved_on (that message's date) and how (what resolved it, in a few words). Resolved means the OUTCOME happened (boards placed, report sent, question answered, visit held); a step towards it (an email sent, a quote asked for, a date proposed) is still "open". If you are not sure it was resolved, it is "open".
- "open": still unresolved. Give last_seen = date of the latest message about it, and rewrite text only if the situation changed -- rewrite it to the CURRENT state in under 50 words, never append history.
- "no_news": nothing about it in the messages.
Do not repeat a prior item under new_items, and only add a new item if it is still open as of the latest message (something raised and already done is not an item). Every item under 50 words.

Return JSON only:
{"standing": "2-3 sentences: the state of the relationship now, what the funder is deciding next if a message says so, and how the open issues bear on it. Put the date of the message behind each claim in brackets, e.g. (31 Aug)",
 "going_well": ["specific positives, each with a date and names"],
 "prior_items": [{"id": "N1", "status": "open|resolved|no_news", "text": "", "last_seen": "YYYY-MM-DD", "resolved_on": "YYYY-MM-DD", "how": ""}],
 "new_items": [{"text": "what is open, who raised it, why it matters", "since": "YYYY-MM-DD", "last_seen": "YYYY-MM-DD"}],
 "suggested_moves": ["concrete next actions for Avanti, most important first"],
 "key_dates": [{"date": "YYYY-MM-DD", "what": ""}],
 "people": ["funder-side person — role in this relationship"]}
Every text value is ONE plain string. Lists may be empty.
```

## 2. Account enrich — `build_model.py`
Fills **blank** `legal_name` + `domain` on the CRM-sourced accounts (used for email-domain matching). Tries a contacts-derived domain first; for what's still blank, one Claude pass. Conservative — returns null rather than guess; never overwrites a value already set in the CRM.

```
For each entry below, fill in:
- legal_name: the full legal/official name of the entity (e.g. "Sample Capital Management LLC", "Sample Consulting Group", "Sample General Insurance Company Limited"). For Individual type, just the person's likely full name. If you cannot determine confidently, return null.
- domain: the official email domain for that entity (e.g. "apollo.com", "bcg.com", "tataaig.com"). For Individual type, return null. If unsure, return null.

Be conservative. Better to return null than guess wrong. Context: these are donors or fundraising prospects for Avanti Fellows, an Indian education non-profit. Many of these are Indian/India-based entities or Indian subsidiaries of multinationals.

Output ONLY a JSON array of objects with keys: account_id, legal_name, domain. No preamble, no code fences.
```

## 3. Per-account narrative — `webdata.py` `run_summaries`
Nightly Gemini call that writes the donor `summary` + `actions` shown on the account page, from the account name + recent email subjects + Discord next-steps/updates + **team-entered notes** (first-hand, weighted). `enrich_donor_summaries.py` (nightly cron, canonical fields) runs alongside it — see the note above.

```
{"summary": "2-3 plain sentences on where the relationship stands and any risk",
 "actions": ["a concrete next step / pending ask on our side", ...]}
actions = things our team must do or is waiting on; [] if none. No preamble, no markdown.
```

## 4. Account research — `research_accounts.py`
Optional web-search research on an org's giving posture (CSR focus, recent grants, foundation arm, key people).

```
Research this organization for a fundraiser at an education nonprofit (Avanti Fellows). Focus on philanthropy / CSR / giving.
Organization: {name}
Use web search for recent, factual information. Return ONLY JSON, no prose:
{
 "csr_focus": ["funding/giving theme they support", ...],
 "recent_giving": ["YYYY-MM — grant / pledge / CSR announcement", ...],
 "csr_mandate": "e.g. India 2% CSR pool size, foundation endowment — or empty string",
 "foundation_arm": "name of their philanthropic/CSR arm, or empty string",
 "key_people": ["CSR / foundation lead — title", ...],
 "confidence": "high | medium | low",
 "summary": "2-3 sentences: their giving posture and how it maps to education / Avanti's work"
}
If little is found, use empty arrays/strings and confidence "low". Do not invent facts.
```


---

*Prompts are quoted from source; the linked file is the source of truth if they drift. See [SCRIPTS.md](SCRIPTS.md) for the module map and [../README.md](../README.md) for the overall flow.*
