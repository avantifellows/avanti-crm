# Avanti CRM — Privacy & Data Handling

A one-page description of what the CRM bot collects, why, where it lives,
how long, and how to opt out.

## Lawful basis

Per-staff explicit consent via individual Gmail OAuth grants (no Workspace
domain-wide delegation). Each staff member runs `authorize_me.py` from
their own laptop, signs in with their own Google account, and explicitly
grants the bot read-only Gmail access. They can revoke at any time at
https://myaccount.google.com/permissions.

For donor data: legitimate interest in fundraising operations. Donor names
appear only because they emailed someone on staff or are listed in
Avanti's existing budget CSV.

## What we collect

From each staff member's mailbox — Gmail (last 30 days only):
- **Only** messages that are **not** private one-to-one emails — i.e. there
  are **3+ distinct addresses** across From/To/Cc (a third participant beyond a
  single sender↔recipient pair). A message between just two people is never
  collected.
- Headers: From, To, Cc, Subject, Date, Labels
- Body **snippet** (first ~200 characters as the provider returns it)
- Thread ID for grouping

Excluded automatically:
- Drafts, Spam, Trash (and, on Gmail, Promotions/Updates/Social/Forums —
  "Primary" category only)
- Any private one-to-one email (only two people on From/To/Cc) — your personal
  1:1 correspondence is never read

**Email signatures (Oct 2026).** For a contact with a blank job title, organisation or LinkedIn,
the nightly job takes the **newest donor email from them that the CRM already keeps** and opens that one
message, in memory. It does not search inboxes, and mail the CRM did not keep is never opened. It cuts
it down to its last lines (the signature), and asks the model for the title, organisation, LinkedIn,
phone and location written there. Only those fields are kept, filling blanks and never overwriting
what the team typed; the message itself is not stored. A phone number goes to the admin-only phone
table, not the shared contact. `signature_checks` records that an address was looked at, and when,
so it isn't read again for 120 days (`signature_enrich.py`).

**Paperwork searches (Dec 2026).** An admin can search connected mailboxes for 80G receipts, cheque scans,
Fidelity reports, the weekly donation report and grant documents. These can open
one-to-one emails and save the matching attachments to Drive. None runs on a timer, and each run is logged
with who started it (`mail_searches.py`; docs/help/search-email-paperwork.md).

**LinkedIn profiles (Oct 2026).** For contacts we are meeting, the team saves the person's public
LinkedIn profile ("Save to PDF") and profile photo into the CRM's private storage bucket
(`contact-assets/<contact>/`), so it need not be looked up again. Only signed-in CRM users can open
them. The education and recent roles read from the PDF are kept on the contact (`contact_profile.py`).

From Discord: messages in the 84 fundraising channels (organisation
permission, not personal DMs).

From the CRM web app: the donor list, contacts, and grants the team maintains there (the master record). A budget CSV still feeds the read-only finance tables.

From each staff member's Google Contacts, once they grant the Contacts permission:
- Their address book (names, organisations, titles, emails, phones, city, notes, labels), copied
  into **their own** private book in the CRM. Only they can search it. It never reaches the shared
  contacts, exports, the assistant or the read-only connector. It is refreshed hourly and deletions
  are mirrored.
- **Phone numbers of people who are also CRM contacts** (matched by email address) can be copied into
  the CRM's admin-only phone store, after an admin reviews them. No other entry leaves the
  owner's private book.
- **Writing back (Phase 2, Oct 2026).** Once an admin switches a staff member's account live, the CRM
  writes every CRM contact into their Google Contacts, in an "Avanti CRM" group: name, title,
  organisation, work emails, LinkedIn URL and the profile note, plus phone numbers for admins only.
  A matching contact already in their book is updated in place. Before every update the whole
  Google contact is saved to `google_contact_backup` in the CRM database so it can be restored;
  that table, the link table and the sync state are never served by the read-only connector.
  Nothing is ever deleted from anyone's Google Contacts. Until an account is live, the push is a
  dry run that only reads.

## What we don't collect

- Email body beyond the ~200-char snippet (a contact's signature lines are read in memory to fill
  blank fields, and not stored; see above)
- Attachments (filename only), except those the paperwork searches above are looking for
- Drive, or anything else outside Gmail, Calendar and Contacts
- Discord DMs
- Anything from inboxes whose owner hasn't authorized

## Where it lives

- **Google Cloud Storage** bucket in `asia-south1` (Mumbai region) —
  Avanti owns this directly, encrypted at rest
- Bot tokens, OAuth tokens, API keys in **Google Secret Manager**
- Source code in private GitHub repo `avantifellows/avanti-crm`

## Who has access

- The CRM owner (project owner) — full bucket access
- Avanti CRM Cloud Run Job — service account with read/write on the bucket
- Bot's Discord token — can read/post to fundraising channels the bot
  was explicitly added to

No one else. Bucket access can be expanded by the CRM owner on request.

## Third parties

**Anthropic** (Claude API). Each night, for each active donor, a JSON payload
of recent activity (account name, email subjects + ~200-char snippets, Discord
message text, prior task list) is sent to Anthropic's Claude API to produce that
donor's structured tasks + updates, and account names are sent to fill in
missing company domains. No raw email bodies leave the system — only subjects
and short snippets.

- Anthropic's standard API terms include GDPR provisions and explicit
  no-training-on-customer-data
- Data is processed in the US
- Snippets are short (~200 chars)

**Google** (Workspace, Gmail API, Cloud Run, GCS, Cloud Scheduler).
Google is the underlying infrastructure for both your mailbox and the
CRM. Data stays within Avanti's Google Workspace tenant.

## Retention

- Raw Gmail dumps: **30 days**, then auto-deleted by `cleanup.py`
- Discord raw messages: **30 days**
- Derived data (account/contact tables, per-donor tasks/updates, dossiers):
  regenerated each run, contains no raw message content beyond the 30-day window
- Bot tokens / OAuth tokens: kept until revoked

## Your rights

- **Opt-out:** revoke at https://myaccount.google.com/permissions →
  Avanti CRM → Remove. Your token stops working immediately. Tell
  the CRM owner so the file gets removed from storage too.
- **See what's stored about you:** ask the CRM owner; he can grep all data files.
- **Delete what's stored about you:** ask the CRM owner; takes minutes to run a
  removal script.
- **Object to a specific use:** any concern about how data is being used,
  tell the CRM owner or the co-CEO.

## Donor data subject requests

If a donor asks to be removed from the CRM:
1. Add their email and any aliases to a "redaction list"
2. Run `request_deletion.py --email <addr>` (TODO: not yet built; for
   now: manual grep/replace + re-run pipeline)
3. Confirm back to the donor

## Last updated

2026-05-18. Updated when material changes are made.
