# Giving (the dashboard)

The home screen — your money at a glance, for one entity (AF India or AF USA) and one fiscal year
at a time. It answers three questions fast: *who are we chasing?*, *what's likely to come in?*,
and *what's already committed?*

![The Giving dashboard](img/dashboard.png)

## The tiles

Click a tile to list what is behind it. The page **opens on Committed**, the money already
agreed with what needs attention on each, and you switch stages from there. The stages run in
the order a donor moves through them, then **All stages**, which puts every stage on one sheet
(Committed first, then Renewals, Pipeline, Cultivation, Prospecting and Lapsed), each with its own
totals. **Renewals** comes last, in violet, because it sits apart from that run: it is the donors to
go back to.

- **Prospecting**: funders we want but have not talked to yet. A *Qualified lead* (nobody has
  reached out) or *Outreach made* (we wrote, no conversation yet), including blank-amount asks
  from **Mark for outreach**. The tile counts **accounts**, split into how many we have **reached
  out** to and how many are still **leads**; the sheet lists them in those two groups.
- **Cultivation**: a conversation has started. *In conversation* or *Concept note*, before a
  proposal is out. Counted in accounts, with the **weighted** money of their asks. A grant that renews
  an earlier one starts here and counts at 70% (see [Renewals](page:renewal-due)).
- **Pipeline (weighted)**: open asks, new or renewing: *Sent* or *Final stages of
  approval*, each counted at its stage's probability of landing (a renewal at 70% or more). The small
  **raw** figure is the unweighted sum.
- **Committed**: money approved or signed for the selected year (organisations + individuals),
  counted at 100%. This **includes organisation gifts that have no grant record** (a foundation
  or company that simply *gave*, e.g. a DAF gift), marked **Gave · no grant**. No double-count:
  an organisation that has a grant shows by its grants only. Below the sheet, **Money on its
  way** lists gifts that aren't in the bank yet (a cheque not deposited, a bank transfer
  clearing). They are in no total until they land.
- **Lapsed**: what did not renew. A grant we won that **ended in the last three years with no
  renewal**, when the donor has nothing else live this year with AF India or AF USA (no grant in
  any stage, no open ask),
  shown as **Did not renew**, or **No renewal needed** when someone decided so. A donor who **missed a
  year or more** (last gave two or three years ago) is here too, or one marked Not renewing.
  After three years with no gift they drop off the page.
- **Renewals due for FY28** (*CY27* on AF USA; always the year after the one you are viewing):
  the grants whose renewal is not won yet. A grant that ends in FY27 is renewed for FY28.
  Every grant we won that **ends in the year you are viewing** joins this list **180 days before its end
  date**, at **Renewal required** (a person's reads **Due to
  renew**). The account's FR POC gets a task the night it joins; the task closes once a renewal grant
  exists or none is needed. Click the field to change it:
  - **Renewal grant created**: create the renewal grant, or link one you already have. The grant **stays
    on this list**, with a link to the renewal grant and the stage it has reached, until that grant is
    *Approved* or *Signed*. The tile says how many have started.
  - **No renewal needed**: the grant ends for good and leaves the list.

  The list has two stage columns: **Grant stage** is the grant's own status, such as *Signed* or *Ended*,
  and **Renewal stage** is this field. The renewal
  grant itself is an ask like any other: it sits in the stage of its own status, in the year its
  money is in. So next year's asks show when you pick next year in the year dropdown. A donor who gave
  **last year but not yet this year** is here too. The tile adds up **Up for renewal**: this year's
  amount of the ending grant; for a donor, the amount someone set on their account page, else their
  last gift.

The stages mirror the funnel: **Prospecting → Cultivation → Pipeline → Committed**, with
**Renewals** bringing a donor back round and **Lapsed** catching the ones who did not come back.
Advance an ask's status and it moves on its own (see [the pipeline](page:pipeline)).

> **Example.** "Pipeline (weighted) ₹1.49Cr · raw ₹2.45Cr" means you have ₹2.45Cr of open asks,
> but risk-adjusted they're worth ~₹1.49Cr. A big gap = lots of early-stage asks; close it by
> advancing or closing them.

## How to use it

1. **Switch entity** — the **AF India / AF USA** toggle (top right). AF India books on the fiscal
   year (Apr–Mar); AF USA on the calendar year. The numbers and the funder list both follow.
2. **Switch year** — the **FY** dropdown. Current year shows live pipeline + committed; pick a
   **past** year to see what was committed then. (A past year shows **no** pipeline — pipeline is
   forward-looking by definition.) The first option is **next year** — **FY28 (next year)** for
   AF India, **2027 (next year)** for AF USA — for gifts already committed or asked for next year
   (see **Next year** below).

   **Which grants a year lists.** Every year, the current one included, lists the grants with
   money in that year (budgeted or carried in). A grant whose money is all in FY28 (a renewal or
   proposal logged now for next year) is on the **FY28** view only, not in FY27's Pipeline. A
   grant with **no amount in any year** (a chase, a Qualified lead, an ask not yet priced) shows
   on the current year and, while it is still an open ask, on next year too, so chases carry
   forward. Past years never show it.
3. **Drill in** — click a tile to list what is behind it, as one compact sheet (see
   [The sheet](#the-sheet-one-row-per-grant) below). There is **one row per grant**, so a funder
   with two grants has two rows; its name shows on the first and **〃** on the next. Donors whose
   money is gifts rather than a grant get one row each: organisations that gave with no grant
   record (**Gave · no grant**) and individual donors. Until December 2026 individuals sat in a
   collapsed section below the organisations, and people missed them; they are rows like any other
   now. An individual who holds a grant shows by that grant, not a second time.
4. **Open a grant or a funder** — click a grant's row to open the [grant page](page:view-grant-detail),
   where every field is editable; click the funder's name, a gift row or the *N needs* count to
   open the [account](page:view-account-detail). Both pages open with the **Issues** and
   **Open needs** at the top, one line each: click a line to see the reason and act on it. (Until
   18 Dec 2026 a row opened a **▸** drawer under it instead.) To
   move several grants to a stage at once, editors
   press **Select** in the toolbar: a checkbox appears on each grant row. Press **Done selecting**
   to hide them again.
5. **Export to CSV** — the **⤓ CSV** button (next to Search / Filters) downloads the grants **in the
   current view** — the entity, the fiscal year, **and the tile you're on**, narrowed by whatever
   you've typed in Search and ticked in the filter pills. On **Committed · AF India · FY22** you get
   `AF India FY22 committed grants.csv` with just those grants; switch to **Pipeline** and you get
   the pipeline ones. (It used to hand you every grant in the year whichever tile you had open.)
   It carries **institutions and individuals together**. Rows marked **Gave · no grant**, and
   individuals who only ever *donated*, have no grant record at all, so they aren't in a grants
   file.

   Two columns describe where a grant stands, and they answer different questions. **Status** is
   the CRM status on the grant — *Signed*, *Qualified lead*, *Final stages of approval*.
   **Phase** is the tile it came from — *Cultivation*, *Pipeline* or *Committed* — so it matches
   what you were looking at when you hit export. Each row carries the **full grant
   record** — every CRM field, including the **linked files** (Proposal, Budget, MoU, Reports, KPI,
   Drive folder), status, funnel phase, dates, POCs, and the amount for that period — so it's a
   complete dump you can slice in a sheet.

   It also carries a **Funds available** column for **every year from the one you're viewing
   forward** — *Funds available FY27*, *FY28*, *FY29* and so on (for AF USA: *2026*, *2027*, …).
   Each is that year's budget **plus** what the grant carries into it — the same number the year
   column on screen shows, so you can lay out a multi-year plan in one sheet without adding the
   two halves up yourself. A year where a grant has **neither** is left blank rather than `0`, so
   an empty cell means "nothing booked" and not "budgeted nothing". The raw halves
   (`fy27_amount`, `fy27_carry`, …) are in the dump too if you want to see the split.

   Each year reads as three clearly named columns — **Budgeted FY27**, **Carry forward FY27**,
   **Funds available FY27** (for AF USA, *Budgeted 2026* and so on) — instead of the `Fy27 Amount` /
   `Fy27 Carry` / *Amount* jumble that gave one year four money columns you couldn't tell apart.

   The column headed **Budgeted FY27** is only that half — it used to read just *Amount*, which
   made a grant living entirely off carry forward look like it had nothing. Those grants also
   now **sort by what they actually hold**, and a past-year export **keeps** them; before, a year
   where a grant had only carry forward dropped it from the file even though the page showed the
   money.

## The sheet: one row per account

Each tile is one row per **account**: its money added up, its most advanced stage, and what it
has given us so far. Click a row (or **▸**) to open it: one row per grant underneath, the grants
in that stage first, then **every other grant the account has had**. Grants still live in
another stage (an Approved grant beside a Cultivation ask, say) come next, in full colour, and
the line under the account's name says so before you open it (*1 other stage*): a donor you are
chasing may already be giving. Old and ended
grants come last, in grey. So the history of a funder is on every tile: a renewal in the FY28 Pipeline sits right
above the FY26 and FY27 grants it continues, with their money in the same year columns. **expand
all** on the group's line opens every account at once.

A grant that renews an earlier one is marked **↻** (hover it for which). An account with a single
grant and nothing earlier has nothing to open: its row is that grant, edited in place, and a click
opens the grant page.

Hover a grant's name for its full name, code and term, and how much of it is **utilised**: *Utilised
40% of FY27 funds available (actuals through Oct 2026, Budget app)*. That is the same figure the grant
page's **Budget and utilisation** section shows: what Tally has booked to the grant up to the last
closed month, from the daily Budget app pull, against the grant's funds available (budgeted + carry
forward) for the year. A grant the Budget app does not carry (an AF USA grant, or one with no grant
code) shows the **Utilised** amount and date typed on its grant page instead, marked *entered by
hand*. A grant with neither shows no line. See [MoU status and utilised amount](page:mou-status-and-utilised).

Every stage starts with **Account** and **Stage**, and then shows what matters at that stage:

| Stage | Columns, in order |
|---|---|
| **Committed** | Status · Next move · Next step · Next step owner · Giving till date · FY26 · FY27 · FY28 · Type · FC · FR POC · Last interaction · open needs |
| **Renewals** | Next move · Next step · Next step owner · FR POC · Ends · Up for renewal · FY26 · FY27 · FY28 · Type · FC · Last interaction · Giving till date |
| **Pipeline** | Ask FY27 · Weighted · Next move · Next step · Next step owner · Decision date · Days since · In stage since · Donor summary · FR POC · Board POC · Priority · Decision maker · Giving till date · Given FY26 · Given FY27 · Ask FY26 · Ask FY28 · FC · Type · Introduced by · Funder interests · Priority reason |
| **Cultivation** | Next move · Priority · Donor summary · Days since · Next step · Next step owner · FR POC · Board POC · In stage since · Giving till date · Potential ask · Priority reason · Decision maker · Given FY26 · Given FY27 · Type · FC · Expected closure · Decision date |
| **Prospecting** | Next move · Priority · Donor summary · Days since · Next step · Next step owner · FR POC · Board POC · Introduced by · In stage since · Funder interests · Priority reason · Type · Giving till date |
| **Lapsed** | Next move · Last gave · Last amount · FR POC · Last interaction · Giving till date · Type · FC · Next step · Next step owner |

(The years shown are for FY27; they follow the year you pick.)

- **Status** (Committed): **Red**, **Amber** or **Green**, the worst health of the account's
  committed grants (the same rating as the grant page), and then the flags behind it in the same
  cell, red ones first: an overdue report, a missing MoU, a budget problem, a renewal to start, a
  concern the donor raised in the channel (marked *Donor:*). Two show; hover for all of them, each
  with its detail. Click the header to sort red first.
- **The years on Committed**: the bold number is what is **committed** for that year (funds
  available), and you can edit it. Under it, in grey, what has **come in** that year and how much
  of the commitment that is, with a bar: *₹12.0L received · 60%*. On the account row that is the
  money received from the account in the year; on a grant row, the gifts linked to that grant.
  Nothing shows when no gift is recorded or linked, rather than a misleading 0%. In next year's
  column, a grant that ends this year with nothing committed for next year shows where its renewal
  stands instead: **Renewal required** (**Due to renew** for a person), **Renewal started** (a link to the renewal grant), or **No renewal needed**. Before the 180 days it says when the renewal falls due.
- **Next move**: the most urgent thing to do with this donor, in a line or two, with a coloured
  dot: **red** needs doing now, **amber** soon, **green** on track. See *The next move* below.
- **Donor summary** (Prospecting, Cultivation, Pipeline): where the relationship stands, from
  the account's AI summary, refreshed overnight. Blank for an account with no summary yet.
- **Weighted** (Pipeline): the ask at its stage's probability of landing, what the Pipeline tile
  adds up.
- **Next step** and **Next step owner**: the account's soonest open task (red when late) and who it
  is assigned to. Click to open the task, or to add one.
- **FR POC**: the account's fundraising owner. Click to change.
- **Days since**: days since the last real contact, *never* when there has been none; hover for
  the date and whether it was an email, WhatsApp, note or meeting.

### The next move

The CRM decides the move and how urgent it is from the data. The AI only puts it into words. The rules:

| Stage | Move | Colour |
|---|---|---|
| Committed | A report past its deadline | red |
| Committed | A report due within 30 days | amber |
| Committed | Nothing due: *On track*, with the next report's date | green |
| Renewals | A grant ends within 90 days, or the year ends within 90 days (31 Mar for AF India, 31 Dec for AF USA), and no renewal has started | red |
| Renewals | A grant ends within 180 days, no renewal started | amber |
| Renewals | The renewal is under way: keep it moving | green |
| Renewals | Already renewed: the new grant is won | green |
| Pipeline | The decision date has passed | red |
| Pipeline | The decision is due within 14 days, or nothing from them in 30 days | amber |
| Cultivation | Nothing from them in 60 days, or no contact on record | red |
| Cultivation | Nothing from them in 30 days | amber |
| Prospecting | We emailed 10 or more days ago and they have not replied | red |
| Prospecting | Still a Qualified lead, but we have heard from them: move the stage on | amber |
| Prospecting | A qualified lead untouched for more than 30 days | amber |
| Prospecting | A newer qualified lead: make the first contact | green |
| Lapsed | A grant ended with no renewal: reconnect, or mark it No renewal needed | amber |

When more than one applies, the reddest wins: an overdue report comes before a renewal to start.
"Nothing from them" counts only what came **from** the donor (an email or WhatsApp, a note
written up after a call, a meeting held), the same as **Days since**. A grant marked **Not
renewing** raises no renewal move.

Each night the AI summary rewrites the line in plain words and adds the detail that makes it
concrete (who to call, what they asked for), without changing the facts or the colour. Hover the
cell to see the CRM's own line. If the move changes during the day (you file the report, say),
the cell shows the CRM's new line at once, and the AI rewords it overnight.

When no open task covers the account, the cell has **+ Task**: it opens a new task on the account
with the move as its title and its date as the deadline. Once a task is open, **Next step** shows it.
Click the **Next move** header to sort red first.

**Individuals** sit in one group at the end of every stage, open, with their totals on the group's
row. Click the group's row to fold them away, and again to bring them back. Everyone whose account
type is *Individual* is in it, whether they gave a gift or hold a grant, and the *N people* on a
tile counts the same people. On **Prospecting** the group comes after *Reached out* and *Qualified
leads*, which list organisations.

The sheet is wider than most screens. Scroll it sideways and the **Account** and **Stage** columns
stay where they are, so you always know whose row you are reading and where it stands (with the
select boxes on, they stay too). Every
list in the CRM does the same. When you save an edit, the sheet stays scrolled where it was; it no longer jumps back to the first column.

**Editing a cell.** Every value reads as plain text. Hover a row and the values you can change
get a dotted underline; click one (or Tab to it and press Enter) and it becomes a dropdown, a
date or a number box, just for that cell. Pick a value and it saves; press **Esc** or click away
to leave it as it was. An empty Likely or Decision shows a faint **—** on hover. Click anywhere in an editable cell, not only on the **—**, to edit it; a click on the account name, or on a cell you can't edit, opens the account or grant.

**Changing a stage moves the row.** The stage list is grouped by where each stage lands
(Committed, Pipeline, Cultivation, Prospecting, Off the sheet). Pick *Signed* on a pipeline grant and it saves
at once, moves to the Committed group, and a note says so, with an **Undo** button for six
seconds: *EXF-ORG → Signed · moved to Committed*. Pick
*Rejected* or *Deprioritized* and the row leaves the sheet (*left the open stages*). The Pipeline
tile's **weighted** figure is worked out by the server, so it catches up on the next load.

**The three years.** Every stage shows the year you picked in the middle, shaded, with the year
before and the year after on either side, so you can see a grant's run without opening it. The
rows are still that year's: a grant whose only money is next year is on next year's view (move
the year picker forward). On a Committed row the number is **funds available** (budgeted plus
carry forward, see below); on a Pipeline or Cultivation row it is the **ask**, in teal. The total
row at the top of each group adds up each year.

**Editing an amount** changes the year's **budgeted** amount, the same field as on the grant page.
Where a grant carries money forward, the cell shows budgeted *plus* carry, so it reads more than
the number you type; hover it for the split. A gift row (**Gave · no grant**, an individual's
gifts) cannot be edited here, because it is money received, not a plan: its stage reads *Gave*
or *Renewal ask*, and hovering it shows the last gift.

Viewers who cannot edit see the same sheet as text.

## The fields behind the columns

Prospecting, Cultivation and Pipeline show the lead fields, one column each. What each holds and
where you set it:

| Column | What it holds | Where you set it |
|---|---|---|
| **Account** | The funder | — |
| **Next step** | The soonest open task on the account, with its due date (red when late). *none* means nobody has one: click it to add one | Click it: opens the task, or a new one |
| **FR POC** | The account's fundraising owner, accountable for moving it | Click it here |
| **Stage** | Qualified lead, Outreach made, In conversation, Concept note | Click it here |
| **Priority** | H / M / L | Click it here |
| **Days since** | Days since the last real contact: an email or WhatsApp message **from them**, a note someone wrote up on the account or one of its contacts (a call, a meeting), or a meeting held. Amber past 90; *never* when none of these has happened. Hover it for the date and which kind. What we sent with no reply does not count. Committed, Renewals and Lapsed show it as **Last interaction**, the date and the days | Worked out |
| **Board POC** | The board member who sponsors the account | Click it here |
| **Giving till date · Given FY26 · Given FY27** | What the account has given: so far, and in each of the two years (see above) | Worked out |
| **Introduced by** | Who brought us to them | Click it here |
| **Next step owner** | Who does the next step: the assignee of the soonest open task | Click it: opens the task |
| **Type** | CSR / Foundation / Corporate / Individual, per grant | Click it here |
| **FC** | FC or NFC | Click it here |
| **Priority reason** | *Size of potential gift*, *Strong fit*, *Warm intro*, *Timing*, *Low fit*, *Unresponsive*, *Small ticket* | Click it here |
| **Funder interests** | What they fund: geography, theme, grade, ticket size | Click it here |
| **Potential ask** | What we expect to ask: this year's amount, else next year's | Click it here |
| **Expected closure** | The year the ask sits in. Move the amount to another year to change it | The ask |
| **Decision date** | When the funder decides: their budget cycle | Click it here |
| **Decision maker** | The person tagged *Decision maker* in **Who to talk to** on the account, else its Grant Lead | Click it: pick one of the account's contacts |
| **In stage since** | The date the stage last changed, and days since (amber past 90). The CRM's history of stage changes starts in June 2026, so an older ask counts from then | Worked out |

Each tile's totals sit on the **Total** row under its name.

Every cell you can set is a click away (editors only): click it, pick or type, and it saves. The
ones marked *Worked out* follow the mail, the meetings, the stage history and the gifts, so there
is nothing to type: to change one, change what it comes from. **Expected closure** moves when you
move the ask to another year.

The funder's budget cycle is the **Decision date**: the date they decide. The expected closure is
the year you put the ask in.

The four account fields behind the Priority column live in a **Cultivation** card on the account
page: Priority, Priority reason, Introduced by and Funder interests. See
[Account page](page:view-account-detail).

## Gifts made in another currency

A few donors gave to AF India in dollars or pounds, for example through AF India's listing on
Benevity, which employees of US and UK companies use. Those gifts are AF India's, so they sit on
the AF India view, but they used to be added to the rupee totals as if they were rupees. They are
now converted at the CRM's fixed rate (US$1 = ₹83, £1 = ₹105) and the amount shows with **≈**;
hover it to see the currency the gift was made in. The figure is approximate: the rupees the bank
actually credited can differ.

## The year column is Funds available

On Committed rows the year columns show the grant's budget for the year *plus* anything it
carried in unspent from the year before. Hover the figure for the split (`₹8.91Cr budgeted +
₹1.79Cr carry forward`). It is one number: don't add the carry to it again. How the two halves
work, and which grant a carry forward belongs on, is in
[Received vs Committed](page:received-vs-committed).

## Next year

Pick **FY28 (next year)** (AF India) or **2027 (next year)** (AF USA) at the top of the year
dropdown to see money people have already put on next year: a pledge signed now for a centre
that opens in 2028, the second year of a multi-year grant, a renewal ask going out for next
year. The header reads **Giving · next year**.

- It lists the grants with money in that year (budgeted or carried in), the same rule as every
  other year, plus the open asks with no amount in any year yet: your chases (Cultivation) and
  unpriced proposals carry forward here from the current year. A grant whose only money is in
  FY27 won't appear.
- The tiles work as usual: **Committed** is next year's Approved + Signed money, **Pipeline** is
  next year's asks with a proposal out (Sent / Final stages), weighted by stage, **Cultivation** holds
  the [renewal grants](page:renewal-due) still in conversation, and **Renewals** the grants that end
  next year. An individual who has
  signed a grant for next year shows as that grant's row.
- The money is **Funds available** for next year: its budget plus any carry forward into it.
- Each entity keeps its own year. AF India's next year is **FY28** (Apr 2027–Mar 2028, the
  grant's *FY28* amount). AF USA's is **2027** (Jan–Dec 2027), which AF USA grants hold in the
  *FY27* amount field, because AF USA books calendar years. So to put a US gift on next year,
  enter it in the grant's 2027 amount (shown as *CY27* on the grant page).
- Only one year ahead. Later years stay on the grant page and in the CSV's **Funds available**
  columns.
- **⤓ CSV** works here too and names the file for the year, e.g. `AF USA 2027 committed grants.csv`.

## The grant name on a row

The **Grant** column shows the start of each grant's **name**, which is what people call it.
Hover it for the full name and the grant **code** (`SAM-ONL`, `HOV-ALM`), the key the Budget app
and finance join on. Search still finds a grant by its code. (Until 18 Dec 2026 the column showed
the code.)

## The Type column

The **Type** column is the **funder type** — what kind of money this is:

- **CSR** — an Indian company's statutory CSR spend (Section 135). A **finance** classification:
  it feeds the budget tool's CSR flag, so it is only ever set by a person, never filled in for you.
- **Corporate** — company money that is **not confirmed as CSR**: a foreign company (Sample Global),
  any AF USA corporate gift, or a corporate grant finance has not yet classified.
- **Foundation** — a grant-making foundation or trust (including a company's foundation arm).
- **Individual** — a personal gift, even where it's recorded as a grant.
- **Award** — a prize or competition we entered. Never assigned automatically; someone sets it.

It is a **property of the funder, not of the individual grant**, so it reads the same on the
account: the [Accounts](page:view-accounts) list has a **Funder type** column and filter, and the
account page shows it beside the account type in the header.

**Where the value comes from.** The grant's own **Type** (on the [grant page](page:view-grant-detail),
under *Stage*) always wins. A grant created **without** one inherits its account's type —
*Corporate → Corporate*, *Foundation → Foundation*, *Individual → Individual* — so you never have to
set it twice. An account typed **Other**, or with no type set, implies nothing: those rows show a
**—**, which is the nudge to set the type on the grant (or fix the account type).

Note that **Type** and the account's own **type** answer different questions: the account type
(*Corporate / Foundation / Individual / Other*) is what the funder **is** and drives receipt
classification; the funder type is what the **money** is. A Corporate account's grant reads
**Corporate** until finance confirms it as **CSR**.

## Status and issues

On the sheet, a committed account's issues are in its **Status** column: Red, Amber or Green,
then the flags themselves (see [the columns](#the-sheet-one-row-per-account)). Everywhere else
they appear (the line above the sheet, the account Overview, the grant page), they are grouped as
three counts:

- **Docs**: documents missing (no signed MoU, no budget document);
- **Overdue**: reports overdue;
- **Other**: everything else that needs a look: a Budget-app problem, a report due within 14 days,
  or a concern from the donor's channel.

Only committed grants owe paperwork, so other stages have no Status. Two kinds of issue belong to
the whole account and ride on each of its committed grants: a concern from the channel, and a
report not tied to one grant. In the Status column, above the sheet and on the account page they
count **once**, not once per grant. (From 18 to 21 Dec 2026 the sheet showed three count columns,
Docs, Overdue and Other, in place of Status.)

The last column is the account's **open needs** (tasks and follow-ups), e.g. *6 needs*, on the
account's first row. They arrive a moment after the rows (they are slow to count) and fill a space
kept for them, so the page does not move. Click it to open the account, where the needs are listed.

**What an issue means.** Either a document or a number is missing or late (paperwork and budget
hygiene from the CRM and the Budget app), or it is a **concern** read by AI from the donor's own
channel, which is marked **Donor:** (*Donor: Second tranche delayed to January*). Treat a Donor:
item as a pointer to go and read the channel, not a CRM fact.

### A worked example

**Sample Logistics — CoE Chandigarh (DEX-COE)**, Signed, ₹20 L. Its row shows **1** under
Overdue and **1** under Other; the grant page lists both:

- `REPORTING` **Quarterly Report 1 overdue** — due 30 Jun, still open.
- `REPORTING` **Quarterly Report 2 due in 7d** — due 30 Sep.

Nothing else is wrong with it: the MoU and budget are on file, and the Budget app agrees with the
grant. Mark Q1 done on the grant's Reporting card and the Overdue count clears on the next load,
leaving the Q2 reminder under Other.

### The flags

| Flag | Counts as | What it means |
|---|---|---|
| *report* **overdue** | Overdue | An open reporting row is past its deadline |
| *report* **due in Nd** | Other | An open report is due within 14 days |
| **No MoU** | Docs | Committed grant with no signed agreement linked |
| **No budget doc** | Docs | Committed grant with no budget *document* linked |
| **No budget** | Other | The *Budget app* has no line items under the grant's code |
| **Budget mismatch · ₹X over** | Other | The Budget app commits *more* than the grant holds — almost always a duplicated line in the Budget app (a lump sum beside its own breakdown). Fix it there. |
| **Under-allocated · ₹X** | Other | The Budget app has allocated *less* than the grant holds — the money is real, part of it just has no plan yet. An allocation gap, not an error: allocate the rest in the Budget app. |
| | | Gaps of **₹1,000 or less** either way are not flagged: below that it is rounding, not a plan to change. (It was ₹1, which flagged a ₹106 gap.) |
| **No reporting dates** | *(not counted)* | The grant says it reports (say, Quarterly) but nothing is scheduled |
| **N needs** | *(no severity)* | Open tasks on the account, in the last column of its first row |

### How fresh the Budget flags are

At the right of the status line above the sheet, a note says how old the Budget-app numbers are:

- **live pull Nh ago** is when the CRM last read the Budget app. It reads it **every night**,
  **after every deploy**, and whenever an editor presses **↻ Refresh** on that line. **No budget**
  is judged from this pull, so a budget someone just entered clears after a refresh. If the pull is
  over a day and a half old, the line turns amber (⚠): the nightly read is failing.
- **committed line budgets pulled N ago** is the Budget app's line budget per grant, which **Budget
  mismatch** and **Under-allocated** are measured against. It arrives with the daily Budget pull each
  morning, so a fix in the Budget app shows here the next day. FR checks each grant's line budgets
  against its MoU on the grant page.

### The reason in words, and concerns from the channel

The grant's paperwork reasons are spelled out on the grant page. The
paperwork part comes from the CRM and the Budget app ("No signed MoU on file; the Budget app
commits ₹6.0L more than the grant holds."). The part after **From the channel:** is different
in kind: it is the concern from the account's [AI summary](page:ai-summaries), rewritten
nightly from the donor's notes, grants, gifts, Discord channel and email. A concern is one of five
things: the funder is unhappy, their money is held or at risk, Avanti is delivering less than it
committed, a promise to them is overdue, or their next tranche waits on Avanti. One about a single
grant shows only on that grant's row; one about their giving in general shows on every committed
grant. The same finding shows as a **Donor:** issue, with its short headline, counted under
**Other** and labelled **AI read of the channel** where it is listed.

Treat a concern as a pointer, not a fact: it is a model's reading of the conversation, dated
("as of …") by the latest message it rests on. It only sees channels and email the CRM already
ingests — a problem discussed only in a programme channel or on WhatsApp will not appear. On the
grant page, each grant shows its own reasons.

**Closing a concern.** Every live concern is also a task on [Tasks](page:view-tasks), under the
**Concern** tab, owned by the account's FR POC. Once the team has dealt with it, mark that task
done (or mark the item **✓ resolved** on the account's summary card): the **Donor:** flag leaves
this page and the task leaves Tasks, and the AI cannot reopen that item. If it is not a real concern,
use **Not a concern…** on the summary card instead, with a note saying why (see
[AI summaries](page:ai-summaries)). It comes back only if a
message dated **after** you closed it raises the problem again, which is what you would want to
see.

### Health

The server rates each committed grant Red, Amber or OK (Green on the sheet). Red needs an overdue
report tied to the grant, a red concern from the donor, or problems in two separate areas at once;
anything else serious is Amber. The Status column shows the worst of the account's grants, and the
flags after it say *what* is wrong.

### Two things that are easy to mix up

- **No budget doc** vs **No budget.** The first is a missing *document* on the grant. The second
  means the *Budget app* has planned nothing against the grant's code. Different fixes, different
  owners — they used to share the words "No budget" in adjacent columns.
- **Account-level reports.** A reporting row can belong to an account without being tied to one
  grant. It shows on *every* grant of that account, marked *account-level*, and scores **Amber** —
  so one untied row cannot turn a whole donor red. Tie it to its grant and it scores normally.

### Above the sheet

One line above the sheet adds up the three counts across the committed grants in view:
*12 documents missing · 5 reports overdue · 9 other issues*. Click a count to list those issues
under the line, each with its grant (click the grant to open it). A link goes through to
[Agreements](page:view-agreements) to fix paperwork in one place. **No reporting dates** is not
counted; it shows on the Agreements page.

A flag clears when you fix the record it points at — there is nothing to dismiss. AF USA grants are
never given Budget-app flags. A flexible grant is **not** exempt from **No budget**: one line,
"General Funds", is enough.

## Filter and sort the list

**Filter pills** next to the search box slice the drilled-in list by **any parameter a grant
carries**. Four show all the time: **FR POC**, **Status**, **Grant type** and **Cost centre**.
**More filters** opens a second row with the rest: Ops POC, account type, FC/NFC, currency,
likelihood, flexibility, line-item adherence, utilisation rule, MoU status, reserves & surplus, review status, reporting frequency, comms cadence and period. Its button
shows how many of those are in use, so a filter never hides.

**Every one of them takes several values at once.** Click a pill for a searchable checkbox list with
**Select all** / **Clear**; the pill then shows how many you've ticked. Within one pill the values
are **OR**'d, and the pills are **AND**'d — so *Status: Approved + Signed* shows both, and adding
*Grant type: CSR* narrows that to the CSR ones. The panel stays open while you tick, so a multi-pick
is one visit. Each pill lists only the values that actually appear in what you're looking at, so an
empty field never appears at all. Every value you tick becomes a **chip** you can click off one at a
time, and **Clear all** resets the lot. **Has open needs** narrows the list to accounts with open
tasks.

**Account type vs Grant type.** Two pills, two questions: *account type* is what the organisation
**is** (Corporate / Foundation / Other — the account's own field, as on
[Accounts](page:view-accounts)); *grant type* is what the **money** is (CSR / Corporate /
Foundation / Individual / Award). A Corporate account's grant reads Corporate until finance
confirms it as CSR.

- **"Show me everything Asha owns"** — the **FR POC** pill → tick *Asha Example*. The grant's
  own POC wins; where a grant hasn't set one it falls back to the account's.
- **"Show me every corporate ask that's still open"** — **Account type** → *Corporate*, then
  **Status** → *Sent* + *Final stages of approval*.
- **Cost centre** and **reporting frequency** hold a *list* on many grants ("Delhi PMU, JNV PMU"),
  so picking one matches any grant that includes it — not only grants where it's the sole value.
- Search covers the funder, grant name, status, **grant code**, **POC** and cost centre.

**POC** is a column on the sheet. To read one owner's list, use the
**FR POC** pill.

**Sort by any column.** Click a column header to sort the sheet by it, smallest or A first; click
it again to reverse; a third click puts the sheet back in its own order, biggest account first.
An arrow marks the sorted column. Amounts, counts and days sort as numbers, and dates (Last
interaction, Next step's due date, Decision date, In stage since) in date order. Stage sorts up
the ladder, Qualified lead to Signed; Priority and Likely sort Low, Medium, High. An empty cell
goes to the bottom whichever way you sort. The sort moves whole accounts: an expanded account's
grants stay under it, and on Cultivation the accounts being worked and the qualified leads are
each sorted under their own heading. Each stage's table keeps its own sort while you edit, switch
tiles or change filters, until you reload. The **Money on its way** table under Committed sorts
the same way.

> **Note.** Gift rows (individuals, and organisations that gave without a grant) carry only three
> of these parameters — **FR POC**, **account type** and **grant type** — and those three do
> filter them. Pick one that only exists on a grant (say cost centre) and the gift rows drop out on
> purpose — there are no individuals in a cost centre — rather than quietly ignoring your filter.
> The **Individuals: all locations** dropdown above the sheet narrows the Individuals group, people
> with a grant included, by where the donor lives.

## Renewals due, and lapsed donors

A person who gives without a grant moves by what they gave, with nothing to fill in:

- Gave **this year**: **Committed**.
- Gave **last year, not yet this year**: **Renewals**. The amount is their last gift, unless
  someone set another on their [account page](page:view-account-detail).
- Last gave **two or three years ago**, or is marked **Not renewing**: **Lapsed**.
- No gift for **more than three years**: off the page. Their account and history stay.
- Had a grant that has ended, and **gave again since**: the new gift is the renewal, so the old grant
  is not listed as *Due to renew*.

Someone who has given to **both AF India and AF USA** belongs to the one they gave to most recently:
only that view lists them under Renewals or Lapsed. Money that came in this year still counts under
the entity that received it.

A donor who gave in three different months of the last four reads **Gives regularly**: thank them,
there is no renewal to chase. Their **Next move** says when to ask everyone else: red from 90 days
before the year ends (31 March for AF India, 31 December for AF USA) for a gift worth chasing, amber
as the anniversary of their gift comes up, green before that. **+ Task** turns it into a task.

Someone who gave a **corpus** (an endowment) is never on Renewals or Lapsed, and its yearly interest
is in its own **Corpus interest** panel under Committed, outside the totals: see
[Corpus gifts](page:corpus-gifts).

### People you are asking

Someone marked with **Mark for outreach** shows in the **Individuals** group with no grant: *Qualified
lead* and *Outreach made* in **Prospecting**, *In conversation* in **Cultivation**, *Asked* in
**Pipeline**. Click the stage or the amount to change it. *Not now* takes them off the page.

They stay on the current year until they give, and then move to **Committed** by themselves. Someone who
is due to renew stays on **Renewals** as well, with the stage of the ask under **Renewal stage**. If the grant
of someone you are asking falls through, they come back at *In conversation* with **Where do they stand now?**
under the stage: click it to answer. A person signing an agreement gets a grant instead: see [Individuals and awards](page:pipeline).

## When to use it

- Start of day, to see where the quarter stands.
- Before a forecast conversation — the weighted number is the honest one to quote.
- To spot stalls: a large raw-vs-weighted gap means asks are sitting early; go advance them.

## Watch out

- The numbers are only as good as each ask's **status**. If a proposal really went out, set it to
  *Sent* — otherwise it's under-counted. See [the pipeline](page:pipeline).
- Entity matters: an AF USA donor won't show under AF India. Check the toggle if a funder seems
  missing.

## Related

- [The pipeline & funnel](page:pipeline) — what "weighted" and the stages mean.
- [Accounts](page:view-accounts) — the full funder list with filters.
