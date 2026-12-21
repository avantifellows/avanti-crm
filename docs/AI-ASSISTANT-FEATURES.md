# AI assistant — features

> **Retired 21 Dec 2026.** The in-app chat (💬 button, AI Chat, the KB page's Chat card) was removed:
> everyone on the team uses Claude with the Avanti connector instead. This doc is kept as history.
> See `docs/MODULES.md` → "No in-app chat".

Working doc for the CRM's in-app AI assistant (the **💬** chat). Seeded 2026-06-29 from the
current shipped state. Designer + EA fill the **Proposed** section with the features we brainstormed.

Sources grounding the "today" section: [docs/help/whats-new.md](help/whats-new.md) and the donor KB Learn page (removed with the KB, Dec 2026).

---

## What ships today (baseline)

| # | Capability | Grounded in |
|---|------------|-------------|
| 1 | One chat box, open from any page (💬 bottom-right). Auto-routes donor vs how-to. | assistant.md |
| 2 | **Donor-grounded answers** — name a donor, answers from that donor's knowledge base (proposals, MoUs, reports, notes, web research); shows which donor it used. | assistant.md, view-kb |
| 3 | **Disambiguation** — ambiguous name → asks which donor, with pick buttons. | assistant.md |
| 4 | **How-to answers** — no donor named → answers from Learn pages, names the page used. | assistant.md |
| 5 | **Comms-aware** — "next comms events for <donor>?" answered from that donor's comms-engagement tiles. | whats-new June 2026 |
| 6 | Session-scoped conversation memory (clears at session end). | assistant.md |
| 7 | Grounded-only — won't invent; says so or asks a clarifying question when it doesn't know. | assistant.md |

### Known limits today (from the docs)
- Donor answer quality = KB quality; thin KB → weak answer (must refresh KB manually).
- Memory does **not** persist beyond the session.
- Read-only — answers/retrieves; does not take actions or write records.

---

## Proposed features — TO FILL

> These are **candidates inferred from the limits above**, NOT decided. the CRM owner/EA: confirm, cut,
> reword, and add the ones we actually came up with. Each row needs: what, why, who-asked.

| Priority | Feature | What it does | Why / pain it solves | Status |
|----------|---------|--------------|----------------------|--------|
| ? | Persistent memory | Remember prior chats across sessions / per donor | Re-ask context every session today | candidate |
| ? | Take actions (write) | Add a grant, log a note, plan an engagement from chat | Read-only today; forces tab-switching | candidate |
| ? | Multi-donor compare | "compare Sample IT vs Sample Finance commitments" | Single-donor only today | candidate |
| ? | Proactive nudges | Surface stale donors / missing receipts / due engagements unprompted | All retrieval is pull, never push | candidate |
| ? | Auto-KB refresh | Flag/refresh thin KBs before answering | Answer silently degrades on thin KB | candidate |
| ? | _add ours_ | | | |

---

## The CEO's assistant's daily workflow → feature map (EA, 2026-06-29)

Source: the CEO's assistant's own answers in Discord. Primary user of the assistant = the EA.

**Her day (recurring):**
1. Start of day: compare the co-CEO + the CRM owner calendars, resolve conflicts first.
2. Scheduling intake from **4 channels** — WhatsApp, Discord, email, phone.
3. Triage meetings by **stakeholder + agenda**: donor / govt first; then urgent / time-sensitive
   team requests; moves existing meetings to make space.
4. Updating new emails into the **Mailchimp sheet** — repetitive, "annoying", time sink.
5. Signature/stamp routing — read the doc, check requirements w/ requestor, route to the CRM owner or the co-CEO.
6. Travel logistics — find best flights + ground transport, book.
7. Board meetings (IN + US): update deck, build agenda, check member availability, chase team;
   email board the material **1 week prior**.
8. Monthly: expense claims for the CRM owner + the co-CEO.
9. Constant: chase team on action items vs deadlines.
10. Donor-meeting prep: check prep status w/ account manager; set internal prep call or tell member
    to post in the channel.

**Feature candidates from this (EA-first):**

| Priority | Feature | Solves | From step |
|----------|---------|--------|-----------|
| ? | Calendar conflict detector (the co-CEO+the CRM owner) | manual AM scan | 1 |
| ? | Unified scheduling inbox — pull requests from WA/Discord/email into one queue | 4-channel chase | 2 |
| ? | Auto-prioritise meeting requests by stakeholder (donor/govt) + agenda | manual triage | 3 |
| ? | Mailchimp-sheet auto-append new emails | #1 annoyance, repetitive | 4 |
| ? | Signature workflow tracker (requirements → route → status) | manual doc chasing | 5 |
| ? | Action-item / deadline chaser (auto-remind owners) | constant manual chasing | 9 |
| ? | Board-meeting prep checklist + availability poll + 1-wk-prior send | heavy periodic load | 7 |
| ? | Expense-claim assembler (the CRM owner+the co-CEO, monthly) | monthly repetitive | 8 |
| ? | Donor-prep status check w/ account manager | coordination overhead | 10 |
| ? | Travel-booking assist (flight options + ground) | manual search | 6 |

> Pattern: most of her load = **repetitive chasing + cross-channel intake + prioritisation**.
> Biggest quick wins likely = Mailchimp auto-append (4) + action-item chaser (9) + scheduling triage (2/3).

---

## Direction (the CRM owner, 2026-06-29): build on the CRM, don't build new

Some EA pain is **already solved by the CRM** — don't rebuild it. Anchor the EA assistant inside
the CRM itself.

- **Contacts already exist** ([view-contacts.md](help/view-contacts.md)): every person the team
  knows — name, org, role, email, **location**, attached account. Auto-discovered nightly from
  the CRM owner's + the co-CEO's **email scrape**; searchable by location.
- The 💬 assistant already answers people queries: *"tell me contacts in Bengaluru"* works today.
- The CEO's assistant can use the live bot directly — it holds the CRM owner's + the co-CEO's email scrape.

**The build = "unified contact list, Claude-enriched, for the CEO's assistant, as part of the CRM."**
- One contact list spanning everyone the CRM owner + the co-CEO know (not just donors).
- Claude enrichment on top (role, org, last contact, location, context for scheduling/triage).
- Surfaced for the EA's actual jobs: who to schedule, who to chase, who matters (donor/govt first).

This **reframes the feature map above**: the contact/lookup half is largely DONE in the CRM — the
net-new EA work is enrichment + the scheduling/chasing/Mailchimp automations that the CRM doesn't
yet cover. Mark contact-lookup candidates as "exists — extend, not build."

**Next for the CEO's assistant:** visit `crm.avantifellows.org`, try the 💬 chat (e.g. "contacts in
Bengaluru"), report what's missing for *her* day — that gap list = the real backlog.

---

## The CEO's assistant's "magic wand" — morning EA digest (Discord) — TOP ASK

The CEO's assistant's #1 want (2026-06-29). A scheduled **every-morning Discord DM/message** to her:

1. **All open action items** in status **Pending + In-progress** (the day's task list).
2. **Meeting heads-up** for the day — **internal team / donor / government** meetings only.
   **Exclude 1:1s** (no indication wanted).
3. **Board-meeting heads-up — 3 weeks before** the board meeting date (India + US).

Buildability (grounded): CRM already has a derived **todos / action-items** layer + a **Discord
bot** that posts. So this is a scheduled-digest job over existing data, not new infra.

**Open spec Qs for this feature:**
- Where do "action items" come from for her digest — the CRM todos layer, or a separate task list
  she keeps? Need the source + how status (pending/in-progress) is set.
- Meeting source = the calendars she watches (the CRM owner + the co-CEO)? How to classify a meeting as
  team/donor/govt vs 1:1 (by attendee count? by tagging the stakeholder?).
- Delivery time (e.g. 8:00 IST) + channel (Discord DM vs a private channel).

---

## Core-architecture leverage (the CRM owner, 2026-06-29)

"Take advantage of the core CRM architecture" — the EA assistant should ride what already exists,
not add parallel infra. Grounded inventory of reusable parts:

| Need | Already in CRM | File |
|------|----------------|------|
| Contacts (name/org/role/email/location) | ✅ auto-built nightly from email scrape | view-contacts.md |
| **Per-user calendar pull** (events + attendees + responseStatus) | ✅ for every authorised user | `calendar_pull.py` |
| **Meeting → donor classification** (by funder-domain attendee + team PoC) | ✅ | `calendar_match.py` |
| Action-items / todos layer | ✅ derived (parquet) | pipeline |
| Discord bot that posts | ✅ | `bot.py` / `discord_*` |
| 💬 grounded chat | ✅ | server.py + assistant.md |
| Email scrape (the CRM owner + the co-CEO) | ✅ | `gmail_pull.py` |

→ The morning-digest + meeting-heads-up features are mostly **wiring existing pieces**, not new build.
No Claude monthly limit (the CRM owner = pro), so enrichment volume is not a constraint.

## Meeting heads-up — classification (reuses calendar_match logic)

The CEO's assistant wants heads-up for **team / donor / govt** meetings, **not 1:1s**. Map to calendar data:
- **Donor** = event has a funder-domain attendee (existing `calendar_match` rule).
- **Govt** = event has a govt-domain attendee → **need a govt-domain list/tag** (new, small).
- **Internal team** = all attendees on internal Avanti domain, >2 people.
- **1:1** = exactly 2 attendees → **excluded**.
- Source calendars = the CRM owner + the co-CEO (already pulled).

## Mailchimp sheet — spec (from the CEO's assistant + link)

New email contacts get hand-typed into a sheet. Automate the append.
- **Sheet:** https://docs.google.com/spreadsheets/d/15Ghe5iaDgBIPDWIifP_GL3P-fhqSqtS5q4ec7e8Zpa0/edit
- **Columns to fill:** Name · Email · Location · LinkedIn profile URL.
- **Source:** new people from the email scrape (CRM contacts already discover these nightly).
- **Build:** for each newly-discovered contact, append a row (Name/Email/Location from CRM;
  LinkedIn via Claude enrichment / web lookup). Dedup against existing sheet rows.
- This is the **#1 annoyance** → high-value, fully automatable from existing contact discovery.

## Action-items tracker — the CEO's assistant has NO tool today

Action items live **in her memory only**; arrive via WhatsApp / Discord / email / phone. She wants
a tracker. This is net-new and the backbone of the morning digest (#1 magic-wand item).
- **Capture:** simplest first — she forwards/types an action into a Discord channel or DM to the
  bot; bot parses → stores {task, owner, source, due, status=pending/in-progress/done}.
  (WhatsApp/phone capture = later; Discord + email first.)
- **Store:** a small `action_items` table in the CRM (human table, like contacts).
- **Surface:** the morning Discord digest lists Pending + In-progress; she marks done via the bot/UI.
- Open: auto-extract actions from emails too? (possible w/ existing gmail scrape + Claude.)

## Recommended build order (designer view — for the CRM owner's call)

1. **Action-items tracker** (Discord capture + `action_items` table). Unlocks the digest; she has
   zero tool today = biggest gap.
2. **Morning Discord digest** (open actions + meeting heads-up team/donor/govt, board 3wk prior).
   Wires #1 + existing calendar pull + Discord bot.
3. **Mailchimp-sheet auto-append** (existing contact discovery → sheet w/ LinkedIn enrichment).
4. **EA contact view / enrichment** in the CRM (unified Claude-enriched list, builds on contacts).

---

## Open questions
- Scope: extend the **existing** 💬 assistant, or a new surface?
- Who is the primary user — the CRM owner, comms lead, whole team?
- Write-access: should the assistant ever mutate CRM records, or stay read-only?

_EA (<@1169526102243430482>): drop the raw feature list and I'll structure it here._
_Designer (<@1519275892059144192>): owns this doc + the design._

---

# The build — plan + mockups (the CRM owner + Claude, 2026-07-01)

**Mockups (share with the CEO's assistant):** [EA assistant mockups](https://claude.ai/code/artifact/00730382-d119-4ed2-9db2-adb4f6a11aa0)
— morning brief · action capture · EA contact list · meeting prep · the CRM/Discord split ·
refinement questions.

## The one decision: CRM is the brain, Discord is the skin

The EA assistant is **not a new system**. It rides everything the CRM already has (contacts from the
email scrape, per-user calendar pull, `calendar_match` classification, the derived todos layer, the
grounded `assistantChat` LLM, the Discord bot). **A live conversational bot is worth it here** — not
because bots are always worth it, but because (a) push (the morning brief, board heads-up) *needs* a
channel she doesn't have to open, (b) capture is frictionless where she already lives, and (c) she
won't open the CRM to ask a quick question on the go. But the bot stays **thin**: it calls existing
RPCs, it does **not** get its own LLM stack or data copy.

| | In the CRM (`crm.avantifellows.org`) | On Discord (thin bot → CRM RPCs) |
|---|---|---|
| **Owns** | EA workspace tab (hers only), contact list + enrichment + CSV export, `action_items` table of record, full meeting-prep pages, the shipped 💬 chat | Morning brief (push 08:00), board heads-up (3wk), plain-language action capture, mark-done, quick Q&A |
| **Why here** | rich views, editing, the record of truth | push + capture + on-the-go, where she already works |

## What changed after reading the code (cuts real build)

- **Mailchimp: do NOT build Sheets-write.** Contacts already has all 4 columns (name/email/location/
  `linkedin`) **and** a ⤓ CSV button on every list view. Writing back to the Google Sheet needs a new
  OAuth scope + append RPC + dedup — real cost, ongoing breakage. Instead: a saved **Mailchimp filter**
  on Contacts → ⤓ CSV → import to Mailchimp. Only real work = **LinkedIn enrichment** (field exists,
  sparse). Revisit sheet-write only if she insists on that exact sheet.
- **EA-only view is cheap.** Role model exists (`team.role`/`department`/`active`); no per-view gating
  yet. Add one gate (email == the CEO's assistant / department) client-side hide + server-side RPC guard.
- **Bot chat reuse.** `bot.py` is slash-command only today; `assistantChat` (the grounded LLM) is
  web-only. Routing a bot DM → `assistantChat` = one entrypoint, reuses the whole brain. Biggest UX
  unlock for the least code.

## Market check (refines the "Proposed" table above)

Grounded in what AI-EA products ship in 2026 ([alfred_](https://get-alfred.ai/blog/best-ai-executive-assistants),
[Lindy](https://www.lindy.ai/blog/ai-executive-assistant), [Motion / Simular](https://www.simular.ai/alternatives/ai-executive-assistants),
[Otto](https://www.ottotheagent.com/blog/best-ai-executive-assistants)):

| Market-standard feature | Our stance |
|---|---|
| Morning Daily Brief (calendar + urgent + tasks) | **Keep — #1.** |
| Task/commitment extraction from email | **Upgrade** — auto-extract from the the CEOs scrape we already have. |
| Meeting-prep one-pager (threads + docs + CRM notes) | **Add** — highest-leverage net-new; KB + account_brief + calendar_match already exist. |
| Shape-of-day calendar summary | Fold into the morning brief. |
| Autonomous execution (write, not just chat) | **Defer** — start read + capture, earn write later. |
| Cross-app agent | Skip — we're CRM-anchored on purpose. |
| Multi-donor compare, proactive-nudge sprawl | Nice-to-have, not EA-core; drop for now. |

## Build order (each ships end-to-end: staging → verify → PR → prod)

0. **Now (days):** Mailchimp saved-view + CSV; EA-view gating. Pure CRM, no new infra.
1. **P1 — Action-items tracker:** `action_items` human table + Discord DM capture (Claude parses
   {task, owner, due, source, status}) + web EA view. The backbone of everything.
2. **P2 — Morning brief:** cron → Discord DM at 08:00 (open actions + team/donor/govt meetings, no
   1:1s + board 3-wk heads-up). Reuses calendar_pull + calendar_match + todos + `action_items`.
   ⚠️ reads *nightly pipeline* parquet — align cron so the calendar pull finishes before 08:00 or the
   meeting list is stale.
3. **P3 — Conversational bot:** route bot DM → `assistantChat`. Live EA on the go; one entrypoint.
4. **P4 — Enrichment + meeting-prep one-pager:** LinkedIn fill on contacts; the on-demand donor brief.

## Calendar access (grounded)

- **the CRM owner + the co-CEO:** already authorized (their own Gmail tokens; scope
  `calendar.readonly` + `calendar.events`). Bot/pipeline can read both today.
- **the CEO's assistant:** **no token yet** — wired into Discord (slash commands) but never did the OAuth calendar
  consent. If the digest/prep needs *her* calendar (not just the CRM owner+the co-CEO), she does one click at
  `/auth` ("Connect inbox/calendar"). Same self-serve flow; token → GCS → synced to VM.

## Refinement questions for the CEO's assistant (also in the mockup)

1. **Time + place** — 08:00 IST? Private DM from the bot, or a channel only she sees?
2. **Brief contents** — add weather / day's travel / "what slipped yesterday"? Anything to cut?
3. **Which meetings count** — hide all 1:1s, or keep funder 1:1s?
4. **Capture style** — type "log: … by Friday", or forward the WhatsApp/email and let it parse?
5. **Biggest action source** — WhatsApp / Discord / email / phone (automate that one first)?
6. **Board heads-up** — 3 weeks; just the date or the full checklist? India + US both?
7. **Mailchimp** — is filter-then-CSV-import enough, or must rows land in *that* sheet?
8. **Dream question** — what would she ask it if it could answer anything?
