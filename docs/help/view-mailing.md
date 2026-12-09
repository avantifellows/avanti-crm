# Mailing Lists

The bridge between the CRM and Mailchimp. Every contact lives in the CRM; a **list** is a
Mailchimp tag or audience the contact belongs to (Donors USA, Prospects India, an event
audience, …). This is where you see who's on each list and move people on and off.

## What it's for

Mailchimp is where the emails go out; the CRM is the source of truth for *who* your contacts
are. The **Mailing Lists** page mirrors the Mailchimp audience so the two stay in step:

- One screen shows every list, grouped into **Fundraising**, **Comms**, and **Events**, each
  with a live member count.
- Contacts are imported from Mailchimp once, matched to the people already in the CRM by email
  (so nobody is duplicated), and new people are created for anyone the CRM didn't have yet.
- A contact who **unsubscribed** or whose address **bounced** ("cleaned") is imported but marked
  **suppressed** — kept for the record, never shown as an active list member, never emailed.

## How to use it

1. **Browse the lists** — the catalog page (**Mailing Lists** in the Comms section of the rail).
   Each card is a list with its member count; click one to see its members.
   Admins get two buttons here:
   - **↻ Pull from Mailchimp** — pull the latest audience + tags into the CRM (new members,
     tag/list membership). Safe to re-run.
   - **↑ Push to Mailchimp** — push CRM → Mailchimp: every *real* contact (kind ≠ imported,
     not suppressed) into the master audience as `subscribed` + tagged **All Contacts**,
     manual list changes synced as tags, and unsubscribes/bounces pulled back into the
     contact's mail status. CRM is the source of truth.

   Both run **automatically every night** (the nightly job does pull then push) — the buttons
   are just the on-demand version. New contacts you add in the CRM flow to Mailchimp on the
   next run; `imported` (raw-load, no signal) and unsubscribed contacts never do.
2. **A list's members** — name, company, owner, mail status, and how they were added
   (`mailchimp` = imported, `manual` = you added them). Tick rows to **remove** them from that
   list in bulk. Export the shown rows with **⤓ CSV**.
   - **💡 Suggested additions** — for some lists the CRM proposes people who *belong* but aren't
     on it yet: **Donors USA / Donors India** (anyone with a gift to that entity) and **Avanti
     Fellows Staff** (the team roster). Each row shows why; **Add** puts them on the list,
     **Dismiss** hides them for good (won't re-suggest), or **Add all**. Other lists (Peers,
     Govt Officials, Prospects, events) have no auto-rule yet and stay fully manual.
3. **Add / remove one contact** — on any [contact's page](page:view-contacts) the **Mailing
   lists** card shows their lists as chips. Click **✕** on a chip to remove; pick from **＋ Add
   to list…** to add.
4. **Move many contacts at once** — on the [Contacts](page:view-contacts) view, filter by
   **In list**, tick the rows, and use the **＋ Add to list** / **✕ Remove from list** bulk
   actions.

## How membership works

- **Manual wins.** When you remove a contact from a list by hand, that sticks — a later
  Mailchimp re-import won't silently add them back.
- **Suppressed stays suppressed.** An unsubscribed or bounced contact is never put on an active
  list, and syncing back to Mailchimp never resurrects them.
- **Two-way sync to Mailchimp** (pushing your CRM changes back as tags/audience membership) is
  planned; today the flow is Mailchimp → CRM on import, and you curate lists in the CRM.
- **Pushing contacts INTO Mailchimp is switched off** (since 6 Aug 2026). A bulk push in July
  added ~2,780 people to the Master audience with Organization, City, Country and both POC
  columns blank, so comms could not segment any of them; those members have been archived and
  the push is gated until contacts carry the fields comms requires — First Name, Last Name,
  Organization, City, Country, Avanti Fellows POC, Organization POC/Individual Donor, and at
  least one tag. If you run **Sync to Mailchimp** you'll get `disabled` back and nothing is
  written. Importing FROM Mailchimp, tag reconciliation for people already in the audience, and
  the unsubscribe pull-back all still run as normal.

- **Deleting or archiving a contact in the CRM does NOT unsubscribe them from Mailchimp.** The two
  systems hold separate copies of the address: removing the CRM record hides them here, but Mailchimp
  still has them and keeps sending. To actually stop the mail the address must be archived in the
  Mailchimp audience too, so ask for that explicitly when you clean someone out. Four ex-staff records
  deleted on 11 Aug 2026 were archived in Mailchimp the same day for exactly this reason.
- **A duplicate list has to go in Mailchimp, not just here.** Lists are read *from* Mailchimp tags, so
  deleting one only in the CRM brings it straight back on the next import. If two lists look like the
  same thing (there were briefly both a `CRM Import 6 Aug 2026` and a `CRM Import Aug 6 2026`), say
  so rather than emptying one — the tag itself needs deleting.

## When to use it

- "Who's on the Donors USA list?" → open that list from the catalog.
- "This person asked to come off our updates" → remove them from their lists on the contact page.
- "Add everyone I just met to Prospects India" → filter/select on Contacts, bulk-add.
- "Why is this deleted person still getting our emails?" → a CRM delete doesn't reach Mailchimp; the
  address has to be archived there too.

## CRM-only lists (Outreach)

Some lists exist only to record who we reached in a round, for example **Diwali 2026 · Messaged**
and **Diwali 2026 · Not messaged**. These live only in the CRM and are **never pushed to
Mailchimp**. They show under **Outreach (CRM only)** on the Mailing Lists page.

- **Create one:** admins click **＋ New list** on the Mailing Lists page and give it a name.
  Claude can also create one from chat.
- **Fill it:** the same way as any list: tick contacts on **Contacts** and use the bulk action,
  or add one person from their page.
- Use them to answer "who did we thank this Diwali?" next year, and to keep the people we
  deliberately left out from resurfacing.
