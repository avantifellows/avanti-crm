# Flags and issues: the catalogue, by stage

A spec to read and edit before the grant and account pages are redesigned. It lists every warning the CRM raises today, every flag the redesign proposes, which stages each one can fire at, and how many live grants each one fires on. Nothing in the app changes with this document.

Written 19 Dec 2026 from `main` at 30f7255, with counts from the live CRM on the same day.

## How to read it

**Stages** are the CRM's own grant buckets, the ones the Giving page already groups by: Cultivation, Pipeline and Committed. The fourth bucket, Out, is split three ways by status: Ended, Rejected and Paused. `grant_funnel.bucket()` owns the mapping (overlaid by the admin list `grant_status` in Settings → Lists), so every stage rule keys off the bucket and a status an admin adds there lands in the right column:

| Stage | Statuses | Funnel bucket | Live grants, 19 Dec |
|---|---|---|---|
| Cultivation | Qualified lead, Outreach made, In conversation, Concept note | cultivation | 92 |
| Pipeline | Sent, Renewal due, Final stages of approval | pipeline | 40 (18 of them Renewal due) |
| Committed | Approved, Signed | committed | 82 (61 AF India, 21 AF USA) |
| Ended | Grant Complete / Ended | out | 62 |
| Rejected | Rejected | out | 65 |
| Paused | On hold, Deprioritized | out | 17 (14 Deprioritized, 3 On hold) |

358 unarchived grants in all. Ended, Rejected and Paused share the bucket `out`; they are told apart only by the status name. The grant page header's status dropdown is coloured by these stages, one colour each.

**Colours.** Every flag carries a severity: red (rank 3), amber (rank 2) or info (rank 1), set in `compliance.py:179` (`SEV_RANK`). The Issues counts on Giving, the account page and the grant page keep red and amber only: `apps_script/modules/issues.js:26` drops anything below rank 2. So an info flag is computed and then thrown away. That is what "hidden" means below.

**Issues buckets.** The red and amber flags are summed into three counts everywhere they show (`issues.js:19`, `_issueBucket`): Documents missing (family `docs`), Reports overdue (family `reporting` with "overdue" in the label) and Other issues (everything else). An AI concern and an account-level overdue report are counted once per account, not once per grant.

**The row rating** on Giving (red / amber / ok) is a separate rule, `compliance.health()` at `compliance.py:306`. Red needs a report tied to this grant and overdue, or an AI concern that is itself red, or amber-or-worse flags in two different paperwork families at once. A renewal flag and an amber concern never count toward "two families". Every new flag below has to say which family it joins, or this rating will change without anyone deciding it.

**Counts.** "Fires on" is the number of live, unarchived grants the flag is raised on today. Each count is marked:

- **R** (reproduced): the owning function's rule, written as SQL against the live CRM and checked against the code line cited.
- **E** (estimate): the rule could not be reproduced exactly in SQL (gift matching, AI overrides, a fingerprint). The note says what was left out and which way it errs.
- For a proposed flag the count is what it **would** fire on under the rule written here.

Counts are aggregates only. No grant, donor or person is named here.

## Decisions for Akshay

These are the calls the build needs before it starts. The detail behind each is further down.

1. **The "fields to fill for this stage" flag cannot use board 4's field list as it stands.** Every Cultivation grant (92 of 92) and every Pipeline grant (40 of 40) would fire, because submission deadline and decision date are blank on all but a handful of grants, and 81 of 82 Committed grants would fire because Ops POC and Reserves and surplus are mostly blank. A short "core" list (below) fires on 51 Cultivation, 11 Pipeline and 44 Committed grants. Pick the core list, or retire the two date fields first.
2. **Line over its line budget: which lines count.** Under the plain rule (year-end above the line budget) it fires on 33 of the 51 Committed grants the Budget pull carries. The Budget app already has its own definition, FLAG = a line over on a grant whose donor holds us to line items (`line_item_adherence` = Yes). That fires on 18. Recommend the Budget app's definition, so the two systems agree.
3. **FR line check not done: amber now, or amber after a date.** Making it amber turns 47 of 82 Committed grants amber on day one: every AF India grant the pull carries, because no FR check has been recorded yet. Recommend amber from a date FR agrees to (say 15 Jan 2027), info until then.
4. **Renewal not started is already noisy: 42 of 82 Committed grants, 16 of 21 AF USA.** The six-month window (`RENEW_WINDOW_DAYS = 183`) catches most AF USA calendar-year grants and every AF India grant ending 31 Mar 2027. Decide the window (three months?) and whether AF USA transfer grants are exempt by default. The new "renewal ask not sent" flag adds a second clock on the same event: all 18 Renewal-due asks renew a grant ending within 120 days, so all 18 would turn red together at the end of January under the proposed 60-day rule.
5. **No comms plan and missing documents: needed or not, by default.** No comms plan fires on 57 of 82 Committed grants (18 of 21 AF USA). No MoU fires on 37 (15 AF USA). Both are only useful with the proposed "Not needed" switch, and with admin defaults by kind of grant (AF USA transfers in particular) set before launch, or they bury the rest.
6. **No contact for 30+ days: one threshold, not two.** Giving already turns "Days since last interaction" amber past 90 days. The proposal adds a flag at 30 days (18 of 82 Committed grants). Keep one number for both places.

7. **Which clears close a linked task.** A flag can vanish without anything being fixed: the grant moves to Ended, the Budget app can't be read, or a date window passes. Recommend closing a linked task only when the rule ran and found the problem fixed, with a note naming the edit that fixed it. Clears with no edit behind them (a projection moving, the AI dropping a concern) only mark the task "flag cleared: check". See "Two rules for every flag".

8. **One severity scale, or two.** Flags carry red, amber or info today. The field-and-flag register scores every flag 1 to 5 by what it blocks: 5 money or a donor obligation already lost or breached (REP-OVERDUE), 4 money at risk (BUD-NONE), 3 a compliance gap with no breach yet (DOC-MOU), 2 a process gap (FR-UNCHECKED), 1 data hygiene (FIELDS-STAGE). Decide whether the 1–5 score replaces the colours, sets them (5 and 4 red, 3 and 2 amber, 1 info), or stays a sorting aid in the register only.

Smaller calls are listed under "Problems found" at the end.

## Two rules for every flag (decided 19 Dec)

### Every switch-off carries a note

Every "Not needed" and every "Don't flag" needs a note, and the switch can't be saved without one. The note stays visible on the row with who set it and when. Turning the switch back on keeps the old note in the history. A switched-off flag leaves both the Issues counts and the row rating (Problem 7), and the row shows a grey line: "Switched off by ‹who›, ‹date›: ‹note›".

Three switches exist today, and two of them break the rule:

- **Not renewing** (`grants.no_renewal`, `grant_renewals.py:131`) stores only "1". There is no note, and who set it is recorded only in the change log.
- **Dismissing an AI concern** until a date stores the date and no note (`summaries.py:756`). Resolving a concern stores the AI's own headline and reason (`concern_resolutions`), not the person's note.
- **Cancelling a report** already needs a reason (`proof_note`, `compliance.py:593`), so it meets the rule as it stands.

### What has to be stored

Nothing today stores a per-grant, per-flag switch-off, or a per-document "Not needed" with a note. The build needs:

| Store | Fields (all TEXT, upgrade-only) | What it holds |
| --- | --- | --- |
| `flag_suppressions`, a new table | suppression_id, grant_id, account_id, flag_code, item, kind, note, until, set_by, set_at, lifted_by, lifted_at, lift_note | Every Don't flag and every Not needed. `item` names the document, field or payout row it covers, or is blank for the whole flag. `kind` is "dont_flag" or "not_needed". `note` is required. `until` is optional. A row is never deleted: lifting a switch fills the `lifted_*` fields, so the history of who switched what off stays. Not renewing moves in here too (flag REN-NOTSTARTED, kind not_needed) instead of growing its own note columns. Nothing to migrate: no_renewal is "1" on 0 live grants (R). |
| `flag_defaults`, admin settings by kind of grant (a table, or `org:` config) | entity, donor_type, flag_code, item, note, set_by, set_at | For example "AF USA transfers: MoU not needed, signed in the US". On the row it reads "Not needed (default for ‹kind›): ‹note›". One grant can override a default, again with a note. |
| `tasks` (existing table), new columns | flag_code, flag_item, close_note, closed_by, closed_at | The link from a task to the flag that spawned it, and the note it closed with. Today `tasks` has `grant` but no link to a flag and no close note (`webdb.py:80`). |

### Flags and tasks are separate

A flag is the CRM noticing something. A task is a person's to-do. Any flag can spawn a linked task (+ Task). When the flag clears, or is switched off, the linked task closes itself with the same note.

This works under four conditions. Without them it closes tasks nobody finished.

1. **Close a task only when the rule ran and found the problem fixed, not when the flag stopped being worked out.** Flags are computed each time a page is read, and nothing stores them. A flag can disappear for reasons that are not a fix:
   - The grant leaves Committed (`compliance.py:220`). Moving a grant to Ended drops every flag on it, so every linked task would close (Problem 2).
   - The Budget app can't be read. The budget rules then switch off for every grant (`grant_guards.py:363`), and every BUD-NONE task would close at once.
   - A date window passes. SUBMIT-SOON stops firing once the deadline is past, with no proposal ever sent.
   - A flag turns into another one. REP-SOON becomes REP-OVERDUE, and FR-UNCHECKED becomes FR-CHANGED. The task should carry over to the new flag, not close.

   So each rule must report "checked, clear" separately from "not checked". `flags()` cannot do that today: it returns only what fires.
2. **The auto-close note says what fixed it**, taken from the change log, for example "MoU link added by ‹who› on ‹date›". This is the reconcile rule from PR #55 (an auto-close needs proof that the thing was done) applied to flags. A flag clearing is a fact in the CRM's own data, not a model's reading of a message, so it meets that bar, provided condition 1 holds. Some flags clear with no edit behind them: a projection moves, or the AI stops raising a concern. Decide whether those close the task, or only mark it "flag cleared: check".
3. **Flapping reopens, it does not multiply.** Some flags cross their line back and forth: BUD-UNDER near its ₹1,000 tolerance, line projections that move with every daily pull, and CONTACT-30, which a meeting clears and which comes back 30 days later. When a cleared flag fires again, the same task reopens, with its history visible. There is one open task per grant, flag and item.
4. **Closing the task does not clear the flag.** If someone marks the task done while the flag still fires, the work was not enough, and the flag stays. That person should be asked to choose: mark it done anyway, or Don't flag with a note.

Three things already have a task, so their flags should link to it rather than make a second one:

- **Reporting flags.** Each reporting row already shows on Tasks from two weeks before its date (`webdb.py:110`, `server.getTodos`), and it is marked done with proof. On REP-OVERDUE, REP-OVERDUE-ACCT and REP-SOON, + Task should open that row.
- **CONCERN.** Tasks has a Concern tab, and a concern is resolved there with `resolveConcern` (`concern_tasks.py:97`). Link to it as well.
- **Reconcile's nightly tasks** are a separate list: a parquet file written by `reconcile.py`, not the `tasks` table. A flag-spawned task is a `tasks` row, so reconcile never closes it, and its completion guard from PR #55 does not apply to it. The flag's own close (condition 2) is that task's guard.

### How each flag clears

| Flag | Clears by itself when | Switch-off (note required) | + Task |
| --- | --- | --- | --- |
| REP-OVERDUE, REP-OVERDUE-ACCT | the report is marked done with a proof link, or its date moves | Cancel the report, with a reason (stored today) | opens the reporting row, which is the task |
| REP-SOON | the report is done; once its date passes it becomes REP-OVERDUE | none | the reporting row; it carries over |
| REP-NODATES | a reporting row or series is added | Don't flag ("donor asks for no reports") | new task |
| DOC-NEEDED (today DOC-MOU, DOC-BUDGET) | the link is added | Not needed, per document; or an admin default by kind | new task |
| REN-NOTSTARTED | a renewal is started or linked | Not renewing (today stores no note) | new task |
| BUD-NONE | the grant is budgeted in the Budget app | Don't flag | new task; not closed while the Budget app can't be read |
| BUD-OVER, BUD-UNDER | the two figures agree within ₹1,000 | Don't flag | new task; reopens if they drift apart again |
| FR-UNCHECKED, FR-CHANGED | FR records a verdict | none: recording the verdict is the action | new task for FR; carries over from unchecked to changed |
| FR-DIFFERS | the verdict changes to matches | Don't flag | new task |
| CONCERN | resolved on Tasks or on the account page | Dismiss until a date (today stores no note) | the Concern tab entry is the task |
| PAY-OVERDUE | a gift is linked, or `received_on` is set | Don't flag ("paid into the AF USA account") | new task |
| BUD-LINE-OVER | money moved between lines, or the projection cut | Don't flag ("donor approved the reallocation") | new task; reopens |
| BUD-UNSPENT | the projection reaches the funds, or the rule changes | Don't flag ("carry-over agreed in writing") | new task; reopens |
| CONTACT-30 | an email from them, or a meeting held | Don't flag; or an AF USA default | new task; reopens 30 days later |
| COMMS-NOPLAN | a deliverable, ask or engagement is added | Not needed; or an AF USA default | new task |
| FIELDS-STAGE | every listed field is filled | Not needed, per field | one task for the grant; stays open until every field is filled or marked Not needed |
| DECISION-PASSED | the status moves on, or the date moves | Don't flag | new task |
| RENEWAL-ASK-LATE | the ask moves past Renewal due | Don't flag | new task |
| SUBMIT-SOON | the proposal link is added | Don't flag | new task; must not close just because the deadline passed |

## The catalogue at a glance

Colour is today's, then the proposed one where it changes. "In Issues" says whether it counts in the Issues totals today.

| Code | What the user sees | Colour | Stages | Box on the grant page | In Issues today | Fires on, 19 Dec | Status |
|---|---|---|---|---|---|---|---|
| REP-OVERDUE | "‹Report› overdue" | red | Committed | Reporting | yes | 7 (R) | existing |
| REP-OVERDUE-ACCT | "‹Report› overdue (account-level)" | amber | Committed | Reporting | yes, once per account | 0 (R) | existing |
| REP-SOON | "‹Report› due in Nd" | amber | Committed | Reporting | yes | 6 (R) | existing |
| REP-NODATES | "No reporting dates" | info → amber | Committed | Reporting | no (hidden) | 5 (R); 38 under the wider rule | hidden; proposed: surface |
| DOC-MOU | "No MoU" | amber | Committed | Documents | yes | 37 (R) | existing; proposed: becomes DOC-NEEDED |
| DOC-BUDGET | "No budget doc" | amber | Committed | Documents | yes | 30 (R) | existing; proposed: becomes DOC-NEEDED |
| REN-NOTSTARTED | "Renewal not started" | amber | Committed | Details › Renewal | yes | 42 (R) | existing |
| BUD-NONE | "No budget" | red | Committed, AF India | Budget and utilisation | yes | 13 (R) | existing |
| BUD-OVER | "Budget mismatch · ₹X over" | red | Committed, AF India | Budget and utilisation | yes | 3 (R) | existing |
| BUD-UNDER | "Under-allocated · ₹X" | amber | Committed, AF India | Budget and utilisation | yes | 13 (R) | existing |
| FR-UNCHECKED | "Line budget not checked" | info → amber | Committed, AF India | Budget and utilisation | no (hidden) | 47 (R) | hidden; proposed: surface |
| FR-CHANGED | "Line budget changed since FR check" | amber | Committed, AF India | Budget and utilisation | yes | 0 (R) | existing |
| FR-DIFFERS | "Line budget differs from MoU" | amber | Committed, AF India | Budget and utilisation | yes | 0 (R) | existing |
| CONCERN | "Donor: ‹headline›" | red or amber | Committed | AI read | yes, once per account | up to 22: 4 red, 18 amber (E) | existing |
| PAY-OVERDUE | "Payout overdue" | none → red | Committed | Committed and received | no (a pill in the schedule only) | about 8 (E) | proposed |
| BUD-LINE-OVER | "‹Line› over its line budget" | none → amber, red at year end | Committed, AF India | Budget and utilisation | no (red % in the table only) | 33, or 18 on adherent grants (R) | proposed |
| BUD-UNSPENT | "‹₹X› unspent at year end, rule is Full utilisation" | none → amber | Committed, AF India | Budget and utilisation | no (box text only) | 13 (R) | proposed |
| BUD-OVERSPEND | "Projected to overspend by ₹X" | box only, red | Committed, AF India | Budget and utilisation | no | 19 (R) | box-only today; not in the proposal (see Problems) |
| CONTACT-30 | "No contact for N days" | none → amber | Committed | Meetings | no | 18 (R) | proposed |
| DOC-NEEDED | "‹Document› missing" | amber | Committed | Documents | n/a | 37 to 45, by which documents are Needed (R) | proposed |
| COMMS-NOPLAN | "No comms plan" | none → amber | Committed | Comms | no | 57 (R) | proposed |
| FIELDS-STAGE | "N fields to fill for this stage" | none → amber | Cultivation, Pipeline, Committed | Details | no | full list: 92 / 40 / 81; core list: 51 / 11 / 44 (R) | proposed |
| DECISION-PASSED | "Decision was due ‹date›; still ‹status›" | none → amber | Pipeline | Details | no | 0 (R) | proposed |
| RENEWAL-ASK-LATE | "Current grant ends ‹date›; ask still at Renewal due" | none → red under 60 days | Pipeline (Renewal due) | Details › Renewal | no | 0 today; 18 by end of January (R) | proposed |
| SUBMIT-SOON | "Due ‹date›; Documents › Proposal is empty" | none → amber | Cultivation | Documents | no | 0 (R) | proposed |

Warnings that are not flags, drawn straight on a page, are listed in their own section further down (account clean-up, overdue tasks, Giving's age columns, the disbursement pills).

## Flags that exist today

All of these come out of one function, `compliance.flags()` at `compliance.py:213`. It returns nothing at all unless the grant's status is exactly "Approved" or "Signed" (`compliance.py:220`), so every flag in this section fires on Committed grants only.

### REP-OVERDUE: report overdue (grant)

- **Rule.** An open `reporting_timelines` row tied to this grant whose deadline is before today. Open = status not done, dismissed or cancelled (`task_states.py:22`). `compliance.py:237`.
- **Colour.** Red. The only flag that makes a row red on its own (`compliance.py:318`).
- **Exceptions.** None by entity.
- **Box.** Reporting. Issues bucket: Reports overdue.
- **Clears when** the row is marked done (a proof link is required, `compliance.py:565`), cancelled with a reason, or its date moves.
- **Don't flag.** No. An overdue report is a real obligation; the fix is done or cancelled with a reason, which already leaves a record.
- **Fires on** 7 grants, all AF India (R).

### REP-OVERDUE-ACCT: report overdue, account-level

- **Rule.** As above, but the row hangs off the account with no grant. It is shown against every committed grant of that account. `compliance.py:241`.
- **Colour.** Amber, so one untied row cannot redden a whole donor.
- **Box.** Reporting. Counted once per account in Issues (`issues.js:27`).
- **Clears when** done or cancelled, or tied to a grant (then it becomes REP-OVERDUE).
- **Fires on** 0 (R): there are no open, overdue account-level rows today.

### REP-SOON: report due within 14 days

- **Rule.** An open row (grant or account-level) due today or within `REPORT_SOON_DAYS` = 14 days. `compliance.py:180`, `compliance.py:244`. The same 14 days as the Tasks page.
- **Colour.** Amber. Issues bucket: Other issues.
- **Clears when** done, or once it passes and becomes overdue.
- **Don't flag.** No: it is a reminder that ends by itself.
- **Fires on** 6 grants: 5 AF India, 1 AF USA (R).

### REP-NODATES: no reporting dates (hidden)

- **Rule.** No open reporting rows for the grant or its account, AND the grant names a reporting cadence (`reporting_frequency`, or one of the four per-cadence date fields). `compliance.py:247`, cadence from `_cadence` at `compliance.py:74`.
- **Colour.** Info. Dropped from Issues by `issues.js:26`.
- **Fires on** 5 grants today (R).
- **Dead cadence fields.** Four of the cadence fields `_cadence` reads (`monthly_report_date`, `quarterly_report_date`, `half_yearly_report_date`, `annual_report_date`) have had no writer since the cash-flow sheet sync was retired; only `reporting_frequency` can still be edited. A rebuilt rule should read `reporting_frequency` and the reporting rows, not the four dead columns.
- **Proposed.** Surface as amber on signed grants. **But the rule matters more than the colour:** 38 of 82 Committed grants have no open reporting rows at all (21 AF India, 17 AF USA), and 33 of those also name no cadence, so today's rule never sees them. Decide whether the new flag is "cadence named but nothing scheduled" (5) or "signed and nothing scheduled" (38). The second needs AF USA exempt by default, since most AF USA grants report nothing on a schedule.
- **Clears when** a reporting row or series is added. "Don't flag" with a reason fits here ("donor asks for no reports").

### DOC-MOU and DOC-BUDGET: missing documents

- **Rule.** `mou_link` blank ("No MoU") or `budget_link` blank ("No budget doc"). Only these two, the list `GIVING_DOCS` at `compliance.py:182`. The Agreements page (`compliance.py:33`) checks four: MoU, Proposal, Budget, Reports.
- **Colour.** Amber. Issues bucket: Documents missing.
- **Exceptions.** None. AF USA grants are flagged like any other.
- **Box.** Documents.
- **Clears when** the link is added.
- **Fires on** No MoU 37 (22 AF India, 15 AF USA); No budget doc 30 (16, 14) (R). Either one: 39 grants.
- **Proposed.** Replace with DOC-NEEDED (below).

### REN-NOTSTARTED: renewal not started

- **Rule.** Committed, `end_date` within `RENEW_WINDOW_DAYS` = 183 days of today or already past, no live grant has `renews_grant_id` pointing at it, and `no_renewal` is not "1". `grant_renewals.py:24`, `grant_renewals.py:53`; raised at `compliance.py:272`.
- **Colour.** Amber. Family `renewal`, which never counts toward a red row.
- **Box.** Details › Renewal. Giving also shows it as amber text in the Pipeline's faint rows (`apps_script/modules/giving_sheet.js:230`).
- **Clears when** Start renewal (creates the linked renewal), a renewal is linked by hand, or Not renewing is marked.
- **Don't flag.** Not needed: "Not renewing" already is the switch. Under the 19 Dec rule it must carry a note, which it cannot store today (see "Two rules for every flag").
- **Fires on** 42 grants: 26 AF India, 16 AF USA (R). 10 of them have already passed their end date but are still Approved or Signed (3 AF India, 7 AF USA).

### BUD-NONE: no budget

- **Rule.** Committed, not AF USA, and the Budget app holds no line items for the grant's code (`grant_allocations`, any year, any measure). `grant_guards.budget_gap` at `grant_guards.py:203`, scope from `owes_budget` at `grant_guards.py:186`; wrapped by `grant_budget_flags.flags` at `grant_budget_flags.py:76`.
- **Exceptions.** AF USA is exempt (`grant_guards.py:183`): the Budget app budgets AF India only. A flexible grant is NOT exempt; it may budget in one "General Funds" line. If the Budget app cannot be read at all, the rule switches off rather than flagging everything.
- **Colour.** Red (`compliance.py:280`).
- **Box.** Budget and utilisation.
- **Clears when** the grant is budgeted in the Budget app under its code.
- **Fires on** 13 of 61 Committed AF India grants (R).

### BUD-OVER and BUD-UNDER: Budget app and CRM disagree

- **Rule.** For a grant that owes a budget and has one: the Budget app's FY27 Committed total for the code, minus the CRM's funds available for FY27 (`fy27_amount` + `fy27_carry`, `server._funds_available` at `server.py:7845`). More than ₹1,000 over is "Budget mismatch · ₹X over"; more than ₹1,000 under is "Under-allocated · ₹X". `TOLERANCE` at `grant_budget_flags.py:43`, rule at `grant_budget_flags.py:98`.
- **Colour.** Over is red, under is amber (`compliance.py:280`).
- **Exceptions.** AF USA exempt, as BUD-NONE.
- **Box.** Budget and utilisation. Today the box shows a grey sentence when the two differ (`apps_script/modules/grant_budget.js:51`); the proposal turns that into an amber line in the box. That is display only and adds no new flag.
- **Clears when** the Budget app's lines are fixed (over), or the rest of the grant is allocated (under).
- **Fires on** over 3, under 13 (R). 32 of the 48 budgeted AF India Committed grants agree within ₹1,000.

### FR-UNCHECKED, FR-CHANGED, FR-DIFFERS: FR's check of the line budgets

- **Rule.** For a Committed grant whose Committed line budgets are in the daily Budget pull: no verdict recorded is "unchecked"; a verdict recorded on different lines than today's (a fingerprint of the lines) is "changed"; a verdict of "differs" is "differs". "matches" and "no document" raise nothing. `budget_utilisation.check_state` at `budget_utilisation.py:253`, `check_for` at `budget_utilisation.py:277`; raised at `compliance.py:287`.
- **Colour.** Unchecked is info (hidden, by decision on 18 Dec, `compliance.py:284`). Changed and differs are amber.
- **Exceptions.** AF USA grants are not in the pull, so never fire.
- **Box.** Budget and utilisation (the FR check panel, `grant_budget.js:75`).
- **Clears when** FR records a verdict on the grant page; "differs" needs a note saying what differs.
- **Fires on** unchecked 47 (every AF India Committed grant the pull carries); changed 0; differs 0 (R). No verdict has been recorded on any grant yet, so changed and differs are zero by construction.
- **Proposed.** Surface unchecked as amber. See decision 3.

### CONCERN: the AI read of the donor's channel

- **Rule.** The account's AI summary carries a concern of level red or amber, not dismissed, and not resolved by the team (`concern_tasks.live` at `concern_tasks.py:51`; the concern itself is chosen in `summaries._concern` at `summaries.py:682`). It rides on one grant if it is about that grant, or on every committed grant of the account if it is about giving in general (`compliance.py:254`).
- **Colour.** Whatever the AI set, red or amber. Only a red concern can make a row red.
- **Box.** AI read. Counted once per account in Issues.
- **Clears when** marked done on Tasks (Concern tab), resolved on the account page, or dismissed until a date.
- **Don't flag.** It already has its own dismiss-until. Under the 19 Dec rule a dismissal must carry a note, which it cannot store today.
- **Fires on** up to 22 Committed grants: 4 red, 18 amber (E). The estimate reads the latest summary's concern and dismissal; it does not apply concerns the team closed on the Tasks page, so it errs high.

## Warnings that are not flags today

These paint amber or red on a page but never enter the flag list, so they never count in Issues and never colour a Giving row. A warning that a proposed flag would replace carries that flag's id; the rest carry a W- id, shared with the field-and-flag register.

| Id | Where | What it shows | Rule and owner | Fires on, 19 Dec |
|---|---|---|---|---|
| PAY-OVERDUE (proposed) | Grant page, Committed and received | "Due" pill (rose) on a payout; "Part received" (amber) | `grant_disbursements.schedule` at `grant_disbursements.py:182`: due date passed, not received, linked gifts do not cover it. Payouts due before 1 Apr 2026 carry no status (`grant_disbursements.py:52`). | about 8 grants, 10 payouts (E) |
| W-SCHEDULE-MISMATCH | Grant page, Committed and received | "Scheduled ₹X of ₹Y committed" in amber | `apps_script/modules/grant_disbursements.js:49`: the schedule's total differs from the grant's budgeted amounts by more than 0.5% | not counted |
| BUD-UNSPENT (proposed) | Grant page, Budget and utilisation | "₹X projected unspent at year end … Full utilisation, so unspent money is lost" (amber box) | `grant_budget.js:47`: year-end (actuals + projection) below 100% of funds and the rule says Full utilisation | 13 (R) |
| BUD-OVERSPEND | Grant page, Budget and utilisation | "Projected to overspend by ₹X" (red box) | `grant_budget.js:50`: year-end above 100% of funds | 19 (R) |
| BUD-LINE-OVER (proposed) | Grant page, Budget and utilisation | Red % on a line item | `grant_budget.js:57`: a line's year-end above 100% of its line budget | 33 grants (R) |
| W-GRANT-INCOMPLETE | Account page, Issues list | "Missing on the grant: …" (amber dot) | `server.py:4542`, from `_grant_completeness` at `server.py:2954`: any of amount, currency, term, cost centre, the four document links, MoU summary blank | 326 of 358 live grants; 54 of 82 Committed |
| W-NO-GRANT-RECORD | Account page, Asks and grants | "This account has received gifts but has no grant record" (amber banner) | `server.py:4558`: a non-individual account with gifts and no live grant | not counted |
| W-TASK-OVERDUE | Account and grant pages, Tasks | An overdue open task's date in red | getTodos, `issues.js:79` | 190 overdue open tasks across 57 accounts |
| W-DAYS-SINCE-90 | Giving sheet | "Days since" last interaction, amber past 90 | `giving_sheet.js:274`; last interaction = later of the last email from them and the last meeting held, `giving_history.py:157` | 0 Committed grants past 90 (8 show "never") |
| W-IN-STAGE-90 | Giving sheet | "In stage since", amber past 90 days | `giving_sheet.js:280`; days since the status last changed, `giving_history.py:145` | 53 Cultivation, 6 Pipeline |
| W-NEXT-STEP-NONE | Giving sheet | "Next step: none" (amber) | `apps_script/modules/cultivation.js:24`: no open task on the account | not counted |

The account page's own Issues count includes the "Missing on the grant" rows (`account_page.js:90`), so it does not equal the Giving count for the same account, against the comment that says they agree.

### Account and contact warnings (outside this catalogue)

This catalogue covers grants. These warnings sit on accounts, contacts or settings pages. They are listed so the ids stay shared with the field-and-flag register; no rules or counts for them were checked here.

| Id | Where | Owner |
|---|---|---|
| W-DUPLICATE | Settings › Duplicates | `server._find_duplicates` |
| W-LOC-REVIEW | Accounts and contacts whose location needs review | `loc_review` = "1" |
| W-KB-CLEANUP | Accounts with an incomplete knowledge base, and their "KB cleanup" tasks | `accounts.kb_status` = kb_incomplete; `flagKbGaps` |
| W-REPORT-NO-OWNER | Compliance tracker, "No owner" tile | a blank account FR POC |
| W-RECEIPT-NO-EMAIL | Bank reconciliation, receipt queue | `bank_recon.js:_rqToCell` |
| W-MAIL-STATUS | Contacts unsubscribed or cleaned from mail | the contact's mail status |
| W-NEEDS-BADGE | The needs badge counts | `getNeedsCounts` |

## Proposed flags

### PAY-OVERDUE: payout overdue

- **Rule.** A disbursement row with status `due` from `grant_disbursements.schedule()`: due date on or after 1 Apr 2026 and passed, `received_on` blank, linked gifts do not cover it. Reuse that function; do not restate it.
- **Colour.** Red, as proposed. Family: a new `money` family, or `budget`. Decide, because it changes the row rating.
- **Stages.** Committed. A grant that ended with a payout still due is also worth flagging: decide whether Ended is in.
- **Box.** Committed and received.
- **Clears when** a gift is linked to the grant, or `received_on` is set on the row.
- **Don't flag.** Yes, with a reason ("donor paid into the AF USA account").
- **Fires on** about 8 grants, 10 payouts (E). Method: past-due rows not covered by the total of gifts linked to the grant, laid over the rows in schedule order. It skips the code's exact-amount matching and currency conversion. Bounds: 5 grants have a past-due payout and no linked gift at all; 22 have a past-due payout with no `received_on`. **Caution:** the module says the status is "a pointer, not reconciliation: most gifts are not linked to a grant yet". Red on a pointer will mostly mean "nobody linked the gift". Amber until gift-linking is routine may be fairer.

### BUD-LINE-OVER: a line over its line budget

- **Rule.** In the daily Budget pull, a line whose actuals + projection exceed its line budget (`grant_budget.js:16`, `_gbOver`, rounded % above 100). Proposed amber, red if the year-end figure is over.
- **Stages.** Committed, AF India (AF USA is not in the pull).
- **Box.** Budget and utilisation.
- **Fires on** 33 of the 51 Committed grants in the pull on year-end; 23 on actuals alone; 30 over by more than 10%. 18 of the 33 are grants where `line_item_adherence` = Yes (R). Separately, 34 grants have a line with spend and no line budget at all.
- **Recommendation.** Use the Budget app's own definition (a line over on a grant whose donor holds us to line items). Do not invent a second one. See decision 2.
- **Clears when** the Budget app moves money between lines, or the projection is cut. "Don't flag" with a reason (donor approved the reallocation).

### BUD-UNSPENT: unspent at year end under Full utilisation

- **Rule.** Year-end (actuals + projection, from the pull) below 100% of the CRM's FY27 funds available, and `utilisation` = "Full utilisation". This is the amber box at `grant_budget.js:47`, promoted to a flag.
- **Stages.** Committed, AF India.
- **Fires on** 13 (R); 10 if a 5% margin is allowed. 31 Committed grants have the Full utilisation rule; 37 have no rule set, so they can never fire.
- **Clears when** the projection reaches the funds, or the rule changes. "Don't flag" with a reason (donor agreed a carry-over in writing).

### CONTACT-30: no contact for 30+ days

- **Rule.** The account's last interaction (the later of the last email from them and the last meeting held, `giving_history.py:157`) more than 30 days ago, or none on record, on a signed grant.
- **Colour.** Amber. Scope: account, shown on each Committed grant.
- **Box.** Meetings.
- **Fires on** 18 Committed grants on 18 accounts: 13 AF India, 5 AF USA (R). 8 of them have no interaction on record at all. Note the activity feed keeps only each account's last ten emails, so "never" can mean "not in the feed".
- **Duplicate.** Giving's "Days since" turns amber at 90. Pick one threshold (decision 6). The canvas suggests AF USA be switched off as a kind ("the US board keeps in touch"): that is 5 of the 18.

### DOC-NEEDED: a needed document is missing

- **Rule.** Replaces DOC-MOU and DOC-BUDGET. Each of the four documents (MoU, Proposal, Budget, Reports) is Needed or Not needed (with a reason). A blank link on a Needed one is a flag.
- **Fires on** with all four Needed: 45 Committed grants (27 AF India, 18 AF USA). With today's two: 39. MoU alone: 37 (R).
- **Admin defaults matter.** Without "Not needed" set by kind (AF USA transfers have no Indian MoU or budget doc), launch is noisier than today, not quieter.
- **A seed for MoU "Not needed".** `mou_status` = "No MoU" on 14 live grants, 9 of them Committed, and all 9 have no MoU link (R). Those 9 can start as MoU Not needed, with the note "MoU status says No MoU" and the import named as the setter, for FR to confirm.

### COMMS-NOPLAN: no comms plan

- **Rule.** A Committed grant with no quarterly deliverables (`comms_q1`–`comms_q4`), no comms ask, and no `comms_engagements` row.
- **Fires on** 57 of 82 Committed grants: 39 AF India, 18 AF USA (R). The comms cadence field is blank on 79 of 82.
- **Recommendation.** Only with "Not needed" and an AF USA default. Otherwise it is noise (decision 5).

### FIELDS-STAGE: fields to fill for this stage

- **Rule.** The grant's stage needs a set of fields (board 4, the "Show" column for that stage). Any blank one is one amber flag listing them by name.
- **Board 4's full list** fires on 92 of 92 Cultivation, 40 of 40 Pipeline and 81 of 82 Committed grants (R). The fields that cause it: submission deadline (blank on all 92 Cultivation grants), decision date (blank on 39 of 40 Pipeline grants), likelihood (blank on 90 Cultivation, 35 Pipeline grants), Ops POC (blank on 63 Committed), Reserves and surplus (blank on 72 Committed).
- **A core list** that works today:
  - Cultivation: FR POC, donor type, currency and entity. Fires on 51 of 92, nearly all for a missing FR POC (48).
  - Pipeline: term, FR POC, an amount for FY27–FY29, and for Renewal due the grant it renews. Fires on 11 of 40.
  - Committed: term, FR POC, FC/NFC, and on AF India the four money terms (cost centres, flexibility, line-item adherence, utilisation rule). Fires on 44 of 82.
- **Duplicate.** The Committed list overlaps the account page's "Missing on the grant" (`_grant_completeness`). Merge them: one list of required fields per stage, used by both.
- **Clears** field by field. "Don't flag" per field, not for the whole flag.

### DECISION-PASSED and SUBMIT-SOON

- **DECISION-PASSED.** Pipeline, `decision_date` set and in the past. Fires on 0 (R): only 1 Pipeline grant has a decision date at all.
- **SUBMIT-SOON.** Cultivation, `app_deadline` within 7 days and no proposal link. Fires on 0 (R): no Cultivation grant has a submission deadline.
- **Both are dead until their field is filled.** Either make the field required for the stage (and accept FIELDS-STAGE noise) or retire field and flag together, as board 4 already suggests. A task with a due date does the same job.

### RENEWAL-ASK-LATE: renewal ask not sent, current grant ends soon

- **Rule.** A grant at Renewal due whose renewed grant (`renews_grant_id`) ends within 60 days. Red.
- **Fires on** 0 today. All 18 Renewal-due asks are linked to the grant they renew, and all 18 of those end within 120 days (R), so all 18 turn red at once around the end of January 2027.
- **Overlap.** REN-NOTSTARTED covers the old grant until a renewal is started; this covers the new ask after. They do not fire together on the same pair. Consider amber at 90 days and red at 30, so the warning arrives in two steps.

## Stage × flag matrix

Which flags can fire at each stage. ● fires today · ○ proposed · blank never.

| Flag | Cultivation | Pipeline | Committed | Ended | Rejected | Paused |
|---|---|---|---|---|---|---|
| REP-OVERDUE, REP-OVERDUE-ACCT, REP-SOON | | | ● | | | |
| REP-NODATES | | | ● hidden → ○ | | | |
| DOC-MOU, DOC-BUDGET → DOC-NEEDED | | | ● → ○ | | | |
| REN-NOTSTARTED | | | ● | | | |
| BUD-NONE, BUD-OVER, BUD-UNDER (AF India) | | | ● | | | |
| FR-UNCHECKED (AF India) | | | ● hidden → ○ | | | |
| FR-CHANGED, FR-DIFFERS (AF India) | | | ● | | | |
| CONCERN | | | ● | | | |
| PAY-OVERDUE | | | ○ | ○ if decided | | |
| BUD-LINE-OVER, BUD-UNSPENT (AF India) | | | ○ | | | |
| CONTACT-30 | | | ○ | | | |
| COMMS-NOPLAN | | | ○ | | | |
| FIELDS-STAGE | ○ | ○ | ○ | | | |
| DECISION-PASSED | | ○ | | | | |
| RENEWAL-ASK-LATE | | ○ (Renewal due) | | | | |
| SUBMIT-SOON | ○ | | | | | |
| Account clean-up "Missing on the grant" (not a flag) | ● | ● | ● | ● | ● | ● |

### Fields to fill, by stage (from board 4)

"Show" fields per stage on board 4, with how many grants at that stage have each one blank today (R). ✱ marks the proposed core list.

| Field | Cultivation (92) | Pipeline (40) | Committed (82) |
|---|---|---|---|
| Likelihood | 90 blank | 35 blank | not shown |
| Submission deadline | 92 blank | not shown | not shown |
| Decision date | not shown | 39 blank | not shown |
| Term (start and end) | not shown | 10 blank ✱ | 1 blank ✱ |
| FR POC (grant or account) | 48 blank ✱ | 1 blank ✱ | 3 blank ✱ |
| Ops POC | not shown | not shown | 63 blank |
| Donor type | 1 blank ✱ | 0 blank | 1 blank |
| FC / NFC | not shown | 7 blank | 15 blank ✱ |
| Currency and entity | 2 blank ✱ | 0 blank | 0 blank |
| Amount, FY27–FY29 | not shown | 11 blank ✱ | 19 blank (many Committed grants end in FY26 or CY2026) |
| Renews (Renewal due only) | not shown | 0 of 18 blank ✱ | not shown |
| Cost centres (moved to Budget) | not shown | not shown | 24 blank ✱ (AF India) |
| Flexibility | not shown | not shown | 25 blank ✱ (AF India) |
| Line-item adherence | not shown | not shown | 37 blank ✱ (AF India) |
| Utilisation rule | not shown | not shown | 37 blank ✱ (AF India) |
| Reserves and surplus | not shown | not shown | 72 blank |

Ended, Rejected and Paused show fields read-only on board 4, so they get no fields-to-fill flag.

## Problems found

Plain statements; each is a question for the build, not a change made here.

1. **The committed gate is a hand-kept pair.** `compliance.flags()` checks the status against the literal ("Approved", "Signed") at `compliance.py:30` and `compliance.py:220`, and `grant_renewals.py:25` keeps a second copy. Every other page asks `grant_funnel.bucket()`. A committed status added in Settings → Lists, or the legacy "Awarded", gets no flags at all. The redesign should gate on the funnel bucket.
2. **Ended grants are never flagged.** The Compliance tracker keeps an Ended grant's final UC and audit as obligations (`compliance.py:408`), but `flags()` returns nothing for Ended, so an overdue final report would never reach Issues. Zero today; it will not stay zero. The same gate means REN-NOTSTARTED vanishes the day a grant is moved to Ended without a renewal decision: 3 grants ended in the last six months with no renewal and no "Not renewing".
3. **Committed grants past their end date.** 10 grants are still Approved or Signed after their end date (7 AF USA). They keep firing REN-NOTSTARTED. A flag "ended, still marked Committed" would catch status drift; it is not in the proposal.
4. **Grant-level overspend has no flag.** "Projected to overspend" (19 grants) is a red box with no flag behind it. The proposal covers lines but not the grant as a whole.
5. **The account page counts more than Giving.** Its Issues count adds the "Missing on the grant" rows for every grant of the account, Cultivation, Rejected and Paused ones included (326 of 358 live grants are incomplete). The comment in `issues.js` says the numbers agree everywhere; they do not on that page.
6. **AF USA is exempt from the budget rules but not from the others.** No MoU, no budget doc, no comms plan, no reporting dates, renewal not started: each fires on most AF USA grants. The proposed admin default by kind is the right tool; set it before launch.
7. **"Don't flag" needs to say what it does to the row rating.** A switched-off flag should leave the Issues counts and the health rating together, or the colour and the count will disagree. "Two rules for every flag" proposes that it leaves both.

## How the counts were made

Each count is a read-only SQL query on the live CRM (Avanti Data Assistant connector, `crm_query`), 19 Dec 2026, aggregates only. Grants: unarchived (`IFNULL(archived,'') = ''`). Open reporting rows: status not done, dismissed or cancelled. Budget figures: the FY27 daily Budget pull stored in `app_config` (`budget_util:2026-27`, pulled 19 Dec 08:27 IST, actuals through Oct 2026), and `grant_allocations` for FY 2026-27, measure Committed. Funds available: `fy27_amount + fy27_carry`. Estimates (E) are marked where the rule needs gift matching (payouts), the AI summary's resolution history (concern) or a line fingerprint (FR changed).
