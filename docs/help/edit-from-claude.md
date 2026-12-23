# Editing the CRM from Claude

The Avanti connector in Claude (claude.ai chat, the Claude app, or a Claude Code cloud session) can
**change** the CRM as well as read it, for people an admin has allowed. Say "mark Asha as RSVP'd for
the Bay evening" or "add a note to Acme Trust: wants the FY27 proposal by December", and Claude makes
the edit as you, through the same code the website uses.

## Turning it on

An admin opens **Team**, edits the person, and ticks **Can edit from Claude**. It is off for everyone
until then. Since November 2026 the fundraising team has it. What it lets them do is set in
**Claude permissions** on the same page (below).

The person's own role still applies: a viewer who ticks the box can still only read.

## Grant money and account type

Since 12 November 2026, anyone with **Can edit from Claude** can also change a grant's money and an
account's money fields from Claude: the yearly amounts and carry-forwards (typed with commas or ₹,
stored as digits), which entity's books the grant sits in and its currency, its grant code (must be
unique among live grants), its cost centre, which account the grant belongs to, and an account's type
and FC/NFC status. Claude can also **create a grant** (account, name and grant code are required).
**Money needs its own, specific yes.** For any change to an amount, a carry-forward, entity,
currency, which account a grant sits on, or an account's type or FC/NFC, Claude shows you a line
like *CONFIRM MONEY on grant Scholarships 2026 (G-12): fy27_amount 100000 INR -> 600000 INR* and
asks you to confirm that exact change. A general "go ahead" earlier in the chat doesn't count, and
the CRM refuses the write unless Claude sends that exact line back with your yes. Creating a grant
with amounts on it works the same way. Moving a grant to another account takes its tasks, linked gifts,
reports and meetings along, and is refused for the same reasons as on
[the grant page](page:view-grant-detail); Claude shows you the list first. Other edits keep the usual preview-then-confirm. Some older AF USA
grants have their amounts pinned by a startup fix and change back within the hour; those are
corrected in code.

## Who can do what: Claude permissions

Since 8 December 2026 what Claude may do depends on who you are, and an admin can change it. The grid
is at the foot of the **Team** page, under **Claude permissions** (admins only). Each row is a kind of
action, each column a kind of person, and each tick saves straight away and goes in the Edit log.

The three columns:

- **Editors (FR)**: anyone whose role is editor and who has **Can edit from Claude**.
- **Finance**: anyone whose role is finance (the finance lead). They don't need the box.
- **Admins**: anyone whose role is admin and who has **Can edit from Claude**.

What each can do to start with:

| What Claude may do | Editors (FR) | Finance | Admins |
|---|---|---|---|
| Everyday edits (notes, fields, creates, tasks, events) | yes | | yes |
| Other website edits (inline and grid edits, a donor's expected renewal) | yes | | yes |
| WhatsApp links to any contact | yes | | yes |
| Contact photos (set or replace one contact's photo, nothing else) | yes | | yes |
| Grant money (amounts, carry-forwards, entity, currency) | yes | yes | yes |
| Bank Recon tagging (map a credit, set its status, resolve a question) | yes | yes | yes |
| Receipts (type, method, recipients, the PDF, skip, **send**) | yes | yes | yes |
| Imports and adjustments (donation imports, deposit adjustments, budget feeds) | | yes | yes |
| Clean-up (merges, duplicates, bulk edits, deletes) | yes | | yes |
| Outbound (calendar invites, the push to Mailchimp, mailing lists, donor-page links, fundraiser pages) | yes | | yes |
| AI and heavy jobs (summaries, re-reads, email search, the pull from Mailchimp, migrations) | | | yes |
| Admin settings (dropdown lists, sync status, the AI-summary switch) | | | yes |

Two rows are fixed. **Reading** is open to everyone who can use the connector. **Never** is shut for
everyone, admins included: changing the team or this grid, deploying, linking a bank through Stripe,
and reading phone numbers, PANs or a private address book.

A tick never goes past the website. If the website keeps an action to admins (switching Google
Contacts sync live, refreshing every money feed, the Stripe bank import, cheque enrichment), Claude
can't do it for anyone else either.

Every change still lands under **your** name, marked *via Claude*, so money tagged or a receipt sent
from a chat shows who asked for it. Claude still shows a preview where an action has one, and money
still needs its own specific yes.

On the website a finance person is a viewer. Through Claude they get the finance column and nothing
else; they cannot edit donors, contacts or notes.

## What it can do

- **Add a note** to an account or a contact.
- **Set a guest's status on an event**: invited, RSVP'd, attended, declined, or remove.
- **Change almost any field on a record** that you could change on the website. Claude shows you the
  change (old → new) first and makes it only when you confirm. That includes:
  - **Owners**: an account's FR POC, a contact's FR owner, a grant's Ops POC, a task's assignee, a comms
    row's owner, and Board POC. Name the person however you like ("the co-CEO", "the co-CEO Goel", "VG", her
    email); if a first name matches two people Claude asks which. People marked inactive on Team can't
    be given new work.
  - **Renaming an account or a grant.** The account's grants, tasks, contacts and comms rows follow the
    new name, and so do a grant's tasks. If another grant on the account has the same name, the tasks
    stay with that one, and Claude says how many. A name another account already has is refused (merging
    stays in the website), and account names still can't contain a comma.
  - **Links**: which accounts a contact belongs to, and a task's account, grant or contact.
  - **A grant's details**: status, likelihood, type, start and end dates, application deadline and
    decision date, period, the proposal / budget / KPI / MoU / reports / folder links, the MoU summary,
    rejection reason, comms cadence and the quarterly comms plan.
  - **An account's comms plan**: core donor, comms engagement (H/M/L/NA/TBD), social handles and the
    donor-side comms contact. A contact's company, an event's host.
  - **Cancel** a task that was added by mistake (status Cancelled), or a reporting deadline (with a
    reason). Cancelled items stay on the record but are not counted as open or done. Nothing is
    deleted from a chat.
  - A grant's **reporting cadence** ("Quarterly Report, Annual Report"). The dated deadlines don't move with it.
  - Next steps, priority, job title, LinkedIn, location, task status and deadline, comms engagement
    details, a grant's flexibility, and similar. Dates are sent as YYYY-MM-DD.
- **Create** an account, contact, task, event or comms engagement (grants are created in the website).
- **Link two contacts as partners** (both ways, by contact), or clear the link.
- **Rename a contact** ("Kiran" → "Kiran Example"). Their tasks on the same account move to the new
  name, and their partner's copy of the name updates.
- **Delete a note you wrote yourself** — a note logged on the wrong person, say. A teammate's note
  can only be deleted in the website.
- A contact's **Often in**, **Avanti alum**, **Collaborator** and **Introduced by** fields.
- A contact's **Goes by** name ("Shar" for Bina): tell Claude "Bina goes by Shar".
- A contact's **photo**: give Claude the picture or a direct link to it. It finds the contact by
  email, id or exact name, shows whose photo it will set, and changes nothing else. See
  [Contact photos](page:contact-photos).
- **Who to talk to** at an account: tag contacts as decision maker, executive sponsor, champion,
  programme / CSR, EA or finance / compliance, mark the Grant Lead or someone to cultivate as an individual donor
  ("these seven are Acme Capital's champions"), or remove a tag, and set the account's **How to reach
  them** text. Claude shows the changes first.
- Task and meeting updates, reporting deadlines (added with their Program / Finance ticks in one
  step), archiving.

## What stays in the website

- Anything your column in **Claude permissions** doesn't tick (above).
- **Team members, roles, and the permissions grid**, for everyone (so a chat can't grant itself more
  access). Dropdown lists are admin settings: admins only.
- Fields the CRM fills in itself: a contact's communication status, champion, engagement and summary.
- **Phone numbers themselves.** Claude can make a WhatsApp link to a contact for an editor or admin,
  but it never reads you the number, and the phone column on the website stays admin-only.

## Where to see what Claude changed

**Edit log** has a **From Claude** tab. Every change made through the connector shows there, under the
name of the person who asked for it, marked *via Claude*.

## Notes from Claude

A note added from Claude is a plain note, the same as one typed in the Notes box on the website:
the account's AI summary picks it up in its ten-minute refresh. Sending the same note to the same
record twice in one day adds it once.

## Next steps

Setting **Next steps** replaces the old text. The old text stays in the Edit log.

## Example

You, in Claude: *"Set Asha Guest to attended for the Bay Area evening and note that she offered an
intro to her CFO."*

Claude looks up the event and Asha with a read, then makes two changes: her status on that event
becomes **Attended**, and a note lands on her contact page under your name. Both show in the Edit log
under **From Claude**.
