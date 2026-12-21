# Grant and account pages: implementation plan

19 Dec 2026. Plan only: nothing here is built yet.

**What it builds.** The design agreed on the private design canvas (boards 0–5):
- every box open, with a left "On this page" list;
- each box checks itself and turns red when it has an open flag, and all flags are listed in "Needs attention" at the top;
- a note on every "Don't flag" and "Not needed";
- money in one view (committed, received, pending, scheduled);
- one number rule and one status colour per stage;
- tasks handled from the page;
- the account page's issues grouped by grant;
- tables that work on a phone.

**What it builds on.** The flag rules, counts, storage and decisions are in `docs/FLAGS.md` (the flags catalogue, branch `claude/flags-catalogue-c6fd46`). The field fill rates and the 1–5 severity scale are in the field-and-flag register sheet. This plan does not repeat them: it says where the code goes.

## 1. What the code does today

A review of `origin/main` at `30f7255`, limited to what the redesign touches.

| Area | Where it lives today | What's wrong for the redesign |
| --- | --- | --- |
| Flags | `compliance.flags()` (docs, reporting, renewal, concern) and `grant_budget_flags.flags()` (budget). Both are called from `server.py`: `grant_budget_flags.flags` at 5 sites, `compliance.decorate` at 3. | They return only the flags that fire, so a page can't tell "checked and clear" from "not checked". Flag tasks need that (FLAGS.md, "Flags and tasks are separate"). The committed gate is a hand-kept `("Approved", "Signed")` pair in two files, not `grant_funnel.bucket()`. Each call site builds its own context. |
| Issue counts | `issues.js`: `_issueBuckets` drops info flags (rank < 2) and sums the rest into three counts on Giving, the account page and the grant page. | The counting rule lives in the browser, so the connector and digests can't reuse it. The account page counts more than Giving (FLAGS.md, problem 5). |
| Number format | `money()` in `Preview.html` (82 callers). `formatting.money()` for Discord. `grant_budget_flags.inr()` for flag text. | Three definitions. Rupees show in K (₹45K). A page mixes Cr and L. Every `_inlineText` money field shows raw digits (42706750) until clicked. |
| Status colours | `statusPill()` in `Preview.html` (14 callers) maps a status to one of three classes. `_gfBucket()` already reads the CRM's funnel buckets. | Three colours for six stages. Paused and Ended share grey, and the colour isn't keyed to the bucket. |
| Sections | `grant_sections.js`: `_gSec` boxes, a pill chip strip, and collapse state in localStorage. The account page reuses it with keys prefixed `a`. | A good spine, but the chip strip is the thing being replaced and the collapse state goes (every box open). |
| Tasks | `tasks` table (`webdb.py:80`). `bulkTaskAction` covers done, cancel, reassign, due and delete. `task_states.py` decides open and closed. `concern_tasks.py` and the reporting rows are tasks of their own. | No link from a task to a flag and no close note. The grant page lists tasks read-only, so actions happen only on the Tasks page. |
| Money | `grant_disbursements.py`/`.js` (payout schedule and status), `donation_grants.setDonationGrant` (gift ↔ grant), `fx.py`, `gift_receipts.py` (receipt PDF via `donations.receipt_link`), `india_80g_receipts.py`. | Budget by year and the payout schedule are two separate boxes, and nothing totals received or pending. Gifts can be linked to a grant only from the gift's side. |
| Documents | Six link fields on `grants` plus `mou_status`. | "Missing" is the only state. There's no "Not needed". |
| Comms plan | `comms_plan.py` lands the comms team's sheet into `comms_engagements`. | Nothing flags a committed grant with no plan. |
| Size limits | `server.py` 10,581 lines, `Preview.html` 7,248 lines. | Both may only shrink. All new code goes in new modules. |

## 2. Design rules for the new code

1. **One definition per idea.** Each concept is defined once:
   - the number rule, in one JS module and one Python module that share test cases;
   - the stage-to-colour map, in one place;
   - flags, in one registry;
   - the fields each stage shows, in one table.
2. **The server decides and the browser draws.** Which flags fire, which are switched off, the counts, and the fields a stage shows are all worked out in Python. The page receives them ready to draw, so the Giving sheet, the account page, the connector and the digests all get the same answers.
3. **Rules are small pure functions.** Each takes a grant and a context built once per request, and returns a result. That keeps them fast on Giving, which checks every grant at once, and testable without a database.
4. **Reuse the write paths that exist.** Tasks go through `bulkTaskAction` and `setTaskStatus`. Gifts are linked through `setDonationGrant`. Payouts go through the `grant_disbursements` RPCs, and fields through `setInlineField`. New RPCs exist only for things nothing stores today.
5. **Hiding is display only.** A field hidden by stage keeps its value, and an edit still sends the full record (`saveRecord` on edit is full-record).

## 3. The modules

### Backend (Python)

| Module | What it does | Replaces or absorbs |
| --- | --- | --- |
| `flag_engine.py` | The registry, holding one `Rule` per flag code:<br>• `code`, `family`, the box it belongs to, the stages it applies to (as `grant_funnel` buckets), severity, and whether it can be switched off;<br>• `check(grant, ctx)`, which returns `fired` with its detail and item, `clear`, or `unknown` (for example, Budget app unreadable).<br>`evaluate(grants)` builds the context once and runs every rule. `counts(results)` is the Issues rule, moved from `issues.js`. | The gate and the fan-out in `compliance.flags()`. `compliance.flags()` stays as a thin adapter returning only fired rules, so Agreements and Giving don't change in the same PR. |
| `flag_rules_docs.py`, `flag_rules_money.py`, `flag_rules_delivery.py`, `flag_rules_stage.py` | The rules themselves, grouped by family. The existing rules move here unchanged first; new ones are added after Akshay's decisions. | Rule bodies now in `compliance.py`, `grant_budget_flags.py` and `grant_renewals.needs_renewal`. |
| `flag_suppressions.py` | The `flag_suppressions` and `flag_defaults` tables (schema in FLAGS.md). RPCs: `dontFlag`, `setNotNeeded`, `liftSuppression` and admin `setFlagDefault`. Each refuses loudly without a note. `apply(results)` marks a result as switched off, with its note, who set it and when. | `grants.no_renewal` (0 live rows, nothing to migrate). The note-less dismissal of an AI concern. |
| `flag_tasks.py` | `addFlagTask(grant, code, item)`, which opens the existing reporting row or Concern task instead of making a second one. `sync(results)` closes and reopens linked tasks under the four conditions in FLAGS.md. The close note is read from the change log. | Nothing today. |
| `field_stages.py` | The fields × stages table from board 4, as data: which fields each bucket shows, hides or locks, and which count as "core" for the fields-to-fill flag. | Hard-coded field groups in `grant_page.js`. |
| `grant_money.py` | `summary(grant)` returns committed, received (linked gifts, converted with `fx.py`, flagged `approx` when converted), pending and scheduled. `rows(grant)` interleaves payouts and gifts in date order. | The totals now scattered across `grant_budget.js` and `grant_disbursements.js`. |
| `receipt_link.py` | `receiptCandidates(donation_id)`: scanned receipts not yet linked to a gift, for the same account and amount. `attachReceipt` (pick one) and `uploadReceipt` (upload to the right Drive folder) both set `donations.receipt_link`. | Nothing; today a receipt is linked only by the nightly 80G match. |
| `grant_view.py` | One RPC, `getGrantPage(grant_id)`, returning everything the page draws: the grant, its bucket, the visible fields, the money summary and rows, flag results grouped by box with suppressions applied, the counts, and the tasks. `getAccountIssues(account_id)` returns the account's flags grouped by grant, each with its box key. | The parts of `getGrantFull` the page uses (it shrinks `server.py`). The page currently makes four separate calls. |

### Frontend (`apps_script/modules/*.js`)

| Module | What it does | Replaces |
| --- | --- | --- |
| `fmt.js` | `fmtMoney(n, cur, {unit, approx})`, `pageUnit(amounts)` (Cr if the page's largest amount is ₹1 Cr or more, else L), `fmtPct(p)` (red over 100%) and `fmtDate`. The board 3 rule: Cr has two decimals and L one; under ₹1 L the amount is written out in full; K is never used for rupees; an approximate figure gets ≈ and one decimal. | The body of `money()`, which becomes a one-line wrapper so the 82 callers still work. `formatting.py` gets the same rule in Python, and one table of test cases runs against both. |
| `status_ui.js` | `STAGE` (bucket → label and colour, six entries), `statusPill(s)` and `statusMenu(grant)`. The menu lists every status grouped under the six headings, each in its colour, and picking Rejected or Deprioritized asks for the reason in the same step. | The internals of `statusPill()`. The status `_inlineSelKV` in Details. |
| `page_rail.js` | The "On this page" list with flag dots, grouped Money / Delivery / Relationship, plus the "Jump to" dropdown under 1100 px. `go('grant', id, '#box')` scrolls to a box. | The chip strip in `grant_sections.js`, which keeps `_gSec` as `box()` below. |
| `box.js` | `box(key, title, html, {results})` renders a box with: a red outline and count when it has open flags, the flag banner, "Don't flag…", and a grey line for each switched-off flag. | `_gSec` and its collapse state. |
| `flag_ui.js` | The "Needs attention" list, with a Go ↓ and a + Task on each row. The "Don't flag / Not needed" dialog, which can't be saved without a note. The switched-off line with Undo and edit. | `_grantIssuesHtml` and the count buttons in `issues.js` (the counts now come from the server). |
| `task_list.js` | Task rows with:<br>• a tick that marks done, with a 5-second Undo;<br>• owner and due changed in place;<br>• Edit;<br>• Close… (Cancelled / Not needed / Done elsewhere, with a note).<br>A reporting task asks for its proof link. Used on both the grant and account pages, through `bulkTaskAction`. | The read-only task list `_nfSlot` draws. |
| `ui_table.js` | `table(cols, rows)` emits `data-label`, `lead`, `mark` and `acts`, so a table becomes cards under 700 px. One CSS block in `Preview.html`. | Hand-built `<table>` strings in each box. |
| `grant_money.js` | The Committed and received box: four figures, then one table of payouts and gifts, with "Link a receipt ▾" (pick or upload) and "+ Add payout". | The Budget by year box and `grant_disbursements.js`'s own box. The schedule editing moves here and reuses the same RPCs. |
| `grant_details.js` | Details drawn from `field_stages`, plus "Show all fields". Board POC shows at every stage: it is the account's `board_poc`, read-only on the grant and edited on the account. | The Details groups in `grant_page.js`. |
| `grant_documents.js` | The documents table, with Needed or Not needed per row, the link, and the note. | The documents box in `grant_page.js`. |
| `account_page.js` (edited) | Issues grouped under each grant, each line opening `go('grant', gid, '#box')`. Received and Pending columns. Board POC stays beside FR POC, as it is today. | The flat issue list and the "Fix on the grant →" link that opens the top of the grant. |

`grant_page.js` becomes a short composer that calls `getGrantPage` once and assembles the boxes above.

## 4. Data changes

All are TEXT, upgrade-only and idempotent: startup migrations re-run every hour.

- **New `flag_suppressions` table.** Every Don't flag and Not needed. A row is never deleted: lifting a switch fills `lifted_*`, so the history stays.
- **New `flag_defaults` table.** Admin defaults by kind of grant, for example "AF USA transfer: MoU not needed".
- **`tasks` gains** `flag_code`, `flag_item`, `close_note`, `closed_by` and `closed_at`.
- **No other schema change.** Payouts, gifts, receipts and documents keep their tables.
- **Seeding: nothing is written automatically.** Example: the 9 committed grants whose `mou_status` already says "No MoU" go to FR as a dry-run list. FR confirms them, and only then are they written as Not needed with FR's note.

## 5. Build order

One PR each, merged to `main`, then staging, then prod (Akshay runs prod). Each PR ships its Learn page, a What's new entry and a `docs/MODULES.md` note, and runs the full suite plus `scripts/pii_scan.py`.

| PR | Contents | Visible change | Needs first |
| --- | --- | --- | --- |
| 1 | `fmt.js` plus the Python twin; `status_ui.js`; `ui_table.js` and its CSS | Numbers follow one rule everywhere, status colours have six stages, and tables stack on phones | — |
| 2 | `flag_engine.py` and the `flag_rules_*.py` files. Existing rules are moved, not changed. The gate uses `grant_funnel.bucket()`. `compliance.flags()` becomes an adapter. | None. A parity test proves the engine fires exactly what `compliance.flags()` fires today on a fixture set. | — |
| 3 | `flag_suppressions.py`: tables, RPCs, note required, defaults | None until PR 4 draws it | PR 2 |
| 4 | `grant_view.py`, `page_rail.js`, `box.js`, `flag_ui.js`. The grant page in its new shell, every box open, Needs attention, Don't flag. | The new grant page, with today's flags | PRs 1–3 |
| 5 | `task_list.js` and `flag_tasks.py`. Tasks act from the page; + Task makes a flag-linked task. | Tasks on the grant page | PR 4 and decision 7 |
| 6 | `grant_money.py`, `grant_money.js`, `receipt_link.py` | Committed and received; Link a receipt | PR 4 and the open question on receipts |
| 7 | `field_stages.py`, `grant_details.js`, `grant_documents.js`, and the proposed flags (PAY-OVERDUE, BUD-LINE-OVER, BUD-UNSPENT, CONTACT-30, DOC-NEEDED, COMMS-NOPLAN, FIELDS-STAGE, DECISION-PASSED, RENEWAL-ASK-LATE) | Details by stage, Documents with Not needed, and the new flags | PR 4 and decisions 1–6 and 8 |
| 8 | `getAccountIssues` and the account page grouped by grant | The account page redesign | PRs 4 and 5 |

**What can run at the same time.**
- PRs 1 and 2 touch different files and can be built in parallel sessions.
- PR 6 can start once PR 4 has merged and run alongside PR 5.
- Everything else is in sequence, because each PR reads the one before.

## 6. What gets removed

All done by 21 Dec 2026.

- ~~The section chip strip and the localStorage collapse state.~~ Done in PR 4 (grant page) and PR 8 (account page).
- ~~The Budget by year box (amounts by year move to "Edit amounts by year…" in Committed and received).~~ Done in PR 6.
- ~~The standalone disbursement box.~~ Done in PR 6.
- ~~The hand-kept `("Approved", "Signed")` gates in `compliance.py` and `grant_renewals.py`.~~ Done in the cleanup PR: every "is it committed?" check now asks `grant_funnel.is_committed()`, including the ones in `budget_feed`, `budget_api`, `doc_sweep`, `mou_link_backfill`, `priorities`, `webdb` and `server.py` (see `docs/MODULES.md`, "the cleanup PR", for what was left and why).
- ~~The browser-side issue bucketing in `issues.js`.~~ Done in the cleanup PR: the server tags each flag (`flag_engine.issue_items`) and `issues.js` only adds them up.
- ~~Raw-digit money in inline fields.~~ Done in PR 1 (`fmt.js`).
- ~~The three-colour `statusPill`.~~ Done in PR 1 (`status_ui.js`).

Net, `server.py` and `Preview.html` get shorter. Each PR's description reports the line counts before and after. The cleanup PR: `server.py` 10,493 → 10,478, `Preview.html` 7,238 → 7,229.

## 7. Tests

- **Number rule.** One table of input, currency and expected text, run against both the JS (through `node`) and the Python.
- **Flag engine.** A parity test with `compliance.flags()` on fixture grants. One test per rule for fired, clear and unknown. A gate test: a status added to the committed bucket in admin lists gets flags.
- **Suppressions.** A save without a note is refused with an error. Lifting keeps history. A suppressed flag leaves the counts and the box colour together.
- **Flag tasks.** The four conditions:
  - a grant moving to Ended doesn't close tasks;
  - an unreadable Budget app doesn't close them;
  - a cleared flag that fires again reopens the same task;
  - ticking done doesn't clear a flag that still fires.
- **Grant view.** `getGrantPage` returns the same flags the Giving sheet counts for that grant.
- **Front-end smoke tests** in the existing style: modules export what the page uses, and `node --check` passes.

All fixtures use fake data (Example Foundation, `EXF-ORG`, Test Donor).

## 8. Before building: decisions and open questions

- **FLAGS.md decisions 1–8** must be settled before PR 7 (decision 7 before PR 5). They cover:
  - the fields-to-fill core list;
  - which lines count as over budget;
  - when FR-unchecked turns amber;
  - the renewal window;
  - Not needed defaults for documents and the comms plan;
  - one contact threshold;
  - which clears close a task;
  - the severity scale.
- **Scanned receipts: where are they?**
  - AF India 80G receipts are matched from the Finance drive and Gmail (`india_80g_receipts.py`), and AF USA receipts from the US archive.
  - "Link an existing scanned receipt" needs one list of receipts not yet linked to a gift. Confirm which folders count before PR 6.
- **Paused gets amber in the status colours.** Amber is also the flag colour. Confirm, or pick another for Paused.
- **Received is low for half of committed grants.** 40 of 82 committed grants have a linked gift. Received reads low until gifts are linked, so PR 6 should ship with a "gifts not linked" view for finance.
- **A grant page shows only that grant's issues and tasks** (FR team ask, call of 21 Dec). Two things leak today:
  - **Tasks.** `_nfSlot` in `issues.js` lists this grant's tasks, then every other task on the account. `getGrantPage` and `task_list.js` (PRs 4 and 5) keep only tasks whose `grant_id` is this grant. Open: account-level tasks with no `grant_id`. Proposed: show them on the account page only.
  - **The AI concern.** It is account-wide (`concern_tasks.live()`), so the same "Donor: …" line shows on every grant of that account. Proposed: show it once on the account page (PR 8), and on a grant only when the concern names that grant.
  - If FR want the task fix before PR 4, a one-line filter in `_nfSlot` can ship on its own; PR 4 replaces it.
