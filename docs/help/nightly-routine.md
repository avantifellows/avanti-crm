# The nightly routine

Every night a job runs that does the busywork around your records. It never changes the donors,
contacts, or grants the team owns — it only **derives** context and surfaces what needs action.
Here's what it does, in plain English.

## What it pulls in

- **Gmail** — your authorised inboxes, incrementally (only group threads of 3+
  people; raw mail auto-deleted after 30 days).
- **Google Calendar** — your meetings, to capture real grant conversations.
- **Discord** — team channels, summarised.
- **#field-photos**, **#field-visits-and-events**, **#chalo-school-chalein** and the other watched
  channels — field posts (text + images) for the [Field stream](page:view-field-stream).
  Each photo is kept at full size, and new field photos are described by Gemini for the
  [Field photo library](page:field-photo-library).
- **The comms photo master folder** (*Avanti Photos - Master Folder*, Comms Media Dump drive) —
  new event folders and photos become album posts in the Field stream; up to 2,000 photos a night
  are copied (2048px) and then described like any field photo.
- **Virtual Office attachments** — scanned checks and documents emailed by AF USA's outsourced
  finance team, filed into a shared Drive folder ([Virtual Office archive](page:virtual-office-archive)).

(You only get email/calendar pulled once you've [connected Google](page:how-link-email).)

## What it works out

- **Email ↔ account matching** — ties your correspondence to the right funder, and discovers new
  **contacts** from senders/recipients, tagging them to accounts by email domain. New addresses are
  **screened first** — shared mailboxes, bulk/campaign senders and bounce addresses are not added,
  and the run won't guess a name or organisation it can't read from the address. See
  [Contacts](page:view-contacts).
- **Activity feed** — the recent email/meeting history shown on each account and contact.
- **Dated tasks** — report deadlines, annual asks, grant submission deadlines and meeting prep
  all surface on [Tasks](page:view-tasks) as their date approaches, and clear themselves when
  resolved. (The old "awaiting reply" items — one per unanswered inbound email — were retired in
  September 2026: they never appeared on the Tasks page, and most weren't donor mail at all.)
- **AI summaries** — one summary per account, contact and active grant, up to 150 a night,
  records whose messages or notes changed first. Each claim cites the message, note or gift behind
  it, and a person's "resolved" always beats the AI. They replaced the status brief, the Giving
  concerns read, the dossier and the old profile text in December 2026. Admins can switch the
  nightly run off from the Team page. See [AI summaries](page:ai-summaries).
- **Open questions** — flags unclear items for the team to resolve.
- **Discoveries** — new people/accounts worth triaging.

## What it sends

- Nothing to Discord automatically. The old **morning priorities** post + per-owner DMs were
  **retired** (July 2026) — the CRM makes no scheduled Discord writes. The bot is slash-command
  only (`/donor`, `/contact`).

## What it doesn't do

- It does **not** edit accounts, contacts, or grants — those are yours. If a derived thing looks
  wrong, the fix is almost always in the underlying record you own. (See
  [Start here](page:start-here): the web app is the source of truth.)

## Plumbing (brief)

The job syncs data to cloud storage, refreshes the app's derived layers, and exports a queryable
copy. None of that touches your canonical records.
