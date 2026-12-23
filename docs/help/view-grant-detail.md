# The grant page

One ask, in full — proposal, budget, money by year, term, links, and status. This is where a grant
is worked through its life, and almost everything edits inline.

![A grant detail page](img/grant-detail.png)

## Finding your way around the page

The page is one column of boxes, read top to bottom, with **On this page** beside them. Every box
is open and every field edits in place. How the boxes show flags, and how to switch a flag off
with a note, is in [Flags on the grant page](page:grant-flags).

- **This is a grant.** A purple **Grant** label sits above the name, because a grant is often named
  after its account. [Account pages](page:view-account-detail) have a green **Account** label and
  [contact pages](page:view-contacts) a blue **Contact** one. The browser tab says it too:
  *Scholarships (Grant)*.
- **Getting to the account.** Beside the label is *in <account>*: click the name, or the
  **Open account →** button, to open the donor's account page. **← Back** goes to wherever you came
  from.
- **Merge…**, **📁 Drive** and **Archive** are beside **Open account**. There is no Edit button: every
  field edits where you see it. Two changes ask first, both in **Details**: *Move to another account*
  and *Change code* (see below).
- **The line under the name** gives the status (a menu in its stage's colour, and the only place
  the status shows), entity, grant code, the money committed (and over which years) and
  the end date. The line below gives the **FR POC**, **Ops POC** and **Board POC**; the Board POC
  is the account's, changed on the account page.
- **On this page.** A list on the left of every box, grouped Money, Delivery and Relationship,
  which stays in view as you scroll. A red dot marks a box with an open flag. On a narrow window
  or a phone it is a **Jump to** menu above the boxes instead.
- **Needs attention** comes first: every open flag on the grant, one line each, with **Go ↓** to
  the box where you fix it, and the flags switched off on purpose below. They are the same flags
  counted on [Giving](page:view-giving).
- **Tasks**: this grant's own open tasks. The account's other tasks are on the account page.
  Click a task for its evidence, **Open** and **✓ Done**.
- **Details** comes next, and shows the fields for the grant's stage (see *Details by stage*
  below). Its groups are **Pipeline**, **Term and people**, **Classification**, **Money terms**
  and **Renewal** (on a grant we won, whether a renewal is required, created or not needed; and which
  grant this one renews). The FR POC belongs to the account, so changing it here
  changes it for all of that donor's grants; the Board POC is the account's and read-only here.
- **Then Money** ([Committed and received](page:committed-and-received), with the payout schedule,
  the linked gifts and their receipts; then Budget and utilisation), **Delivery**
  (Documents, Reporting, MoU summary) and **Relationship** (Meetings, Comms plan, Notes, and the
  AI read when there is one).
- **A red box** has an open flag: a red outline, the count in its title and the flags listed at
  its top. A flag someone switched off is a grey line with its note, who and when.
- **Activity log**, the last box, lists who did what on this grant, newest first. See *Activity
  log* below.
- **Actions keep your place.** Marking a report done, reopening or deleting one, saving the
  reporting or meeting form, or marking a meeting held or missed refreshes the page without
  jumping back to the top.

## Details by stage

A lead does not need a cost centre, and a signed grant does not need a submission deadline, so
Details shows the fields that matter at the grant's stage and folds the rest away:

| Stage | Shown | Read-only | Moved to another box |
|---|---|---|---|
| **Cultivation** (lead to concept note) | Likelihood, submission deadline, FR POC, Board POC, grant code, donor type, currency, entity; on a grant that renews another, also term and renewal | | |
| **Pipeline** (Sent, final stages) | Likelihood, decision date, term, FR POC, Board POC, grant code, donor type, FC / NFC, currency, entity, renewal | | |
| **Committed** (Approved, Signed) | Term, FR POC, Board POC, Ops POC, donor type, FC / NFC, currency, entity, renewal, the money terms (cost centres, flexibility, line-item adherence, utilisation rule, reserves and surplus, Budget app link) | Grant code: the Budget app joins on it, so **Change code** beside it asks first | Meeting cadence → **Meetings**; MoU status → **Documents** |
| **Ended** | Term, Ops POC, donor type, FC / NFC, currency, entity, renewal, the money terms | Grant code (**Change code**); FR POC and Board POC, set on the account | MoU status → **Documents** |
| **Rejected, deprioritised or paused** | The reason we lost or passed, donor type, currency, entity | Grant code (**Change code**); FR POC and Board POC, set on the account | |

An AF USA grant never shows the money terms: they belong to the Budget app, which carries AF
India grants only. A grant with no status shows every field.

- **Show all fields** at the bottom of Details lists the fields not used at this stage. A value in
  one of them is **kept**: hiding a field only changes what the page shows, never what is saved.
  The fields there still edit in place.
- The **status** is not in Details: it shows once, in the header.

## Move a grant to another account

Use this when a grant was put under the wrong donor. In **Details**, beside **Account**, click
**Move to another account** and pick the account. Nothing moves yet: the next screen names the grant
and both accounts and lists what will happen. **Move grant** does it.

- **Moves with it:** the grant's tasks (open and closed), the gifts linked to it, its reports,
  meetings, comms items, donor files and switched-off flags. The gifts then count as the new
  account's giving; the screen gives their number and total.
- **Stays:** the old account's contacts, notes and other gifts. The grant keeps its code, amounts,
  payout schedule, dates, documents and Drive folder, so the Budget app still matches it.
- **Changes by itself:** the FR POC and Board POC, which belong to the account, and both accounts'
  stages.

Sometimes the screen says the grant **cannot move yet**, and why:

- A linked gift already has a **receipt** made out to the old donor. A receipt cannot change donor, so
  take the gift off the grant under **Committed and received** first.
- It **renews**, or is renewed by, a grant that would stay behind. Undo the link in **Renewal** first.
- The new account already has a grant of the **same name**, or the old one has two: their tasks would
  mix. Rename one first.
- A linked gift sits on a third account, or either the grant or the new account is **archived**.

The activity log keeps the move, with the old account and what went along. To undo it, move the grant
back. A gift whose contact is not on the new account loses that contact, and moving back does not
restore it.

## Change a grant's code

Until a grant is won, its code edits in place like any field. Once won, click **Change code** beside it.
The Budget app joins on this code: it is how the grant finds its actuals, projections and line items.
The confirmation says whether the Budget app holds the old code or the new one, so you can see if the
figures would go missing. A code another live grant uses is refused. See [Grant codes](page:grant-codes).

## Documents: Needed or Not needed

The **Documents** box lists six documents, one row each: **MoU / grant letter**, **Proposal**,
**Budget**, **Reports**, **KPIs** and the **Drive folder**. Each row has its link (click to add
or change it, ↗ opens it) and whether the grant needs it:

- **Needed**: the MoU, proposal, budget and reports are needed by default. One with no link reads
  *Needed · missing*.
- **Not needed**: some grants will never have one of them (an internal transfer has no proposal).
  Click **Not needed…** on its row, write **why** (the note is required) and **Save**. The row then
  shows the note, who set it and when: *“An internal transfer” · Asha Example, 2026-12-20 · edit ·
  Needed again*. **edit** changes the note; **Needed again** turns it back on and asks why. An admin
  can mark a document not needed for every grant of a kind (*Not needed (default for AF USA)*).
- **Optional**: KPIs and the Drive folder are shown with their link but never counted.

The box's title counts what is needed: **Documents · 2 of 4 needed** means four documents are
needed and two are linked. Marking the MoU or budget document Not needed also clears the grant's
*No MoU* or *No budget doc* flag, with the same note. At Committed and Ended the box also holds
the grant's **MoU status** (the MoU summary stays in its own box).

## What a grant carries

- **Status** — the pipeline stage: Qualified lead → Outreach made → In conversation → Concept
  note → Sent → Final stages of approval → Approved / Signed, plus Grant Complete / Ended,
  Rejected and On hold.
  This single field drives the account's funnel position and the weighted pipeline.
- **Grant code** — a short, human-readable key (e.g. `SMC-ALM`) the budget tool matches on. Required
  when the grant is created, **unique** among live grants, and editable under Classification: in
  place until the grant is won, then through **Change code**, because the Budget app joins on it. A committed grant with no
  budget behind its code gets a banner on this page. See [Grant codes](page:grant-codes).
- **Amounts per year** (`fy26_amount`, `fy27_amount`, …) — what's booked in each year. **What that
  year MEANS depends on the entity:** AF India books on the fiscal year (`fy27` = FY 2026-27), AF
  USA on the **calendar** year (`fy26` = CY 2026). The column labels follow the grant's entity
  everywhere now — a table holding both entities says *FY/CY* rather than picking a side.
- **Term dates**, **entity** (AF India / AF USA), **currency**. An AF USA grant is always in **USD**: the CRM refuses INR on one, because AF USA totals are dollar totals and a rupee amount would be read as dollars.
- **FC / NFC** — whether the money is foreign contribution under FCRA (**FC**) or Indian (**NFC**).
  It is set **on each grant**, because one donor can fund different grants from different pockets
  (an Indian CSR budget and an overseas parent, say). A new grant starts with its account's value,
  and every grant was given its account's value once when this moved (Dec 2026); change it on the
  grant where it differs. The account page shows its grants' values rolled up — **FC + NFC** when
  they differ.
- **Cost centres** — the budget line items this grant funds (drives
  [Cost Centres](page:view-cost-centres)).
- **Line-item adherence** — does the donor hold us to **each line item** of the budget (**Yes**),
  or only to the overall total (**No**)? Some donors (Example Bank, at least until last year) require
  spend to match every line; others accept movement between lines. The FR owner sets it under
  Classification from the MoU or the donor's terms. Blank means **not set yet**, not No. It goes
  to the Budget app with the grant, so finance knows where spend can move — mostly non-personnel and
  shared costs, which are allocated across grants.
- **Utilisation rule** — must the grant be spent **in full** within its period (**Full utilisation**),
  or may unspent money roll forward (**Carry forward allowed**)? Underspending is only acceptable
  on a carry-forward grant; **overspending the total is never allowed** on any grant. Set it with
  Line-item adherence, from the donor's terms. It uses the Budget app's own wording, so both tools
  say the same thing.
- **MoU status** (Attached / Draft / WIP / No MoU) on the MoU summary card. **Utilised** comes from
  the Budget app (see *Budget and utilisation* below); only a grant the Budget app does not carry
  keeps a hand-entered **Utilised** and **as of** date. See
  [MoU status and utilised amount](page:mou-status-and-utilised).
- **Owners** — **Ops POC** and **FR POC**, both set here. The FR POC belongs to the **account**,
  so there is one owner per donor relationship: changing it on a grant changes it on the account and
  so on **all** of that donor's grants.
- **Document links** — proposal, budget, MoU, KPI, reports — and the Drive folder.
- **Reporting** — the obligations (cadence, deadlines) the funder expects.
- **Meetings** — scheduled/held update meetings.
- **Budget and utilisation** — this grant's budget against what it has spent and is expected to
  spend this year. Three numbers, from three places:
  - **Budget** is the grant's own: the year's budget plus carry forward (both edit in place here)
    make **Funds available**. Per line item, the budget is the donor's line budget as the Budget app
    holds it.
  - **Actuals to date** is what finance has booked in Tally to this grant, up to the last closed
    month, which the section names (*Actuals through Oct 2026*). Beside it, **% utilised** and how
    much of the year has gone, so you can see at a glance whether spending is behind.
  - **Year-end (projected)** is actuals plus the Budget app's projection for the months not yet
    closed, as a % of funds.

  The year is the current one, and it changes by itself: AF USA on 1 January, AF India on 1 April. An
  amount you type is saved under the year in the heading. The Budget app's figures can move to the new
  year later than the budget does. Until they do, they are marked with their own year, *Actuals to date
  (FY27)*, and no percentages are shown, because last year's spending says nothing about this year's
  budget.

  Under them: a note of the money **projected unspent** at year end (amber when the grant's
  utilisation rule is *Full utilisation*, because that money is lost), or of a projected
  **overspend**; a **Line items** table (below); and **Expense heads** (staff, travel, books…) with
  their actuals and projection, collapsed. If the Budget app holds a different total for the grant than
  the CRM, a line says so; the percentages are always against the CRM's funds available.

  The **Line items** table reads left to right as a sum:

  | Column | What it is |
  |---|---|
  | **Committed Budget** | The donor's budget for the line, as the Budget app holds it. |
  | **Actuals (till Oct 2026)** | Booked in Tally up to the last closed month, which the heading names. Under it, how much of the budget year that covers: *7 of 12 months, FY27*. |
  | **Projections** | The Budget app's projection for the months not yet closed. |
  | **Actuals + Projections** | The two added: what the line is expected to spend by year end. |
  | **Actuals + Projections - Committed Budget** | The difference. **+** is over the budget, **−** is under. |
  | **% Overspend / Underspend** | That difference as a % of the Committed Budget: *12% over*, *8% under*, or *On budget* when it rounds to 0%. A dash when the line has no committed budget. |

  The **Total** row at the bottom is the grant's own total from the Budget app, the same actuals and
  projection as the summary above the table. The rows should add up to it.
  If they ever do not, a note under the table says so, and the Total is the figure to use.

  When the last column says *over*, it and the difference beside it are in red.

  **FR check.** The line budgets are pulled from the Budget app, but what the donor committed to is
  in the signed MoU or grant document. So under the line items the grant's FR person records a check,
  with a link to the MoU: **Matches the document**, **Differs…** (say what differs, and fix it in the
  Budget app), or **No document** when there is nothing to check against, in which case the pulled
  figures stand. Until it is done the box reads *Not yet checked by FR*; that alone does not count as
  an issue. *Differs* does, and so does a check made before the Budget app's line budgets changed:
  the box turns amber (*Changed since the FR check*) and the grant gets a Budget issue until someone
  looks again.

  The numbers arrive once a day from the Budget app; there is no refresh button. Spend and its
  tagging are changed in the Budget app, not here. A grant the Budget app does not carry (no grant
  code, or an AF USA grant) shows the hand-entered **Utilised** and **as of** fields instead.

All of these — doc links, reporting cadence + dates, cost centre, FY26/27 amounts — are edited here
in the CRM (the grant page is the source of truth). Reporting deadlines are added on the grant too.

## Activity log

The last box on the page. It shows the latest eight changes, with **Show all** for the rest:

- **Notes** added, edited or deleted, with the words, and what they replaced.
- **Flags** switched off (**Don't flag**, **Not needed**) or turned back on, with the note.
- **Tasks** added, closed with their note, done, reopened or deleted.
- **Changes to the grant**: status, amounts, dates, people, document links, its code, a move to
  another account, and renewals linked or unlinked.
- **Reports, meetings, payouts, linked gifts and comms items** added, changed or removed.

Each line has the date and the person. *Through Claude* means Claude made the change for them, and
*Automatic check* means the CRM closed or reopened a task because its flag changed.

What it cannot show:

- Before late December 2026, a change made by clicking a field on the page was saved without the old
  value. Those lines say what a field was **set to**, not what it was. The same goes for a note:
  *Notes written* means it may have replaced an earlier one.
- Meetings pulled in from a calendar, and comms items loaded from the comms team's sheet, are not in
  the log. Neither is anything before June 2026, when the CRM began recording changes.

Every change to every record is still in **Settings → Edit log**.

## Renewal

The **Renewal** line at the top of the page, under the POCs, says where this grant's renewal stands:
its status, a link to the renewal grant and the stage that grant has reached. Click the status to
change it. On a grant that renews an earlier one, the line says **Renews**, with a link back. The
same field is in **Details**, with the choice of which grant this one renews.

The **Renewal** group in Details links a grant to the one it continues, so its history follows it: the
Giving page shows the earlier grants beside the renewal, with their money by year.

- **Renews**: the earlier grant of the same account this one continues. Pick it from the list, or
  *— none*.
- **Renewal**, on a grant we won (Signed, Approved, or already *Grant Complete / Ended*), is a field
  of its own, separate from Status: **Renewal required**, **Renewal grant created** (with a link to
  it) or **No renewal needed**. The same field is on Giving's Renewals sheet, which lists a grant
  until its renewal is won, or none is needed.
- **When it falls due**: 180 days before the grant's end date. Until then the field reads *Due from*
  and the date; you can still set it early. On the day, the account's FR POC gets a task (*Renew
  ‹grant›*), unless the grant already has an open renewal task. Creating or linking the renewal
  grant, or choosing *No renewal needed*, closes the task.
- **Create the renewal grant** makes next year's ask, already linked, and shows a link to it. It copies the account, name, type, entity, currency, FC/NFC, Ops POC, cost
  centre and the money rules; its stage is *In conversation*, its term starts the day after this one
  ends (or, if that day has passed, on 1 April of the next year for AF India, 1 January for AF USA)
  and runs a year, and its ask is last year's amount (change it on the new grant). It gets a
  new code. Documents, reports and utilisation are not copied: they
  belong to the old agreement.
- **Link:** followed by a grant's name links a grant this account already has.
- **No renewal needed**: this grant ends for good. The *Renewal not started* warning stops. Set it back to
  **Renewal required** to undo it, or to remove a link.

A renewal made before December 2026 has no link yet: set **Renews** on it once.

## How to use it

1. **Edit inline** — click any value to change it: status, amounts, dates, links, cost centres.
   It saves immediately.
2. **Advance the stage** — change **status** as the ask progresses; the funnel and forecast update
   automatically. *(Set it to Sent the day the proposal actually goes out — that's what moves it
   into the weighted pipeline.)*
3. **Tag cost centres** — open the picker and add the real budget centres it funds; see
   [tag cost centres](page:how-tag-cost-centres).
4. **Reporting** — add reporting deadlines in the **Reporting timeline** card; each becomes a task
   two weeks before it's due. The sheet's cadence (e.g. *Quarterly*) shows here, and explicit report
   dates from the sheet appear as deadlines automatically. **Reporting is edited here on the grant**
   — the account page shows a read-only roll-up across all its grants.
5. **Send a meeting invite** — **📅 Send invite** (Update meetings card) emails the ops + FR POC a
   calendar invitation. See [Calendar invites](page:calendar-invites).
6. **Mark Rejected** — choose Rejected in the status menu and type the reason when it asks; the
   account can then be re-cultivated.

## When to use it

- After a proposal goes out / a decision lands — update status + amounts the same day.
- When finance asks "what does this funder cover?" — check/fix the cost-centre tags.

## Watch out

- **Renaming a grant takes its tasks along.** Tasks find their grant by its name. A renewal starts with
  the name of the grant it renews, so until you rename one of them, both show the same tasks. When you
  do, the tasks stay with the grant that keeps the name, and a message says how many. To move one, edit
  the task and pick the other grant. A name that another grant on the account already uses is refused
  if either has tasks, because they would mix.
- A grant links to its account **by name**. Renaming the account carries its grants along; putting a
  grant under a different account is **Move to another account** (above).
- Tagging a cost centre that isn't a real budget line shows up as **Unmatched** in Cost Centres
  and won't count — always pick from the picker.

## Related

- [Cost Centres](page:view-cost-centres) · [The account page](page:view-account-detail) ·
  [The pipeline & funnel](page:pipeline)
- [Calendar invites](page:calendar-invites)
- [Committed and received](page:committed-and-received)
- [Disbursement schedule](page:disbursement-schedule)
