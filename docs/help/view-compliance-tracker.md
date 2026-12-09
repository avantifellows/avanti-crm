# Compliance Tracker

**COMPLIANCE → Compliance Tracker.** Every compliance we owe a donor on a live grant, in one list,
one row each: programme and finance reports, utilisation certificates, audits and special MoU
conditions (such as a dedicated bank account). It answers "what is due this month, for which donor,
and who owns it?" without opening each grant.

## What it's for

Each grant keeps its own **Reporting timeline** card. That's where obligations are added, but it
means seeing a month's work used to mean opening every grant. The tracker puts all of them together,
grouped by the month they are due, so Finance, Operations and Fundraising work off the same list.

It is not the same as [Agreements](page:view-agreements). Agreements has **one row per grant** and
checks its paperwork (MoU, proposal, budget, reports folder). The tracker has **one row per
obligation**. On Agreements, a grant's **all reports →** link opens the tracker filtered to that grant.

## What's in a row

- **Due**: the deadline, and how many days late or how many days left.
- **Donor**: with its entity (AF India or AF USA).
- **Grant**: name and grant code. *account-level* means the obligation was filed against the donor
  rather than a specific grant. It shows once, not once per grant.
- **Compliance type**: the report type. **Program** / **Finance** tags show which teams need to give
  input, and *template ↗* opens the report format if one was linked.
- **Frequency**: Monthly, Quarterly, Half-yearly, Annual or One-off. For a recurring report it also
  says which one this is, e.g. *3 of 12*.
- **Status**: **Overdue** (red), **Due soon** (within 14 days, the same window Tasks uses), **Open**,
  **Done** (green) or **Cancelled**. Worked out from the deadline. You never set "overdue" by hand.
  A cancelled item shows its reason under the status.
- **Action**: **Mark done** or **Cancel** on an open item, **Reopen** on a done or cancelled one.
  **Cancel** closes an item added by mistake or no longer owed: it asks for a one-line reason, and
  the item counts as neither open nor done (it can be reopened). See [Reporting deadlines](page:reporting).
- **Proof**: see *Doing the work* below.
- **Owner**: the donor's **fundraising owner** (the FR POC set on the account). It is the same person
  the Tasks page reminds 2 weeks before the deadline. To change it, change the owner on the account.
  *No owner* means the donor has no FR owner set.

## Tabs and filters

Tabs: **All open** *(default)* · **Overdue** · **Due in 14 days** · **This month** · **This quarter** ·
**No owner** · **Done** · **Cancelled** · **All**. The four tiles at the top are shortcuts to the same tabs and
always count the whole tracker, not the filtered view.

Filters: **Donor** and **Type** (pick several), plus **Grant**, **Entity**, **Owner**
(including *No owner*), **Frequency**, **Due month**, **Due between** two dates and
**Account-level only**. **⤓ CSV** exports exactly the rows you're looking at.

## Doing the work

- **Mark done** on a row opens a small box asking for **proof of submission**: a link to the document
  that was sent (the report, certificate, or the email saved as PDF), the date it was submitted, and
  an optional note. A link to a Drive **folder** is not accepted: the grant's reports folder is
  already in the CRM, so it would not show which report was sent. **Reopen** undoes it and clears
  the proof (the Edit log keeps it); if the item has proof, it asks first. Items are marked done one
  at a time, each with its own document. A green note in the corner confirms each action, naming the
  item: *marked done · proof saved*, or *reopened · proof removed*.
- The **Proof** column shows *submitted doc ↗* and the date sent for a done item. Items done without
  a link show *no proof · + add*, so proof can be attached afterwards. For an open item it shows
  the grant's **reports folder ↗**, so the documents are one click away.
- The same box appears wherever an item can be marked done: the grant's Reporting card and the
  Tasks page too. **The link is required**: an item can't be marked done without one. Items marked
  done before this rule show *no proof · + add*, so the document can be attached later.
- Click a row to open its grant (or the donor, for an account-level item).
- **Adding, rescheduling or deleting** an obligation happens on the grant's Reporting timeline card,
  where a recurring report can be added once and fans out into dated rows. See [Reporting](page:reporting).

Every change goes through the same validated, change-logged path as the grant page, so it shows in
the Edit log. Viewers see the same page and buttons, but the CRM refuses any change they try
to save.

## Related

- [Reporting](page:reporting): how obligations are added to a grant, including recurring ones.
- [Agreements](page:view-agreements): the grant-by-grant paperwork check.
- [Tasks](page:view-tasks): where an item shows up for its owner 2 weeks before it's due.
