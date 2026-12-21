# AI summaries

An AI-written summary sits near the top of three pages. Each one answers one reader's question:

| Page | Card | Answers |
|---|---|---|
| [Account](page:view-account-detail) | **Where things stand** | Where is this relationship, and what do we do next? |
| [Contact](page:view-contacts) | **Briefing** | Who is this person, and how do I talk to them? |
| [Grant](page:view-grant-detail) | **Compliance read** | Is the funder asking for anything we owe? Is a report slipping? |

They replaced the older AI layers in December 2026: the status brief, the donor concerns read for
Giving, the dossier and the profile text. An account's concern is what Giving shows as **Donor:**
and what Tasks lists under **Concern**.

## A worked example

Acme Capital's account card might read:

> **Where things stand** · AI · written 23 Nov 2026
> The relationship is positive and active: a USD 1M unrestricted grant was approved for FY27–28
> and the first $500k tranche arrived in September. The 6-month report is due 1 December. [2]
>
> **Open items**
> - The 6-month interim report is due 1 Dec; the financials are with finance for checks. [1] ✓ resolved · hide 30 days
> - The AOF Summit Survey is still outstanding; Lauren sent a reminder on 29 Oct. [1]
>
> **Next moves** · 1. Submit the interim report by 1 Dec …

The **[2]** after a line is its sources: click it and the messages, notes or gifts behind that
line open underneath, each with its date, who wrote it and where (a Discord channel, an email, a
CRM note). An email has an **Open in Gmail ↗** link to the thread; click a long message to show
all of it, and click the **[2]** again to close. A source that has since been deleted, or a
message older than the activity log, says so. A line with no source is never shown, because the AI is only allowed to say what a
message, note, gift or document supports.

## What each card holds

- **Account:**
  - a relationship concern (amber or red). It has to be one of five things: the funder said they are
    unhappy, their money is held, late, cut or at risk, Avanti is delivering less than it committed,
    something Avanti promised them is overdue, or their next tranche or renewal waits on Avanti.
    It must also be about an approved, signed or on-hold grant, a grant that ended in the last
    two years (a final report can still be owed), or giving in the last two years. A proposal
    the funder has not decided on yet is pipeline, not a concern, even if it is slow or over
    their budget. The concern is the most serious such open item, marked ◐ (amber) or ● (red) in the
    list, and the card names which kind and which grant. Resolve that item and the concern goes
    with it. A slow assistant, a missed call with a prospect, Avanti's own bank, an event invite
    or a board debate never shows as a concern;
  - where things stand;
  - **open items** carried from night to night;
  - next moves and the dates coming up;
  - **the next move** shown on the Giving page: the CRM picks the most urgent step and how
    urgent it is (an overdue report, a renewal to ask for, a passed decision date, a long silence),
    and the summary only words it, adding the person or detail that makes it concrete. If the move
    changes before the next night's run, Giving shows the CRM's own line. See [Giving](page:view-giving);
  - sensitivities (anonymity, 80G / 10BE / US tax receipts, CSR or FCRA limits);
  - how we know them;
  - who the funder is, under **About this funder**.

  An item nobody has mentioned for 60 days is marked **confirm or close**.
- **Contact:** who they are (role, organisation, background), their connection to Avanti, and
  talking points from notes, their profile and their recent emails. Health, family, religion and
  personal finances are never written. Phone numbers and email addresses are removed.
- **Grant:** a checklist of compliance asks (utilisation certificates, audited statements, data
  requests), delivery concerns and slipping reports seen in the funder's channel. Reporting dates
  and the document checks on the grant page come from the CRM itself, not the AI.

## Your word beats the AI

If you can edit, each card gives you these controls:
- **✓ resolved** on an open item. It moves to *Recently resolved* as "marked resolved by you",
  and the AI cannot reopen it. **reopen** undoes it.
- **hide 30 days** on an open item, when it is not a real issue right now.
- **Not a concern…** on the concern, when it is not one. Say why: the note is required, and it is
  shown to everyone. The concern is hidden for 30 days (or until the date you pick) on this card,
  on [Giving](page:view-giving), on Tasks and on the account page. The card then shows one grey
  line with the note, who and when, and **Undo**, which asks why it should show again. The account
  page's Needs attention lists it with the other flags switched off on purpose.
- **✎ This is wrong**: write the fact the summary got wrong ("The FY28 renewal was approved on
  20 Nov"). It is kept and given to every later rewrite as always true. It is listed under
  *Corrections given*.
- **✨ Generate summary** (on a page with no summary yet) or **↻ Regenerate** (top right of the
  card) writes it now, in about a minute. Use it before an unexpected call with someone the
  nightly run does not cover.

A pinned note on the account steers the summary the same way.

## From Claude

In claude.ai, with the Avanti connector, staff can ask about a summary ("where do we stand with
Acme Capital?", "which funders have an amber concern?"). Claude reads the same summaries and says it is
quoting the CRM's AI summary. If you have **Can edit from Claude**, you can also say "mark the
UC item for Acme Capital resolved" or "Acme Capital's summary is wrong: the renewal was approved on 20 Nov".
That is logged as you, exactly as if you had clicked. Generating a summary stays a button on the page.

Summaries are for Avanti staff: anyone using the connector who is not on the CRM's Team page
(board members, outside collaborators) cannot read them, because a contact summary is a briefing
on a private person.

## When it is rewritten

- **Nightly**, for records whose inputs changed. That means a new message or email, a note, a
  grant status or amount, a gift, a report going overdue, or a profile edit. Every record is
  also rewritten after a set time even if nothing changed: an active account after a week, a
  quiet account after a month, a contact after 60 days, a grant after two weeks.
- **Within about ten minutes** of a note being added, pinned, edited or deleted, a grant's
  notes or MoU summary being edited, or a correction.
- **"Inputs changed since"** next to the date means something has changed and a rewrite is
  coming.

Summaries cover accounts with a live or proposed grant, a gift in the last three years, an
upcoming meeting or recent messages, plus contacts with an event, recent contact or a board link,
and committed grants. Anything else shows **✨ Generate summary**.

## Status (December 2026)

The nightly and ten-minute rewrites were switched on on 24 Nov 2026, after the CRM owner and the co-CEO
reviewed a sample of 11, and the older AI layers were retired in December. The nightly run is
still filling in records that have no summary yet, up to 150 a night, so some pages show
**✨ Generate summary** for a while.
Accounts, grants and contacts take turns, so contact briefings fill in alongside the accounts
rather than after them. A record whose messages, notes or grants changed is always rewritten
before the backlog.

**Admins can switch it off and on** from the **AI summaries** card at the top of the
[Team](page:view-team) page. Off stops all new AI writing (summaries already written stay on the
pages, and Generate still works). The card also shows the last 24 hours (attempts and failures
by kind), how many summaries exist, and how the last nightly step went. Every switch is logged.
See [Nightly routine](page:nightly-routine).
