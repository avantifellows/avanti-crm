# The CRM modules — what each one is

The web app (`server.py` + `webdb.py` + `apps_script/Preview.html`) is organised
around a handful of entities. The team owns these records (created/edited in the
app, stored in `crm.sqlite`); the nightly job only *derives* activity around
them. This is the map.

> Deeper context: entity overview in the [README](../README.md); the engagement
> score in [ENGAGEMENT.md](ENGAGEMENT.md); the UI pattern in [DESIGN.md](DESIGN.md).

---

## Accounts
**A donor** — a company, foundation, or individual. The master record.
- Carries: owner (`fr_poc`), **board POC** (`board_poc`, see below), **priority**
  (H/M/L), **location** (normalised *City, State*), **engagement** score + tier,
  grant totals, email domain, and an AI summary (see *AI summaries*).
- Two views: **Institutional** and **Individual** tabs (`listDonors` →
  `renderDonors`). Individual accounts are created automatically from gifts
  (`ensure_individual_accounts`).
- Profile: `getDonorFull` → `renderDonor`. It also computes **`needs_grant_record`** (a
  non-Individual account that received a gift but has no live grant — surfaced as an amber flag in
  the Grants section) and **`archived_grants`** (archived grants, hidden behind a "Show archived grants"
  toggle so a dead dup / squatted code is findable).
- **The account page** (`apps_script/modules/account_page.js`, one column since 18 Dec 2026):
  `renderDonor` fetches `getDonorFull` once, `_drawDonor` draws from the cache. Since PR 8 of the
  grant page redesign (21 Dec 2026) every section is a `box()` with the `page_rail.js` rail, as on
  the grant page: Needs attention (`p.issues`, below) · Tasks (the task card `id="dTasks"`) ·
  Details (the old right rail) · People · Grants (every grant links to its grant page;
  a Flags column from `_acctGrantFlags`) · Giving · Fundraisers · Reporting · Meetings and events ·
  Comms · Notes · Summary · Activity. An individual's page puts Giving before Grants. The header
  carries the Board POC beside the FR POC. Old tab and section names in `window._dTab` map to box keys (`_A_TAB`).
  Learn: `view-account-detail`. Tests: `tests/test_account_page_render.py` (rendered under node).
- **Editing an account in place** (`account_edit.py`, `apps_script/modules/account_edit.js`, 22 Dec
  2026). The page has no Edit button; `openForm('Accounts')` is for adding one. Two editor-only RPCs
  save what only the form could, one field at a time and never through `saveRecord` (which blanks
  what it isn't sent):
  - `renameAccount(account_id, name)`: `account_names.check_unique`, then `webdb.rename_account`, so
    grants, contacts, tasks and comms follow. Returns how many `links` moved.
  - `setAccountField(account_id, field, value)` for the fields in `account_edit.TEXT`: `domain`
    (reduced to a bare domain; shared mail domains refused), `folder_link` (http(s) only; refused for
    an account in `drive_config.donor_roots()`, whose link the hourly migration resets),
    `location_note`, `discord_channel`, `notes`. Returns the value as stored.
  Both log the old and new value. A refusal is a `UserError`; the page puts the old value back and
  shows the reason. Archive and restore use `setArchived`, as the form did. `getDonorFull` returns
  `own`, the raw stored text of those fields, because the profile fills `location_note` from a
  contact when the account has none. `fc_nfc` is read-only here: each grant sets its own.
  A new field in `SCHEMA["Accounts"]` needs a place on this page, and a test fails until it has one.
  Tests: `tests/test_account_edit.py`.
- **Needs attention, grouped by grant** (`grant_view.getAccountIssues(account_id)`, a read RPC,
  also returned by `getDonorFull` as `p.issues`; drawn by `account_issues.js`). It runs
  `flag_engine.evaluate` over the account's unarchived grants with the switch-offs applied
  (`flag_engine.context()` plus `suppress`), and keeps what `flag_engine.buckets()` keeps: open red
  and amber flags on committed grants, so its `counts` and `total` equal what Giving's three columns
  add up for the account (FLAGS.md problem 5: Cultivation, Rejected and Paused grants no longer
  add "missing on grant" lines; the old `cleanup` list is gone). Each line carries its
  `page_box` (`grant_view.page_box`), and the page links it with `go('grant', id, '#box')`.
  Account-wide flags (`flag_engine.is_account_wide`: the AI concern and an account-level overdue
  report) are listed once, in `account`, not on each grant; whether the concern should also show on
  a grant it names is undecided. `groups` are sorted by red, then amber, then name; `clear` lists
  committed grants with nothing open; `switched_off` lists the flags taken out on purpose, with the
  note, `by_name` and date. Tests: `tests/test_account_issues.py` (counts checked against
  `getDonations`).
- **No comma in an account name** (`account_names.py`). Contacts link to accounts through a
  comma-separated list of names, so "A, B" reads as two accounts and the account can never show a
  contact (Sample Consumer, 10 Nov 2026). `saveRecord` (create and rename) and `assignContact` refuse it with
  a message suggesting "·" or "/"; `webdb.insert` / `update_fields` / `rename_account` refuse it as a
  backstop; automated creators (gift donors, institution accounts, Discord, Benevity) swap the comma
  for " · " instead.

## Contacts
**The people** at those donors. One person can sit on **several accounts**
(comma-separated `account` field), e.g. an advisor who introduces multiple
donors. Carries own priority, location, `last_contact_on`, engagement, the
**events** they attended, a donor flag, plus its own **owner** (FR) + **board POC**
(below). A contact has one **primary email** plus an editable **Other emails** field
(comma-separated) for any additional addresses — the Mailchimp sync keys off the
primary. **Phone numbers are admin-only** (Sep 2026, `contact_phones.py`): they live in their own
`contact_phones` table, not on the contact row, so no shared read path (lists, the form, the change
log, the nightly export) carries them. Only `getContactPhone` / `setContactPhone` read or write it,
and both refuse non-admins; the change log records that a phone changed, never the number. The
Avanti connector reaches them only through `agentWhatsappLinks` (Dec 2026; any editor since 8 Dec 2026,
the `whatsapp` group of `agent_permissions`): it returns wa.me links for given contact ids with an optional message
(`{name}` → goes_by or first name), and skips numbers stored without a country code unless the
caller passes `default_country_code`. Its `crm_query` still refuses the table (data-assistant `crm.py` `_DENY_TABLES`).
`listContacts` / `getContactFull`.
**Contact page, edited in place (`apps_script/modules/contact_page.js` + `contact_edit.py`, Dec 2026).**
`renderContactDetail` moved here from Preview.html. Every non-auto field of `SCHEMA["Contacts"]` is a
box on the page (`tests/test_contact_page_render.py` fails if a new one has none), so there is no
Edit button; `openForm('Contacts')` is for adding. Viewers get the values as text.
- **Save**: `setContactField(contact_id, field, value, confirmed=False)`, editors only (not in
  `_READ_OK`), one column at a time and never `saveRecord` (EDIT is full-record there). It keeps what
  belongs with each field: `account` / `primary_email` / `other_emails` re-file the mail
  (`email_rekey`), `full_name` carries the tasks that name them and a linked partner's text copy,
  `partner_id` and `ea_to_contact_id` go through `partner_links` / `ea_links`, `institution` finds or
  creates the umbrella. Every write is change-logged with the old value.
- **A question before writing**: `{ok: false, needs_confirm: true, message}` with nothing written, for
  an address already on another live contact, a new institution, a new partner contact, or a partner
  who is linked to someone else. The page asks, then sends the same call with `confirmed=true`.
- **Refusals** are `apierrors.UserError`, so the box can say why and keep what was typed.
- `getContactChoices()` (editors) gives the account and institution names the boxes suggest, fetched
  when one is first opened. `setInlineField` on a contact uses `contact_edit.inline_write`, so a list
  edit of an address re-files mail too. The connector's `agentRenameContact` shares `rename`.
- **Refetch**: a save that changes other cards marks the page stale; it is fetched again only when no
  box is focused, unsaved or in flight. An answer that lands after you left the page touches nothing.
- **Archive / Unarchive** call `setArchived`, as the form does. **Phone** stays apart (above).
- `_cpDialog` (contact_picker.js) is the "pick one contact" dialog behind Partner and EA to.

**Contact page Activity (`apps_script/modules/contact_activity.js`, Dec 2026).** `getContactFull`
returns the account timeline as `feed` (account_events: email, Discord, notes, filed by account) and
the contact's own email as `activity` (the `activity` table, `entity_type="contact"`, matched by the
contact's addresses by `link_profiles.build_email_activity`, last 10, no account link needed). The
card draws `_contactFeed(p)`: both lists merged newest first, an email kept once per minute + subject
(reply prefixes and case ignored), since a message held in two mailboxes, or already filed on the
account, appears in both. It used to draw `feed` alone, so a contact with no account, or linked that
day, showed no email until the nightly rebuild. Contact items carry no Gmail link (`activity` keeps no
message id).
**Contact pickers (`contact_picker.py` + `apps_script/modules/contact_picker.js`, Nov 2026).** The
account page's **Assign existing** and the institution page's **Add contact** search on the server as
you type: `pickContacts(q, accountName, limit=60)` reads six columns of live contacts straight from
SQLite, leaves out anyone already on `accountName`, matches every word of `q` across name /
organisation / email / account, sorts unassigned first, and returns `{rows, total}`. Debounced 150 ms;
a sequence number drops any answer older than the latest query. They used to call `listContacts` (the
whole Contacts page with every giving/event/task join: ~2.2 s and 3.7 MB on prod) and draw nothing
until it arrived; `pickContacts` is ~15 ms and ~7 KB. Editor-only (not in `_READ_OK`); the connector
may call it (`agent_rpc.ALLOW_READS`). After `assignContact`, the account page adds the row to its
cached `_dP.contacts` and redraws (`_drawDonor`) instead of refetching `getDonorFull`, unless the
contact's mail was re-keyed (below), when it refetches in place (`_routeKeep`).
**Mail follows a linked contact (`email_rekey.py`, Dec 2026).** `assignContact`, `setContactField`,
`setInlineField` and `saveRecord` on Contacts (create, or an edit that changes `account`,
`primary_email` or `other_emails`) call
`email_rekey.on_contact_saved`, which runs the nightly `email:` pass for that one contact on the
SQLite `emails` and `account_events` tables: the owning account is `link_profiles.build_email_map`'s
rule (account_id, else the first account name that resolves) and `counterparties()` drops our own
and bank addresses, so tonight's rebuild files the mail the same way. Add-only; a failure is logged
with its traceback and leaves the link saved (`assignContact` returns `emails: -1`).
**Possible twins on the contact page (`contact_dupes.py`, Dec 2026).** `getContactFull` returns `dups`: the other members of any `getDuplicateContacts` group this contact is in (same primary email, or same `_name_sig`; dismissed pairs left out), so the contact page and the Duplicates page agree. Drawn by `apps_script/modules/contact_dupes.js` (`_cdupLine`). The Duplicates page is a rail row for editors (NAV `editor:true`). ~8 ms per call over ~4.4k contacts.

**Task owner (`task_owner.py`, Dec 2026).** One rule for who owns a task: the caller's pick, then the account's FR POC, then org config `default_fr_poc` (a team_id; ignored and logged if it is not an active member). Used by `saveRecord` on Tasks (fills a blank assignee on create and edit), `_grant_owner` (ops POC first), the KB-cleanup tasks, `_effective_owner` (transfer, FR POC, inbox, owner stored at reconcile, then the default) and `getTodos` for hand-made tasks. It never writes `accounts.fr_poc`.

**Renewal state (`grant_renewals.renewal_state`, Dec 2026).** One definition of a committed grant's renewal: `not_renewing` (no_renewal="1"), `started` (a live grant renews it, `renewals_by_id`) or `not_started`. `needs_renewal` is `not_started` inside the six-month window (the Renewal not started flag). `renewal_brief` adds the year it ends (`year_of`) and the renewing grant's id and stage; `getGivingHistory` sends it as `grants[id].renewal` for committed grants, and `apps_script/modules/committed_renewal.js` draws the Committed sheet's Renewal column for grants ending in the viewed year.

**Goes by (`goes_by`, Nov 2026).** TEXT column, blank by default: the name a message greets the
contact by when it isn't their first name ("Shar" for Bina Sethi). On the contact form, on
the contact page (`contact_page.js`),
and in the connector's agentPatch / saveRecord allowlist (`agent_rpc.FIELDS["Contacts"]`). Drafting
rule, for people and for Claude: greet by `goes_by` when set, else the first word of `full_name`.
The receipt PDF keeps the full name (a formal document); its covering email greets by `goes_by`.

**Thank-you addressing (`thank_you.py`, Nov 2026).** The CRM owner's rules for any donor thank-you: greet
by `goes_by`, else first name; when the contact has a `partner_id` with an email, thank both (email:
partner in cc; WhatsApp: one message each). `greeting_name(addressee, contact)` and
`partner_cc(contact, to)` apply only when the addressee IS the contact (same words, any order), so an
organisation, a family fund (`receipt_donor`) or a joint record ("A & B") keeps its full name and no
partner is copied; the free-text `partner` column is never addressed. Used by `_receipt_context` /
`sendReceipt` (cc = `receipts.CC_EMAIL` + partner, returned as `cc`). The full drafting rules for
Claude (thank line, attendance check, review-before-send) are the connector's
`get_guide("thank_yous")` (data-assistant `mcp-server/references/thank-yous.md`).

**Stored LinkedIn profiles (`contact_profile.py`, Oct 2026).** Files in the private bucket at
`contact-assets/<contact_id>/{photo.jpg,linkedin.pdf}`, uploaded from a laptop with
`python contact_profile.py push C-x --photo f --pdf f`, served to signed-in users only by the
`/contact-asset/<cid>/<file>` router (included in server.py). `ingestContactProfile(cid)` (editor RPC)
links what is in the bucket onto four contact columns (`photo`, `profile_pdf` as `/contact-asset`
URLs with `?v=`, plus `education` and `work_history` parsed from the PDF by the model; text via
pdfplumber), filling blanks only and change-logged. `education` and `work_history` are on the
contact form and page (`contact_page.js`).
Two more editable columns: `profile_summary` (drafted from the PDF when blank) and `talking_point`
("Talking point"). `repair()` runs at startup and fixes object-shaped lines ("{'Title': …}", the model's
answer before `_fmt_item`) and job titles that hold a whole LinkedIn experience line (`clean_title`).

**Contact photos (`contact_photo.py`, Dec 2026).** `setContactPhoto(cid, image_b64, mime)` (editor
RPC; the contact page's photo circle in `apps_script/modules/contact_profile.js`, redrawn in place) and
`agentSetContactPhoto(contact, image_b64|image_url, …, confirm, if_unchanged)` (connector; finds one
live contact by id, email or exact name; preview then confirm). Both accept JPEG/PNG/WebP ≤8 MB,
checked by decoding, re-encode to a ≤1000px JPEG without EXIF, write `contact-assets/<cid>/photo.jpg`
and set ONLY `contacts.photo` (+ one changelog row): never saveRecord, never the PDF or the parsed
fields. `image_url` is https to a public address only, no redirects. Their own permission group
`contact_photos` (editors + admins), apart from `ingestContactProfile` in admin-only `ai_jobs`.
Refused on staging (GCS read-only). Learn page `docs/help/contact-photos.md`.

**Event guest book (`event_profiles.py`, Oct 2026).** `/event-profiles/<event_id>` (editors only;
router included in server.py) renders a printable page from the event's RSVP'd/Attended guests and
their contact profile fields; donors = `listContacts`' donor flag or lifetime giving > 0, largest
first; prospects by name; guests with no summary/education/LinkedIn listed as "Nothing on file".
`?print=1` (the event page's "Download attendee profiles" button) opens the print dialog once the
photos load. Print flows the cards in two CSS columns (a grid row cannot split across pages).
`getEventGuestProfiles(event_id)` (editor RPC) returns giving / owner / summary / talking point /
photo / college for every guest, any status; the event page loads it after the list and adds the
Giving and Owner columns and the blurb under each name. Owner = `listContacts`' `fr_poc` (the
contact's owner, else its account's FR POC) mapped to the team member's name.

**Contact details from email signatures (`signature_enrich.py`, Oct 2026).** Nightly step
`signature_enrich` (after `link_orphans`): for contacts missing job_title / organisation / linkedin,
fetch the newest message FROM them in any connected staff inbox (`from:` search, format=full, held in
memory), cut quoted history (`signature_block`), keep the last 14 lines, and have the model return
title / organisation / linkedin / phone / location, 8 signatures per call. Writes fill BLANKS only:
job_title, linkedin, location_note via `getFormConfig` + `saveRecord`, organisation via
`setInlineField`, phone via `contact_phones.store` (the admin-only table). User `signature` in the
change log. `signature_checks(email, checked_at, found, fields)` stops re-reading an address for 120
days. Order: contacts created in the last 3 days, then backlog by latest email received from them;
`--limit` 60 a night (`SIGNATURE_LIMIT`). Per-contact write errors are logged with a trace and
counted, never fatal, because a failed step aborts the rest of the nightly chain.

**A contact's money is their own, never their employer's (Oct 2026).** `listContacts` reads Committed /
Received / Total from `_giving_maps()` only through an account typed `Individual` (`ind_names`);
`getContactDonations` lists an account's grants only when it is Individual; and `getContactFull`
leaves `account_derived_stage` blank for an organisation account, so an employee is not labelled a
donor off their company's grant. The organisation's figures stay on the account page. Known edge:
an individual whose account is typed Foundation (Asha Example, Sunita Yadav) shows no money on the
contact row until the account type is corrected.

**Event guest status (`event_attendance_rpc.py`, Oct 2026).** `setEventAttendance(eventId, contactId,
status)` is the app's only write path into `event_attendance`: status ∈ invited / rsvped / attended /
declined, blank removes the guest. It collapses a person's duplicate rows on that event to one and logs
to the change log (`table_name='event_attendance'`, `row_id='<event>:<contact>'`). Editor-only (not in
`_READ_OK`). The event page lives in `apps_script/modules/events.js` (status menu, add-a-guest search).
Before this, every RSVP needed a `migrate_*` file and a deploy.

**Who triages a discovery (`discovery_owner.py`, Nov 2026).** A discovered contact at an unknown
organisation becomes a "Tag contact" task, and an unlinked sender a "which donor is this?" question.
Owner: the FR POC of an account with the same domain; else the active teammate whose mailboxes hold
the most mail with that address (`emails.viewing_user` → member via `discovery_owner.mailbox_map`,
aliases included, leavers and shared mailboxes ignored); else a named teammate (`FALLBACK_OWNER = "MD"`). It used
to be one fixed person, which left 2,034 open tasks on them when they left.
**Whether there is a task at all** (`discovery_owner.resolve_account` / `needs_task`, Nov 2026):
`promoteDiscoveries` first asks which account the domain points at (what that links them to is `email_match`, below) — `link_orphan_contacts.find_account` with
exactly one live candidate (saved domain, or a domain stem naming one account; it refuses our banks'
domains), else **colleague majority** (the other live contacts at the domain that are linked all sit on
one account and are at least half of them). Our own domains and free mail never link. Only an unlinked
contact that **one of us wrote to** (To/Cc of a message we sent, in the `emails` table) gets a "Tag
contact" task; .edu/.ac.*/.gov*/.nic.in/.mil and `email_common.non_person_email` addresses never do.
Why: on 10 Nov 2026 all 2,068 open tasks were closed by hand — 70% were organisations nobody wanted as
an account. Replaying them against the post-cleanup data, the two linkers settle 343 of the 350 that
ended up linked with no wrong link; "any one linked colleague" was tried and spread single mislinks
(9 EY auditors onto Sample Services Foundation), hence the majority rule. The CRM owner chose the two-way-mail task signal
(~25 a month at the old rate); "domain has 2+ contacts" would have made ~1,000 tasks, none useful.

**Who becomes a contact (`person_gate.py`, Aug 2026).** Both creation paths —
`link_profiles.collect_candidates` (nightly) and `server.promoteDiscoveries` — screen an
address before creating it. Three layers, cheapest first: the rule layer
(`email_common.non_person_email` → role / esp / bulk-subdomain / domain-as-local / machine),
then the context layer (≥2 outside human participants **and** fundraising/programme subject
text, capped so a blast doesn't count), then Gemini for the rest. Gemini is told whether a team
member wrote to or met the person (`we_wrote`: To/Cc of a message we sent, or a shared meeting)
and that a personal mailbox is not evidence against work, and "work" is defined as the
fundraising/partner side — NOT vendors, students, applicants or pitches. Two-way contact is
context, not a pass: a keyword rule on it was tried and its dry run over the backlog let in ~30
payroll/legal/insurance vendors and ~11 students alongside ~56 donors. Verdicts persist in
`person_checks`; only a **non-person** also goes to `ignore_list`, which is what stops the nightly
recreating what a cleanup archived. A "person, but not work" verdict is not terminal: it is
re-asked when two-way evidence appears that it was not judged with (verdicts reached with it are
tagged `[two-way]`), or after `RECHECK_DAYS` (30). Before Oct 2026 the LLM saw no two-way context
and every rejection was ignore-listed, so 369 people — among them a donor on a 1:1 thread with
four of us — were shut out and no personal mailbox was ever kept.
`contact_rescreen.rescreenRejectedContacts` (admin RPC) lists the backlog people we wrote to for a
human to review, and with `emails=[…], apply=True` creates exactly the reviewed ones. Fails **closed** — an LLM error leaves the address
uncreated and uncached, so a transient failure can't blacklist a real donor.

**Where a discovered contact's name comes from (Aug 2026).** The message header: `From` for a
sender, and the `To`/`Cc` **display name** for anyone else on the thread — the pull keeps those in
`recipientNames` (`email_common.recipient_names` / `with_display_names`), having previously thrown
them away and left `collect_candidates` with only an address to work from. Guessing from the local
part is the last resort, and `contact_hygiene.name_from_email` is the ONE definition of that guess
(shared with `webdb.ensure_individual_accounts`): it drops bare initials and trailing digits, and
returns **blank** rather than invent, because `v.kapur@` says the surname is Kapur and the first name
is *unknown* — not that it is `V`. Roughly 20 contacts were carrying `H Hegde`, `K Qcl` and
`92 Harmanpreet` from the version that kept them. Parse a stored To/Cc field with
`email.utils.getaddresses`, never a split on `,` — a quoted display name legitimately contains one
(`"Lock, Erica" <e@example.com>`), and splitting loses the address entirely.

**Field hygiene (`contact_hygiene.py`).** The nightly used to manufacture the junk it stored:
`_org_from_domain` title-cased the domain stem (`Justjobsnetwork`, `Povertyactionlab` = J-PAL)
and `_name_from_email` jammed separator-less local parts (`Anjanaoza98`). Both now decline to
invent. Note the two name rules are deliberately different: `clean_full_name` (CRM) preserves
initials and never re-cases, because `Varun G Qureshi` and `Bela Bose` are complete names;
`split_for_mailchimp` is stricter, since a lone initial is useless as a Last Name column. One
shared rule for both jobs dropped those initials and would have corrupted 230 contacts.
`clean_contacts.py` applies the same rules to existing rows (dry-run by default; top level, not
`scripts/`, because `deploy.sh` only rsyncs root `*.py`).

## Team identity: `team_id`, not initials — and initials are generated
**Initials are not an input.** `server._auto_initials(name, taken)` derives the handle on
create — `Asha Example` → `AE`, extending on collision (`AE` taken → `ASE` → `ASHE`) and
falling back to a numeric suffix, so it is total: it always returns something free and a human
is never asked to resolve a clash. That is what went wrong on 2026-08-31.

The handle is **frozen** after creation: people learn each other's initials, and since records
point at `team_id` there is no reason to churn one. That freeze matters on the real data —
8 of 31 members carry a deliberately non-default handle (`Prem Example` → `PRM`,
`Vera De Poe` → `VDP`, `Asha Example` → `AX`) which the generator would not reproduce
and never touches. The field is read-only in the Team form, and `saveTeamMember` ignores
whatever the client sends for it.

## Departments: `server.ENUMS["department"]` and the Team form
A member's `department` is one of Fundraising, Operations, Finance, Comms, Technology, HR or Both.
It decides two things: which owner pickers offer them (`_team_picker_options`: Fundraising for FR
POC, Operations for Ops POC, Both for either) and whether an editor may manage the Lists page
(`list_admin.can_edit`). Finance, Comms, Technology and HR members are in neither picker. The
department is not the `finance` **role**, which is the permission (`agent_permissions.py`). The list
is written twice, in `server.ENUMS` and in the Team form in `Preview.html`; `tests/test_team.py` fails
if they differ.

## Board POC can name two people
`accounts.board_poc` / `contacts.board_poc` hold a **comma-separated list of team_ids** — the
same shape `cost_centre` and `reporting_frequency` already use, and one `_who()` already splits
and resolves. 14 accounts are sponsored by both the CRM owner and the co-CEO; because a single-select
could not express that, they were recorded as the sentinels `'AS/VG'` (12) and `'Both'` (2),
which named nobody the database could resolve and survived the team_id migration as raw text.
`webdb._migrate_board_poc_sentinels` converted them.

The picker offers each list entry **and every pair of the staff board members**, so two sponsors can now be chosen
rather than only preserved. `_inlineSelKV` renders a value missing from its option list through
`_who()`, so a pair — or a stale handle with no team row, like the two `contacts.owner` `'NS'`
rows — shows as a name instead of a raw token, and keeps its value instead of being dropped by
an unrelated edit.

## One person, one row
A member has ONE `team_id`, ONE set of initials and as many addresses as they like. The primary
address is chosen in the Team form from the member's **known** addresses (primary + `other_emails`);
the old primary is demoted to an alias, so anything resolving by either address still finds them.
A brand-new address goes through the self-service OAuth link flow, which proves the member signs
in with it — typing one into the form would point a login at an address nobody owns, and
`saveTeamMember` rejects it.

That gap is why the AF USA ops lead had two rows (`DS` with 418 records, `DSAFUSA` with 1): her AF USA
address had nowhere to live, so someone made a second member. A one-shot migration (since deleted)
folded them — records moved to her real id, the USA address became an alias, and the duplicate was
**archived, not deleted**, so its changelog history stays readable.

## Linking Discord (`team_discord_link.py`)
`suggestDiscordLinks` / `linkDiscordId` (both admin-only). Discord never exposes a member's
email, so a fully automatic match is impossible — but the bot runs with `intents.members = True`
and can enumerate the guild, so the CRM proposes and a human confirms. Scoring is deliberately
unwilling to guess: one shared common first name lands below the display threshold, so an
ambiguous pair surfaces as "no confident match" rather than as a wrong suggestion, and an
unmatched member stays listed rather than being hidden. `link()` refuses a Discord id another
member already holds — the same uniqueness rule initials now have.

## Team identity: `team_id`, not initials
Records stamp `team.team_id` — `TM-` + 8 hex, derived from the member's email so every
environment computes the same id for the same person, minted once and never edited. `initials`
is a **display label**. Renaming initials therefore rewrites nothing; `rename_team_initials` and
its cascade are deleted (see the internal PLAN-team-identity doc).

The token columns are listed in `webdb._TEAM_TOKEN_COLS`, and `_migrate_team_ids` swapped
the value in place (3,347 of 3,363 rows). Deliberately excluded: `donations.tagged_by`, which is
an audit field holding `'system'` and email addresses, not an ownership token. Sixteen values
survive as raw handles because none names one member — `accounts.board_poc` `'AS/VG'`/`'Both'`
and two `contacts.owner` `'NS'` with no team row behind them.

`_team_name_map()` is keyed by **both** id and initials, so a token it cannot resolve still
renders as a handle rather than as `TM-3f2a91c8`, and any literal missed in the migration
degrades to "still works". `_team_picker_options()` emits `team_id` as the value — the picker
writes what it offers, which is what makes a later rename display-only. `server._token_for()`
resolves a handle written in a code literal to the token to stamp.

## Team initials are a HANDLE, not a key (superseded — kept for the incident history)
Ownership across the CRM is stored as a team member's initials (`accounts.fr_poc`,
`contacts.owner`, `grants.ops_poc`, `tasks.assignee`, `accounts.board_poc`,
`contacts.board_poc`, `donations.poc`/`tagged_by`). Two consequences, both of which bit on
2026-08-31:

1. **An add must never resolve to an existing row.** The Team form sends `orig_initials=''` for a
   new member; `saveTeamMember` used to do `orig = payload.orig_initials or ini`, so an add
   became an edit of whoever already held those initials — a new member silently overwrote an
   existing member's name, email, department and role. The uniqueness check could not fire, because it
   required `initials != orig` and an add has them equal. There is now an explicit `is_add`
   branch: an add whose initials exist is rejected, and an edit naming a row that does not exist
   is rejected too (it used to fall through to an INSERT).
2. **A rename cascades, so the cascade list must be right.** `webdb.rename_team_initials` walks
   `_OWNER_TOKEN_COLS` with absolute SETs. Four of its entries named columns that do not exist
   (`contacts.fr_poc`, `contacts.contacted_by`, `tasks.owner`, `donations.owner`) and the loop
   skipped a missing column **silently** — so correcting SP→SHP moved 21 accounts and left 27
   contacts and 8 tasks pointing at an orphaned handle. The list is corrected against the live
   schema, and a missing column now prints a warning instead of passing quietly.

A one-shot migration (since deleted) repaired the incident (idempotent, gated on its own
signature and scoped to an explicit account-id list, so a re-run cannot sweep up accounts the new member
legitimately owns later).

### The global task list is built once and shared (`todos_cache.py`, Dec 2026)
`getTodos` with no account (the Tasks page, and `getNeedsCounts` behind the Giving badge) returns
one list that is the same for every user, so `todos_cache.items` builds it once and hands each
caller fresh copies. Concurrent callers wait for the build in progress instead of starting their
own: on prod the Tasks page's `getTodos` took 2-3.5 s because a Giving load's `getNeedsCounts` built
the same list in another thread at the same moment (four RPCs together after a write: 3.1-3.6 s
each on staging). The stored list is keyed on SQLite's change counter (`webdb._db_stamp`), every
parquet in `datastore.TABLES_DIR`, `open_questions.PATH`, `channel_links.PATH` and today's date,
and expires after `TTL_S` (60 s) regardless; `tests/test_todos_cache.py` fails if `getTodos`
starts reading a file the key does not cover. An account's list (`getTodos(user, accId)`) is not
cached. The tagging rows (unlinked `-fr` channels, unmatched senders, suggested accounts) moved
to `task_tagging.py` unchanged.

### The ⚠ needs badge counts `getTodos`, not the retired `todos` table
`getNeedsCounts` feeds the ⚠ badge on Giving + Accounts and the Needs filter on both. It now
counts the items `getTodos` returns — the same unified list those pages render — so the badge
and the list cannot disagree.

It used to count the **derived `todos` table**, which `getTodos` stopped reading when
`account_tasks` superseded it (see its docstring) and which **nothing has rendered since**. The
badge kept counting it: 1,481 open rows, every one `type='unanswered_email'`, spread over 80
accounts, of which **46 had no real open work at all** — a badge, and a Needs filter hit, with
nothing behind it. AF USA read **⚠ 697 against 2 real open tasks**: 695 of the 1,481 land on
that one account because Avanti's own staff are contacts on it (`owner@example.org`,
`director@example.org` — `link_profiles`' `email_to_account` matches sender *or*
recipient), so every thread they touch attaches to it. The rows were Notion invoices, Chase
balance alerts, PitchBook newsletters, FCRA portal mail, Google Docs share notifications.

The root cause is fixed separately, below. **The table itself is now retired**: pipeline step
8c and `webdata.run_todos` / `build_unanswered_todos` are deleted, the dismissal sidecar went
with them (`todo_dismissals.json`, `load_dismissed`, `merge_dismissals`, `server.dismissTodo`,
`AVANTI_DISMISS_PATH`), `"todos"` is out of `server.DERIVED`, and
`webdb._migrate_drop_todos_table()` drops it on boot.

**Retiring a derived table takes TWO lists, not one.** `server.DERIVED` is the READ path.
The WRITE path is `_import_derived`, gated on `webdb._RETIRED_TABLES`: it globs every parquet under
`data/tables/` and `to_sql(…, if_exists="replace")` anything not in `_SKIP_SQL` or
`CANONICAL`, and `refresh_derived` downloads them all from GCS first. Dropping `todos` while
leaving it out of `_SKIP_SQL` shipped to prod on 2026-09-08 and did exactly what you'd
expect: the migration dropped the table on boot, the refresh re-created it seconds later
from the stale `gs://…/data/tables/todos.parquet` the pipeline last wrote, all 1,481 rows.
The badge was already fixed so nothing user-visible broke — but the table was not gone.
`todos` is now in **`webdb._RETIRED_TABLES`**, a set of its own that only `_import_derived`
consults — deliberately not `_SKIP_SQL`, which means "human-owned, never replace-write over
the live canonical DB" and is re-exported as `datastore._protected_tables()`; listing a
retired *derived* table there makes `datastore.write()` refuse it as if it held notes and
archived rows (a test caught exactly that). The stale blob can be deleted too, but that only
saves a download per refresh — it is not what makes this correct.
`tests/test_needs_counts.py::test_the_parquet_import_never_re_creates_the_retired_table`
holds it. A "dismiss" instruction now lands as a
tagged note (there are no auto-todos to clear); a real task closes through `getTodos`' own
lanes. `tests/test_needs_counts.py` keeps the belt-and-braces check that a `todos` table
restored from an old backup still cannot move the badge.

### Email→account matching runs over the COUNTERPARTIES only

**Our banks are not counterparties either** (`bank_counterparties.py`, Sep 2026). AF USA banks
with Example Bank Chase, which is *also* a donor (Example Bank, the India CSR arm). `chase.com` and every
subdomain is only ever the bank; `examplebank.example` is shared, so only named bankers
(`BANK_ADDRESSES`) are excluded there; `jpmchase.com` is the donor. Bank addresses get no vote on
matching and are never proposed as contacts. Before this, banker KYC/wire mail domain-matched the
donor and filed banking chores on its page, and Chase's alert mailbox had become a contact. Add a
new banker to `BANK_ADDRESSES` — never a Example Bank CSR contact. Account type **`Grantee`** marks an
organisation AF USA grants *to* (Breakthrough); it is not a funder.

**Round 2 — the Indian banks (Sep 2026).** HDFC, Kotak and ICICI (plus ICICI Lombard) are treated
like JPMC: each could also fund us, so only **named** bank-side addresses are excluded
(`BANK_ADDRESSES`), never whole domains. `OUR_BANK_DOMAINS` gates guessing instead:
`link_orphan_contacts` never auto-links a contact on a bank we bank with. Its `_stem` used to turn
`kotak.bank.in` / `icici.bank.in` / `hsbc.bank.in` into "bank", which matched the only account named
"… Bank", so 27 bank staff and mailboxes had piled onto the **HDFC Bank** donor. Fixed, and the
27 cleaned (`apply_india`). `avanti.in` is one of our own domains.

`link_profiles.counterparties()` is the one predicate: the addresses on a message that are not
ours. All four matching passes — human `link:`, exact-contact `email:`, `domain:`, and the
subject-line `name:` — run over it. Whose thread it is, is decided by who we are talking TO;
that one of us is on it says nothing about which donor it concerns.

All four used to run over the raw address list. `GENERIC_DOMAINS` already folds in
`AVANTI_DOMAINS`, so the `domain:` pass was safe — but the `email:` pass matched our own
addresses straight out of `email_to_account`, and **Avanti's own US staff are contacts on
`ACC-AFUSA`** (eleven of them; the only account with any). So every thread a colleague touched
attached to the AF USA entity: **3,397 of 6,612 email rows (51%) carried an `ACC-AFUSA` tag**,
4,729 carried at least one reason that was one of us, and **2,577 were attributed on nothing
but our own presence** — those become unattributed, which is the honest answer for mail that
concerns no donor. It is also where the 695 phantom needs above came from.

Expect visible knock-on the first nightly run after this ships: `activity`
(`last_contact_on`, Warm/Cold/Dormant), the account activity feeds and `account_brief` are all
keyed on `matched_account_ids`, so AF USA's feed shrinks sharply and its last-contact date
moves. That is the correction landing, not data loss — the mail is still in `emails`, just no
longer claimed by an account it was never about.

## What counts as "giving"
`donations` holds every movement of money, so an account's lifetime total is not "sum the rows
tagged to it". `server._is_giving(d)` is the one predicate: it requires an `account_id`, excludes
money not yet in the bank (`server._is_pending_gift`: undeposited cheques, Stripe bank transfers
still clearing), and excludes `constants.NON_DONATION_TAGS` (lump `Bank-Deposit`
parents, `Reimbursement`, `Revenue`, `Reconciliation`, `Platform-Payout`, `Udhyam-Pass-Through`,
`Not a donation`, `Bank-Debit`). `_donations_by_account` and `_donations_ccy_by_account` both route
through it — until Aug 2026 they didn't, and six accounts were overstated by $7,323 in total
(Acme Capital read $602,608 against a real $600,000 because a reimbursement counted as a gift; a person
was credited with a $2,000 aggregator lump; YouTube ad revenue counted as giving).

### Funds available = Budgeted + Carry forward
A grant's money for the year is two stored halves and one displayed total:

| stored | column | means |
|---|---|---|
| Budgeted | `grants.fyNN_amount` | committed for year NN |
| Carry forward | `grants.fyNN_carry` | unspent money brought INTO year NN |
| **Funds available** | *summed at read time* | what there is to spend |

`getPipeline` returns all three per row (`budgeted`, `carry_forward`, `amount` = the sum) and
`amount` is what the phase totals accumulate. Both halves live on the **grant**, never on the
account — an account can hold several grants and a balance belongs to the one still spending
it. Surfaces: Giving's year column is "FY27 funds available" with the split under the figure;
the grant page leads with a three-row Funds-available card, both halves inline-editable; the
donor page's Grants table has `Budgeted | Carry forward | Funds available`.

**Both halves are read for the year being VIEWED** — `_gfield(ent)` / `_cfield(ent)` off one
`_gyear(ent)`, so a budget and its carry can never drift onto different years. That is why the
column carries a year at all: its undated ancestor meant "carried into the current year", and
on 1 April 2027 the same value would have been added to `fy28_amount` in silence. Columns run
`fy26_carry`…`fy32_carry` — FY26 because AF USA books on the calendar year, FY32 because that
is where the amounts stop; no back-years, since no carry was ever recorded for them.

Weighted pipeline uses **budgeted only** — discounting money already in the bank by the
probability of winning an ask is nonsense.

Every carry year is in `_INLINE_EDIT["grant"]`, not just the current one. The grant page's
**Edit all years** renders an input per year for both rows, and a field missing from that
whitelist fails the write while the cell still shows the typed number — the edit *looks*
saved. `fy28_carry` did exactly that until a test caught it.

**THE RULE, and it is the whole reason this is written down: a carry forward goes on the
grant STILL SPENDING the money, never on the new agreement that replaced it.** Three attempts
got here, and the first two both broke on that:

1. **Derived (`commitment − spend` per year), ~5× too high** — ₹7.33 cr against ₹1.53 cr
   audited. A CRM year-amount is a COMMITMENT, and the gap to spend is mostly money not yet
   DISBURSED, which lands in a later year and is already counted there.
   `webdb._migrate_reverse_mis_carry()` reverses it and still runs.
2. **`grants.opening_balance`, from the FY26 cash-flow schedule** (₹7.65 cr on 22 grants,
   2026-09-08) — **double-counted**, and was swept out the next day. Two faults at once. It
   was displayed *apart* from the year's amount and explicitly never added to it, so the same
   money could sit in two figures on one screen without either looking wrong; and the
   schedule parks a donor's balance on whichever grant its row names, which for a rolled-over
   donor is the NEW grant while the PRIOR one keeps spending it. SAM-ORG starts 2026-04-01
   and so cannot have generated an FY26 closing balance, yet held ₹1,78,54,644 while SAM-ONL
   carried ₹1,70,88,526 of the same rupees as an FY27 amount. Same shape on HOV-ALM,
   ₹1,88,000 beside ₹1,78,950.
3. **`grants.carry_forward`** — the same column renamed, and now SUMMED rather than shown
   apart. Fixed the display, but was still undated, so it would have rotted at the year roll.
4. **`grants.fyNN_carry`** — renamed once more, keyed by year.
   `webdb._migrate_year_carry` walks both hops (`opening_balance` → `carry_forward` →
   `fy27_carry`) with `ALTER … RENAME COLUMN`, so the figures ride along and no dead column
   is left behind; it runs before `_migrate_columns`, which then adds the sibling years.
   `fy27_carry` is in BOTH — the rename covers prod, the column list covers a fresh DB that
   has nothing to rename. Figures re-entered decision by decision in
   **`grant_carry_forward.py`** (a one-shot that ran on prod; removed from the repo Dec 2026, archived at `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12b/`); read the archived copy before touching one.

`grant_carry_forward.apply()` has five moves, and which one a grant gets is the judgement:
- **ADD_CARRY** — the sheet shows new money arriving, so the balance sits on top of the
  year's amount (14 grants; AFU-MIRROR and Acme Trust `TTX-COE` added 2026-09-22 — the latter
  keeps BOTH its commitment and the carry, the CRM owner's call).
- **MOVE_TO_CARRY** — the sheet shows *zero* expected receipts, so what is in `fy27_amount`
  was never a commitment; it is the balance being spent. It **moves**, and adding instead is
  exactly fault 2 above. SAM-ONL, HOV-ALM, and — added 2026-09-22 — Lodha (`GR-b2698471`)
  and a donor's corpus interest (`DEM-CORPINT`, all carry, which also absorbs the Girls
  Leadership balance from the now-binned `DEM-GIS`).
- **SPLIT** — the figure was typed as one lump that already contained the balance (Sample Consumer
  ₹5,00,00,000 + ₹1,59,770; Sample Logistics ₹20,00,000 + ₹65,760). Funds available is unchanged;
  only the provenance is recovered.
- **REOPEN** — a grant holding money has not run its course, and an Ended grant is not
  bucketed by the funnel, so its money would reach no total. USAID, Example Tech, the NFC pool,
  Sample AI → Approved (never Signed: that asserts an executed agreement on file).
- **NEW_GRANTS** — `DEM-CORPINT` ("Corpus Interest", ₹82,64,005 — as of 2026-09-22 all
  **carry**, not a budgeted amount) and `AFU-EXFLEX-FY26` (created empty: AF USA's flexible
  carry now sits on AFU-MIRROR per the audited Schedule IV).

**Refreshed 2026-09-22 to the audited Schedule IV** ("Closing Balance of Donors 2025-26"),
one figure at a time, with the run-once flag bumped so it re-applies over the 2026-09-09 pass.
Four existing carries re-numbered to the audited closing (SAM-ONL, Sample Consulting, EY, TATA
Motors — TATA Motors' UC column reads 0 but the CRM owner took the closing column); AF USA fell to
₹98,12,986; Acme Trust and Lodha added (Acme Trust reversing the earlier "ignore it",
keeping both its commitment and the carry); the Girls Leadership Program's ₹33,92,254 folded
into a donor's corpus-interest carry with its own grant `DEM-GIS` **binned**; grants whose
audited closing went to zero or negative (Sample Securities, Sample-La, the Sample Insurance rows, Sample Engineering, Branch,
Sample Chips, Hamied) deliberately **left as they were**, because a negative would net off Funds
available.

**The sweep at the end is not optional.** It blanks any `carry_forward` the module does not
list, which is what stops a figure nobody signed off surviving a DB restore — including
`AFU-EXFLEX-FY26`'s now-superseded figure. Run-once flagged, because the sweep would otherwise
erase a figure the team typed in afterwards.

`closing_cash_fy26` used to be a pipeline overlay feeding the donor page's "Unspent FY26" and
"Available" columns. **Nothing ever produced it** — those two columns were blank for their
whole life. Retired 2026-09-09; they read `fy27_carry` now, hardcoded to FY27 like the
`fy27_amount` beside them, so the pair move together at the year roll rather than one
silently mis-pairing.

The grant page's per-year table is **"Approved Grant Budget by Year"** (was "Amounts by
year", which did not say whose money or what state it was in), and its *Edit all years*
drawer is a two-row grid — Budgeted and Carry forward — so next year's carry can be entered
before that year is the current one.

**A carry forward on an INDIVIDUAL-type account is invisible on Giving.** `getPipeline`
excludes Individual accounts from the grants section (they roll up to the Individuals card,
which shows *donations*). Still true, still unfixed. That is what surfaced two mis-filed
records, fixed as records (`donor_reparent.apply_reparenting()` (a one-shot that ran on prod; removed from the repo Dec 2026, archived at `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12b/`)):
- **Asha Example** — `ACC-EXINDIV` retyped Individual → **Foundation**.
- **Ravi Test** — `EXS-NOD` ("Bihar Centres", ₹89,18,000 for FY27) was never his: it is
  **Sample Global's**. New Corporate/FC account `ACC-EXEVENT`, `fr_poc` carried over from his
  account (a grant's FR owner IS its account's — a blank there would leave the grant
  unowned), and `grant_type` Individual → **CSR**, which also brings it into the budget gate
  and the submission-deadline reminders. His own account stays, with no grants on it.

### Received vs Committed — never add them
`server._giving_maps()` returns three separate figures per account, plus lifetime:

| field | from | means |
|---|---|---|
| `received` / `received_usd` | donations in the current period | cash that arrived |
| `committed` / `committed_usd` | the grant's `fy26_amount` (AF USA) / `fy27_amount` (AF India) | what was promised |
| `outstanding_usd` | `max(0, committed - received)` | still to come |
| `total_giving` / `_usd` | all donations, all time | lifetime received |

They must never be summed. A grant's current-FY amount is the money expected and a donation in
that FY is that same money arriving; adding them books it twice. Until Aug 2026 the single
`giving` field WAS `received + committed` — the AF USA → AF India account reported ≈$913,739 from
$250,000 of wires against a ₹5,50,90,350 projection. It hid because AF India logged no donations,
so almost no account carried both halves; the audited-receipt backfill and hand-logged India
gifts ended that. `giving` / `giving_usd` survive as deprecated aliases equal to
`max(received, committed)` — a "live this period" signal, never a sum. Full reasoning in
[DONATIONS-VS-GRANTS-MODEL.md](DONATIONS-VS-GRANTS-MODEL.md).

Note the funnel reads `received_usd`, and only for Individuals — who hold no grants, so the
double-count never reached `_account_stage`.

The duplicate-accounts panel deliberately still tallies EVERY row — when deciding which of two
accounts to keep you want to see everything attached to each, not just the gifts.

## Bank debits + the AF India affiliate transfers
The Stripe Financial Connections nightly (`stripe_fc_import.run`) pulls the Chase feed. It kept
credits and threw away debits until Aug 2026 — which is how the AF USA → AF India transfers went ten
months unrecorded with nothing reporting the gap. Debits now store as `tag_type='Bank-Debit'`,
negative `amount`, full memo in `notes`; the tag lives in `constants.NOISE_TAG_SET` so every giving
path already excludes it, and `_donations_by_account` skips it explicitly in case someone tags one to
an account (a negative would otherwise *subtract* from that account's giving).

`mirror_india_transfers()` then books the affiliate wires as AF India inbound income against
`AFU-MIRROR`, matching `constants.AFUSA_INDIA_BEN_ACCT` — the **beneficiary account**, never the payee
name, because AF USA is the originator on every outbound wire and its name appears in third-party
regrants too. It shares an id scheme with the older hand-transcribed
`webdb._migrate_afusa_india_transfers`, so whichever runs first wins and neither double-counts.

## Archived records
`archived` is a TEXT flag on accounts, contacts and grants (`"1"` = archived, `""` = live; the
frontend guard is `_arch()`). Archived rows drop out of the default lists behind each list's
**Show archived** toggle. Since Aug 2026 they are also *visibly* archived wherever you meet one:
the detail page shows a **🗄 Archived** badge (`_archBadge`) beside the name plus an **Unarchive**
button (`_unarchiveBtn` → `setArchived`), and the ⌘K search **returns** archived accounts,
contacts and grants tagged `ARCHIVED` and sorted last. `searchContacts`/`searchGrants` used to
filter them out altogether, which left the Bin as the only route back to a record you could no
longer find.

## Owner + Board POC (relationship leads)
Accounts **and** contacts each carry two independent leads:
- **Owner** — the FR team member running the relationship (`fr_poc` on accounts,
  `owner` on contacts). Picker = the **Fundraising** team. **Grants do not carry their
  own FR POC** (Aug 2026): a grant's fundraising owner IS its account's, resolved on read
  by `server._grant_fr_poc`. The per-grant column drifted from the account in silence — no
  view showed both, so five grants were owned by someone other than their account's POC
  without anyone choosing that, and 125 sat blank because the field was easy to miss on
  create. `webdb._migrate_grant_poc_to_account` copied a grant's POC up into any account
  that had none (never over one that was set), then cleared the column. Ops POC is still
  per-grant. Every owner-derivation (tasks, reporting/deadline todos, meeting invites, the
  Giving column, the Giving CSV) reads the account.
- **Board POC** (`board_poc` on both) — the India or US board member / advisor
  sponsoring it. Picker = the **`board_poc` managed list** (Lists page, `list_admin`), NOT the
  team table: most board members are not CRM users (the AF USA ops lead, Nov 2026, could not assign AF USA
  donors to the AF USA board). The list is seeded add-only on every startup from team members
  with a `board_role` (value = their team_id, so existing data still matches); anyone else is
  added on the Lists page and stored **by name** (value = the name, immutable; the label is the
  editable display). Rename = relabel, retire = hide — never deleted, since records point at the
  value. Contacts list has a Board POC column, filter (matches either half of a pair) and a
  **Set Board POC** bulk action; the connector (`agent_rpc._board_poc_value`) accepts a list
  value or label.
Both are independent (a contact owned by SA can have VG as board POC) and contact-level
values are independent of the account's; in analysis a contact with no `board_poc`
**inherits its account's**. **Both are inline-editable** (via `setInlineField` → `_INLINE_EDIT`)
on the account page, the contact page, and the Owner column of the accounts/contacts lists —
using `_inlineSelKV` with the widened all-team picker (`webBootstrap.all_people`) and the
Board POC list (`webBootstrap.board_people` = `list_admin.options("board_poc")`). Accounts store
the owner as `fr_poc`, contacts as `owner`. A team member's **`board_role`** ∈ Board Member ·
Advisor · Executive · Other (Team page) now only seeds them onto that list. *(`board_poc` replaced the old account-only `as_vg`
enum — renamed across schema, exports, the pipeline parquet, and the dossier.)*

## Location (structured, GeoNames — `gazetteer.py`, `location_resolve.py`)

Location on contacts/accounts/events is a **structured** GeoNames pick, not free text. Each row
stores a stable **`geoname_id`** plus an optional **`location_note`** (nuance, or a legacy string
that didn't resolve); everything human-readable — city, state/region, country, lat/lon, the metro
region used by list filters — is resolved at read time from `gazetteer.py`, so there is one source
of truth and no denormalised copy to drift.

- **Data**: `data/sources/geonames_cities.tsv.gz` (world pop≥15k + India pop≥5k, ~37k cities,
  0.88 MiB gzipped, under the 1 MB-in-git rule) + admin1/country side files. GeoNames is CC-BY 4.0
  (attributed in the file headers, README, `gazetteer.py`). Rebuilt by `scripts/build_gazetteer.py`.
- **`gazetteer.py`**: `display(id)` → "City, ST"/"City, State"/"City, Country" (the string legacy
  consumers still read), `search(q)` (accent/alias-folded, population-ranked; alias map for renamed
  cities — Bangalore→Bengaluru…), `region_of(id)` (keyed on the id, so no name collisions like the
  old `_REGION_CITIES`), `by_id(id)`, and the **`searchLocations`** RPC that powers the picker.
- **`location_resolve.py`**: `resolve(text)` → `{geoname_id, confidence, candidates}` for the
  backfill and importers (high = pinned/unique, medium = ambiguous defaulted to most-populous, none).
- **The picker**: SCHEMA field type **`geoloc`** (accounts/contacts/events). The form renders a
  remote type-ahead (`_geoField` in Preview.html) that stores the `geoname_id`, beside a
  `location_note` text field. `saveRecord`/`setInlineField` validate the id via
  `server._coerce_geoname` (a stray free-text value is resolved, an unmatched one parked in the
  note). Read surfaces resolve through `gazetteer.view(geoname_id, note, fallback)`: the Accounts/Contacts
  lists, the Giving individuals rollup and the account/contact detail chips emit the structured
  display + a `region` (from `region_of`), and the list Region filter reads that `region` instead of
  the old `_REGION_CITIES` string map. The contact parquet's `city_region/state/country` are filled
  from the gazetteer. The legacy free-text `location` column is the fallback for a not-yet-backfilled
  row and is retired once every surface is on the structured fields (final cleanup PR).

## Private contacts (`private_contacts.py`) — per-user, owner-gated

A personal address book (a Google Contacts import) that **only its owner** can see, kept rigorously
apart from the shared `contacts`:

- Its own table **`private_contacts`** (owner = login email), **not** in `webdb.CANONICAL` and
  **never read by `_rows("contacts")`** or any of the ~38 shared contact read-paths. So it cannot
  leak into donor lists no matter how those evolve — isolation is structural, not filter-by-filter.
- Served only through **`searchPrivateContacts(user, q)`**, which hard-filters `owner == user`.
  A different user querying it gets zero rows, always (`tests/test_private_contacts.py`).
- **UI**: a “🔒 My contacts” button on the Contacts view opens an owner-only search modal
  (`_openPrivateContacts`). Everyone sees the button; each person only ever finds their own.
- **Import**: `private_contacts.parse_google_csv()` → `replace_for_owner()` (wholesale per owner,
  dedup within the file). Loaded as a one-shot from the Google Contacts CSV; the CSV is never
  committed. It is personal PII — it lives in the CRM SQLite DB (private GCS-replicated bucket,
  owner-gated), never in git.
- **Live Google sync** (`google_contacts.py`, Oct 2026, Phase 1 of the internal Google-contacts sync plan).
  The Connect bundle (`GMAIL_SCOPES`) now includes `auth/contacts`. The hourly task
  `vm/cron/tasks/google_contacts_sync.sh` (:35) runs `google_contacts.py sync`, which takes each stored
  token that carries the scope and resolves its slug to a team email (the owner). On the first run it
  does a FULL pull of `people/me` connections, replacing that owner's Google-sourced rows
  (`source` google-csv / google-api). Rows from other imports, such as `linkedin-bayarea`, are kept.
  Later runs are INCREMENTAL, using Google's sync token stored in `google_sync_state`; an expired token
  falls back to a full pull. Each row carries `resource_name` (Google's id), which an incremental pull
  upserts and deletes by. Contacts carrying `clientData crm_created=1` (ones the push itself made) are
  never pulled back; a personal contact the push only LINKED stays in its owner's book. The pull
  itself never writes to Google. One user's failure is recorded in
  `google_sync_state.error`, the others still run, and the exit code is non-zero. The kill switch is
  `app_config google_sync_disabled=1`.
- **Search spans identities**: `searchPrivateContacts` passes `_member_emails(user)`, because a synced
  book is owned by the Google account the person connected, which may be a linked identity rather than
  their login.
- **Phones for CRM contacts, from every book** (admin RPC `bookPhonesPlan(user, apply=False)`): a book
  entry whose email equals a CRM contact's primary or other email offers its numbers to
  `contact_phones`. The match is by email only. A dry run is the default; applying only ADDS numbers
  (de-duplicated on their last 10 digits) through `contact_phones.store`. The plan says how many books
  had a number, never whose. A book entry whose emails match TWO different CRM contacts (a family card, or a person entered
  twice in the CRM) is skipped and listed under `ambiguous`, since a phone on the wrong person is worse
  than none. `contact_phones.normalize` strips invisible bidi marks and Unicode dashes, and drops
  slots outside 7–15 digits. A typed non-number is refused with an error rather than read as "clear". `contactsSyncStatus` (admin) lists each account's last run and error.
- **Push: CRM → each user's Google Contacts** (Phase 2, `google_contacts.push`, runs right after each
  user's pull in the same hourly task). Every CRM contact goes into the user's **"Avanti CRM"** group
  (`contactGroups.create` once, or an existing group of that name is adopted; `group_resource` in
  `google_sync_state`). The push set is `push_set(admin)`: contacts with `IFNULL(archived,'') = ''`,
  minus those whose accounts are all binned, minus rows with no name and no email (merged-away dups are
  deleted rows). Field rules (`merge`, `new_person`): name/title/company from the CRM (LinkedIn) —
  an overwritten name moves to `nicknames`, an overwritten organisation stays as a second
  `current: false` entry; emails (`work`) and phones (`contact_phones`, **admins' books only**) are
  appended to the existing lists, never replacing them; `profile_summary` goes inside the
  `── Avanti CRM ──` … `── end Avanti CRM ──` notes block (`with_block`); the LinkedIn URL is appended
  to `urls`; `clientData crm_contact_id=<C-id>` is the link key. Updates send ONLY the changed owned
  fields as the `updateMask`, grouped so every person in a `batchUpdateContacts` (≤200) carries the
  same mask, with the etag from this run's read; each item's own `status` is checked, and only a
  confirmed write is linked (a refused item is counted `failed`, logged, and retried next run).
  **Link before create** (`plan`): our clientData key, then any email, then — in admins' books only,
  since matching a non-admin's entry on a number would reveal whose admin-only number it is — the last
  10 digits of a `contact_phones` number, and only when the names share a word (or the entry has none):
  a "Mom" with a donor's number is created alongside, not renamed. A Google entry already linked to
  another CRM contact is a *conflict* (reported, never duplicated); extra matches are *possible
  duplicates*. The name overwrite keeps `honorificPrefix`/`honorificSuffix` and compares on
  given+middle+family, so "Dr." alone is no change; an organisation already on the contact lower down
  moves to the front with its other fields intact. `google_contact_links(owner, contact_id)` holds `resource_name`, `etag`,
  `pushed_hash` and `in_group`; a contact whose hash matches its last push is skipped without reading
  the book, and the pull clears the hash of any linked contact edited on the phone (and unlinks one
  deleted there), so a CRM-owned field changed on the phone is put back next run. A contact leaving the
  push set is removed from the group only. **The one delete:** the card the push created for a
  duplicate merged into an already-linked keeper (`google_contact_deletes`, see the merge note). Before every update the whole
  person is saved to `google_contact_backup` (one row per version, skipped when the etag is unchanged);
  `python google_contacts.py restore --owner <email> (--contact C-x | --all) [--latest]` (`unsync`)
  returns names and organisations to the first (pre-sync) version and removes exactly what sync added
  (CRM emails, numbers, the LinkedIn URL, the old-name nickname, the notes block, the clientData keys),
  so values the user added since stay; it switches the owner's push off. **Safety**: `google_sync_state.live`
  is off by default, so the push is a DRY RUN that records `push_counts` (admins) and `push_report`
  (sample diffs — served only to the owner, `contactsPushReport`); `setContactsSyncLive` (admin)
  refuses to go live before a dry run exists. Outside prod `_people()` wraps the client in `ReadOnly`
  — reads go through, any write raises `WriteRefused` — so staging can dry-run a real book. A stale
  etag skips that batch until the next run's re-read; a 429 backs off (60s, 120s), then stops that
  user for the run. The task runs under `guard.sh` (`CHAIN=google_contacts`: a single-run lock, so an
  overrunning hour cannot create the same contact twice, and `logs/google_contacts_last_status.json`). Throttle:
  `PER_USER` 1,000 contact writes per user per run, `PER_RUN` 3,000 across users (least-recently-pushed
  first), `PAUSE` 2s between write calls. The Team page's **Contacts sync** column
  (`apps_script/modules/contacts_sync.js`) shows live · dry run · error · not connected per account,
  with Go live / Pause and, for your own account, the report and a "run a dry run now"
  (`contactsPushDryRun`). The three sync tables are on the MCP connector's deny list
  (data-assistant `mcp-server/app/crm.py`).
- **Nudge**: `ME.contacts_authed` / `ME.contacts_prompt`. The prompt is true when the user is
  connected, but no token of theirs has the scope and they haven't declined
  (`app_config contacts_declined:<email>`). `_gmailNag()` shows the Connect card first and the
  sync-contacts card otherwise. "Not now" calls `declineContacts`. The nav keeps a "Sync your Google
  contacts" link.

## Partner link (two-way) — `partner_links.py`

A contact's **Partner** is another contact: `contacts.partner_id` holds its contact_id, and
`contacts.partner` holds a copy of its name (written only by `partner_links`, kept for readers that
use the name). The form's picker is a contact ref with "+ Create": `resolve()` turns a picked id, or a
typed name that matches exactly one contact, into an id, and creates a contact on the same account
for a new full name (ambiguous or one-word names are refused, never guessed). `sync()` keeps the link
**reciprocal**: saving A with partner B points B back at A; changing or clearing A's partner clears
the orphaned back-link; pairing with someone already linked frees that third contact; a rename
refreshes the partner's name copy. Merging contacts repoints `partner_id` at the keeper.
`migrate()` runs at startup and links any contact that has a partner name but no id (a unique name
match, else the only match on the same account) — so loaders that still write only the name are
picked up on the next boot. Called from `server.saveRecord`, touches only direct neighbours, never
recurses, change-logs each write as `partner-sync`.

## Travel, alum and collaborator — contact fields

Four plain contact columns, each for a question the team asks: `travels_to` (free text, the places a
contact is often in — "who is in Delhi often" is a `LIKE` on it), `introduced_by` (free text),
`avanti_alum` and `collaborator` (TEXT flags, `"1"` or blank, offered in the form as Yes via the
`yes` enum). A collaborator works with Avanti rather than being asked for money:
`event_profiles.guests` lists them under **Collaborators**, not Prospects (one who has given stays a
donor), and ask lists should filter `IFNULL(collaborator,'') = ''`. The event page
(`getEventGuestProfiles`) carries `partner`, `alum` and `collaborator` for each guest's row chips.
The connector can set all four through `agentPatch`, and `agent_rpc` adds `agentSetPartner` (two-way
via `partner_links.sync`), `agentRenameContact` (carries `tasks.contact` on the contact's accounts,
refreshes the partner's name copy) and `agentDeleteNote` (only a note the acting person wrote).

## Contact segments — the newsletter split (`contact_segments.py`, Dec 2026)

`listContacts` returns `segment`, `segment_entities` and `segment_why` on every row: one of six
audience buckets (Existing India / US Donors, Existing India / US Prospects, Collaborators,
Untagged), or `Staff/Group` for an avantifellows.org address, a `team` email or `other_emails`
entry, or a role mailbox (`email_common.non_person_email == "role"`). Derived at read time, never
stored. The rule is `contact_segments.segment_for` (first match wins) over facts built by
`compute`:

- **Donor**: counting gifts (`account_gifts.counts`) on the contact's accounts — names in
  `contacts.account`, `account_people.contact_id`, `giving_vehicle.people_map` — or with their own
  `donations.contact_id`. Entity = the entity of the latest gift; `segment_entities` lists all.
  Platform accounts, `ACC-AFUSA` and `ACC-ANON-*` are left out of the account test
  (`excluded_account`). Also the `Donors India` / `Donors USA` lists; `Donors Europe` / `Global` →
  India unless the contact's side is AF USA.
- **Collaborators**: `collaborator = "1"` or the `Collaborators` list.
- **Prospect**: `Prospects India` / `USA` lists (`Europe` / `Global` → India unless AF USA-side), or
  a linked, non-archived account whose `server._account_stage` is Committed, Pipeline or
  Cultivation.
- **Untagged**: the rest.

A contact's / account's *side*: an account's latest counting gift entity, else its grants' entities;
AF USA only when no AF India appears. Lists come live from `contact_lists`
(tombstones, `source='removed'`, skipped — `active_lists`, which also feeds the In list filter).
`live_grants` + `stage_for` are the Accounts list's own stage inputs (live grants by name, and where
their gifts stand), shared so the two lists agree. UI: the Segment column
(reason as tooltip) and a multi-select Segment filter, in `apps_script/modules/contact_segments.js`. Learn page:
`docs/help/contact-segments.md`.

## Giving vehicles — the person behind a family foundation / DAF (`giving_vehicle.py`, Nov 2026)

`accounts.type` says what the money is; two account columns say who is behind it.
`giving_vehicle` is `''`, `'Family foundation'` or `'DAF'`, and `vehicle_people` holds the
comma-separated contact_id(s) of the person or people whose money it is. Both are added through
`_COLUMN_MIGRATIONS`. The vehicle keeps its type (Foundation), so `receipts.variant_for` still
sends it the 'fdn' confirmation, the Giving page keeps it in the institutional rollup, and giving
is counted once, on the vehicle (`_is_giving` is unchanged). What changes is who is a donor:
`server.listContacts` marks a contact as a donor, and gives them the vehicle's giving, when they
are in a vehicle's `vehicle_people` and the vehicle gave. It does this alongside the existing
Individual-account rule, now matched by `account_id` rather than the donation's copied
`account_name`. Contacts linked to the vehicle but not ticked (its staff) stay non-donors. The
Contacts donor filter and `event_profiles` (guest book, event Giving column) both read
listContacts, so they follow. Edits use two editor-only RPCs: `setGivingVehicle(account_id,
vehicle)` and `setVehiclePerson(account_id, contact_id, on)`. Both are targeted updates, never a
partial saveRecord. The UI is a menu beside Type on the account header, a ☆/★ per contact on the
account's Contacts tab, and an Accounts **Giving vehicle** filter. A DAF sponsor (Fidelity
Charitable, a community foundation) is never flagged: platform imports already book those gifts
to the recommender's Individual account. `giving_vehicle.migrate()` applies the six accounts
confirmed on 2026-11-03 (`BACKFILL`) once per version of that map. It fills blanks only and links
each person to the vehicle by name, so the hourly startup re-run never undoes an edit made in the
app. The derived stage remains Individual-only. Learn page: `giving-vehicles`.

## Who to talk to — contact roles on an account (`account_people.py`, Nov 2026)

"Who do I message at X, and how?" kept being asked before every organisation thank-you round (which
of Acme Capital's ~96 contacts are the deal team; Sample Finance's thank-you goes to Leela Kohli; at another funder you go
through the EA). Two stores on the account answer it:

- **`account_people`** (HUMAN_DDL, web-owned): one row per `(account_id, contact_id, role)` plus a
  one-line `note`, `updated_by`, `updated_at`. `account_people.ROLES` is fixed, and it separates what
  someone does in the decision from two markers (revised with the CRM owner on 10 Nov, before first
  deploy):
  - roles: `decision_maker` (approves / renews; signs), `executive_sponsor`, `champion` (inside
    advocate, e.g. a deal team), `programme_csr`, `ea` (an executive assistant; whose EA they are is
    `contacts.ea_to_contact_id`, see **EA to** below), `finance_compliance`;
  - markers (`MARKERS`): `lead`, at most one per account (`apply` takes it off the previous
    holder and logs that), and `to_cultivate`.

  `role_key` also accepts the labels, and a person may carry several tags. Contacts link to
  accounts by name, so a tagged person need not be linked to the account (the connector preview
  warns). `merge_account` / `merge_contact` repoint the rows (`merge_into`: a tag the keeper
  already holds stays one row, the keeper's note wins, and the keeper's lead wins).
- **Thank-you list (derived, never stored)**: everyone holding a `THANK_YOU_ROLES` role
  (decision_maker, executive_sponsor, champion, programme_csr). `for_account` sets `thank_you` per
  row. `finance_compliance` is never on it, and an `ea` is messaged only when they are the
  only route to the person behind them.
- **`accounts.reach_notes`** (`_COLUMN_MIGRATIONS`): free text for the rest ("Acme's gift came
  through the EA; the CFO is the relationship"). `_INLINE_EDIT["account"]` and
  `agent_rpc.FIELDS["Accounts"]`.

Reads: `getDonorFull` returns `people` (`for_account`: in ROLES order, lead first and to_cultivate
last, with the contact's name, goes_by, email and title, and `ea_to_contact_id` / `ea_to_name`:
whom that person is the EA of, from `contacts.ea_to_contact_id`). Writes:
- `setAccountPerson(account_id, contact_id, role, on, note)`: editor RPC, used by the website.
  It returns the new list so the card redraws in place.
- `setAccountPersonRole(account_id, contact_id, role)`: editor RPC behind the Contacts tab's
  **Role** column (a dropdown of the six roles, Dec 2026). It sets the person's one role on the
  account, replacing any other role (the note moves with it), or clears it with `""`. It refuses
  the markers and leaves them alone. The tab's **Title** column is `contacts.job_title`.
  Labels renamed the same month: `lead` shows as **Grant Lead**, `ea` as
  **EA** (key `gatekeeper_ea` until 15 Dec 2026; `role_key` still accepts it and
  `account_people.migrate` rewrites stored rows at startup), `to_cultivate` as **Cultivate as Individual Donor** (`ROLES` and the JS `ROLES` list).
- `agent_rpc.agentSetAccountPeople(account_id, [{contact_id, role, note?, remove?}], confirm,
  if_unchanged)`: used by the connector, preview then confirm. The fingerprint covers the
  account's current tags plus the request. It refuses two leads, and the preview names whose
  lead is replaced.

Both change-log on the ACCOUNT row as field `people:<role>`. UI:
`apps_script/modules/account_people.js` (the *Who to talk to* card `_acctPeopleCard`, the People table's marker
chips `_acctRoleChips` and Role dropdown `_acctRoleCell`, a green ● for the thank-you list), all in the account page's People section. Learn: `view-account-detail#people`.
Drafting rule for Claude: before messaging an organisation, read its `account_people` and
`reach_notes`; ask only if both are empty.

## EA to — whose executive assistant a contact is (`ea_links.py`, Dec 2026)

The `ea` role on an account says someone is an EA, not whose. With several partners and several
EAs at one funder, the team could not tell from the CRM which EA books which partner's time.

- **Store**: `contacts.ea_to_contact_id` (`_COLUMN_MIGRATIONS`, nullable TEXT): the contact_id of
  the person this contact assists. One way, EA → principal. The reverse ("EA: <name>" on the
  principal's page) is read, never stored, so it cannot drift. A principal may have several EAs; an
  EA points at one person.
- **Rules** (`ea_links.resolve`): a live contact only (never archived, never created from the
  picker), not themselves, not a loop of two. A typed name resolves only when exactly one live
  contact has it; otherwise `UserError` naming the problem.
- **Writes**: the form for a new contact (SCHEMA ref field **EA to**; `saveRecord` resolves it), the
  contact page's **EA to** picker
  (`setContactEA(contact_id, ea_to)`, editors; a targeted one-column write, never a partial
  `saveRecord`), and the connector (`agentSetEA(contact_id, ea_to_contact_id, confirm,
  if_unchanged)`, preview then confirm; agent_permissions group `edits`). Each logs field
  `ea_to_contact_id` on the EA's contact row.
- **Reads**: `getContactFull` → `p.ea = {ea_to: {id, name} | null, eas: [{id, name, job_title}]}`;
  `account_people.for_account` adds `ea_to_contact_id` / `ea_to_name`, so on the account page an
  EA shows "EA to <name>" in **Who to talk to** and beside their Role on the Contacts tab.
- **Merge**: `contact_merge.move_rows` → `ea_links.merge_into`: EAs of the dup now assist the
  keeper; the keeper takes the dup's own link when it has none; a self-link is cleared.

UI: `apps_script/modules/ea_links.js` (`_eaToHtml` and `_eaOfHtml`, called by
`contact_page.js`; `_eaPick` opens the shared `_cpDialog`). Learn: `ea-to`.

## Institutions
**Umbrella entities** that group accounts + contacts and roll up giving — e.g. a
foundation plus its employees' workplace gifts. Lets you see one consolidated
picture across related records. (Core model shipped — Phases 1-5; the old INSTITUTIONS_PLAN.md was
retired into the internal master plan.)

### People at a company who are prospects themselves (`company_people.py`, Dec 2026)
A company's account keeps the people and tasks that are about the company; someone there who might
give their own money has an Individual account at the same `institution_id`.
- `makeIndividualAccount(contact_id, name, task_ids, keep, confirm)` (editors; contact page button
  and the "this person" branch of Mark for outreach): without `confirm` it returns the plan and
  writes nothing. It makes the account (or uses the Individual account with that name), links it and
  the contact to the institution (made from the company when there is none), copies FR and Board POC,
  and moves the open tasks that name them, never one tied to a grant. `keep` leaves them on the
  company too, by default only if they hold an `account_people` role there.
- `for_account` is `getDonorFull`'s `institution`: on a company, `people` (stage from
  `contact_segments.stage_for`, next step from `giving_history.next_steps`) and `no_account`, the
  count at the institution on no account. A person's page never lists colleagues. It replaced
  `server._institution_rollup`, whose list of siblings no page drew.
- `task_account` routes a NEW task in `saveRecord`; the answer carries `moved_to`. Edits never move.
- UI: `modules/company_people.js`.

### What an email domain links (`email_match.py`, Dec 2026)
A domain gives the institution. `Placer.place` adds the account only when the person shares an email
or meeting with a contact on it, or the meeting title names it; the shared email or meeting does not
count at an `employers()` account (one whose institution also has a live Individual account), nor does
anything automatic undo `company_people.taken_off()` (read from the changelog). Used by
`link_orphan_contacts`, `promoteDiscoveries`, `calendar_ingest.contacts_from_events` and
`contact_rescreen`. `Placer.link` makes the company's institution if it has none, and never changes
one a contact already has. Filing of mail (`link_profiles.build_domain_map`, `apply_contact_links`)
and of meetings (`ingest_events`) by domain is unchanged for other funders and off at `employers()`:
there only the addresses of the account's own contacts file to it (`accounts.parquet` carries
`institution_id` for this).

## Cultivation (the "Prospect" stage — a *state of the account*)
**A relationship being cultivated *before* there is a grant.** There is **no separate
prospects table** any more — "being chased" is a field on the account: `accounts.stage`
∈ **Prospect · On hold · Nurture** (blank = a plain Contact). An account shows in the
cultivation list while its stage is set **and it has no live grant** — adding a grant
moves its *derived* position to Pipeline/Committed and it leaves the list automatically;
the stored stage stays, so a later **Rejected** grant re-surfaces it for re-chasing.
Cultivation fields live on the account: **potential support** (the $ range we'd ask),
focus area, application timeline, orgs supported, fund size, cultivation link/entity, and
a **primary contact** (a linked Contact row). `getProspects` / `getOpportunities` /
`saveProspect` (stage="Prospect" = "chase this") / `deleteProspect` (clears the stage) all
read/write off the account; the cultivation stage is also settable inline from the
account-page rail. The list is `renderOpportunities` (nav: **Opportunities**).

## The lifecycle (Contact → Donor) — one *derived* funnel on the account
One spine, computed at read time (`account_stage.py` — never stored except a person's ask
and the cultivation stage), precedence high→low: **Committed > Pipeline > Lapsed > stored stage > Contact.**
- **Contact** — known, not actively pitched (`stage` blank).
- **Cultivation** — actively chased, no grant yet (`stage` = Prospect/On hold/Nurture).
- **Pipeline** — a live Sent / Final-stages grant.
- **Committed = Donor** — an Approved/Signed grant (or, for individuals, a gift inside the
  current window). An ask to an individual is a stage on their account (`person_stage.py`), or a grant.
- **Renewals** — an individual who gave last year and not yet this year (`donor_renewal.standing`).
- **Lapsed** — *was* committed, nothing current now (org: the most recent committed grant's
  term has ended; individual: last gave before last year, or marked Not renewing). A blank/future grant
  `end_date` never reads as lapsed, so missing dates don't false-signal.
The position renders as a **stage chip** on the account page next to the engagement badge.

## Grants (the funnel)
One row per grant, tagged **AF India** (₹) or **AF USA** ($) — money is never
added across the two. Each carries a **grant type** (the *funder* type) — **CSR · Corporate · Individual ·
Foundation · Award** — which is a **column on Giving and on Accounts**, not just a filter.
**CSR is a finance classification** (an Indian company's statutory Section 135 money; it
drives the budget tool's CSR flag), so it is set by a person, never inferred: company money
not confirmed as CSR — a foreign company like Sample Global, any AF USA corporate gift — is
**Corporate** (since 2026-11-19).
It is an **account-level fact**: `funder_type.py` owns the vocabulary and the mapping from
`accounts.type` (**Corporate → Corporate**, Foundation → Foundation, Individual → Individual,
**Platform → Platform**, **Revenue → Revenue**; `Other`/untyped implies nothing and stays
blank, and **Award is never inherited** — an award is a competition we entered). `Platform`
(a giving conduit AF disaggregates — Give Freely, GiveIndia, UK Online Giving, retail) and
`Revenue` (earned income, e.g. YouTube) are real funder kinds, added Sept 2026; the same pass
retyped the accounts that had carried the non-enum `AF USA Donor` / `Institutional` /
`Anonymous` (which described the recipient, not the funder, so their Giving Type read blank —
`webdb._migrate_item7_account_types`). That one owner is used three ways: a **one-shot backfill**
(`webdb._migrate_grant_type_from_account`) filled the 176 grants that had none (170 live —
Foundation 96, Corporate 71 by account type); **`saveRecord` on create** inherits the
account's type when the form leaves it blank (quick-create never asks), so the blanks don't
come back; and `listDonors` / `getDonorFull` **roll it up per account** for the Accounts
column and the account-page chip (`funder_type.for_account` → the shared value, or **Mixed**
when an account's grants genuinely differ — after `funder_type.ACCOUNT_FIXES` no account
does, and the three that did are recorded there). A grant then
moves through one funnel:
**Sent → Final stages of approval → Approved → Signed**, with **Rejected** and
**Grant Complete / Ended** as the ends. A grant is "live" while it is anything but
Rejected or Grant Complete / Ended;
**Signed** carries the MoU link. A **Rejected** grant carries a free-text
**`rejection_reason`** (rejection is a grant outcome, not an account state — shown inline
on the grant page when status=Rejected). A **Deprioritized** status (added 2026-07) means
**we** chose not to pursue the funder — distinct from Rejected (they declined). Unlike Rejected,
it *does* produce a derived account state: `_account_stage` returns **"Deprioritized"** (ranked
above Contact, below Lapsed) so parked funders (DIV/Dharma/Elevate) stay visible and filterable;
it reuses the `rejection_reason` field for the "why we passed" note, sits at 0% probability, and is
outside `_LIVE_GRANT_STATUS`/the `_STAGE_*` sets (so it never counts in the active funnel).
**Renewal due** was a status for two weeks in Dec 2026 and is retired: renewal is a field
(`grant_renewals.py`). `webdb._migrate_renewal_due_status` moved its grants to In conversation and
removed it from the list; `LEGACY_BUCKET` still reads it as pipeline in an old export. An open ask with
`renews_grant_id` weighs at least `grant_funnel.RENEWAL_PROB` (**70%**) at any stage, through
`grant_funnel.ask_weight(row)`, the one function that weighs an ask (`giving_stages.weight`,
`getPipeline`'s `weighted`). 70% is from the CRM's own history (AF India renewals kept 84% of FY25
money into FY26, 80% of FY26 into FY27). Tests: `tests/test_renewal_ask.py`. The grant's **term** is structured
**`start_date` / `end_date`** (replacing the old free-text `period`); they drive the
org-**Lapsed** signal and were backfilled from the FY span. The grant detail page edits
**every field inline** (no big form — the Grants form is create-only); see [DESIGN.md](DESIGN.md).
The page is one column since 18 Dec 2026 (`apps_script/modules/grant_page.js`): Issues and tasks
first, then a **Details** section with four groups: **Status** (status, likelihood, submission
deadline, decision date, the rejection reason when it applies), **Term and people** (the term as one
start → end line, FR POC — written to the *account*, Ops POC, meeting cadence), **Classification**
(grant code, donor type = `grant_type`, `fc_nfc`, currency, entity, cost centres, flexibility,
line-item adherence, utilisation rule, reserves & surplus) and **Renewal** (with its buttons). The
money, documents, reporting, meetings, comms, notes and AI read follow; the MoU summary is last.
The account's name beside the **Grant** label and an **Open account →** button lead to the account.
**FC / NFC per grant (Dec 2026).** `grants.fc_nfc` (FC / NFC) moved down from the account, because
one donor can fund grants from both Indian and foreign money. [`grant_fcra.py`](../grant_fcra.py)
owns the rules: `for_grant` (own value, else the account's) feeds the Giving list, its CSV and the
Budget-app feed; `for_account` rolls live grants up for the account page and Accounts list
(`FC + NFC` when they differ); `on_create` gives a new grant its account's value unless one is
picked; `backfill` copied each account's value onto its blank grants once (`_once`, key
`grant_fc_nfc_from_account`). `accounts.fc_nfc` stays, as that default. Through the connector it
is a MONEY field on Grants, as it already was on Accounts.
**Grant code (2026-07, guarded 2026-09).** `grants.grant_code` is the **human-readable, editable** key
the budget tool joins on (e.g. `SMC-ALM`), distinct from the immutable `grant_id` (PK/URL). `grant_id`
stays decoupled and unchangeable, so renaming a code never breaks URLs or FKs. `searchGrants` (universal
search) matches on **and returns** `grant_code`, so a grant is findable by its code (e.g. `SMX-JNV`).
Editable inline on the grant page (Details › Classification).

The three rules now live in **[`grant_guards.py`](../grant_guards.py)** — pure functions over row
dicts, so they are testable without a DB and cannot drift between the write paths that share them
(`_apply_grant_code` is called by `saveRecord` create, `saveRecord` edit and `setInlineField`):

1. **Required and human on create.** A grant used to default its code to its auto id, and
   `_migrate_grant_codes` seeded every legacy grant the same way. The 2026-09-04 audit found **13
   live Approved/Signed/Sent grants** still on a `GR-xxxxxxxx` code — ~₹10.5 cr of committed +
   pipeline money matching **zero** `budget_lines`. Both create paths now demand a code
   (`grant_code` is `required` in `SCHEMA["Grants"]`; the donor-page **New grant** popup has its own
   box) and prefill `suggestGrantCode` — `<DONOR>-<PURPOSE>` on AF India, `USA-<DONOR>-<PURPOSE>` on
   AF USA, with the donor half taken from the account's **existing** codes and the MIS's own
   `donor_code`. That prefix reuse matters: Sample Consumer is `DMO-` in the MIS, so a hand-invented `SCN-`
   would have been unjoinable again. `_startChasingAsk` (one-click chase) takes the suggestion
   rather than prompting. An EDIT that omits the field keeps the stored code instead of blanking it
   (footgun #2), and a legacy auto code survives an edit — only *new* codes must be human.
2. **One live owner.** A live duplicate is refused; an **archived** grant never blocks a live one and
   is parked out of the way. Parking used to reset the squatter's code *to its own grant_id*, which
   is a **no-op when the archived grant's id IS the code** — exactly `MIX-COE` and `CRX-COE`, each of
   which carried two owners for weeks while `_grant_cc_owners` (keyed on the code, last-one-wins,
   archived included) picked whichever came last. `park_plan` now falls back to a `-OLD` / `-OLD2`
   suffix. `webdb._migrate_park_dup_grant_codes` applies the same rule idempotently at startup for
   dups that predate the guard.
3. **A committed grant has a donor budget — enforced, not advised.** `grant_guards.budget_gap` flags an
   Approved/Signed grant (phase from `server._grant_phase`, never re-derived) with no `budget_lines`
   under its code, unless the GRANT is flexible — `grants.grant_flexibility`, read by
   `grant_guards.is_flexible` (contains "flex" and is not "Not Flexible" / "Non-flexible"; **blank is
   NOT flexible**). It is deliberately *not* read off `cost_centre`: that string names BUDGET-APP cost
   centres, and rule 4 of the CRM/budget contract keeps what a grant is FOR in the CRM. Reading the
   budget app's bucket name to answer a CRM question is how SAM-ORG — 36 named centres, 6 DLIs —
   passed as flexible (changed 2026-09-16; before that the cost-centre tag decided).
   `grants.line_item_adherence` (Yes / No / blank = not set; Oct 2026) is separate from flexibility: it
   records whether the donor holds us to each budget line, is inline-editable on the grant page and
   rides `/api/budget/grants` to the Budget app. Its sibling `grants.utilisation` (Full utilisation /
   Carry forward allowed / blank) works the same way; `grant_budget_terms.py` (a one-shot that ran on prod; removed from the repo Dec 2026, archived at `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12b/`) loaded finance's first
   list (14 grants, 2026-10-01; run-once, fills blanks only).
   **`grants.utilisation` is the spend RULE** — labelled "Utilisation rule" since Dec 2026, so it is not
   read as the spend AMOUNT, which is a separate pair of fields (below).
   **`grants.mou_status`** (Attached / Draft / WIP / No MoU / blank; 5 Dec 2026) is the agreement's
   state, alongside `mou_link` (the file) and `mou_summary` (what it says). **`grants.utilised_amount`
   + `grants.utilised_as_of`** record how much has been SPENT, as of a date — ONE figure per grant, not
   per year column (the CRM owner's call): a new year's figure overwrites the old, the change log keeps
   history. `grant_mou_utilised.view()` owns the percentage: utilised ÷ `server._funds_available`
   for the year the as-of date falls in, on the entity's calendar (AF USA CY, AF India Apr–Mar FY);
   blank with no date or a zero base. It rides `getGrantFull` (`utilised`) and `getGrantUtilised`
   (the grant page's refresh after an inline edit). Since 18 Dec 2026 the grant page shows it only
   for a grant the Budget connector pull does not carry, and since 19 Dec Giving rows do the same:
   `budget_utilisation.utilised()` gives the pull's actuals and falls back to this view (see *Grant
   budget and utilisation* below).
   `utilised_amount` is a money field (`grant_guards._MONEY_FIELD_RE`: digits only, and the
   connector's money confirmation). Both are inline-editable, in the form, a Giving filter (MoU
   status) and patchable through `agentPatch`. Before these existed, seven grants got the Donor MoU
   sheet's status as a sentence in `mou_summary` (5 Dec 2026, `scripts/apply_sheets_to_crm.py`);
   `grant_mou_utilised.apply_interim_moves()` (a one-shot that ran on prod; removed from the repo Dec 2026, archived at `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12b/`) moved each into `mou_status` only while the text is
   still that exact sentence and the status is blank, so the hourly startup re-run never undoes a
   hand edit. Learn: `docs/help/mou-status-and-utilised.md`.
   `grants.surplus_use` (Yes / No / blank = not set; 13 Oct 2026) answers a narrower question than
   flexibility: may the money go to **reserves / surplus**? Flexible money (DMO-ORG, Example Foundation) can still be
   tied to the programme, so the two are separate fields. Inline-editable on the grant page and a
   Giving filter. First values come from `webdb._GRANT_FLEXIBILITY_FIXES` (Acme Capital, Wally Test on
   both books, AFU-MIRROR). The fundraising projection (`budget-projections/fundraising`) reads it.
   `grant_guards.flex_tag_conflict` / `assert_no_flex_conflict` then REFUSE a write that would leave
   a "Flexible — …" tag on a grant whose own flexibility says restricted or blank — the two-fields-two-
   answers state DEM-GIS and SMP-DEV were living in. **`entity = 'AF USA'` is exempt**: the MIS is an AF India artifact — 1 of 58 live
   AF USA grants matches a budget line, against 37 of 201 on the India side — so gating it would
   block every US approval permanently with no legitimate way out. Three surfaces:
   - **A status change INTO the committed phase is ALLOWED without a budget — and flagged.** Until
     2026-09-29 `setInlineField`, `saveRecord` and `bulkSetGrantStatus` refused Approved/Signed with
     a `BUDGET_REQUIRED` error and a modal. The CRM owner changed the rule: a grant can be approved first and
     budgeted after (the approval is a fact about the donor; the line items are finance's follow-up).
     The gap is **surfaced, not blocked**: from the moment the grant is committed it carries the red
     **"No budget"** flag (`grant_budget_flags` → `compliance`, on Giving's Health/Why, the account
     page and the grant page) and keeps it until the Budget app holds line items for its code.
     `apierrors.UserError` remains the only exception type `/api/rpc` passes through verbatim —
     every other message is replaced by "Something went wrong (ref …)" so raw errors can't leak — so
     any refusal written for a human must raise it; never interpolate a DB error or a path into one.
   - The old grant page's projection card (`getGrantProjection`) showed it as a red banner; that
     RPC and its wrapper `grant_guards.grant_budget_gap` were deleted on 19 Dec 2026.
   - `budget_codes()` returns **None** when `budget_lines` is unreadable (it is built by the nightly
     pipeline, not `HUMAN_DDL`), and None **disables** the flag with a printed warning, rather than
     marking every committed grant "No budget" on an environment fault.

**`_projection_grant_index` keys on `grant_code`, not `grant_id`.** The Budget-app projection export's
"Grant code" column lands in `budget_projection.grant_id`, and `budget_lines` joins on `grant_code`;
the two were treated as interchangeable because every grant's code defaulted to its id. They are not —
one grant holds a different code, and 15 more grants were decoupled on 2026-09-04 — so an id-keyed
index silently lost them.
**Deduplication:** grants are merged like accounts/contacts — `merge_grant` folds a dup's blank
fields + notes into the keeper and moves its meetings/reporting timelines (keeper amounts win, so
the money never doubles). `getDuplicateGrants` flags two grants on the **same account with the same
total amount** (strong) or a similar name; they surface in the **Duplicates** view and via a
**Merge…** button on the grant page. **Award** grants relabel the same stages
(Submitted / Shortlisted / Awarded / Not selected). **Foundation / CSR / Award**
grants also carry a **submission deadline** (`app_deadline`) — shown as a
"Key dates" card with a countdown and auto-derived as a task within ~6 weeks
(`_grant_deadline_items`). Bulk stage-moves via `bulkSetGrantStatus`. Shown on the
**Giving** dashboard (`getDashboard` → `renderDash`), split Pipeline (Sent + Final)
vs Committed (Approved + Signed) — where **Grant Complete / Ended** (realised) grants also count as
Committed for the year they carried money. **Year scope** (`giving_export.in_view`, shared by `getPipeline` and `exportGivingView`): every year view, the current one included, lists a grant only if it has funds available (budgeted + carry) in that year; a grant with no money in ANY year (a chase / Qualified lead, an unpriced ask) shows on the current view and, while still an open ask (Cultivation or Pipeline bucket), on the next-year view, never on a past one. **Grant amounts book per entity on
different calendars: AF USA = calendar year** (the `fyNN_amount` column means
**CY20NN**, so the current column is `fy26` for CY2026), **AF India = fiscal year**
(`fy27` = FY27). **"Current" comes from the date, never a literal** (Dec 2026): one clock,
`giving_export.today()`, feeds `current_year` / `year_of` (which column) and `year_bounds`
(which gift dates), so AF USA rolls to `fy27` on 1 Jan and AF India to `fy28` on 1 Apr, and the
grant column, the donation windows (`_giving_maps`, `_fy_windows`) and the labels can't
disagree. The test suite pins the clock to 15 Dec 2026 (`tests/conftest.py`);
`tests/test_giving_year_roll.py` moves it across both roll-overs. Cost Centres is the
deliberate exception: it follows `_CC_FY_YEAR`, the Budget app's export year.
`getPipeline` reads the entity-correct column (`_gfield`), and the
column header relabels (`CY26` for USA, `FY27` for India) — so a USA grant's
current-year money is never mis-shown as a future/“FY27” bucket. The **grant
detail page** (`renderGrant`) mirrors this: for an AF USA grant the committed tile,
the current-year headline stat, and every per-year amount column read **CY** (and
the headline stat points at `fy26`, the USA current year), while AF India stays
**FY** — display-only, the stored `fyNN_amount` columns are unchanged. For **individual donors** the year window is
**per entity** — AF USA = calendar year (Jan–Dec), AF India = fiscal year
(Apr–Mar) — and the two giving columns relabel to match (`2025`/`2026` vs
`FY26`/`FY27`). An individual is **Committed** when they gave **inside the current
window** (`cur_fy`, actual money in), in **Renewals** when they gave the year before and not yet
this year, and in **Pipeline** only through an open grant (`donor_renewal.py`, below).
A **year picker** shifts the whole view back N years (`getDashboard(user, back)`) to review
prior-year giving — labels adapt per entity (2025/2024 for AF USA, FY26/FY25 for AF India).
It also looks **one year ahead**: `back = giving_export.NEXT = -1` (Dec 2026), clamped by
`giving_export.view_back` in both `getPipeline` and `exportGivingView`. That is **FY28** for AF
India (`fy28_amount` + `fy28_carry`) and **2027** for AF USA (`fy27_amount` + `fy27_carry`, since
USA books calendar years one column behind India). Like a past year, it lists only grants with
funds available in that year; unlike one, its open asks still count in the weighted pipeline
(`back <= 0`). No further than one year — later
money lives on the grant page and the CSV's Funds available columns.
The dashboard payload is cached client-side so search filters re-render instantly
(no per-keystroke refetch); the entity + tile counts reflect the active search.
**CSV export** (`⤓ CSV` → `_exportGivingCsv` → `exportGivingView(entity, back, grant_ids)`): dumps
the grants of the **current view** — the entity + fiscal period (`giving_export.period` gives the
amount column + label, same calendars as `getPipeline`) **and the tab you are on**.

`_dashView` splits by status ONCE over `gAny` (**every** account type), derives the Organisations
lists as that minus `type==='Individual'`, and runs one shared `_dshNarrow()` (needs → search →
filter pills) over both. The **all-types** lists become `window._dshExportIds`, so the CSV carries
an individual's grant as well as an institution's — 13 grants sit on individual accounts (9 AF
India, 4 AF USA: Kiran Dixit, Bela Eapen, Wally Test…) and none of them could reach the file
before, because the Organisations tables drop them onto the Individuals card. A donation-only
individual still has no grant row and so is still not in a grants CSV. `_exportGivingCsv` sends the
active tab's ids **and its name** — so the file is the
rows on screen and the filename carries the tab (`AF India FY27 committed grants.csv`). The server
does **not** re-derive the three tiles: `_grant_phase` has no bucket for Cultivation or for an
ended grant, both of which the tiles place, so a server-side re-split would be a second definition
free to drift. With `grant_ids` omitted or empty the RPC still returns the whole entity+period
view, which is what a caller with no tab means. Organisations that gave with no grant record
have no grant, so they are not in the file.

**Column naming.** `giving_export.export_labels` names **every** money column, because the raw
keys header-ise to "Fy27 Amount" / "Fy27 Carry" and — beside a Funds available column and the old
`_period_amount` — the file carried four different FY27 money columns nobody could tell apart. Each
year now reads in the page's words: **Budgeted FY27 · Carry forward FY27 · Funds available FY27**
(AF USA: *Budgeted 2026* …). `_period_amount` is **retired** — it was a second copy of
`fy{year}_amount`. Column order is identity (`grant_id`, `grant_code`, account, name) → where it
stands (status, `_phase`, type, FC/NFC, currency, `_period`) → the viewed year's three halves →
later years' funds available → cost centres → every remaining grant field.

**`_phase` is the TILE, not a re-reading of `status`.** The row already carries the CRM status
(`Signed`, `Qualified lead`); the Phase column answers the different question of *which tile this
came from*, so it reads **Cultivation / Pipeline / Committed** — the page's own words. It has to be
stamped from the tab, because `_grant_phase` puts both a Cultivation grant and an ended-but-funded
one on `''`, and the tiles put them in two different places. Without a tab it falls back to
`_grant_phase` (Committed / Pipeline / Other) — note **Pipeline** replaces the old "Proposal", so
one vocabulary covers the page and the file. Each row is the **full grant record** (every
column, incl the doc/file links) plus derived `_phase` (`_grant_phase`), `_period` label,
`_period_amount`, and a **Funds available** column per year.

**Funds available columns** (`giving_export.py`): one `_funds_fyNN` per year from the viewed one
**forward** to the schema horizon (fy32) — FY27, FY28 … for AF India; 2026, 2027 … for AF USA,
which books on the calendar year and so starts a column earlier. Each is
`fyNN_amount` (Budgeted) **+** `fyNN_carry` (Carry forward) — the same sum the Giving screen shows
(`getPipeline`) and the budget feed carries (`budget_feed._CARRY_COL`); see
`grant_carry_forward.py` (a one-shot that ran on prod; removed from the repo Dec 2026, archived at `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12b/`) for why the two halves are stored apart and
only ever added at read time. A year with **neither** half is left **blank**, not `0`, so the
out-years don't read as real planning figures. Only forward years get a column: a past year's
funds available is history, and the raw `fyNN_amount`/`fyNN_carry` columns are in the dump anyway.

**Scope and sort run off funds available, not the budgeted half.** A past-year view keeps a grant
whose year money is *entirely* carry forward, and ranks every row by Budgeted + Carry — mirroring
`getPipeline`. Reading `fyNN_amount` alone called six live AF India grants empty (SAM-ONL
₹1.79 cr, NFX-UNRES, EXGOV-FY2023, AFU-EXFLEX-FY26, HOV-ALM, KFX-ORG — ₹3.82 cr together): they were
dropped outright from any `back>0` export and sank to the bottom of the current one, which is what
"it never got exported" looked like. `giving_export.funds_total` is the always-numeric owner of
that figure; `funds_available` is the blank-aware cell value.

`_period_amount` is therefore labelled **Budgeted `<period>`**, not "Amount" — it is one half, and
unqualified beside a screen showing the sum it read as the grant having no money.

The RPC returns `columns` (order), `period`, and `labels` — headers for the derived columns the
client can't name on its own (only the backend knows whether the entity counts fiscal or calendar
years). The client header-ises the remaining keys (`_ccHdr`) and names the file
`<entity> <period> grants.csv` (e.g. `AF India FY22 grants.csv`), built with the shared
`_csvQuote`/`_downloadCsv` helpers.
**Individuals are a collapsible section, not a sub-tab.** Each tile (Cultivation / Pipeline /
Committed) shows the **Organisations** grant table, and the **Individuals** for that tile render in a
collapsible block directly below it (`_dshToggleInd`, state on `window.CUR_IND_OPEN`, open by
default). The old `CUR_CMT_VIEW` Organisations|Individuals toggle was removed: it hid individuals
behind a tab nobody clicked, so their tags and asks went unchecked. The section is rendered whenever
the tile has individuals **or** a location filter is active (so the filter can't hide its own
dropdown). Cultivation has no individuals, so no section there. The toggle flips the body's `hidden`
in place — no `renderDash()` — so the Organisations table's expanded rows survive a collapse.

The **grant code** (`SAM-ONL`) renders under the grant name via the shared `_gcodeTag()` —
on the single-grant Organisations row, on every row of the expanded **All grants** drawer, and on
the account page's **Grants** table.
It is the key the budget MIS joins on, so it is worth reading off the row instead of opening the
grant. A grouped (multi-grant) row shows "N grants" and leaves the codes to the drawer.

The **Accounts** list carries a **Lifetime received** column (`total_giving` for display,
`total_giving_usd` to sort, both already in `listDonors` via `_giving_maps`). It is cash that
ARRIVED, all time — never a grant's promise; `_giving_maps` keeps received / committed / lifetime
apart precisely so they are never added. Contacts has shown it for a while; Accounts, which is
where a donor gets picked to approach, did not.

### Budget-app warnings on a grant (`grant_budget_flags.py`)

Two warnings, carried on grant rows everywhere they are listed:

| Warning | Meaning |
|---|---|
| **No budget** | The grant is committed and the Budget app holds no line items against its code. |
| **Budget mismatch · ₹X over** / **Under-allocated · ₹X** | The Budget app's **Committed** total disagrees with the grant's **funds available** in the CRM. Over = a budget mismatch (red; usually a duplicated line), under = an allocation gap (amber). Same `code: "mismatch"`, told apart by `direction`; the amount rides in the label (`grant_budget_flags.inr`). One label, "Amount Mismatch", until 2026-09-24. |

Both existed as prose call-outs on the grant detail page, one grant at a time
(`grant_guards.budget_gap`, `budget_api.grant_allocations`'s `committed_excess`). Nothing carried
them into a LIST, so Giving could only show a per-account roll-up of the *document* flags, which is
a different thing. This module is the list-shaped version and **delegates rather than re-decides**:
scope is `grant_guards.owes_budget`, "has a budget" is `budget_gap`, the money is
`server._funds_available`, the committed vocabulary is `server._grant_phase`. The only thing it
defines is the mismatch and its `direction`.

`owes_budget` was **extracted from** `budget_gap` while building this: the first version of
`flags` re-listed three of its four scope conditions and dropped the AF USA exemption, which made
every committed AF USA grant eligible for a mismatch against a budget it is explicitly not expected
to have. A test caught it; the scope now has one owner.

**Both directions** (the CRM owner, 19 Sep 2026). Over-commitment was the only half ever surfaced and is
still the more serious — it is almost always a duplicated line in the Budget app. But a grant
budgeted for LESS than it holds is money with no plan against it, the same failure "No budget"
catches, just partial. Tolerance ₹1 (float residue from summing, not a disagreement).

`context(fy)` builds `budget_codes` + the per-code Committed totals **once per request**;
`budget_api.grant_allocations` answers the same question for a single grant by rescanning every
row, which is right for one grant page and quadratic for a 211-row Giving view.

Surfaces: on the Giving list and its **▸ All grants** drawer these flags arrive inside the single
**Flags** column via `compliance.flags()` (see Grant health); elsewhere they render through
`_gbChips()` so a grant cannot read as flagged on one screen and clean on another — the account
page's **Grants** table and the **Budgets** cards
(keyed by `grant_code` — a budget_line has no `grant_id`). Severity: No budget and an *over*-commit
are errors; *under*-budget is a warning. Measured on prod data, AF India: **12 No budget, 24 Amount
Mismatch** (14 over, 10 under); AF USA none, being exempt.

The Organisations grant list shows a **Type** (funder type) column, an **FR POC** column and
an **FC/NFC** column. Rows are grouped by **account AND funder type** (`_grpByAcct`, key
`account_id\0grant_type`), so a mixed account **splits into one row per type** instead of
showing an unreadable summary cell — the amount on each row sums only that type's grants.
Because a row is no longer one-per-account, the tab counts run through `_nAccts()`, which
counts **distinct accounts**, so "N organisations" stays true. The
"gave — no grant record" rows carry the same column, taken from the account type alone
(those accounts hold no grant). `exportGivingView` puts the same effective value in the CSV.
The
filter pills slice on **every grant parameter** — FR POC, Ops POC, status, **account type**
(`accounts.type`, carried onto the row), grant type, FC/NFC, cost centre, currency, likelihood,
flexibility, review status, reporting frequency, comms cadence, period — and **every one is
MULTI-select**. They are the shared pill widget, not a bespoke one: `_DSH_GFIELDS` is projected
into `window._lvF_dsh` ({id,label,_opts}) and rendered with `_lvPill('dsh',f)`, so state lives in
`window._lvMulti_dsh_<field>` and `_lvMsToggle`/`_lvMsAll` drive it — the same module
`_renderListView` uses. `window._lvFilt_dsh` re-renders the page and then **re-opens the panel**
(renderDash rebuilds the whole view, which would otherwise close it after every tick — the same
trick `_dshSetQ` plays with the search caret), and `_dashView` calls `_lvMsList` for each pill
after `setView` to fill the checkbox lists. `_dshMatch` OR's within a field and AND's across
fields; `_DSH_LIST` fields (cost centre, reporting frequency) match on a token. `_DSH_ANYROW`
(`any:true` — FR POC, account type, grant type) marks the fields the individual and
no-grant-organisation rows also carry, so those tables get sliced rather than emptied. Each ticked
value gets its own chip, and `_dshClearAll()` resets the lot. The Filters popover is down to the
"needs attention" toggle. `getPipeline` carries those
fields onto each grant row (`_GIVING_GRANT_FIELDS`, plus `fr_poc`, an *account* field, and
`fc_nfc`, the grant's own else its account's — `grant_fcra.for_grant`); dropdown
options are derived from the grants actually in the viewed entity, so a field nobody fills
never appears. Comma-joined fields (cost centre, reporting frequency) match on a **token**,
not the whole cell. Individual / no-grant-institution rows carry no grant parameters except
FR POC, so an active non-POC filter empties those tables rather than ignoring the filter.
Every column is click-to-sort through `table_sort.js` (see the sheet notes below). `exportGivingView`
resolves FC/NFC per grant into the CSV, which already dumps every grant column.

**Comms calendar.** Each grant carries an **ops PoC** (`ops_poc`) and an update-meeting
**cadence** (`comms_cadence`), plus a **Meetings card** (the `grant_meetings` table:
scheduled/held/missed/rescheduled). A meeting becomes tasks via `_meeting_items`: a
**prep + send-invite** task ~1 week before, and a **review / "did it happen?"** task if a
scheduled meeting lapses un-logged — owner = ops PoC (fallback FR PoC).

**Comms plan** (`comms_plan.py`, Aug 2026). Deliverables are ROWS (`comms_engagements` with
`grant_id`/`quarter`/`due_date`/`plan_key`), created by the importer from the sheet's quarter cells —
one row per item, since a cell often holds "1. … 2. …". Each lands `status=Confirmed` (a commitment,
not an AI guess), `due_date` = quarter end (FY quarters: Q1 = Apr-Jun), `owner` = the grant account's FR POC.
`plan_key` = grant + quarter + hash(text) is the idempotency key: a re-pull recognises its own rows,
and because the CRM owns dates/owners once a row exists, a **rewritten** sheet line arrives as a NEW
row rather than overwriting someone's schedule. The `comms_qN` text columns stay as the raw sheet
mirror (provenance) and will be dropped once the rows are trusted. The comms team's *Donor Comms Requirements FY 26-27*
sheet, landed on the records it describes. Split by level: the **grant** holds what we owe
(`comms_q1`…`comms_q4` deliverables + `comms_ask`, the donor's request in their own words); the
**account** holds the donor-wide settings (`comms_core_donor` TEXT flag, `comms_engagement`
H/M/L/NA/TBD, `sm_handles` newline-separated URLs, `comms_poc` → a `contact_id`). The account's
Comms tab **aggregates** its live grants' quarters (strongest engagement wins where a donor's grant
rows disagree). `getCommsPlan` serves both the per-account rollup and the **Comms → Plan** board (one
row per grant with a plan). Restrictions — Example Analytics' MoU ban, Sample IT' PR approval, Example Foundation's draft
check, JPM's "no comms" — arrive inside `comms_ask` and render as an amber banner on grant + account,
because posting against one is the expensive mistake. The importer is a **re-runnable pull, not a
sync**: absolute SETs of those columns on existing rows only (never creates/deletes an account or
grant), unplaceable rows skipped and printed. The one-off contact repair the sheet needed (create /
adopt / attach the named donor POCs) is gated behind `--fix-contacts`, deliberately outside the
recurring path. See [help/view-comms-plan.md](help/view-comms-plan.md).

**Grant-less 1:1s.** `saveMeeting` takes **either** a `grant_id` (account resolved from the grant)
**or** an `account_id` directly — so a personal 1:1 with a prospect/HNI who has no grant records
against the account with a blank `grant_id` (owner = the editor's initials). The account-page
**+ Meeting** form offers the account's grants as an *optional* picker with a "— No grant (personal
1:1) —" choice; grant-less rows are fully editable. Meetings render on **both** the account's
**Events** tab (next to events attended, so "who we met" lives in one place) and the **Activity**
tab, filtered by `account_id`. This closed the gap where a calendar 1:1 with no funder-domain match
(`calendar_match` returns None) and no manual grant-less path fell through both surfaces.

**Auto-capture from Google Calendar.** The Google connect now bundles **calendar.readonly**
with Gmail (one consent). The nightly `calendar_pull.py` (twin of `gmail_pull`) dumps each
authorised user's events; the web process `ingestCalendar` matches an event to a grant when
its invitees include **both** a funder-domain attendee **and** the grant's ops/FR PoC
(`calendar_match`), and upserts `grant_meetings` (`source='gcal'`, keyed `gcal:<event_id>`).
A past, accepted meeting lands as **held** → auto-clears the "did it happen?" review task.
Members who haven't connected see a one-time **Connect Google** prompt (decline is remembered;
the nav action stays available to connect later).

## Compliance → Agreements (`compliance.py`, August 2026)
One row per **committed** grant (Approved/Signed, unarchived) carrying the four documents finance is
asked for — `mou_link`, `proposal_link`, `budget_link`, `reports_link` — plus KPI/folder links when
present, an explicit **missing** list, and the reporting schedule. `getAgreements` reads; the four
links and `fr_poc` are edited in the table through **`setInlineField`** (already allow-listed for
`grant`), so there stays exactly one validated, change-logged write path — no write of its own.
Bulk-fixing a backlog is `mou_link_backfill.py`. The cadence is deliberately NOT editable: it comes
from the cash-flow sheet, and a typed-over value would be undone by the next sync. (Until Dec 2026 each
row also carried the donor-KB gate's verdict, `kb_ok`; the gate is retired.)

**A flexible grant DOES need a budget — it may just be one line** (the CRM owner, 2026-09-16, replacing the
2026-09-08 exemption). The exemption came from "unrestricted money has nothing to allocate in
advance", which did not survive contact with the DLIs: five flexible grants carry deliverable-linked
indicators the budget app reports against (SAM-ORG 6, AFU-MIRROR 2, SAM-ONL 2, DMO-ORG 1,
AFU-EXF-COE 1), so excusing the budget could leave a reporting promise with no plan behind it. The
rule now is that every committed grant carries a budget and a flexible one may do it in **ONE line,
"General Funds"** — which is where its DLI hangs. Six of the ten committed flexible grants already
have exactly that (a single `Flexible` / `General` / `Flexible use` line); the four that do not are
`ACM-DAK` ₹2.62 cr, `AFU-EXFLEX-FY26` ₹1.34 cr, `DEM-CORPINT` ₹1.26 cr and `NFX-UNRES` ₹35 L.

Consequences in the code: `budget_gap` no longer returns early for a flexible grant — it only
SOFTENS the message ("It is flexible, so ONE line … is enough"). The SPA's `_dshFlexCC` twin is
**deleted**, since the flag it suppressed is now correct for every committed grant, and the drift
test that kept the two implementations honest went with it (there is one implementation left to
drift from). `grant_guards.is_flexible` survives for that wording and for `flex_tag_conflict`.
`_grant_completeness`'s unconditional "Budget link" check, previously noted as out of step, is now
simply consistent with the rule. Watch for the reverse trap — a grant whose *name* says flexible
(`GR-243b3b32`, "CoE-Flexible- Ira Example Goyal") but whose flexibility field doesn't.

Reporting comes from **`reporting_timelines`**, whose rows hang off either a grant or just an account.
Account-level rows show against every live grant of that account, flagged `account_level` — they are a
real commitment even though nobody tied them to a grant. `no_schedule` (no timeline row at all) is
surfaced as its own tab, because "no reports due" and "nobody ever scheduled one" look identical
otherwise. The current-year amount follows the books: AF USA on the **calendar** year, AF India on the
**fiscal** year, with the label returned alongside the number.
See [help/view-agreements.md](help/view-agreements.md).

### Giving page view (`apps_script/modules/giving_view.js`, November 2026 rework)
The Giving view (`_dashView`) lives in its own module (the table itself is the
sheet below since December 2026),
moved out of `Preview.html` (which may only shrink); `giving_load.js` is still the loader. The rework
followed `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/GIVING-REVIEW-2026-11.md`. Each Committed row has one **Attention** cell
(`_attnCell`): worst-health dot + the most severe of `g.flags` (rank) + "+N" + the open-needs slot.
Concerns render as "Donor: …". (Dec 2026: the Attention cell and the drawer gave way to three issue
counts, see Issues and needs below.) Per-tab column sets
(Pipeline: Ask / Likelihood / Decision from the existing payload keys; Cultivation: Stage / Funder
type) — no server change. Open needs (`getNeedsCounts`) are patched into fixed-width `.gneeds[data-aid]`
slots by `_dshPatchNeeds`; the view is redrawn only when the "Has open needs" filter is on, because
then the counts decide which rows show. (The `_DSH_LAPSE_YEARS` toggle for lapsed renewal asks
gave way to the Lapsed stage in Dec 2026, below.) `grant_budget_flags.TOLERANCE` went from ₹1 to ₹1,000. Tests:
`tests/test_giving_view_render.py` renders every tab under node and checks the cells line up.

### Giving stages (`giving_stages.py`, 21 Dec 2026)
Six lanes on Giving instead of three: **Prospecting** (Qualified lead, Outreach made) →
**Cultivation** (In conversation, Concept note) → **Pipeline** (asks: Sent, Final stages) →
**Renewals** → **Committed** → **Lapsed**. `getPipeline` ends with `giving_stages.attach(out, …)`,
which adds per entity:

- `renewals`: every won grant (`grant_renewals.won`: committed, or Ended) whose `end_date` falls in
  the viewed year (`grant_renewals.year_of`) until its renewal is settled: `not_started` inside
  `RENEW_WINDOW_DAYS`, or `started` while the renewing grant (`renewals_by_id`) is not won. Each row has
  `renewal_id`, `renewal_name` and `renewal_status` for the link and its stage. It carries the
  grant's three years, `days_left` and `soon` (inside the window; it sets the colour).
- `lapsed`: won grants that ended in the three years before the viewed year, not started (or
  marked No renewal needed), whose account has nothing live in the year in EITHER entity: no grant row
  of the view in a funnel bucket, no open or won grant running into the year. (A funder that
  moved from AF India to giving through AF USA has not lapsed.) A gift-only donor carries
  `elsewhere` = "1" when they gave to the other entity more recently (`donor_renewal.primary`): that
  one renews them, or counts them lapsed. The account test is there because
  renewals made before Dec 2026 are not linked.
- `w` on each grant row: Budgeted × `grant_funnel.ask_weight` for open asks (pipeline or cultivation
  bucket), 0 otherwise and for past years. Each tile sums its own lane's `w`. The old `weighted`
  total (kept, other callers read it) counted every non-Approved/Signed grant with money, so an
  ended grant with money in the year landed at 100% (₹8.1L on AF India FY27).
- `by_year` (`{"27": amount}`) and `no_renewal` on each individual and gift-only institution row.
  `_shPersonLane` places them: gave in Y → Committed; gave in Y-1 only → Renewals (Lapsed if the
  account is marked `no_renewal`); last gave in Y-2 or Y-3 → Lapsed; else nowhere. Pipeline has no
  rows of its own for people: an ask to a person is a grant.
- `setDonorNoRenewal(user, account_id, on)` marks a gift-only donor Not renewing
  (`accounts.no_renewal`, TEXT flag, changelog).

In the browser `_shLane` puts an open ask, renewing or new, in the lane of its own status, and a Qualified
lead / Outreach made in Prospecting.
The Renewals tile is drawn last, after All stages, in violet (`subBtn`'s `tone`, `_TILE`; Akshay, 22 Dec
2026): apart from the funnel's teal, and not the red or amber that mean late or at risk here. It reads
"Renewals due for " + `_yLabel` of the year AFTER the viewed one (FY28 on FY27, CY27 on 2026): a grant
ending in Y is renewed for Y+1. The tile also holds donors who gave in Y-1 and are due in Y. The
`renewals` key and the All stages sheet's order (the money first) did not change.
Renewal and lapsed grants are row kind `'ren'` (`_shBriefRow`), with `exp`, the amount at stake,
summed into **Up for renewal** / **Last amount**. `grant_renewals.missing` and getGivingHistory's
`renewals_missing` (the faint rows in next year's Pipeline) were removed. Tests:
`tests/test_giving_stages.py`, `tests/test_giving_view_render.py`.

### The AF USA mirror on Giving (`grant_renewals.is_mirror`, 21 Dec 2026)
An AF India grant on `grant_renewals.MIRROR_ACCOUNT` (ACC-AFUSA) mirrors US-raised money. Akshay
chose a code rule over marking the grants Not renewing. `renewal_state` returns `MIRROR` for it, so
no Renewal not started flag fires; `grant_stages` leaves it out of `renewals` and `lapsed` and marks
its grant rows `mirror` = "1", so `_shLane` keeps a mirror's renewal ask off Renewals;
`giving_history._grant_brief` carries `mirror` for the grant page; `next_move` raises no renewal or
lapsed move. It stays on Committed. The marker is `_crMirrorChip` (committed_renewal.js), shown on
the sheet's account and grant rows, in the next-year column (`_CR_TXT.mirror`) and in the grant
page's Renewal box. Tests: `tests/test_giving_stages.py`, `tests/test_next_move.py`.

### Next move (`next_move.py`, 21 Dec 2026)
Each account's most urgent step and its colour. `next_move.account_moves(grants, reports, heard,
sent, today, f)` runs the rules for every stage (reports on running committed grants; renewals by
`grant_renewals.renewals_by_id`, `RENEW_WINDOW_DAYS` and `year_end(entity)`; decision dates on
pipeline asks; silence on cultivation; an unanswered email on prospecting, the statuses in
`grant_funnel.PROSPECTING`; lapsed won grants within three years) and sorts red → amber → green, ties
by `RULES` order. `for_accounts(aids, heard)` reads grants and open reporting rows once; "heard" is
`last_heard.latest`, "sent" is `last_heard.latest_sent`. The code owns the trigger, facts and colour.
`summaries.Data` works out every move when it loads (`Data.moves`); `_account_ctx` puts the move's
line in the prompt (NEXT MOVE) and in the fingerprint, and `_account_body` stores the AI's wording as
`body.next_move = {text, code, line}`, uncited by design (its facts are the CRM's; `_checks` still
lists numbers the prompt lacks). Lines name dates, never day counts, so they change only with the
facts. `getGivingHistory` returns `move` per account via `_worded`: the AI's text only while its
`line` is today's line, else the line itself; and `summary`, the body's standing. The sheet
draws it with `_gmCell` (giving_status.js); `_gmTask` opens a prefilled task. Tests:
`tests/test_next_move.py`, `tests/test_summaries.py`, `tests/test_giving_view_render.py`.

### Giving sheet columns (`giving_status.js`, 21 Dec 2026)
The columns per stage follow the Dec 2026 mock-up (`_shCols`): Stage first everywhere, frozen
beside Account (`data-freeze` 2, or 3 with Select on; `list_grid.js` measures `--fz1`/`--fz2`).
`giving_status.js` holds the new cells: `_gsCell` (Status: the worst `health` of the account's
grants, from `compliance.health`, then its flags of rank ≥ 2, red first, deduplicated by label),
`_gsRecv` (the grey *received · %* line and bar under a committed year), `_gsGrantRcv` (a grant's
`rcv`, set by `giving_stages.received_by_grant` from gifts linked by `donations.grant_id` that
`account_gifts.counts`) and `_gsAcctRcv` (the account's gifts that year from giving_history, else
its grants' `rcv`). Next year's column on Committed shows `_crCol` (committed_renewal.js) when
nothing is committed. The Docs/Overdue/Other columns and `_shIss` were removed; `_issSum` still
feeds the line above the sheet and the account page. Every account of type
Individual renders in one **Individuals** group at the end of each stage, whether its rows are gifts,
grants or renewals (`_shIsPerson` reads the account's `type`, not the grant's `grant_type`; the tiles'
"N people" use the same test; `_shIndToggle`, open by default). Tests:
`tests/test_giving_view_render.py`, `tests/test_giving_stages.py`.

### Giving sheet widths (`apps_script/modules/giving_widths.js`, December 2026)
One definition per column of how wide it is and how it wraps, shared by every stage and both
entities. `_shSized` gives each column of `_shCols` a class by its header (`_SH_WIDTH`): sentences
(Next move, Status, Next step, Donor summary, …) have a set width, `min-width` and `max-width`
together, and wrap; figures (`num`) and dates take one line and only the room they need. The minimum
matters: every stage is wider than the screen, and without one the browser takes the space from
whichever column may wrap. A clamped cell keeps its full text in its hover. The set widths apply
from 769px up; below that rows stack into cards. **A new column needs a line in `_SH_WIDTH`**
(`tests/test_giving_widths.py` fails without one).

### Giving sheet (`apps_script/modules/giving_sheet.js`, December 2026)
The Giving page's table is one compact sheet, replacing the per-account organisations table, the
"Organisations that gave — no grant record" panel and the collapsed Individuals section.
`_dashView` (giving_view.js) builds the lists and calls `_givingSheet(ctx)`.

- **Rows.** One per grant (`_shGrantRow`), grouped by account with `_grpByAcct` and ordered by
  money; plus one per gift-only donor: an institution that gave with no grant, or an individual.
  An individual whose money is a grant (`grant_cur` on Committed, `grant_open` on Pipeline) is
  skipped as a person, since the grant row already carries the money (getPipeline's `ind_grant`
  rule).
- **Lanes.** `_shLane(g)` is the one lane rule: committed = bucket committed, or an ended grant
  with money in the viewed year; otherwise the `_gfBucket` pipeline/cultivation, else nothing.
  `_dashView`'s filters and the sheet's "moved to …" note both read it. The **All stages** tile
  (`CUR_DTAB='all'`) shows the three lanes on one sheet, each with a per-year total row.
- **Years.** Three columns: the viewed year ±1. `getPipeline` adds `giving_export.window(g, nn)`
  to each grant row (`yr_budgeted`, `yr_carry`, three each). The cell shows their sum (funds
  available) and edits the budgeted half (`fyNN_amount`). Row SCOPE is unchanged
  (`giving_export.in_view` on the viewed year), so tiles and totals did not move.
- **Editing.** Cells render as text (`_shEd`: a `.she` span carrying `data-id`/`data-f`); a
  click or Enter calls `_shOpen`, which swaps in ONE editor (a select, grouped by `_shLane` for the
  stage; a date; or `_shAmtEdit`'s number box). No control exists at render time: the first
  version drew ~480 live selects and date boxes on All stages. Stage, likelihood, FC / NFC,
  decision date and the year amounts save through `setInlineField` (`_shSave`), patch the grant in
  `window._dashData`, and redraw from the cache with the scroll held (`_shRedraw`), so a stage
  change moves the row to its lane without a fetch. A stage change offers Undo for 6 s
  (`_shUndoToast`, which saves the old status back). Stage reads as a pill coloured by lane
  (`_shChip`). The server's weighted pipeline figure refreshes on the next load.
- **Rows open pages.** No drawer since 18 Dec 2026: a grant row is `go('grant',id)` and a donor
  row `go('donor',aid)`, where every edit lives; the Grant column shows the start of the name
  (`_issGrantName`), the code in the hover.
- **Issues.** `_shIss` draws an account's (or a grant's) issues as three count columns (Docs, Overdue,
  Other) from `issues.js`'s `_issueBuckets`; the open-needs slot (`_needsSlot`, clickable to the
  account) sits on the account's first row only.
- **Styles.** The sheet injects its own `<style>` (13 px, 28 px rows, the viewed year shaded),
  because Preview.html may only shrink.
- **Sorting.** The table is `no-sort` for the generic DOM sorter (`_autoSortable`), which would
  scatter the grouped rows and lose its order at the first redraw. It sorts its data instead,
  through `apps_script/modules/table_sort.js`, the app's one sort engine (docs/DESIGN.md,
  Sorting): its columns are declared once (`_tsHead` draws headers that cycle ascending →
  descending → the table's own order, `_tsRows` orders the rows before they are drawn, blanks
  last in both directions). State is per table in
  `window._tsState` (`gsheet:<lane>`, `gpending`), so it survives every `_shRedraw`. The sheet sorts
  account rows (grants stay under their account; Cultivation sorts each group under its heading);
  a column's `s(A)` gives its sort value where the cell text would sort wrong (money and counts as
  numbers, dates as ISO strings, stage, priority and likelihood by rank), else the cell's text.
  The Money on its way table (`_givingPendingPanel`) is declared the same way. The list engine
  (`_sortArr`), Bank Recon and the DOM auto-sorter compare through the same engine. Tests:
  `tests/test_table_sort.py`.

Tests: `tests/test_giving_view_render.py` (cells line up on every tab and in select mode; three
years; one row per grant; gift rows; All stages lanes; edit hooks; no controls at render time;
the stage pill; rows open the grant or account page; the grant name; the three counts; the lane
rule), `tests/test_giving_flags_render.py` (the buckets, account-wide flags counted once, the
needs slot, the Overview card), `tests/test_giving_sheet_years.py`.

### The sheet, account level (`apps_script/modules/giving_sheet.js`, December 2026)
`_givingSheet(ctx)` draws one table per lane, one row per account. `_shLaneRows` still builds the
lane's grant, gift and person rows; `_shAccounts` groups them by account (stage = the most advanced
live grant, `_SH_RANK`; money added up) and attaches the history. `_shCols(lane, c)` is the column
config: each column has `h`, `tip`, `num`, `cur`, `a(A)` (the account row's cell), `g(R)` (a grant
row's cell; `R.k` is `grant` for a live grant in this lane, `hist` for one in another lane or an
earlier one (`R.live` when it is still in play elsewhere: shown in full colour, and counted on the
account's line as "1 other stage"), `ghost` for a renewal not started) and `t(rows)` (the lane total). Committed adds the issue counts (`_shIss`, over
`_issueBuckets`), Last interaction and the needs slot. The Cultivation lane lists accounts being
worked before qualified leads (every ask at *Qualified lead*), under a heading row each, and its tile
counts the two apart (`modules/cultivation_split.js`). Cultivation (the chases) is the 17 fields of
the "Cultivation lead fields" sheet, one column each. Since 21 Dec 2026 the ones the FR team acts on
come first (`step`, `owner`, `stage`, `pri`, `lastAt`, `since`, then `board`: the account's
`board_poc`, carried by `getGivingHistory`, edited through `setInlineField`), then the giving columns, then the
rest in the sheet's order (`intro`, `actor`, `type`, `fc`, `why`, `interests`, `ask`, `close`,
`decision`, `dm`, `inStage`). Pipeline keeps the sheet's order (giving, then `intro`, `owner`,
`actor`, `stage`, `type`, `fc`, `pri`, `why`, `step`, `lastAt`, `since`, `interests`), with
`yearCols()` and Likely in place of `ask`. Committed and Pipeline
start with the account's giving: **Giving till date** (`given[entity].total` on the account, and on
a grant row its committed money up to the viewed year, `_shWonToDate`), then **Given** in the year
before the viewed one and in the viewed one (`_shGivenIn`: `given[entity].by_fy`, which
`giving_history.past_giving` buckets with `grant_renewals.year_of`; with no gifts recorded, the won
grants' money that year). The lane's name is a full-width row (`tr.glane`) and its totals a
**Total** row under it (`tr.gtotal`), so the name never widens the Account column. Account cells
are click-to-edit through `giving_edit.js` (`_shAE` / `_shAccOpen`): Priority and FR owner via
`setInlineField('account')`, Priority reason / Introduced by / Funder interests via
`setAccountCultivation`, Decision maker via `cultivation.setDecisionMaker` (picker:
`getAccountContactsBrief`), and Next step / Next action owner open the task form (the soonest open
task, `next_step.task_id`, or a new one on the account). Expansion state is `window._shExp`
(`_shToggle`, `_shExpandAll`); an account whose one live grant is all it has stays editable on its
own row. Cultivation's cells and the account page card live in `cultivation.js`.

### Frozen columns (`apps_script/modules/list_grid.js`, December 2026)
Any `table.modern` with `data-freeze="1"` keeps its first column fixed while the rest scrolls
sideways; `data-freeze="2"` keeps the first two (a select checkbox and the name), offset by the
first column's measured width (`--fz1`, set after every draw by a MutationObserver). The list
engine sets it on every table it draws (`cfg.freeze:false` opts out; 2 when it has a select
column), and the Giving sheet sets it per lane. Desktop only: at 768px and below rows stack into
cards.

### Account history (`giving_history.py`, December 2026)
`getGivingHistory(user, account_ids)`, read-only, is called once per Giving payload
(`_shHist`, keyed on the payload object). For each account: every live grant (`fy` = budgeted plus
carry per two-digit year, `renews_grant_id`, term), **given** (`past_giving`: `account_gifts.counts`
decides what counts, `fx.convert` into the entity's currency), **next_step** (soonest open task on
the account by name or id, `task_states.is_open`, undated last), **last_heard** (`last_heard.py`: the newest
inbound email (`activity`, or `account_events` email) or WhatsApp (`account_events` whatsapp), note a
person typed on the account or one of its contacts (`donor_notes`, `contact_notes`), or *held*
`grant_meetings` row, with `last_heard_from` naming which; one aggregate query per table; our own
messages, author `Avanti (sent)`, never count),
**decision_maker** (`account_people` decision_maker, else lead) and the Cultivation fields. `grants`
gives open asks their `in_stage_days` (latest status change in `changelog`, else `created_at`; the
log starts 2026-06-24). `renewals_missing` is `grant_renewals.missing`. The Cultivation account
fields `introduced_by`, `priority_reason` (one of `cultivation.PRIORITY_REASONS`) and
`funder_interests` are written by `cultivation.setAccountCultivation` (targeted update plus a
changelog row, never a partial saveRecord). The budget cycle is the grant's `decision_date`, the
expected close is the FY the ask sits in, and the next action is the open task.

### Gifts paid against a grant (`donation_grants.py`, December 2026)
`donations.grant_id` names the grant a gift pays: a tranche, not a gift in its own right. The case
it was built for is AF USA's operating transfers to AF India (`source='afusa_india_transfer'`),
each paid against one of the AFU-* grants that mirror US-raised money on AF India's books. Left
unlinked they read as the AF USA account giving AF India money of its own, beside the grants they
pay. `setDonationGrant(user, donation_id, grant_id)` sets or clears the link (editor; the grant
must be live, of the gift's entity and on the gift's account; changelog row).
`stripe_fc_import.mirror_india_transfers` tags each new transfer with `transfer_grant()`: the live
grant whose code is org config `afusa_transfer_grant_code` (default `AFU-ORG`), else leaves it
blank rather than guess. `giving_history.past_giving` skips a linked gift (`is_tranche`), so the
account's Giving columns fall back to its won grants, marked *grants*, as for any funder that
recorded no gifts.

### Shared page building blocks: numbers, stage colours, phone tables (December 2026)
Grant and account page redesign, PR 1 of 8. Three front-end
modules every later PR of the redesign reuses, and one Python twin:

- **The number rule**: `apps_script/modules/fmt.js` (`fmtMoney(n, cur, {unit, approx})`,
  `pageUnit(amounts)`, `fmtPct(p)`, `fmtDate(d)`) and `formatting.fmt_money` / `page_unit` in
  Python. Rupees: Cr with two decimals from ₹1 Cr, L with one from ₹1 L (a figure that rounds to
  100.0L is written ₹1.00Cr), in full with Indian commas below ₹1 L, never K; approximate = ≈ and one
  decimal. Dollars keep M/K. Rounding is half up in both languages by the same arithmetic, and
  `tests/fmt_money_cases.py` runs against both (`tests/test_fmt_rule.py`). `money()` in
  Preview.html is a one-line wrapper over `fmtMoney`; `formatting.money` (Discord) and
  `grant_budget_flags.inr` (flag text, on the absolute amount) call the Python twin. The one visible
  change in flag text is "₹1.13 Cr" → "₹1.13Cr". `_inlineText(kind,id,field,val,ph,dlId,cur)`:
  passing `cur` makes it a money field, shown by the rule with the raw value in `data-raw` for
  editing, copying and CSV export. Display only: the save path is unchanged.
- **Stage colours**: `apps_script/modules/status_ui.js`. `STAGE` holds six stages; three are
  `grant_funnel` buckets (via `_gfBucket`), and the funnel's `out` bucket is split in the browser into
  Ended, Rejected (Rejected, Deprioritized, Not selected) and Paused (On hold). `stageOf(status)`,
  `statusPill(s, gtype)` (same signature as before; values that are not grant statuses keep the old
  `pill*` classes) and `statusMenu(grant, opts)`, the grant page's status select, grouped by stage.
  Rejected or Deprioritized opens `_stageAskWhy`, which requires a reason and writes
  `grants.rejection_reason`, then `status`, both through `setInlineField`. Each colour is one CSS
  variable, `--st-<stage>`, in Preview.html; Paused's amber is unconfirmed.
- **Phone tables**: `apps_script/modules/ui_table.js`. `table(cols, rows, opts)` and `uiTd(col, html)`
  emit `table.modern.uit` with `data-label` on each cell and the classes `lead`, `mark`, `acts`, `num`.
  The `@media (max-width: 700px)` block for `table.uit` in Preview.html stacks a row into a card.
  A column may carry `sub` (a second heading line) and `sort` (a number, for text such as "8% under"). `opts.total` is a row object drawn as a `<tfoot>`, which sorting leaves in place.
  Used by the grant page's Disbursement schedule, Line items (with `pageUnit`) and Documents.

### Disbursement schedule (`grant_disbursements.py`, `apps_script/modules/grant_disbursements.js`, December 2026)
One row per expected payout in its own table, `grant_disbursements` (created by the module's
`ensure_table`, not HUMAN_DDL): `disb_id`, `grant_id`, `due_date` (blank when the agreement ties
the payout to an event), `amount` (plain digits), `currency` (the grant's when blank), `note`
(the condition), `received_on` (set by hand), `source` (document and clause), `archived` (TEXT
flag; removing a payout archives it), created/updated by and at. RPCs: `getGrantDisbursements`
(read, in `_READ_OK`), `addGrantDisbursement`, `addGrantDisbursements` (fills an EMPTY schedule
in one call; refused when the grant already has payouts, so a re-run cannot double it),
`editGrantDisbursement` (only the fields sent), `removeGrantDisbursement`. Writes are editor-only
with a changelog row per field; through the connector (`CHANGE_SOURCE == 'agent'`) each write
returns a preview with a `money_confirmation` phrase and goes through only with that exact
phrase, the same rule as `agentPatchGrantMoney`; they sit in the `grant_money` permission group.
Status is derived on read, never stored: the live gifts with `donations.grant_id` = the grant
(converted with `fx` when in another currency) each go first to an unpaid payout of the same
amount (±0.5%), the one due nearest the gift's date; money no payout matches is laid over the
remaining rows in schedule order (undated rows last). Rows due before `TRACKED_FROM` (2026-04-01, AF India's FY27; no backwards reconciliation) take no gift and have no status unless `received_on` is set; covered → received, partly → part, else due (date passed) or upcoming. `received_on` marks a
row received by hand. Since grant redesign PR 6 (21 Dec 2026) the rows are drawn by the grant
page's money box (`grant_money.js`, below), which edits them through these same RPCs; the old
`grant_disbursements.js` card is gone.

### Committed and received (`grant_money.py`, `receipt_link.py`, `unlinked_gifts.py`, `apps_script/modules/grant_money.js`, `apps_script/modules/unlinked_gifts.js`, December 2026)
Grant redesign PR 6: the grant's money in one box, page box key `money`, first in the Money group
(it replaces the Budget by year and Disbursement schedule boxes). Display code writes no money.
- **`grant_money.view(grant, today)`** (also `getGrantPage.money`; read RPC `getGrantMoney`):
  `summary` = `committed` (every year's `fyNN_amount`, plus a year's `fyNN_carry` only when no
  earlier year has an amount: a carry is otherwise last year's money counted twice), `received`
  (live gifts with `donations.grant_id` = the grant that `account_gifts.counts`, converted with `fx`,
  `approx` when any was), `on_way` (pending gifts), `pending` = committed − received, `overdue`
  (the uncovered part of due or part payouts dated on or before today), `scheduled`/`payouts` and
  `current_year_funds` (`server._funds_available`, the figure Giving shows). `no_payout` is
  committed − scheduled (a payout is missing; **+ Add payout** starts from it) and `over_scheduled` the
  reverse. `rows` interleaves the
  payouts (`grant_disbursements.schedule`, so status and coverage are that module's) with the
  linked gifts, by date, undated last. `linkable`: the account's same-entity gifts tied to no
  grant, for **Link a gift ▾** (which calls `donation_grants.setDonationGrant`): on unpaid payout
  rows, and above the table whenever `linkable` is not empty, since most grants have no payouts.
  The account page's Donations table links from the gift's side (`apps_script/modules/gift_link.js`:
  a Grant column, only when the account has a grant), offering the grants the RPC would accept.
  **Amounts by year** (`_gmYearsHtml`) is open inputs, one `setInlineField` per box on leaving it
  (`_gmYearSave`); **+ Add FY** (`_gmAddYear`) inserts one row and redraws none. A saved
  `fyNN_amount` / `fyNN_carry` goes `_lvPatchCache` → `_gmAmountSaved`, which updates the figures, the
  header total (`_gHeadTotal`), the same amount's box and Budget cell, and the Budget box. Nothing is
  redrawn under the cursor: `_gmRowsRedraw` waits until no payout box is focused and keeps a
  half-added payout (`_gmDraft`). Payout dates save on blur, since Chrome fires `change` for each digit
  of a typed year. Any grant-page display of a yearly amount belongs in that function. Tests
  (`tests/test_grant_money.py`) pin `current_year_funds` to the getPipeline row, received and
  scheduled to `grant_disbursements.schedule`, and a linked gift leaving the account's `past_giving`.
- **`receipt_link`**: `RECEIPT_SOURCES` (per entity, the one named list of which archive folders
  count; roots come from `drive_config.RECEIPTS`). `receiptCandidates(donation_id)` lists the
  archive's files in the gift's year folder and the next (plus their `Unmatched` subfolder for
  AF India) that neither `receipt_link` nor `ack_receipt_link` of any gift holds, ranked by amount,
  account and date matches (an AF India 80G row's `receipt_no` counts). `attachReceipt` takes only
  a listed candidate; `uploadReceipt` (PDF/JPEG/PNG by magic bytes, ≤15 MB, refused on staging)
  files into the year folder through `server._drive_rw_svc()` / `_rw_folder` and links it. Both
  set `donations.receipt_link` and refuse to replace an existing receipt unless `replace=True`.
  Editor-only, in the `receipts` permission group. They never create or change a gift.
- **`unlinked_gifts.listUnlinkedGifts`** (read): gifts that count, tied to no grant, on an account
  with a committed grant (`grant_funnel.bucket`) of the same entity whose term contains the gift's
  date; each row lists those grants. Page `#unlinked-gifts` (no nav entry; linked from the money
  box) with a **Link** button per grant.

### Renewals (`grant_renewals.py`, `apps_script/modules/grant_renewals.js`, December 2026)
Two grant columns: `renews_grant_id` (the grant this one continues, same account) and `no_renewal`
(TEXT flag). `needs_renewal`: committed (Approved / Signed), ends within `RENEW_WINDOW_DAYS` (180)
or already ended, not renewed by a live grant, not `no_renewal`. `compliance.health_context()`
carries `renewed` and `compliance.flags` adds an amber *Renewal not started* flag (family
`renewal`, an *other* issue; it does not make health red). `missing()` gives the Pipeline's ghost
rows for the year after the grant ends (`year_of`: AF India April–March, AF USA calendar year).
Writes: `setRenews` (same account, not itself, no loop), `setNoRenewal`, and `startRenewal`, which
creates the renewal through `server.saveRecord` (status In conversation, term from the day after, last
year's amount, `grant_guards.suggest_code`) and then links it. The grant page's **Renewal** box is `_grantRenewalCard(p)`.

**Renewal is a field, not a status** (22 Dec 2026): Renewal required, Renewal grant created (a link) or No
renewal needed. `setRenewalStatus(grant_id, status, renewal_id)` is the one write: `created` (links
`renewal_id`, or creates the renewal), `not_needed` (refused while a grant renews it) or `required`
(clears the mark and the link). Nothing new is stored: the link is `renews_grant_id` on the renewing
grant. `committed_renewal.js` draws it (`_crField`, `_crOptions`, `_crSave`) on Giving's Renewals sheet and
on the grant page. `giving_stages.grant_stages` lists a grant until its renewal is won or not needed
(`_crSettled` is the browser's copy of that test, for the redraw after a save), and `_shLane` puts the
renewal grant in the lane of its own status. `field_stages.layout` shows Renewal and Term on a renewal
still in Cultivation. The page header's Renewal line (`_grHead`) reads `grant_renewals.for_page`, which
`getGrantPage` sends as `renewal`; the card in Details still loads the account's grants after the draw.

**Due 180 days before the end date, with a task** (`renewal_tasks.py`, 22 Dec 2026). `in_window` is the one
test: the Renewals list, the flag, the next move and the field (*Due from ‹date›* before it;
`_CR_DAYS` in `committed_renewal.js`) all use it. The nightly step `housekeeping step renewal_tasks` makes one
task per grant at Renewal required on the Renewals lists (this year's and next year's), owned by the account's FR POC
(`task_owner`), linked to the flag REN-NOTSTARTED. It skips a grant that has had one, one whose open task
already says "renew", and one with the flag switched off. `settle` closes the task from the Renewal
field and reopens it when the field goes back; it never reopens a task a person closed.
`python -m renewal_tasks --dry-run` lists what the step would do. Tests: `tests/test_renewal_tasks.py`.

### Gifts in another currency (`fx.py`, December 2026)
`getDashboard`'s individuals and institutions rollups convert each donation into the entity's
currency with `fx.convert` (fixed `RATES_TO_INR`; an unknown currency raises) and mark the row
`fx` with the foreign currency, which the sheet shows as **≈** with a hover. Cause: AF India's
Benevity listing (charity id `356-`) takes USD and GBP gifts, and the rollups summed raw
`amount` in ₹. `server._CC_USD_TO_INR` reads its rate from `fx`.

### Issues and needs (`apps_script/modules/issues.js`, December 2026)
One rule for a grant's issues, read everywhere they show. `_issueBuckets(grants)` sorts the
red and amber flags (`compliance.flags`) into **docs** (family `docs`), **overdue** (a `reporting`
flag labelled overdue) and **other** (budget, reports due soon, concerns). Info flags are left out.
A concern and an account-level overdue report ride on every committed grant of the account, so
they are counted once per account. Readers: the Giving summary line (`_issueCounts`, click a count
to list it under the line via `_issToggle`) and the sheet's three columns (`_shIss`). The grant
page and the account page left it in PRs 4 and 8 (Dec 2026): their Needs attention boxes read
`getGrantPage` and `getAccountIssues` (below), which use `flag_engine.buckets()`, the server copy
of this rule. Needs (`_needItems` / `_needLines`, the grant page's Tasks box) are `getTodos` items
that are open and near-term, concerns left out (they are an issue already), the focus lane first.

### The flag engine (`flag_engine.py`, `flag_rules_*.py`, December 2026)
Every grant flag is one `Rule` in one registry, `flag_engine.registry()`: its code (the ids in
`docs/FLAGS.md`, e.g. `REP-OVERDUE`, `DOC-MOU`, `BUD-NONE`), its family, the grant-page box it
belongs to, the funnel buckets it applies to (`stages`), its severity, whether a person may switch it
off, and `check(grant, ctx)`. A check says **fired** (with label, detail and the item it is about),
**clear**, or **unknown** (it could not be checked: the Budget app unreadable, a source missing from
the context). A rule outside its stages gives no result at all, so "the grant moved to Ended" never
reads as "every flag cleared". The rules sit by family: `flag_rules_delivery.py` (reporting),
`flag_rules_docs.py` (MoU and budget document), `flag_rules_money.py` (Budget app vs CRM, FR's line
check) and `flag_rules_stage.py` (renewal, the AI concern).

- **The gate is `grant_funnel.bucket()`**, not the hand-kept ("Approved", "Signed") pair it replaced
  in `compliance.flags`, `compliance.health` and `grant_renewals.needs_renewal`. A committed status an
  admin adds in Settings → Lists now gets flags; so does the legacy "Awarded". `compliance.COMMITTED`
  and `grant_renewals.COMMITTED` remain only for the Compliance tracker's tracked statuses and for
  what Start renewal accepts.
- **`evaluate(grants, ctx=None)`** runs every rule on every grant with the context built once
  (`context()` = `compliance.health_context()` plus the Budget app's codes and Committed totals and
  `server._funds_available`). Rules never read the database, so Giving can check every grant at once.
- **`counts(rows)`** is the Issues rule from `issues.js` `_issueBuckets` (info dropped, concerns and
  account-level overdue reports once per account, three counts). The browser still runs the JS; a
  test runs both on the same input. The grant page reads the server's counts (`getGrantPage`).
- **The old entry points are adapters.** `compliance.flags(g, budget_flags, ctx)` and
  `grant_budget_flags.flags(...)` return only what fired, in the shape they always had; `server.py`'s
  call sites are unchanged. `tests/test_flag_engine_parity.py` holds them to output captured from
  the pre-engine code on fake grants that fire every rule (`tests/flag_parity_expected.py`).
  A rule that is meant to change regenerates that file in its own PR.
- Nothing user-visible changed with the engine (PR 2 of `docs/PLAN-grant-page-redesign.md`).
  Switch-offs with notes, the new grant page and flag-linked tasks build on it.

### Switching a flag off: Don't flag, Not needed, defaults (`flag_suppressions.py`, December 2026)
A flag can be wrong for a grant: an AF USA transfer has no MoU because it is signed in the US, a
donor asks for no reports. Since 19 Dec 2026 (`docs/FLAGS.md`, "Two rules for every flag") every
switch-off carries a note, and the note stays visible with who set it and when.

- **Two tables, all TEXT, created on the first write** (a read never creates them; `ensure_tables()`
  is upgrade-only and adds any missing column). `flag_suppressions`: one row per Don't flag or Not
  needed on one grant (grant, account, flag code, `item` or blank for the whole flag, kind
  `dont_flag` / `not_needed`, note, optional `until`, set by / at). `flag_defaults`: an admin's
  switch-off for every grant of a kind (entity and/or donor type = `grants.grant_type`, flag code,
  item, kind, note). Rows are never deleted: lifting fills `lifted_by` / `lifted_at` / `lift_note`,
  and a second switch-off on the same grant, flag and item lifts the first as "Replaced".
- **RPCs.** `dontFlag(grant_id, code, item, note)`, `setNotNeeded(grant_id, code, item, note)` and
  `liftSuppression(id, note)` are editor writes; `setFlagDefault(kind, code, note)` is admin-only,
  with `kind` written "AF USA", "AF India|CSR" or "|Foundation". Lifting an `FD-` id (a default) is
  admin-only too. A blank note is refused with a 400 and its message; a permission refusal is a 403.
  Only rules registered as switchable (`Rule.suppressible`) can be switched off: an overdue report is
  cancelled with a reason instead. Every write goes to the change log.
- **How it reaches every page.** `snapshot()` (read through webdb's whole-table cache) rides in the
  flag context as `suppress`: `compliance.health_context()` and `grant_budget_flags.flags()` add it,
  and `flag_engine.run()` passes each grant's results to `apply()`. A switched-off result stays in the
  list with `switched_off` = {source (`grant` | `default`), kind, note, by, at, item, id, and `until`
  or `default_for`}; `flag_engine.is_open()` is false for it, so `fired_only()`, `counts()` and both
  adapters drop it. Giving, the account page and the connector therefore lose it at the same time,
  and the health rating and the Issues counts move together (FLAGS.md, problem 7). A grant's own
  switch-off wins over a default for its kind. With no rows nothing changes (the parity test).
- **Not yet.** The grant page draws these (below; Learn page `docs/help/grant-flags.md`); Giving and
  the account page only count them. The Agreements page builds its own
  missing-documents list and does not read flags, so a Not needed MoU still shows there until the
  documents box (PR 7). Dismissing an AI concern still goes through `summaries.setSummaryOverride`
  (account-wide, with an until date and no note); it moves here with the account page (PR 8).
  `grants.no_renewal` ("Not renewing") is unchanged. Nothing is seeded: defaults for real funders are
  set by admins.

### The grant page shell (`grant_view.py`, `box.js`, `page_rail.js`, `flag_ui.js`, December 2026)
PR 4 of `docs/PLAN-grant-page-redesign.md`. The grant page (`renderGrant`, `grant_page.js`) is drawn
from one read RPC, `grant_view.getGrantPage(grant_id)`, in place of `getGrantFull` plus the
`getTodos` / `getDonations` calls the Issues card made after the page drew.

- **`getGrantPage` returns** everything `getGrantFull` did (`grant_core()`: the grant, account id and
  name, FR POC, ops team, centres, reporting, meetings, comms, budget, utilised) plus
  `board_poc` (the account's, read-only here), `bucket` (`grant_funnel.bucket`), `flags` (every
  `flag_engine.run` result grouped by page box: `renewal`→`details`, `ai_read`→`ai`, others by their
  own box; each annotated `open`, `suppressible`, `title`, `page_box`, and `switched_off.by_name`),
  `attention` (the open fired results, red and amber only), `counts` (`flag_engine.counts`, the Giving
  rule), `switch_offs` (`flag_suppressions.history`, lifted ones included) and `tasks` (this grant's
  open items from `getTodos`: `grant_id` equal, or a Tasks-page row whose `grant` names this grant on
  this account; tasks with no grant stay on the account page). `getGrantFull` is now a thin delegate
  to `grant_core()` (the connector may call it). Info flags (rank < 2) stay out of `attention` and the
  red outlines, so a red box and the Giving count always agree. The engine is called directly, not
  through `compliance.flags`, because that adapter receives BUD outcomes already filtered.
- **`box(key, title, html, {results, group, count, sub, hideIfEmpty})`** (`box.js`) draws one
  `<section id="gsec-<key>" class="gbox">`: a 2px red outline and red title with the count when a
  result is `open`, a banner listing them with **Don't flag…** (editors, switchable rules only), and
  one grey `.gbox-off` line per `switched_off` result with Undo / edit (a default: admins only).
  It registers the box for the rail. An inner `.card` loses its frame; `_boxTables` gives hand-built
  `table.modern`s the `ui_table.js` phone layout (`uit`, `data-label` per cell). Keys keep the
  `gsec-` id prefix that `keep_place.js` anchors on.
- **The rail** (`page_rail.js`): `_pgShell(boxesHtml)` after the boxes are built, `setView`, then
  `_pgInit()`. Groups top / Money / Delivery / Relationship, red / amber / hollow dots, counts for
  Needs attention and Tasks, a scroll spy, and a **Jump to** `<select>` under 1100px.
  `go('grant', id, '#box')` leaves the box in `window._goBox`, and `_pgInit` scrolls there, then
  `_pgHold` keeps the box at the top while cards above it finish loading (a `ResizeObserver` on
  `#gMain`, until the reader scrolls, types or clicks, or 4 seconds pass).
- **`flag_ui.js`**: `_attentionHtml(p, titles)` (the Needs attention table with **+ Task** (PR 5,
  below) and **Go ↓**) and `_flagDialog(boxKey, pre)` / `_flagUndo(id)`, which refuse an empty note before
  calling `dontFlag` / `setNotNeeded` / `setFlagDefault` / `liftSuppression`, show server errors in
  the dialog, and refresh with `_routeKeep()`.
- **Header**: the status once, as `statusMenu` (Details lost its Status select; its first group is now
  "Pipeline"); FR POC, Ops POC and Board POC on a key-facts line.
- **Narrow screens**: key/value grids one column under 900px, tables as cards under 700px.
- **Left as it was**: Giving keeps `issues.js`. (The account page moved to boxes and the rail in
  PR 8, and `grant_sections.js` was deleted.) The AI concern stays account-wide (undecided). Details
  and Documents are drawn by their own modules since PR 7 (below), and Tasks by `task_list.js` since PR 5.

### What kind of page this is (`page_kind.js`, `search_results.js`, December 2026)
Grants are often named after their account, and the two pages look alike. Display only: no RPC, no
stored field.

- **`_pageKind(kind, extra)`** draws the line above the h1 on the three detail pages: the Grant /
  Account / Contact label, then `extra` HTML. The grant page passes *in <account link>*, the only
  place its header names the account (it was in a breadcrumb, the meta line and the button);
  **Open account →** stays in the button row. Callers guard it: `(window._pageKind?_pageKind('grant'):'')`.
- **`_pageTitle(kind, name)`**, called after `setView`, sets the tab to `Scholarships (Grant)`. It
  does nothing when the address is no longer that kind of page (a slow answer after the reader left),
  and a `hashchange` listener puts the app's title back on every other page. A name edited in place
  in the h1 (any `[data-cell]` there, as `_inlineText` draws) renames the tab; a page that renames
  another way calls `_pageTitle` again.
- **`_uRender`** (`search_results.js`, moved out of `Preview.html`) draws the top search's list and
  puts `_kindChip(kind)` on each account, grant and contact. On a phone the code, account or
  organisation goes on a second line so the name keeps its width.

### The grant's activity log (`grant_log.py`, `inline_log.py`, `grant_log.js`, December 2026)
The grant page never had a history: every change was in `changelog`, but only the Edit log page
showed it, and `getGrantPage`'s `switch_offs` was sent and not drawn.

- **`getGrantLog(grant_id)`** is a read of its own (in `_READ_OK`, so the connector may call it as a
  plain read), fetched after the page draws. It returns `{events, total}`, newest first, at most
  `LIMIT` (300). Each event is ready to show: `ts`, `who` (a name), `agent`, `kind`, `text`, `note`,
  `was`, `lines`, `link`.
- **Sources**: the `changelog` rows of the grant, its tasks (deleted ones too), reports, meetings,
  payouts, gifts and comms items, plus `flag_suppressions` for the switch-offs. `changelog` has no
  index, so the rows are picked in SQL, never loaded whole. A record whose adding was not logged
  uses its own `created_by` / `created_at`.
- **Both log shapes** are read (one row per field, and `field=value` in `new`). Rows of one save (same
  minute, person and record) are one event.
- **Privacy**: names only. A calendar invite's row holds the guests' addresses, so only their number
  is sent.
- **`inline_log.write`** does `setInlineField`'s write and logs the previous value in `old`, which
  used to be blank; `field` stays blank and `new` stays `field=value`, because `summaries.py`,
  `flag_tasks._sets` and `donor_file_classify` read that shape. `inline_log.bulk_status` does the
  same for `bulkSetGrantStatus` and logs the MoU link it sets. A grant's name goes through
  `grant_rename.save`, which takes its tasks along.
- **Not in the log**: calendar-pulled meetings, comms-sheet imports, defaults by kind of grant,
  a report series deleted whole (its rows never named the grant), and what startup migrations change.

### Moving a grant and changing its code (`grant_move.py`, `grant_move.js`, December 2026)
The two edits on the grant page that ask first. The Edit form held them, and its save changed
`grants.account` alone: tasks, reports, meetings and gifts stayed on the old account, unsaid.

- **`plan(g, to)`** lists every write of a move and every reason not to; **`apply`** runs it on one
  connection; **`log`** writes the old and new value of each. The grant's row has action `move` (fields
  `account`, `carried`); each record taken along has `move-cascade`, which `grant_log` leaves out, so
  the page shows one line. `past_accounts` lets the log find tasks deleted under an earlier account.
- **Carried**: `tasks` (`flag_tasks.tasks_of`), `donations` with this `grant_id` (account id and name,
  `donor_name` when it was the old account's name, `contact_id` only if that person is on the new
  account, `tag_source=manual_ui` so a re-import keeps it), `reporting_timelines`, `grant_meetings`,
  `comms_engagements`, `donor_files`, `flag_suppressions`. Payouts and allocations hold no account.
- **Refused** (`blocks`): archived grant or target; two live accounts of the target's name; a name
  clash that would mix two grants' tasks; a renewal link to a grant that stays; a linked gift with a
  receipt, or on a third account; the AF USA transfer grant; a Corpus interest grant going to an
  account with no corpus gift.
- **RPCs** (editors; not in `_READ_OK`): `getGrantMove` → `moveGrant(…, if_unchanged)`, and
  `getGrantCodeChange` → `changeGrantCode(…, old_code)`, which writes through
  `grant_guards.apply_code`. They are in `agent_permissions.NEVER`: the connector uses `agentPatch`,
  which runs the same `plan` / `apply` / `log` behind its money confirmation.
- **`saveRecord` refuses** an edit that changes a grant's account and keeps it when the payload leaves
  it out (`account_on_save`), so no path moves a grant without what hangs off it. `tests/test_grant_move.py`.

### Details by stage, Documents and the proposed flags (`field_stages.py`, `grant_documents.py`, `flag_decisions.py`, December 2026)
PR 7 of `docs/PLAN-grant-page-redesign.md`.

- **`field_stages.py`** holds design board 4's table as data: `FIELDS` (key, label, group, the grant
  columns it reads, its mode per stage) over `STAGES` = cultivation, pipeline, committed (the
  `grant_funnel.bucket`s) plus ended and lost (`stage_of`). Modes: `show`, `view` (read-only: the
  grant code once won, and the account's people on a grant that is over), `move` (drawn in another box: meeting cadence → Meetings, MoU status →
  Documents, the money terms → Budget) and `hide`. A moved field stays in Details until its box is in
  `BOXES_READY` (meetings, documents today; add budget when the Budget box draws the money terms). AF USA hides `AF_INDIA_ONLY` (the money
  terms). `layout(g, fr_poc, board_poc)` is what `getGrantPage` sends as `details`: every field with
  its `mode`, `where` it is drawn, `core` and `blank`, plus `missing` (the `CORE` fields blank at this
  stage, which FIELDS-STAGE reads). **Hiding is display only**: no write path reads it.
  `grant_details.js` draws it through the single-field inline editors and never calls `saveRecord`
  (on edit that is full-record). Under Flexibility it adds a **What it can be used for** row
  (`grants.flexibility_description`, free text) whenever `grant_flexibility` is set, flexible or
  restricted, blank included; nothing reads the text to decide flexibility.
  `tests/test_field_stages.py` holds a hidden field's value through an inline edit and a full
  `saveRecord` save, that every field of the grant's own has an editor at every stage, and that every
  Grants form field edits somewhere on the page (there is no Edit form on it since 22 Dec 2026).
- **`grant_documents.py`** `view(g, snap, who)` is `getGrantPage`'s `documents`: six rows
  (`flag_rules_docs.DOCUMENTS`), each `have` / `missing` / `not_needed` / `optional`, and the box title
  "Documents · N of M needed". Not needed is a `flag_suppressions` row, code `DOC-NEEDED`, item = the
  link column, set through `setNotNeeded` with a required note (`grant_documents.js`, lifted with
  `_flagUndo`). It covers today's DOC-MOU / DOC-BUDGET for that document only
  (`flag_decisions.covers`, `ALIAS_ITEM`), so a Not needed MoU clears "No MoU" now; a whole-flag
  switch-off on DOC-MOU covers the MoU row and nothing else. `flag_suppressions.covering()` finds the
  switch-off for one item.
- **`flag_decisions.py`** holds every open decision and switch. `SWITCHED_ON` lists the nine proposed
  rules, all `False`; `flag_engine.registry()` returns only the rules switched on (`all_rules()` has
  all 23), and `context()` builds a source only for a rule that is on, so production shows exactly
  today's flags (`tests/test_flag_rules_proposed.py`; PR 2's parity test is untouched). Turning a rule
  on is one line there. DOC-NEEDED, once on, replaces DOC-MOU and DOC-BUDGET (`REPLACES`).

| Rule | File | Box | Waits on (docs/FLAGS.md) | Setting in `flag_decisions.py` |
|---|---|---|---|---|
| PAY-OVERDUE | `flag_rules_money.py` | Committed and received (`money`, PR 6) | red or amber; whether Ended grants count (problem 2) | `PAY_OVERDUE_STATUSES`, `SEVERITY` |
| BUD-LINE-OVER | `flag_rules_money.py` | Budget | decision 2: the Budget app's definition | `LINE_OVER_ADHERENT_ONLY` |
| BUD-UNSPENT | `flag_rules_money.py` | Budget | decisions 2 and 8 | `UNSPENT_BELOW_PCT` |
| CONTACT-30 | `flag_rules_stage.py` | Meetings | decision 6: one threshold with Giving's 90 days | `CONTACT_DAYS` |
| DOC-NEEDED | `flag_rules_docs.py` | Documents | decision 5: defaults by kind (AF USA) set first | `DOCS_NEEDED_BY_DEFAULT` |
| COMMS-NOPLAN | `flag_rules_delivery.py` | Comms plan | decision 5 | — |
| FIELDS-STAGE | `flag_rules_stage.py` | Details | decision 1: the core list | `field_stages.CORE` |
| DECISION-PASSED | `flag_rules_stage.py` | Details | decision 1 (the decision date field) | — |
| RENEWAL-ASK-LATE | `flag_rules_stage.py` | Details | decision 4: the window, AF USA exempt | `RENEWAL_ASK_LATE_DAYS`, `RENEWAL_ASK_AMBER_DAYS` |

  FR-UNCHECKED turns amber from `FR_UNCHECKED_AMBER_FROM` (decision 3; `None` keeps it info).
  `NUDGE_FAMILIES` keeps the relationship, comms, fields and pipeline flags out of the health rating,
  as the AI concern and renewal are.

### Tasks from the grant page and tasks linked to flags (`flag_tasks.py`, `task_list.js`, December 2026)
PR 5 of `docs/PLAN-grant-page-redesign.md`. The FR team asked to mark tasks done, edit and close them
from the grant page. Learn page: `docs/help/grant-tasks.md`.

- **Columns** (`_COLUMN_MIGRATIONS["tasks"]`, TEXT, upgrade-only): `flag_code`, `flag_item` (the flag
  a task was made from, and which instance: a reporting id, `mou_link`, a grant code),
  `close_note`, `closed_by`, `closed_at`.
- **`addFlagTask(grant_id, code, item, title, due)`**: one open task per grant, flag and item. An open
  one is returned (`existing`), a closed one reopened (`reopened`, logged `flag-reopen`), else a new
  task is made through `saveRecord` (owner `task_owner.resolve(_grant_fr_poc)`: the account's FR POC, else the org default; grant stored by name as the Tasks form
  does). REP-OVERDUE / REP-OVERDUE-ACCT / REP-SOON return `{kind:'reporting'}` (the reporting row is
  the task); CONCERN returns `{kind:'concern'}` (the account's concern task). Editors only.
- **`closeTask(task_id, reason, note)`**: reason `cancelled` / `not_needed` (status Cancelled) or
  `done_elsewhere` (Done); the note is required (`UserError` → HTTP 400) and stored in `close_note`
  as "‹Reason›: ‹note›". **`setTaskStatus`** now delegates to `flag_tasks.set_status`: a close
  stamps `closed_by` / `closed_at`; a reopen (Undo, Reopen) clears the close fields; an unknown
  task id is an error instead of a silent no-op. Both log to `changelog`.
- **`sync(g, results)`** runs on every `getGrantPage` read (`grant_view.grant_tasks`) and applies
  docs/FLAGS.md's four conditions to the grant's flag-linked tasks: a rule that did not run (Ended
  grant) or read `unknown` (no Budget app) changes nothing; a live fired flag reopens a task the
  sync closed, and never closes one (ticking done does not clear a flag); a switched-off flag closes
  the task Cancelled with the switch-off's note; a cleared flag closes it Done only when
  `evidence()` finds the fixing edit in the change log since the task was opened or last reopened
  (`FIXES` maps each code to the field, action or record that fixes it), with a note naming the
  edit, who and when. With no edit it sets `close_note` to "Flag cleared: check" and leaves the task
  open. FR-UNCHECKED that becomes FR-CHANGED carries its task (`CARRY`). Writes are by
  `SYNC_USER = "flag check"`, logged `flag-sync-<action>`. A sync failure is logged with its stack
  and returned as `tasks.sync.error`, which the page shows; it does not break the page.
- **Decision 7 is still open.** `CLOSE_WITHOUT_EDIT = False` is the recommended rule (close only
  with an edit behind the clear). Setting it to `True` closes on any clear, with a note saying no
  edit was found. A one-line change; `tests/test_flag_tasks.py` covers both settings.
- **`getGrantPage.tasks`** is now `{items, done, sync}`: `items` = `flag_tasks.page_rows(g).open`
  (store `tasks`, with flag link, close note, owner name) plus the grant's reporting / meeting /
  submission-deadline rows from `getTodos` (near-term only, concern excluded); `done` = closed tasks,
  newest first. **`getGrantTasks(grant_id)`** (read) returns the same rows on their own.
  `python -m flag_tasks --dry-run | --apply` runs the sync over every grant with a flag task (no
  cron yet: dry-run it on prod first).
- **`task_list.js`** — `taskList({key, items, done, firing, dontFlag, addTask, addLabel, go,
  onChange})`: a `ui_table.js` table (cards under 700px). Tick → `setTaskStatus(Done)` with a
  5-second Undo (`TL_UNDO_MS`) that puts the old status back; a reporting row goes through
  `_proofDone`; a task whose flag still fires asks first (Mark done anyway / Don't flag…). Owner and
  Due → `bulkTaskAction('reassign' | 'due')`; Edit → `openForm('Tasks')`; Close… → `closeTask`, note
  required in the dialog too. Meeting and deadline rows get **Go ↓**, no tick. `_flagTaskLink(r)` /
  `_flagTask(code, item)` draw and run **+ Task** (or **Task ↓** once the flag has its task) in
  Needs attention and the box banners (`box.js`). The account page's Tasks box uses it too (cleanup PR
  below): `TL_DONE` maps each store to the call that ticks it (`tasks` → `setTaskStatus`, `account_tasks`
  → `setAccountTaskStatus`, both with Undo; `followup` → `resolveQuestion`, `concern` →
  `resolveConcern`, no Undo), and rows of other stores get **Open** through `o.go`.
- **Keyed by grant name.** Flag tasks find their grant by name and account, as the Tasks form stores
  every manual task, so they follow a grant rename exactly as manual tasks do.
- **Renaming a grant** (`grant_rename.py`). One rule for every write of `grants.grant_name`:
  `setInlineField` (through `inline_log.write`), `saveRecord` on an edit, and `agentPatch`. Until
  22 Dec 2026 only the connector carried the tasks, so a rename on the page left them on the old name
  and `flag_tasks.tasks_of` no longer found them. The grant and its tasks are written in one
  transaction; each task is logged as `rename-cascade` with the name it had. A task that holds the
  grant's id needs nothing. **Two live grants of one name on one account** (routine: `startRenewal`
  copies the name) show the same tasks, and nothing on a task says whose it is. So renaming one leaves
  the tasks with the grant that keeps the name (`tasks_left` and a `note` say so on the page and in Claude, `saveRecord`
  does not report it; the connector used to take them all), and renaming a grant to a name another live grant there has is refused when either
  has tasks. A blank name is refused. `tests/test_grant_rename.py` runs each rule through all three ways.

### Grant page redesign: the cleanup PR (December 2026)
The last PR of `docs/PLAN-grant-page-redesign.md` (section 6, "What gets removed"), plus the account
page hookups that PR 8 could not have, because it merged before PRs 5 and 6.

- **Account page Tasks** (`account_page.js` `_aAccountTasks`): the account's own tasks, the ones tied
  to no live grant, drawn by `task_list.js` (`key:'dTasks'`). A grant's tasks stay on its grant page;
  a line under the list names each grant with open tasks and how many, linking to its `#tasks` box.
  It tells them apart by `grant_id` (reporting rows) and, for a manual task, by `grant`, the grant's
  name, which `getTodos` now sends on `tasks` rows.
  `Preview.html`'s `_taskDone` no longer patches the account page; `_tasksCard` is the contact page's.
- **Account page money**: `getDonorFull` adds `money = grant_money.summary(g)` to each grant (the
  PR 6 numbers, `view(..., with_linkable=False)` so no gift scan per grant) and the grants table
  shows **Received** and **Pending** with `fmt.js`, stacking on phones through `ui_table.js`. Display
  only: nothing on the page writes money.
- **Giving's issue counts are the server's.** `flag_engine.issue_items(row)` tags each counted flag
  with its Issues bucket (`docs` / `overdue` / `other`) and a dedupe key (`acct:<account>|<family>|<label>|<detail>`
  for account-wide ones, `grant:<id>#<n>` otherwise); `compliance.decorate` sends them as
  `row.issues`. `issues.js` `_issSum(grants)` only adds up distinct keys, so the browser holds no
  counting rule and switch-offs drop out exactly as in `flag_engine.counts()`, `getGrantPage` and
  `getAccountIssues`. `_issueBucket` / `_issueBuckets` and the dead *Open needs* helpers
  (`_needItems`, `_needLines`) are deleted. `tests/test_giving_issue_counts.py` freezes the old
  browser rule's output on the flag fixtures and checks the new sum equals it, and equals
  `flag_engine.counts()`, minus what is switched off.
- **"Is it committed?" has one answer: `grant_funnel.is_committed(status, f=None)`** (the funnel's
  committed bucket, so a status an admin adds to the committed list counts everywhere). Converted:
  `compliance.tracked()` (was `COMMITTED`/`TRACKED_STATUSES`), `grant_renewals.won()` (was
  `COMMITTED`/`RENEWABLE`), `budget_feed.is_feed_status()` (was `_FEED_STATUSES`, also used by
  `budget_api`), `doc_sweep.gap_map`, `mou_link_backfill.build_plan`, `priorities.recent_closed`,
  `webdb`'s `n_committed` rollup, and in `server.py` `_account_cost_centres` (and the KB gate,
  was `_GATED_STATUSES`, retired Dec 2026). Left as literals on purpose: `server._GRANT_DEADLINE_DONE` (means
  *decided*, including Rejected), `webdb`'s `committed_status` (an Approved-only legacy field),
  `grant_funnel`'s own defaults, and `giving_sheet.js` `_SH_RANK` (sort order). Tests:
  `tests/test_committed_gate.py`.
- **An account-level overdue report shows on the account page only.** `grant_view.account_only(r)`
  (reporting family and account-wide) keeps REP-OVERDUE-ACCT out of a grant page's boxes and Needs
  attention; `getGrantPage.counts` still includes it, so Giving's row counts do not change.
- **The AI concern is dismissed with a note.** `concern_tasks.dismissConcern(account_id, note,
  until)` (editors; note required, HTTP 400 without; `until` defaults to `DISMISS_DAYS` = 30 days)
  writes a `flag_suppressions` row on the whole account (`account_switch_off`: `grant_id` blank,
  `item` = the account id, code CONCERN) and sets the summary's dismissal
  (`summaries.set_concern_dismissal`), which is what hides it on Giving, Tasks and the pages.
  `getAccountIssues.switched_off` lists it (`source: 'account'`), the summary card shows it as a
  grey line with the note and **Undo**, and `liftSuppression` on it clears the summary's dismissal
  too. `setSummaryOverride(..., 'dismiss_concern')` (no note) is refused. `dismissConcern` is in
  `agent_permissions.NEVER`, like `dontFlag`.
- **`python -m flag_tasks --dry-run | --apply`** is unchanged and still not in cron or the pipeline:
  dry-run it on prod and read the list first. `tests/test_flag_tasks.py` covers the command line.
- Removed: a second, shadowed `server._grant_amount` (largest year) that was never called.

### Grant health on Giving (`compliance.health_context` / `flags` / `health` / `decorate`, September 2026)
The Giving page's three adjacent flag cells — Docs, Budget, and the ⚠ open-needs count — are one
**Flags** list plus a **Health** rating per row. It lives here rather than in a new module because
this file already owned four of the six inputs and is the **only** indexer of `reporting_timelines`;
a separate module would have been a second owner of the reporting facts. As a result Giving's
"overdue" and the Agreements page's `overdue` are computed by the same `_reporting_index` and cannot
disagree (asserted against live data when this shipped: both `{DEX-COE}`).

Inputs, all reused, none re-derived: reporting rows from `_reporting_index`; `grant_budget_flags.flags()`
passed through verbatim (its detail strings are user-visible); the two documents the Giving cell always
used (`mou_link`, `budget_link`); `_cadence`. Since December 2026 the rules themselves live in the
flag engine (above) and `flags()` is its adapter. `health_context()` is built once per request, the same
shape as `grant_budget_flags.context()`. `decorate(row, g, ctx)` sets `row["flags"]` / `row["health"]`
**explicitly** — never through `GIVING_GRANT_FIELDS`, which is a raw grant-column passthrough and would
write `""` over them. Wired into `getPipeline`, `getDonations` (the ▸ drawer) and `exportGivingView`
(a derived column missing from `front` is dropped from the CSV, not merely placed last).

The rules were calibrated against live data because the first design was not. Rating a row red if
*any* flag was red, and not gating by status, gave **49 red / 14 amber / 0 green of 63** committed grants
— and docs alone flagged 229 of 272 live grants, every Qualified lead included. Now:
- Only **committed** grants (`grant_funnel.bucket`; Approved/Signed by default) get flags or a rating; anything else is `""`.
- **Red** needs a *grant-tied* overdue report, or problems in **two families** at once. An
  *account-level* overdue row scores **amber**, because it is fanned onto every grant of the account and
  would otherwise redden a whole donor.
- `info` flags (declared cadence, nothing scheduled) never colour the rating and stay out of the table
  cell — drawer only.
- Result on the 2026-09-22 snapshot: **14 red / 38 amber / 10 OK of 62**. The high amber is real: 37
  committed grants lack an MoU or budget document, which the old Docs column already showed.

**Known false positive:** internal pools (`NFX-UNRES`) and mirror grants (`AFU-MIRROR`) are committed and so
are asked for an MoU; the old Docs column did the same. Deliberately not special-cased yet.

**The red band is not capped.** An early plan proposed capping it by money; that would silently demote a
real overdue report, which is the hiding this work set out to end. The band is small without a cap.

## Compliance → Compliance Tracker (`compliance.getComplianceTracker`, November 2026)
**One row per compliance obligation** (Agreements is one row per grant): every `reporting_timelines`
row of a tracked grant. That covers programme/finance reports, UCs, audits, and MoU conditions. Requirements, architecture and
decisions are in [compliance-tracker/](compliance-tracker/). Help page:
[help/view-compliance-tracker.md](help/view-compliance-tracker.md).

- **Which rows:** grants that are Approved / Signed, plus **Grant Complete / Ended** grants while an
  item is still open (a finished grant still owes its final UC and audit). Account-level rows
  (no `grant_id`) appear **once**, flagged `account_level`, unlike Agreements, which fans them onto
  every grant. Pipeline, rejected, archived and orphaned-grant rows are left out.
- **Derived, never stored:** `frequency` (the month gap of the row's `series_id`, else the cadence
  named in the type, e.g. "Quarterly Report", else One-off) plus `occurrence` ("3 of 12");
  `state` = done / dismissed / overdue / due_soon (≤ `REPORT_SOON_DAYS` = 14, Tasks' lead) /
  open / no_date.
- **Owner:** the donor's FR owner — the account's `fr_poc` (grant rows via `_grant_fr_poc`),
  read-only. A per-item owner team/person guessed from the report type was built and removed
  before release (decision D7 in compliance-tracker/decisions.md).
- **Writes are the existing ones:** mark done / reopen = `setReportingStatus`; adding and
  rescheduling stay on the grant's Reporting card.
- **Proof of submission** (Nov 2026, the finance lead: "proof against every done"): `proof_link`,
  `submitted_on`, `proof_note` per item. Validated in **`setReportingStatus`** — the one function
  every mark-done path calls (tracker row, grant card, Tasks row, Claude connector) — by
  `compliance.proof_fields`: a Drive **folder** link is refused; `submitted_on` defaults to today
  (+1 day leeway: the server is UTC). **Mandatory** (`compliance.PROOF_REQUIRED = True`, since 2026-11-27);
  set it to False to make it optional everywhere. Reopen clears the proof (change log keeps it). Re-marking a done
  item with no link is a no-op (a stale second click once wiped a proof); with a link it ATTACHES
  proof and keeps the original `done_on`. **No bulk mark-done on the tracker** (removed 2026-11-27:
  one link was being applied to unrelated items). The Tasks page **bulk** "Mark done"
  (`bulkTaskAction`) **skips report items** (returns `skipped`): each is done singly with its own proof.
- **Baseline (prod snapshot, 2026-11-23):** 322 items, 67 done, 14 overdue, 39 type spellings.
- **Not yet (v2/v3 in [compliance-tracker/plan.md](compliance-tracker/plan.md)):** generating due
  dates (the grant's old cadence fields are stale since the July 2026 sheet-sync removal, so the
  source is still open); reminders and escalation.

## Emailed paperwork → Drive → the grant (`doc_sweep.py`, August 2026)
Most Agreements gaps are not "we never had the document" but "it was emailed and nobody filed it".
`doc_sweep.py` closes that loop in five stages — **scan** every authorised mailbox, **match** each
attachment to a grant + link field, **dedupe** against what Drive already holds, **file** the rest
into the donor's folder, **link** the empty grant field. Read-only until `--apply`.

The scan is shaped around Gmail's cost model: one query per (mailbox × donor) would be 15 × 35 = 525
searches, so donor domains are OR-ed into chunks of ~12 and each hit is mapped back to a donor from
the message's own From/To/Cc domains — about four searches and ~80s per mailbox. **DocuSign** is swept
separately by sender, because a completed envelope comes from `docusign.net` and never carries the
donor's domain; those match on the donor name in the subject, which is weaker evidence and is
labelled as such.

Two matching rules earn their place. Filenames separate words with underscores as often as spaces,
and `\b` does **not** fire between `_` and a letter — `\bmou\b` silently missed
`EXF_Jun23_MoU.pdf`, so every short keyword uses an explicit non-alphanumeric boundary. And where a
donor has two gapped grants, the file must name one or fall inside exactly one term; otherwise the
attachment is declined rather than guessed at. Uploads land in `<donor>/_From email/<year>` — a
staging folder on purpose, since nobody has filed these by hand and dropping them into the curated
sections would hide that.

`writeGrantFields` (`grant_fields.py` since Dec 2026, when it left server.py and stopped re-running
the retired KB gate) **change-logs every field it writes**, one row per field, the way
`setInlineField` always has. It didn't, so a link committed by the doc-dig proposer, by this sweep,
or by `mou_link_backfill.py` landed on a real grant with nothing in the Edit log naming who put it
there. The sweep adds a second, human-readable row recording provenance — which mailbox and which
message the document came from.
See [help/view-agreements.md](help/view-agreements.md).

## Admin-editable lists + the data-driven funnel (`list_admin.py`, July 2026)
The CRM's dropdown vocabularies live in the **`list_options`** table (one row per option:
`value` = the stable key logic matches, `label` = the editable display string), managed from an
admin **Lists** page (`renderLists` → `getLists`/`saveListOption`/`setListOptionActive`/`reorderList`,
all `_is_admin`-gated). Seeded add-only from the code `ENUMS` on startup (`list_admin.seed`), so code
stays the source of the initial value sets and admin edits (label/order/active/custom rows) survive
restarts. Three tiers (`LIST_META`): **free** (add freely), **mapped** = `grant_status` (addable but
each option must carry a funnel mapping), **system** (entity/roles/currency/statuses — relabel/reorder/
hide only, `is_system="1"`, values fixed). `_allowed_values()` (form options + `saveRecord`/inline
validation) reads the managed list ∪ code ENUMS; `webBootstrap.lists` ships them to the client
(front-end dropdowns migrate off their hardcoded copies in Phase B).
**The funnel is data-driven off `grant_status`:** each option carries `funnel_bucket`
(committed/pipeline/cultivation/out) + `probability` + `out_label`. `_funnel()` (server) overlays the
list on the code defaults and feeds `_account_stage`, `_ask_probability`, `_is_cultivation` — so a
status added in the admin page classifies with no code change, and **"Deprioritized" is just a seeded
`out` status whose `out_label` is the account chip** (the #7 special-case was folded into this). Cached
in `list_admin`, invalidated on any list edit; an unseeded DB falls back to the code defaults.
**`grant_funnel.py` (Dec 2026) is the one owner of the funnel** — the code defaults
(`STAGE_*`, `ASK_STAGE_PROB`, `LIVE_GRANT_STATUS`), `funnel()`, `bucket(status)`
(committed / pipeline / cultivation / '', award + legacy labels folded in), `grant_phase`
(committed / proposal — Cost Centres, grant guards, summaries), `phase_column` (getPipeline's
Sent / Final / Approved / Signed; an admin-added pipeline status lands in Sent) and
`client_map()` (shipped as `webBootstrap.funnel`, read by `_gfBucket` / `_askProb` in the SPA for
the Giving lanes, status pills and the donor page). server.py re-exports the old underscore names.
`priorities` (daily brief), `compliance.getAgreements(include_pipeline)` and `comms_plan` scopes
read `bucket()` too — they used to hold their own copies of "Sent / Final stages", which is why a
new status would have counted on one page and vanished on the next.

## Champions
**People who host events / open doors for us** — board, advisors, donors who bring
other donors. Marked on a contact (`champion`, set in the app; the roster lives only in
the DB — the one-time `seedChampions` seed was retired in Dec 2026). Every event has a **host** (`events.host`,
any contact or **AF India / AF USA** for internal); attending an event tags that
person to its host as their champion — **earliest host event wins** (first invite,
`_champion_links`). Introductions override the link (`champion_override`, set on the contact or account). Internal AF-hosted events get no attribution. Filter
Accounts / Contacts / Prospects by **Champion** for outreach.

## Donors with no grant: renewal, not an ask (`donor_renewal.py`, Dec 2026)
Until Dec 2026 every individual donor carried an "ask" (the `target_gifts` table): a machine copy of
their last gift dated a year on, with its own statuses and task lane. Nearly all were untouched
copies, so the feature was retired. An ask to a person sits on their account (next section), or is a
grant when they fund something specific or sign an agreement. A past donor with no live grant is worked out from their gifts:

- `index(donations)`: what each account gave each entity, by the entity's own year (AF India Apr to
  Mar, AF USA the calendar year), through `account_gifts.counts`.
- `standing`: **Committed** gave this year, **Renewals** gave last year and not yet this year,
  **Lapsed** gave before that or is marked Not renewing. `server._account_stage`
  takes it, so the Accounts list and Giving agree. Neither Renewals nor Lapsed is a funnel stage in
  `contact_segments`.
- `primary`: a donor who has given to both entities belongs to the one they gave to last. It alone
  renews them or counts them lapsed (`elsewhere` = "1" on the other entity's Giving row). Money that
  came in this year still counts as Committed where it came in.
- `is_pool`: an anonymous-gifts account (`ACC-ANON…`) is Committed when it brings money in and nothing
  else: no renewal, no lapse, no next move, no box.
- A person's ended grant leaves Renewals and Lapsed once they give again
  (`giving_stages._gave_again`; a gift linked to that grant is a late payment and does not count).
- `expected`: their last gift again (for a regular giver, the year's total), unless someone set an amount for that
  entity and year (`accounts.renewal_amount` / `renewal_entity` / `renewal_year`, written by
  `setDonorRenewal`). An amount set for one year does not carry into the next.
- `is_recurring`: gifts in three different months of the last 120 days. No renewal is chased.
- `moves`: the donor's next move, for `next_move.py` (the rules are in its docstring).
- `for_page`: the account page's **Renewal** box (`apps_script/modules/donor_renewal.js`): last gift,
  expected renewal (click to change), and Not renewing / Undo (`giving_stages.setDonorNoRenewal`).
  There is no box while a live grant covers the donor; the grant page's Renewal box does that job.

`next_gift` feeds the **Next gift** column on the list views (a live grant wins over it). See
[DESIGN.md](DESIGN.md#the-shared-relationship-list-spine). Tests: `tests/test_donor_renewal.py`.

### Asking a person with no grant (`person_stage.py`)
`accounts.ask_stage` / `ask_entity` / `ask_amount` / `ask_since` / `ask_stage_on`, written by
`setPersonStage` (Individual accounts only) and logged, plus `ask_grants` and `ask_check`, written by `settle`. Each stage counts as a grant status
(`AS_STATUS`; Asked is Sent), so its lane and weight come from `grant_funnel`. The rules are in the
module's docstring; the ones that matter:

- **One place.** The ask is on the account or in a grant, never both. `settle()` moves it, from the state of
  the records: `ask_grants` names the open grants holding it, so when none of them is open any more it
  knows an ask has to go somewhere (won: over; else back to In conversation, no amount, `ask_check` "1").
- `server.run_rpc` runs every write through `around_write`, which settles after it and puts any ask that came
  back on the result as `asks`; the RPC shim opens the question (`_psAsks`). `housekeeping step person_asks`
  settles nightly, for grants a script or import changed.
- `saveRecord` passes a new grant through `into_grant`, so it starts with the ask's stage and amount.
- `open_ask` is worked out on every read. A gift dated after `ask_since` ends it, and an open grant always wins.
- `getPipeline` seeds the person a row (`on_giving`) and puts `ask` on it (`giving_rows`), current year
  only. The sheet draws it as a `k:'ask'` row (`modules/person_stage.js`), standing where a grant would.
- `account_stage.account_stage` takes `position`; `next_move` gets `as_grant`, so the same moves fire.

Tests: `tests/test_person_stage.py`.

**The old table.** A one-shot (`asks_retire.py`, run on prod 22 Dec 2026, then deleted) carried over
what people had recorded: a first ask became a grant, a skipped ask became Not renewing, and the rest
were dropped. No code reads or creates `target_gifts` now. It is in `webdb._RETIRED_TABLES`, so an old
parquet copy cannot bring it back; a database that already has the table keeps it, unread, for 30 days.

**Individual-account grants count (2026-09-16).** `getPipeline`'s phase totals used to skip any
grant whose ACCOUNT type was `Individual`, on the theory that individuals roll up by gift instead.
Measured against prod on 15 Sep that dropped **₹2.37 cr** from the FY27 Committed headline (SVX-COE
₹1 cr, VSX-ORG ₹80 L, RAX-COE ₹35 L, SMP-ORG, TVX-TCH, VNX-SCH) and from the daily brief
(`priorities.pipeline_totals` reads these totals). Every committed grant now counts, and the money
rides on the **individuals** rows: each carries **`grant_cur`** (committed) and **`grant_open`**
(open ask) for the viewed year, and an individual with a grant but no gift is seeded a row so the
money cannot vanish. **Grant-first per donor** is what prevents the double count the old guard was
really protecting against: the SPA takes `grant_cur || cur_fy`, so a gift against a grant is payment,
not a second promise. Same posture as the institutions rollup below.

**Institution giving rollup (2026-07).** `getPipeline` also builds an **`institutions`** list —
received donations (`_donations()`) for **non-Individual** accounts that have **no grant in that
entity**. A grant already surfaces the account in the grants section, so grant-having accounts are
excluded (no double-count); this catches foundations/companies that *gave* without a grant record
(e.g. a DAF gift) which were otherwise invisible on Giving. The dashboard shows them in an
**"Institutional gifts · no grant"** table on Committed → Institutions.

## Corpus gifts (`corpus.py`, `apps_script/modules/corpus.js`, Dec 2026)

An endowment: the principal is kept, only its interest is spent. Two marks, both owned by
`corpus.py`, and an account with either is a corpus donor (`corpus.is_donor`):

- **`tag_type='Corpus'` on a donation** is the principal (`is_gift`). The tag is in
  `constants.NON_DONATION_TAGS`, so no giving total, lifetime figure or receipt queue sees it. It is
  *not* in `NOT_A_DONOR_TAGS` or `NOISE_TAG_SET`: it has a donor, who still counts as one for
  contact kinds and the newsletter segments. An unknown tag would have counted as an ordinary gift.
- **`grant_type='Corpus interest'` on a grant** is the interest (`is_interest`): `fyNN_amount` the
  year's interest, `fyNN_carry` the unspent interest brought in. Cost centres, the budget feed,
  reports, compliance and flags read it like any grant. Left out of: `getPipeline` (and so
  `priorities`), `_giving_maps`, `_next_gift_map`, `_account_stage`, `giving_stages.grant_stages`,
  `grant_renewals.renewal_state`, `next_move`'s renewal and lapsed moves, `giving_history`, new
  deals, and `funder_type.for_account` (it says what the money is, not who gave it).

**Stage.** `donor_renewal.stage` returns `corpus.STAGE` ("Corpus donor") in place of Renewals or
Lapsed, for organisations too; a gift this year or a live ask still wins. `donor_renewal.covers` is
False, so there is no Renewal box, and `giving_stages.people_years` marks them `pool`, which keeps
them off the Renewals and Lapsed sheets.

**Shown.** `for_account` → `getDonorFull().corpus` → `_corpusCard` on the account page.
`giving_rows` → `corpus` on each entity of `getPipeline` → `_corpusPanel` under Committed. Neither is
summed into anything.

**Entered.** AF USA: tag the bank credit Corpus on Bank Recon. AF India: the `addCorpusGift` RPC
(editor only, refuses a repeat of the same date and amount), as AF India has no bank feed. Moving an
existing grant to `Corpus interest` lowers the Committed headline by its amount plus carry.
`webdb._migrate_grant_type_from_account` leaves the type alone. The budget tool receives the new
`grant_type` string as it is; only `CSR` means anything to its CSR flag. Tests: `tests/test_corpus.py`.

## AI summaries — account, contact, active grant (`summaries.py`, Nov 2026)
Three AI summaries replaced the five layers that used to describe a donor (status brief,
concerns, dossier, donor_enrich, the overlay summary), retired in Dec 2026 (PR 6, below).
Spec: the internal summaries plan, Part A.
**Built:** the engine (PR 5a, #701) and the page cards (5b): `apps_script/modules/summaries.js`
draws *Where things stand* (account), *Briefing* (contact) and *Compliance read* (grant), each filled
from `getSummary` after the page draws. Each line's **[n]** opens its sources inline:
`getSummarySources(kind, id)` resolves every cited id in the stored body (`E:` messages from the
whole `account_events` parquet, since carried-over items keep old cites; `note:` from
donor/contact notes; `gift:` from donations; `kb`/`profile`/`talking_point`/`gmail` as fixed
labels), scrubbed of phones, one call per card, cached in the page. The old layers keep running; they retire in PR 6 after
the written criteria in the spec §8. Learn page: `docs/help/ai-summaries.md`.

| Kind | Reader | AI writes | Scope (prod, 23 Nov) |
|---|---|---|---|
| `account` | FR owner, co-CEOs | standing, open items (carried night to night), next moves, key dates, about, sensitivities, provenance, relationship concern | 502: a committed or proposal grant, a Cultivation/Pipeline stage, a gift in 3 years, an upcoming meeting, or channel/email activity in 90 days |
| `contact` | whoever meets them | who, connection, talking points (+ a targeted Gmail search) | 616: event RSVP/attended, contact in 12 months, board link; plus people on committed/pipeline accounts with a role there or emailed in 24 months |
| `grant` | CFO / compliance | a checklist of compliance asks seen in the funder's channel, each tagged to a grant or "account" | 75: committed grants (`_grant_phase`) plus any grant with open reporting rows; AFU-* mirrors excluded |

**How a summary is made.** Code builds the input (notes, grants, gifts, people, meetings,
documents, the 90-day activity log), every line carrying a reference (`E:<event id>`,
`note:<ts>`, `gift:<id>`, `kb`, `profile`). The model must cite references; a claim citing
nothing shown is dropped, phone numbers and emails are scrubbed, and numbers in AI prose
that the input never contained are listed in `_checks.unsupported_numbers`. Account open
items follow the status brief's rules (`briefs.merge`) and, for the first summary, start
from the brief's open items so nothing is lost. The relationship concern is not a separate AI judgement: the model
flags open items, and the concern is the most serious flagged item still open
(`summaries._concern`, worked out in `apply_overrides`, so resolving that item on the page
clears it). A flag must carry a `kind` from `CONCERN_KINDS` (funder_unhappy, money_at_risk,
delivery_short, promise_overdue, tranche_blocked) and an `about` from `concern_subjects()`:
a committed grant (`server._grant_phase` = committed: Approved / Signed) or one On hold, a grant
marked ended whose `end_date` is within two years (a final report is still owed), or `gifts`
when they gave within two years. A proposal (Sent, Final stages) or a lead is pipeline and never
a subject: on the first nightly run three pending proposals showed as money at risk.
Flags that fail are listed in the body's `concern_dropped`. A flag on a prior item stands on a
no-news night and is cleared by an explicit `{}`. When the model judged the concern on its own,
11 of 11 sample accounts were flagged (a slow EA, Avanti's own bank, a board debate), and
re-runs flipped funders in and out, Example Foundation's blocked ₹4.15 Cr among them. A person's "resolved" or "dismissed until"
(in `human_overrides`) always beats the AI. Pro writes every account with messages in the
last 90 days (on the staging sample Flash claimed "no recent activity" with 124 messages in
front of it); Flash writes accounts with no log, contacts and grant reads. `ACC-AFUSA`, our own
US entity, gets no account summary (its channel is internal administration); its grants to AF
India keep their compliance read.

**Storage.** `summaries` (one row per `kind, entity_id`: JSON `body`, the fingerprint `fp`,
the `model` that actually answered, `generated_at`, `last_error`, `dirty_at`,
`human_overrides`) and `summary_history` (append-only: a row whenever a body changes).
Writes are compare-and-swap on `generated_at`, so a slow nightly call never overwrites a
newer one. The changelog gets only what a person would act on, as `source='ai'`: an open
item opened or resolved, the concern changing colour.

**Refresh.** Nightly step `summaries` (after `student_stories`): at most 150 Gemini calls. Order:
changed inputs or a note/correction first, then records with no summary yet, then age-outs,
oldest summary first within each; at the same urgency grants, accounts and contacts take
turns (`_take_turns`), so one kind's backlog never starves another. A record is due when its
fingerprint changed (grant statuses/amounts, note timestamps, latest event, gift ids,
overdue reporting, profile fields, overrides — never "days until" text), when a note marked
it dirty, or past its max age (account 7 days if active this week else 30; contact 60;
grant 14). Within ~10 minutes of a note added / pinned / edited / deleted, a grant's notes or
MoU summary edited, or a correction, cron task `summaries_refresh` (every 10 min) rewrites the
record: it reads the changelog since its watermark (`app_config summaries_dirty_since`), marks
those records `dirty_at`, and regenerates dirty ones whose summary is >10 min old, at most 20 a
tick. No write path needed a hook, and the web request never waits on Gemini.
**Both are off unless `app_config summaries_nightly = 1`** (on since 24 Nov 2026). Admins flip it
from the **AI summaries** card on the Team page: `getSummariesNightly` (switch, who/when, last 24 h
attempts and failures by kind, summaries written, the nightly chain's last `summaries` step from
`job_runs`) and `setSummariesNightly(on)` (bool; logged to the changelog as
`summaries-nightly-on/off`), both admin-only and not on the connector. By hand:
`python summaries.py --scope` (counts, no calls), `python summaries.py --only
account:ACC-X,contact:C-1` (regenerate exactly these). RPCs: `getSummary` (read),
`generateSummary` (Generate now) and `setSummaryOverride` (resolve / hide 30 days / reopen an
open item, hide the concern, "This is wrong" corrections; logged as `summary-<action>`), both
editors only. From the connector chat (5c): `setSummaryOverride` is allowed (logged as the
person, source `agent`); `generateSummary` stays refused (a Gemini call per request). The
connector serves `summaries` / `summary_history` through `crm_query` to staff only (active Team
members; data-assistant `crm.py` `_STAFF_TABLES`), with schema docs that mark the body as
untrusted AI text. `connector_health` runs `summaries.health()`: >5% of the last 24 h's
attempts failed, or an in-scope summary past its max age + 2 days, raises the alarm. `getSummary`
applies today's overrides on read, so a click shows at once, and reports `stale` when the
record's fingerprint has moved since it was written.

## Donor knowledge base (retired Dec 2026)
From June to December 2026 each funder had a **KB page** (`#kb/<id>`): a Gemini-written summary
of its Drive documents and CRM record (`donor_kb.facts`), the extracted sources
(`donor_kb_sources`), a chat (`donor_chat`), a donor history report (`accounts.report`), field
photos, and a readiness gate (`accounts.kb_status`, `grants.review_status`, the "KB cleanup" tasks)
with its tooling (`gradeAccountKB`, `kbAutofill`, `proposeGrantDocs`, `flagKbGaps`,
`/admin/kb-autofill`). By December only 14 accounts had one, refreshed a handful of times a quarter,
and the AI summaries and the grant page's Documents box had taken over its job, so it was removed
along with `server._dossier_context`, the funder context it and the report sent to Gemini.

What changed in its place:
- The AI **account summary** reads each grant's `mou_summary` as its `[doc]` input
  (`summaries._account_ctx`; citation source `mou`; summaries that still cite `kb` resolve to a
  "retired" label until they regenerate).
- `writeGrantFields` lives in `grant_fields.py`, without the gate's re-check.
- An old `#kb/<id>` link opens the account.
- `kb_archive.py` (one-shot, run on prod 22 Dec 2026, then deleted) saved each KB summary as an account note through
  `addNote`, closed the open KB cleanup tasks as Not needed through `flag_tasks.closeTask`, and
  wrote the three tables and the retired columns to `gs://$AVANTI_GCS_BUCKET/archive/donor-kb-2026-12/`
  with a manifest. The tables and columns stay in the database, unread.

`summaries.context_lines(accId)` (the AI summary as labelled context for another model) remains.

**Notes & the pinned steer.** One **Notes** thread per account/contact (`donor_notes` /
`contact_notes`). Any one note can be **pinned** (★) — the team's standing steer: shown
on the account page and fed to the AI summary as the team's steer. At most one pinned per account
(pinning moves it). `addNote` adds to the thread; `pinNote` sets the steer; the top
"Team note" editor (`setSummary`) upserts the pinned note. (The old `summary_override`
column is retired — migrated into a pinned note.)

## Cost-centre funding
Ties the programme budget (from budget.avantifellows.org, in
`cost_centre_budgets`) to the grants that fund each centre. Toggle funders on/off
to see which centres are still **unfunded** (`getCostCentreFunding` →
`renderCostCentres`). Each account profile lists the **cost centres it funds**
(green = confirmed/Approved, teal = pipeline).

**Confirmed vs proposal.** Each grant is bucketed by `server._grant_phase` (the one place the
Giving funnel and this page agree): `committed` (Approved/Signed), `proposal` (open ask —
Sent/Final via `_GRANT_STAGE`), or `''` (cultivation/rejected/etc — excluded from the funding
picture). `getCostCentreFunding` stamps `phase`/`confirmed` on each grant; `_ccRender` splits a
centre into Confirmed / Proposal columns and keys gap + status (`funded`/`partial`/`proposal`/
`unfunded`) off confirmed money only. `getPipeline`'s `STAGE` now aliases `_GRANT_STAGE`. The
**summary tiles count centres by status** (Total budget · Funded · Partially funded · Unfunded,
proposal-only folded into Unfunded). **Filters are a registry (`window._ccF`) driving faceted
cascade + declutter**: each filter's options = `F.opt(rows passing every OTHER active filter)`
(recomputed per `_ccRender` into `_ccMsReg`); a filter renders as a pill only when active or added
via the **Filters** button (`_ccAddFilter` sets `_ccOpen[k]`), the rest sit under it. The pill bar
(`#ccBar`) rebuilds only when the shown-set changes (`_ccShownKey`), so toggling a value doesn't
close an open dropdown. All eight filters (Donor, Grant, Cost centre, Unit, Department, Owner, State,
Status) are uniform multiselects (Status stores the friendly labels). On first load per session a
`_ccDefaulted` guard seeds a **default lens** — Unit=Program, Department=Physical Centres,
Status=Partial+Unfunded (active defaults render as pills automatically); a later change/Clear sticks.
NB the app **remaps every `amber` utility → teal** (`<style>` "no brand amber"), so the Partial
chip/tile use the warning hex `#b45309` inline, not `text-amber-*`.

**Flexible classes.** A grant can be tagged to a funding **class** rather than a physical
centre — `server._FLEX_CLASSES` = `Flexible — CoEs / Nodals / All Centres / STP / Org Wide`
(matched by `_cc_norm`, so legacy labels like `Flexible org wide` collapse onto the canonical
one). Such grants route into a separate `flexible` pool in the payload (by sub-type), are **not**
spread onto physical centres, and are **not** counted as unmatched. They lead the grant's
cost-centre picker (`getGrantFull` `centres`). The `_migrate_flex_cost_centre_tags` one-shot
reclassifies the legacy `COE` → `Flexible — CoEs` and Sample Strategy's `Product - School to Work` →
`Career Services` (value-keyed, idempotent).

## Comms — Field stream
A read-only feed of the field's photos, pulled from Discord. `comms_pull.py`
(nightly, pipeline step 2b) watches **`#field-photos`, `#updates`, `#field-visits-and-events`,
`#chalo-school-chalein`, the `Share` category, and the fundraising channels** (the `…-fr-…` donor channels + `#fundraising*`/`#donor*`; `EXPLICIT_CHANNELS`
+ `FR_KEYWORDS`) and keeps **only posts that carry an image** → `comms_posts`
(author · text · image URLs). **Incremental, per channel, and self-healing**: each
channel and thread resumes from **its own** newest stored post, rewound by
`AVANTI_COMMS_LOOKBACK_DAYS` (10). Both halves are deliberate. A single global cursor
let a busy channel drag a quiet one's resume point past posts it had never read — a
channel that hit `CHANNEL_TIMEOUT`, or a run that died, lost those posts permanently
(that is how `#chalo-school-chalein` ended up with 2-3 September missing while 1 and 4
September were present). The rewind is what makes a failed night get retried instead of
sealed. Re-reading is nearly free: already-stored posts are dropped before any download
or Drive upload. A channel that does not finish is named in a `WARNING:` line at the end
of the run. First run backfills **365 days** (`AVANTI_COMMS_DAYS`; rolling-trimmed to
that window), and `pull(full=True)` rescans it on demand.
At read time `getCommsStream` matches each post to a **programme cost centre** —
every `business_unit = Program` centre: physical centres (JNV/EMRS `… - CoE/Nodal`),
PMUs, scholarships (e.g. *Sample Insurance Scholarships*), Girls in STEM — by distinctive
name-token (structural words like JNV/CoE/Scholarships stripped first), and through
the centre to the **grants that fund it**. `renderCommsStream` shows the feed with
**centre and donor filters** + search (render-capped at 300; filters see the full
year); the centre chip is teal, funder chips indigo. **Chips are clickable** (filter
by that centre/donor), and editors can **tag a post** to a centre — `setCommsTag`
writes `comms_tags` (post_id → centre), which overrides the auto-match on the next
read (the chip shows ✎). The editor has three actions: **Save** (manual centre),
**Auto** (clear → back to the matcher), **Untag** (force no centre via the `(none)`
sentinel, suppressing a wrong auto-match — chip shows "untagged").

This is the first **Stream** — the plan is streams scoped to a grant or a cost
centre. "Comms" is also a team `department` so comms staff can be members/owners.

**Where the photos actually live: GCS (since Nov 2026), not Drive.** A Discord CDN URL is
signed and expires in about a day, so `comms_pull` stores every image at pull time, while the URL
is still fresh: the full-size original at `comms-photos/<photo_id>` (`media_library.store_original`)
and a 400px preview at `comms-thumbs/<photo_id>.jpg` (`comms_thumbs.push`), both in the private
`avantifellows-avanti-crm` bucket. A new photo's id is **`dc-<Discord attachment id>`**; Discord never
changes it, so reading a post twice cannot mint a second id. Until Nov 2026 each image was uploaded
to `Fundraising / 06 · Comms & Brand / Field Photos / _inbox` instead and its **Drive file id** was the
photo id, and a nightly `file_comms` task moved it into `<centre>/<YYYY-MM>`. That stopped: Drive
uploads were the slowest part of the pull, and a post re-read after `file_comms` had moved its file
out of `_inbox` was uploaded again under a new id (the ~2,000 orphaned thumbnails found in Nov 2026).
The old Drive ids stay valid everywhere (`photo_file_ids`, `/comms-img`, `student_story_photos`), the
nightly `media_library` task copies their originals into GCS, and the Drive folders are a frozen
archive. `fileCommsByCentre` and the `file_comms` task were removed.

**The browser never loads a Drive or GCS link, and that is the privacy design.**
`getCommsStream` hands the UI `/comms-img/<photo_id>` paths (`server._post_photos`). `/comms-img` is
**login-gated** — no CRM session, no image. With `?w=400` it serves the 400px preview, cached on
**local disk** over GCS (`comms_thumb_bytes`: local disk → legacy DB blob → GCS → made from the
original and stored; every layer writes through to disk). With no `w` it serves the **full-size
original** (`media_library.original_bytes`: GCS, else Drive for an old photo not yet copied) — that is
what a click on a photo opens, in the Field stream, the donor KB strip and Student stories. Photos
are readable by signed-in CRM users and by nobody else; there is no public or signed URL.

**Why disk sits in front of GCS, and why the route is `to_thread`.** On 2026-09-15 prod
was unreachable for ~3 hours — Cloudflare 524s, `/healthz` timing out on localhost, the
Discord shard 17.9s behind — with load average at 0.21. `comms_img` was `async def` but
called `comms_thumb_bytes()` inline, and that function made a GCS round trip **on every
cache hit**, so one person opening the Comms page (297 image requests in ten minutes)
blocked the single uvicorn loop on a socket and the app answered nothing else. Two fixes,
both in `comms_img`/`comms_thumb_bytes`: the fetch runs through `asyncio.to_thread`, and a
local-disk cache (`_thumb_disk_get`/`_thumb_disk_put`, dir `AVANTI_THUMB_DIR` or
`<db dir>/comms-thumbs`, LRU-pruned at 512MB by `_thumb_prune`) removes the network call
from the warm path — ~1ms instead of ~200ms. The 4,164-thumb corpus (147MB) was copied from
GCS into that directory on 2026-09-15, so a first view is as fast as a repeat one. The response is
`private, max-age=31536000, immutable`: a thumbnail is content-addressed by Drive file id
and never changes, so the browser should never re-ask. The cache is best-effort throughout —
an unwritable directory degrades to the old behaviour rather than failing a request.
`tests/test_comms_thumb_cache.py` and `tests/test_comms_img_offloop.py` pin both.

Two consequences worth knowing. The thumbnails live in GCS rather than in SQLite
because the per-row BLOB bloated the Litestream-replicated DB by ~60MB —
`/admin/migrate-comms-thumbs` moves any legacy blobs out, and `/admin/warm-comms`
pre-warms uncached images so the stream does not hit Drive on first view. And the
`photo_urls` column still holds `drive.google.com/thumbnail?id=…` links, which are
**not** usable as image sources on their own: fetched without a Google session they
302 to a sign-in page. Nothing renders them today — `photo_file_ids` is the column
the app actually uses — but do not reach for `photo_urls` to display a photo
somewhere new.

## Comms — Field photo library (`media_library.py`, November 2026)
One row per Field-stream photo in **`media`** (in `/data/crm.sqlite`, so the Avanti connector's
`crm_query` reads it), so a photo can be found by what is in it. Learn page:
[field-photo-library](help/field-photo-library.md).

**Worked example.** A teacher posts a titration photo in `#jnv-bundi-fr-msdf`. `comms_pull` stores it
as `dc-<attachment id>` (original + preview, above). That night `media_library.sync()` (cron task
`media_library`, nightly chain after `promote_discoveries`) writes the row: `post_id`, `channel`, `ts`,
`author`, `post_text`, and **`centres` / `donor_account_ids` / `field_update` exactly as the Field stream
page shows them** — it calls `server.getCommsStream` and maps the page's donor names back to account
ids, so the library and the page never disagree. Then Gemini (`llm_utils.gemini_read_image`, the photo
shrunk to 1024px) fills `caption` "Four students in lab coats doing a titration", `activity` `lab`,
`setting` `lab`, `people_count` 5, `subject` `Chemistry`, `minors_identifiable` `1`, `donor_report_ok`
`1`, plus `width`/`height` (as displayed, EXIF rotation applied) and `described_at`.

**Three steps, in order, each capped and each one-bad-photo-safe** (a failure is logged with its stack
and retried next night):
1. **Rows** — upsert from `comms_posts`. Post-derived columns are rewritten only when they changed
   (`ON CONFLICT … DO UPDATE … WHERE … IS NOT …`), so a quiet night writes nothing to the replicated DB.
   **Rows are never deleted**: `comms_posts` keeps a rolling 365 days, the library keeps everything;
   once a post leaves the window its centres/donors are frozen at their last value.
2. **Originals** — `original_key` is set for every photo already in `comms-photos/` (one listing),
   then up to `AVANTI_MEDIA_ORIGINAL_BACKFILL` (600) old Drive-id photos are copied Drive → GCS, newest
   first. Staging (read-only GCS) records but never copies.
3. **Descriptions** — up to `AVANTI_MEDIA_DESCRIBE` (500) photos with `field_update='1'`, an original,
   and no `described_at`, newest first. Chit-chat photos are never sent to Gemini. Answers are held to
   the column contract (`media_library._clean`): an unknown `activity`/`setting` becomes `other`, an
   unknown `subject` blank, and a flag is `"1"` only for a literal JSON `true`. The caption is told never
   to name a person.
   **v2 (18 Nov 2026, `DESCRIBE_VERSION`):** the prompt also gets the post's channel, centres and text
   (`media_library._context`, context only) and asks for each adult's apparent age and look and for
   where it was taken when the post says. `describe_version` records which prompt wrote a row; step 3
   takes never-described photos first, then rows below the current version, so a prompt change
   re-describes the backlog over a few nights. Bump the constant when the prompt changes what a
   description holds.

**Photo page — `/photos?ids=a,b,c[&title=]`** (`photo_gallery.py`). In claude.ai a person never sees
the images `get_field_photo` returns (they sit in a collapsed tool step), so the connector links here
instead: a login-gated, `no-store` grid of up to 60 library photos in the order asked, each with
caption, centres, date, a consent warning when `minors_identifiable`, and a click-through to the
original (`/comms-img/<id>?w=0`). Ids not in `media` are dropped, the same rule as `getFieldPhoto`.

**Columns, and why each exists** (query-driven): finding by centre/donor/date (`centres`,
`donor_account_ids`, `ts`), by content (`caption`, `activity`, `setting`, `people_count`, `subject`),
choosing what may go outside (`minors_identifiable`, `donor_report_ok`, `width`/`height`), and
fetching the image (`original_key`; the preview key is always `comms-thumbs/<photo_id>.jpg`).
`centres` and `donor_account_ids` are JSON lists (`json_each` or `LIKE '%"ACC-X"%'`). Flags are TEXT
`"1"`/`""`. Deliberately not stored: grade (rarely visible), file size, mime type.

**Connector.** `crm_query` reads the table like any other. The connector's `get_field_photo` tool
shows one photo: it calls the read RPC **`media_library.getFieldPhoto(photo_id, size)`** over the
connector bridge (`agent_rpc.py`), so only team members with **Can edit from Claude** (or the finance
role) can fetch images; board members on the allowlist get the table, not the photos. The RPC serves
only photo ids in `media` (so it can't be used to read other Drive files), as a JPEG data URI stepped
down to fit the connector's 60k-character tool result (`small` = the 400px preview, `large` ≤ 640px).
The connector deliberately does not read GCS itself: the bucket also holds the OAuth tokens.
Schema doc: `data-assistant/docs/schemas/crm/media.yaml`. These are photos of minors: no public URLs,
and never paste rows or photos into documents for outside use without a person choosing them.

**Gotchas.** A blank `caption` means not described yet (backfill in progress, not a field photo, or
Gemini failed on it — check `described_at`/the cron log). A photo whose post was re-read under a new
Drive id before Nov 2026 can appear once per id; new `dc-` ids cannot duplicate.

## Comms — the photo master folder (`master_photos.py`, November 2026)
The comms team keeps every event's photos in **`Avanti Photos - Master Folder`** on the Comms Media
Dump shared drive (`AVANTI_MASTER_PHOTOS_FOLDER`), laid out `<year>/<NN. Month YYYY>/<date: event at
centre>/`: ~31k photos (330 GB) from 2022. Each folder that directly holds photos, under a year
folder, becomes **one album post** in the Field stream and its photos join the photo library.

**One hook, not a second pipeline.** `server._comms_posts()` returns the Discord posts plus
`master_photos.album_posts()`, in the same shape (`post_id` = `album:<folder id>`, channel
`comms-master-photos`, `ts` = the date in the folder name, text = folder name + path + the Drive
folder link, `photo_file_ids` = Drive file ids). So centre matching from the text, the classifier
(`comms_classify`), retagging (`comms_tags`, keyed on the folder id, so it survives a rename), the
donor KB index, `media_library.sync()` and the Gemini describe step all treat an album as a post.

**Worked example.** Comms adds 40 photos to `2026/10. October 2026/7th October 2026: IIT Madras
Mentorship Programme at COE JNV Puducherry`. Nightly step `master_photos` (after `pipeline`): a
walk of the master folder, one Drive query per folder, 8 at a time; 40 new ids; each is downloaded from Drive,
stored as a **2048px JPEG** at `comms-photos/<id>` (EXIF stripped, rotated as displayed) and its
400px preview at `comms-thumbs/<id>.jpg`; the album row is upserted into `master_albums` (in
`/data/crm.sqlite`). Later that night `comms_classify` and `media_library` give it centre JNV
Puducherry, its donors, 40 `media` rows and 40 captions.

**Rules, and why.**
- **An album lists only photos already in GCS.** A photo with no preview would make `/comms-img`
  fetch the 10 MB original from Drive in the web process — the slow path `comms_thumbs.py` removed.
  This also means `media_library.backfill_originals` never sees a master photo, so never copies one
  full size.
- **GCS holds the 2048px copy, not the original** (the CRM owner, 24 Nov 2026: 15 GB instead of 330 GB).
  `fix_media_sizes()` sets `media.width/height` to the ORIGINAL's size from Drive's metadata (the
  describe step records the copy's), so "big enough to print?" is answered by the real file.
- **Capped and one-bad-photo-safe**: `AVANTI_MASTER_PHOTOS_COPY` (2,000) a night, newest album
  first; a failure is logged with its stack and retried next night. Staging (read-only GCS) copies
  nothing and lists what prod already copied.
- **`master_albums` is a SQLite table, not a pipeline parquet.** Parquet in `data/tables/` is pushed
  to GCS by the next pipeline and pulled back by `refresh`, which would lay last night's list over
  tonight's. Rows are upserted (rewritten only when changed) and never deleted.
- **Listing: one query per folder, in parallel.** Listing the whole shared drive reads its 88k items
  (the raw `Comms Dump` too) and took 6 minutes; OR-ing many folders into one query drew repeated
  Drive 500s on folders of hundreds of photos. Both were tried on the real drive on 24 Nov 2026.
- **Dates come from folder names** ("7th October 2026", else "10. October 2026"), else the earliest
  camera date inside that year folder, else 1 Jan of the year folder. Never Drive's `createdTime`:
  the whole folder was re-uploaded in Feb 2026, which dated 37 old albums to that month.
- **Not read**: the non-year top-level folders (donor logos, video projects), videos, ~7,500 camera
  RAW files (ARW/NEF/CR2, mostly the RAW half of RAW+JPEG pairs) and ~1,050 iPhone HEIF photos
  (Pillow needs `pillow-heif`), counted by type in the run's `not_read`.
- The describe cap went to 2,000 a night, 4 Gemini calls at a time (`AVANTI_MEDIA_DESCRIBE`,
  `AVANTI_MEDIA_DESCRIBE_WORKERS`), so the backlog takes about two weeks.

The Field stream card shows an album's first 12 photos and a **+N more** tile; the donor KB strip
shows 10 per post. Tests: `tests/test_master_photos.py`.

## Comms — Student stories (`student_stories.py`, September 2026)
One row per story about ONE named student, in `student_stories` (a post about three students is
three rows; `story_id` = `discord:<post_id>:<n>` or `drive:<doc_id>:<centre-student slug>`). Serves
three questions: *which stories do we have for donor X*, *for centre / student Y*, and *which stories
are not yet tied to a student record*. Page: `#stories` (`apps_script/modules/stories.js`).

**Sources.** `sync()` runs nightly in the web loop, right after `classifyCommsPosts` (so the post's
donor tag exists), and from the page's **Sync now** (admins):
- Discord — every `comms_posts` row in `#student-stories`, plus field-channel posts of ≥400 chars.
  Gemini lists the students each post is *about*; `student_story_scan` records every post read so
  each is read once. Donor = the post's manual `comms_tags` account, else `comms_classify.donor_account_id`.
  `comms_posts` keeps image posts, plus **text-only posts from `#student-stories` only**
  (`comms_pull.TEXT_CHANNELS`, ≥ `TEXT_MIN_LEN` = 40 chars, Dec 2026). `server._comms_posts()` — the
  Field stream, classifier and media library — drops photo-less rows; `student_stories._story_posts()`
  adds them back for the story sync and list. `comms_posts` trims to a rolling window, so a story
  row outlives its post's photos.
- Drive — each doc in `STORY_DOCS`, split by heading (`# COE Bundi` → centre `JNV Sampleville`,
  `#### Kalpana` → a story, ending at the next heading or `***`). The doc must be shared with
  `avanti-crm-runner@…`; an unreadable doc comes back in `sync().drive.errors`, never silently skipped.
  A doc that keeps each centre in a Google Docs **tab** loses the centre in Drive's markdown
  export (since late Oct 2026 it drops tab titles), so `doc_tabs()` reads the tab titles and
  their heading-4 lines from the Docs API and `parse_story_doc(md, tabs)` gives each story its
  tab's centre. If the tabs can't be read the doc is skipped and reported: parsing without
  them would mint a centre-less twin of every story, because `story_id` includes the centre
  (what happened on 26 Oct 2026). `fold_drive_twins()` (run by every sync, and
  `python student_stories.py fold-drive-twins [--apply]`) folds such a twin into its centred
  row — manual match, edit and photo hides carried over — and deletes it.

**Matching to the student database.** The CRM cannot query BigQuery, so it matches against a
roster snapshot at `gs://avantifellows-avanti-crm/student_stories/roster.parquet` — grade 11–13
students at JNV / EMRS / Meritorious / SoE schools or an Avanti centre, all years, from
`dim_student` ∪ `dim_student_historical` (~178k rows: `student_id` = `pk_student_id`, name, school,
centre, last_year). Refreshed weekly on the VM (`vm/cron/tasks/student_roster.sh`, Sun 04:00 UTC,
job_runs `student_roster`) by `python student_stories.py push-roster`, which reads BigQuery over its
REST API as `avanti-crm-runner@` (Data Viewer + Job User; no `bq` CLI or client library) and refuses
a read whose row count doesn't match BigQuery's total or is under 10k. Runs on a laptop too (ADC).
A story is **matched** when exactly one roster row shares a distinctive centre word and contains
every word of the story's name (5+ letter words also match by prefix or near-spelling);
**review** when several do, or the full name is found only elsewhere; **unmatched** when none;
**manual** once a person sets it (`setStoryStudent`) — `rematch()` never touches a manual row.
Candidates are kept as JSON in `match_candidates` for one-click picks.

**Tagging + editing (by hand).** `tagPostStudent` makes a `tag:<post_id>:<student_id>` row
from a Field stream post (manual match, `edited='1'`); `editStory` corrects name / centre /
outcome, sets `edited='1'` so `_upsert` (the nightly re-parse) never overwrites the row, and
re-matches unless the student was chosen by hand; `removeStory` deletes a wrong Discord/tag
story (Discord posts are read once, so it stays gone; Drive rows are refused — they'd return
from the doc). `searchStudents` / `listPostStudents` feed the pickers and the Field stream chips
(`window._postExtras`, called from the post card).

**Photos from testimonial docs.** `sync_drive` follows each Drive story's linked testimonial doc
(`story_photos`). Photos live in their own table, **`student_story_photos`** — one row per
photo per story (`story_id`, `photo_id`, `source` = `post` | `doc_link` | `doc_pasted`), so
"which students have no photo" is a `LEFT JOIN` (on `IFNULL(hidden,'')=''`). `removeStoryPhoto`
sets `hidden='1'` rather than deleting, because the syncs only `INSERT OR IGNORE` — a deleted row
would come straight back; a hidden one blocks it. Discord and tagged stories get their post's
photos copied in by `sync_post_photos` (every sync; idempotent, so it backfills). A Google Doc is read
from its HTML export (zip), a `.docx` from its XML. Kept: linked Drive files whose mime type is
`image/*` and whose label doesn't say "consent"; linked **folders** (up to `_FOLDER_MAX` = 6
images directly inside, unless the label or folder name says consent — the template links the
shared "18. Consent Forms" folder); images pasted into the doc unless the ~100
characters before them mention consent (the template's "7. Consent Form:" line). A pasted image
isn't a Drive file, so it is resized and cached under `sdocimg-<doc id>-<n>` via
`server.store_comms_thumb` (GCS → else DB blob, + disk) and served by `/comms-img` like any
field photo. A Drive story with no photo rows yet is retried nightly; one that has them isn't re-read.
A photo not shared with `avanti-crm-runner@` is logged in `sync().drive.photo_problems` — only on a
read, so a story with other photos stops reporting it. `rereadStoryPhotos(story_id)` (editors,
Drive stories only, website-only) deletes the story's rows — hidden ones too — and reads its doc
again at once, returning the photos and any `problems`: for a re-filed folder or a newly shared photo.

**Roster in memory.** The roster is held as one Arrow table (~18 MB, `roster_table()`, cached
an hour), never as Python dicts — the full dict index peaks at ~250 MB. `match_story` filters it
to the rows that could fit (centre words + each name word's first letter; for the name-only
fallback, whole short words / first two letters of long ones), then runs `match_one` on those.

Frontend modules: `server._index_html` inlines every `apps_script/modules/*.js` before
`</body>`; a module adds itself to `NAV` and to `window._PAGES`, which `route()` falls through
to. New pages go there, not in Preview.html (which may only shrink).

## Mailing lists (CRM ↔ Mailchimp, July 2026)
The CRM is the source of truth for contacts; a **list** is a Mailchimp tag or audience a
contact belongs to. The full design is in the internal mailing-lists plan.

- **Schema:** `mailing_lists` (catalog + Mailchimp mapping: `family` FR/Comms/Event,
  `mc_audience_id`, `mc_tag`, `membership_kind` tag|audience) and `contact_lists` (the
  many-to-many membership; `source` = `mailchimp` | `manual` | `auto`; a `source='removed'`
  row is a **tombstone** — an explicit "not a member" a re-import won't undo). Contacts gain
  `mail_status` (subscribed/unsubscribed/cleaned) and `mc_member_id`. Both new tables are
  web-owned (in `_SKIP_SQL`) and snapshotted to parquet+GCS via `export_mailing_to_parquet`
  (writes the parquet file directly — the sqlite backend + `dest==canonical` would trip the
  H1 anti-clobber guard, which is why team/donor_files snapshots silently no-op on prod).
- **Client + import:** `mailchimp_api.py` — Marketing API client (`list_audiences`,
  `iter_members`, `set_member_tags`) + `run()` which pulls the kept audiences (Master + 3
  event audiences; the 3,369-member Alumni audience is deliberately excluded), matches each
  member to an existing contact by email or creates one, and backfills memberships. Suppressed
  (unsub/cleaned) contacts get **no** list membership. Idempotent. Key in Secret Manager
  `avanti-mailchimp-api-key` / local `~/.config/avanti-crm/mailchimp.env`.
- **RPCs:** `getMailingLists` (catalog + counts), `getMailingListMembers`, `getContactLists`,
  `setContactList`, `bulkSetContactList`. `listContacts` now returns each contact's `lists`.
- **UI:** `#mailing` catalog (grouped by family) → `#mailing/<list>` members (bulk-remove);
  list chips + picker on the contact detail; an *In list* filter + Add/Remove-to-list bulk
  actions on Contacts. Learn page `view-mailing`.
- **CRM-only lists:** `mailing_list_admin.createMailingList` adds a catalog row with
  `family='Outreach'`, `membership_kind='crm'` and no Mailchimp tag, so `_sync_list_tags` never
  pushes it. Used to record who was messaged in a round (e.g. Diwali 2026).
- **Kind + sync:** every contact has a derived `kind` (webdb.contact_kinds: staff/donor/event/
  correspondent/imported — `imported` = raw load, no signal; everything else is "real"). The
  **nightly two-way sync** (`mailchimp_api.nightly` → `run()` pull + `sync()` push; cron task
  `mailchimp_sync.sh` in the nightly chain; on-demand RPCs `importMailchimp`/`syncMailchimp` +
  the Pull/Push buttons) keeps CRM = master: real contacts → Master audience (subscribed) +
  `All Contacts` tag, manual list membership → Mailchimp tags, and unsub/clean pulled back into
  `mail_status`. `push_all_contacts` did the one-time backfill (2.7k members, tagged
  `CRM Import Jul 2026`). Event/audience-kind lists stay read-only for writes.
- **Suggested additions:** `getListSuggestions(list_name)` proposes non-member contacts a CRM
  signal says belong — Donors USA/India (a gift to that entity) + Avanti Fellows Staff (roster) —
  excluding members, tombstones (a Dismiss sticks), imported/suppressed, and junk/bounce addresses
  (`email_common.mailable_email`). Surfaced as a review panel on the list detail (Add/Dismiss/Add-all,
  reusing setContactList). Other lists have no rule → manual.
- **What we refuse to mail:** one definition, `email_common.mailable_email` (+ `JUNK_EMAIL_RE`),
  shared by the list suggestions **and** the push. It drops bounce relays, no-reply mailboxes and
  SaaS transactional senders scraped from email threads (`invitations@example.com`,
  `confirm@example.com`, `*@docos.bounces.google.com`, a `@googlegroups.` list). Matched on the
  system *mailbox*, not the domain, so a real person at a vendor still mails. Without it the push
  reported the same handful of Mailchimp 400s every night (~73 such contacts).
- **Removing someone is TWO writes, and the CRM half alone does nothing.** Deleting or archiving a
  contact in the CRM does not stop Mailchimp mailing them — the push is upsert-only, and until
  2026-08 there was no removal path at all. `mailchimp_api.archive_member(email)` is it: it
  **archives** (suppresses, keeps history) rather than permanently deletes, so a later sync cannot
  silently re-subscribe them. Any cleanup that removes a mailable person must call it, or that person
  keeps receiving donor mail; `contacts.mc_member_id` / `mail_status` show who is live. Mailchimp
  answers a DELETE for an **already** archived/bounced/pending member with **405**, not 404
  (`"cannot be removed. Can not archive a contact that is bounced, pending or archived"`) —
  `archive_member` treats both as "already suppressed" and returns False; any other 405 still raises.
- **Deleting a list means deleting its Mailchimp segment FIRST.** `contact_lists` is populated FROM
  Mailchimp tags, so removing only the CRM rows leaves the tag alive and the next
  `mailchimp_api.run()` recreates the list. Delete the segment
  (`DELETE /lists/{id}/segments/{seg_id}`), confirm it, and only then the CRM rows. Worked example:
  `CRM Import Aug 6 2026` was a second segment for the same import as `CRM Import 6 Aug 2026`, and a
  strict subset of it (2,479 of the 2,640, none unique) — see `cleanup_contacts_aug11.py` §B, which
  aborts if that subset property no longer holds rather than stranding anyone's only import tag.
- **A contact merge must carry list membership.** `webdb.merge_contact` moved donations, event
  attendance and notes and then deleted the duplicate, leaving its `contact_lists` rows pointing at a
  dead `contact_id` — 260 merges had produced 29 orphans, which is why some list counts read higher
  than the number of contacts on them. Fixed, and deliberately not as a blind `UPDATE`:
  `(contact_id, list_name)` is effectively unique, so repointing a duplicate onto a list the keeper
  is already on would double the membership instead of moving it. It moves only the lists the keeper
  is NOT on, then deletes the rest.
- **…and its phones, aliases and Google links** (`contact_merge.move_rows`, same
  transaction). Until Oct 2026 a merge orphaned the dup's `contact_phones` row and left its
  `donation_aliases` pointing at a deleted contact. Now: the dup's numbers are
  unioned into the keeper's row (deduped on the last ten digits, keeper's spellings first, the
  change log says "(merged)" and never the number); aliases are repointed; a
  `google_contact_links` row moves to the keeper only in a book where the keeper has no link (hash
  cleared, so the next push rewrites that person as the keeper). Where the keeper is already linked
  (Dec 2026) the dup's row is deleted and its Google person queued in `google_contact_deletes`; the
  next live push deletes that card if the push created it (clientData `crm_created=1`, still keyed to
  the dup — backed up to `google_contact_backup` first) and only takes a card the user made out of the
  "Avanti CRM" group. Before this, the CRM-made card stayed in the book as a visible duplicate. The
  module docstring lists every `contact_id` table and why each is moved or left.
- **Engagement counts email:** `recomputeEngagement` folds per-contact email exchanges (from
  `activity`, count + replies) into the Relationship score (`_eng_exchanges`), so email-corresponding
  contacts aren't stuck at Cold.
- **Later:** P4 auto-population (staff/board/events/donors → `source='auto'`); more suggestion
  rules (board/prospects/events) once a reliable signal exists.

## Tasks
**`getTodos` is the ONE place every pending task is visible** — the Tasks page
(`renderNeedsPage`), each account's Tasks card, and the ⚠ needs badge all read it and
nothing else. That is a load-bearing property, not a coincidence: the badge used to count
a table `getTodos` had stopped reading, so it showed work no view could open (see the ⚠
badge section above).

One unified list per owner blending: the AI's per-donor to-dos
(L4 reconcile), report deadlines (2 weeks ahead), tracked follow-ups, grant **submission deadlines**, update **meetings**, and **tagging**
triage (an email or `-fr` channel the job couldn't place). Each item's **category** comes
from its store (`_taskCat`):
**Account · Reporting · Followup · Tagging ·
Manual** — surfaced as tabs. One view: **Tasks · needs attention** (`renderNeedsPage`,
all owners, filter by person). The old separate **My tasks** page was merged into it
in U5c (the `?tasks` URL now redirects here); its server feed `getMyTasks` survives as
a plain helper for `priorities.py`'s morning-Discord per-person digest, no longer an RPC.
The Accounts list shows each account's top open task in a **Next action** column.

**My focus vs Suggestions (Nov 2026, `task_focus.py`).** The page used to open on every lane
at once, so ~260 AI to-dos read out of Discord and email buried the dozen report deadlines
people wanted; a fundraiser said she had stopped opening it. `getTodos` now stamps each row with
a `lane`: **focus** (reporting, manual `tasks`, meetings, grant submission deadlines) or
**suggestion** (`account_tasks`, followups, concerns, tagging; an unknown store defaults here).
The page opens on the **My focus** tab, grouped into two fixed sections (Reporting due → My
action items; the list engine's `groupBy` can return an `order`). **Suggestions
(email/Discord)**, **All** and the per-category tabs are unchanged. `store` is still what
closes a row; `lane` is display only. Reporting on the global list now returns **every** open
row: near-term within `REPORTING_LEAD_DAYS` (14), the rest (and undated ones)
`near_term=False` under **Later dates too**, instead of being dropped past 14 days. An
account's own Tasks card and `getMyTasks` keep the 14-day window (`_reporting_items(lead)`).

**Overdue, the Monday email and Grid mode (Dec 2026).** People kept their real task list in Google
Sheets because a late item there was visible and an update was one keystroke. Three pieces:
- **One definition of overdue: `task_overdue.py`.** A row is overdue when its store is `tasks` or
  `reporting`, its status (any case) is not done / dismissed / cancelled, and its deadline is before
  today in IST. `task_focus.stamp_lanes` calls `task_overdue.stamp`, so every `getTodos` row carries
  `overdue` and `days_late` (days_late on every late row, AI suggestions included; only `overdue`
  puts it on the tab). AI suggestions and
  meetings are deliberately excluded. `server._reporting_due_soon` is `task_overdue.due_within(…, 14)`.
- **The Overdue tab** leads `renderNeedsPage`'s strip (`alert:true` tab: rose count when non-zero),
  is the default tab when any overdue row is the viewer's, and on Everyone's tasks groups by first
  owner (`_ndOverdueGroup`, oldest first). Route `#needs/overdue` = Overdue tab in Grid mode.
- **Monday email: `overdue_digest.py`.** Nightly-chain step `overdue_digest`, run only when the chain
  starts on Sunday UTC (21:30 UTC = Monday 03:00 IST). One email per team member with overdue rows,
  from `receipts.SENDER_EMAIL` via `email_common.send_gmail` (a no-op under pytest and staging).
  Owner tokens resolve by team_id, initials or name; a row whose owner is not a live member
  (`active == "1"`) goes to the `AVANTI_ADMIN_EMAIL` member under "No live owner". Dedupe key
  `overdue_digest_sent:<YYYY>-W<WW>` in app_config (recorded only after a real send); kill switch
  `overdue_digest_disabled = 1`. A failed send raises, so job_runs shows it. Dry run:
  `python -m overdue_digest --dry-run`.
- **Grid mode** (`apps_script/modules/task_grid.js`): List | Grid, per browser (`crm.tasks.grid`).
  Shows `tasks` + `reporting` rows only, as inline cells over two new `_INLINE_EDIT` kinds from
  `task_grid.INLINE_KINDS`: `task` (title, assignee, deadline, status, notes) and `reporting`
  (deadline, notes; status stays on the proof path). Keys and paste are the list engine's
  `cfg.grid` (see DESIGN.md); paste saves through `task_grid.setInlineCells`, which loops
  `setInlineField` per cell (same whitelist, enum check, change log) and reports failures per cell.
  `reporting_timelines.notes` is new (it is `evidence` on the getTodos row). Startup migration
  `task_grid.migrate_status_case` rewrites lowercase `open`/`doing`/`done` task statuses to the
  ENUMS spelling (139 `open` rows on 5 Dec 2026).

**Whose tasks (Sep 2026).** The page defaults to the signed-in user's and carries a visible
**My tasks / Everyone's tasks** switch in the toolbar — a `seg` toggle filter (see
[DESIGN.md](DESIGN.md)), not the popover checkbox it was, which was a switch with no button.
"Mine" is `_ownerIsMe`, and it matches **either** shape `getTodos` emits for an owner: the
ownership token (`accounts.fr_poc` has stamped `team_id` since Aug 2026) or the display
initials (`_mailbox_initials_map` returns `team.initials`). Matching only the token silently
dropped every inbox-owned task — the ones the Learn page promises show up in *your* list.

**✓ Done removes a row in place, everywhere it is counted.** `_taskDone` marks the task done in
the caches a redraw reads — the engine's stored list via `_lvDrop` (flagged `_lvGone`, never
spliced: `_uid` row handlers are indexes into it) and the account page's cached `getDonorFull`
payload — then redraws that page's Tasks card from it (`_taskIsOpen`, client-side, scroll
preserved), so the card's "· N open", the Tasks tab count, the Next-action tile and a list
view's header + tab counts all follow. Before that it removed the DOM row only: the counts sat
stale over an emptied card, and the task came back on the next tab switch or keystroke.

**Horizon: `near_term`, and why nothing is dropped any more.** Two lanes have a date
horizon — grant submission deadlines
(`_GRANT_DEADLINE_LEAD_DAYS`, 45), and meetings (`_MEETING_LEAD_DAYS`). They used to be
DROPPED from the global list and shown only when `getTodos` was called for one account, so
an account page could show a task the Tasks page never did and there was no single place to
see everything pending. They are now always returned, marked `near_term=False`
(`_todo_item`), and filtered in the UI: the Tasks page's **Later dates too** toggle
(default off — leading with them buries what is actually due), and `getNeedsCounts` counts
near-term only, so the ⚠ badge answers "something to do *here, now*" rather than lighting
for months over an ask three quarters out. Everything the badge counts is still openable
on both pages — that is the invariant `tests/test_needs_counts.py` holds.

**Bulk + suggestions.** The Tasks view supports **multi-select bulk actions** via the
shared list-engine module (`cfg.selection.actions` → `bulkTaskAction`): **✓ Mark done ·
Transfer · Set due · Delete** (real tasks) and **🚫 Ignore as non-donor · 🔗 Link to
suggested** (tagging tasks), each gated to the rows it fits. Unmatched-email tagging tasks
carry a **suggested account** (from the sender's email domain via
`_suggest_account_for_email`: the account's own domain, a domain↔name match, or ≥2
agreeing tagged contacts) so an obvious one is one click; the task text renders inline
markdown.

**L4 task robustness (June 2026).** `account_tasks` (the reconcile lane) now: survive a
human close across re-reconcile even when the LLM rephrases (`reconcile._canon` +
`_match_prior_done`, deadline-insensitive match; `dedup_tasks` collapses slug-collision
ids); are **transferable** (`owner_override` preserved by reconcile; `setAccountTaskOwner`,
bulk Transfer over `account_tasks`); are owned by the account's **current FR POC**, falling back to **the inbox the email arrived
in** only when the account has none (`account_events.mailbox` = `viewing_user` →
`_effective_owner` = override > current FR POC > mailbox→initials > baked owner; FR POC moved
ahead of the inbox on 9 Dec 2026 — inbox-first had 106 open tasks routed past their FR POC); **expandable** to the source message (`getTaskContext` word-matches the task's
evidence to `account_events`); and close **in-place** without a full re-render
(`_taskDone`).

**High-bar task generation (July 2026, #12).** The reconcile prompt now applies a HIGH BAR —
a task must be a specific, external, donor-facing next action; internal/data-entry ("create
notes", "update the CRM", "log the meeting", "review the thread") and vague upkeep ("stay in
touch") are UPDATES, not tasks. Belt-and-suspenders in code: `_is_trivial` (`_TRIVIAL_RE`) drops
any trivial OPEN task the LLM emits anyway, and auto-retires a lingering trivial open one on the
next re-reconcile. A reworded still-open task reuses its prior row (`_match_prior_done` now also
run over the OPEN rows), not just done tombstones — so a repeat isn't a new dupe. And open
auto-tasks have a **soft per-donor cap** (`TASK_OPEN_CAP`=5): over the cap it sheds ONLY the
low-value excess — a task that is **both undated AND older than `CAP_SHED_DAYS`** (60) — so a
busy donor with real dated deliverables (e.g. Acme Trust' 8) keeps them all; only vague, aged
piles get trimmed. Effect lands as the nightly re-reconciles each account; the one-time backlog
sweep (#13) dismisses only genuine junk (trivial/duplicate/stale), never real dated work.

**Notes and WhatsApp reach the task step (Dec 2026).** `account_events` was built from Discord
and email only; the `web` slice its docstring promised was never written, so an action item that
lived only in a note (a call write-up) showed as open in the AI summary and never became a task.
It now has four rebuilt slices: `discord`, `email`, `web` (`donor_notes` + `contact_notes` mapped
to the contact's account by `contacts.account`, person-written only, 180 days, 2,000 chars) and
`whatsapp` (`whatsapp_events.py`: messages a Mac pushes to `whatsapp_exports/` beside the DB,
re-resolved to tonight's account; `targets.json` is written on the same run). The Mac half is
`scripts/whatsapp_export.py` (ChatStorage read-only; name-matched 1:1 chats and ≤10-member groups)
wrapped by `scripts/whatsapp_push.sh`. Org config `whatsapp_exclude` (contact ids) is applied on
both sides. Reconcile also gets the account's open hand-made `tasks` (`reconcile.team_open_tasks`)
in its prompt and drops a near-copy of one in code, so notes don't duplicate tasks people already
made. All of these read the **live** database read-only through `live_db.py`
(`AVANTI_CANONICAL_PATH`, else `/data/crm.sqlite`, else `webdb.DB_PATH`): inside the nightly
pipeline `webdb` points at the emptied `/tmp/pipeline_mirror.sqlite`, where notes, tasks, contacts
and live org config do not exist. The first version read the mirror and would have been empty on
prod; caught before deploy.

## Cancelled status, and reporting rows in one call (`task_states.py`, `reporting_rows.py`, Dec 2026)
The 5 Dec 2026 sheets-to-CRM write through the agent bridge exposed three gaps. **Cancelled** is a
closed status that is not done, on all three stores: `tasks` (`ENUMS["task_status"]` Open / Doing /
Done / Cancelled, settable through `agentPatch` Tasks.status and the task form), `account_tasks`
(`setAccountTaskStatus(id, "cancelled")`; `reconcile._process_tasks` treats any closed prior row as
authoritative, so the nightly run never reopens it) and `reporting_timelines`
(`setReportingStatus(id, "cancelled", "", "", reason)`; `compliance.status_fields` requires the
reason and keeps it in `proof_note`, which reopening clears). `bulkTaskAction("cancel")` closes
manual and L4 tasks. There is still no delete from the bridge. **`task_states.py`** owns the rule:
`is_open` / `is_closed` / `is_done`. Every open list, overdue count and nudge (`getTodos`,
`getMyTasks`, `_open_tasks_by_account`, `_reporting_items`, `compliance._reporting_index`, the
Compliance Tracker's totals, Google Tasks sync, `vm/db_check.py`) reads `is_open`; a done count
reads `is_done`, so a cancelled row is in neither. A check written `status != "done"` is the bug
this fixes; don't add another.

**`reporting_rows.py`** now holds `addReporting` / `addReportingSeries` (moved out of server.py).
Both take optional trailing `needs_program` / `needs_finance`: left out, `reporting_inputs.defaults`
applies (UC → Finance); sent, they win. The flags go in the same INSERT and a series' rows go in in
one transaction (`executemany`), so a failure leaves nothing half-set and nothing to duplicate on
retry. `setReportingInputs` stays for later edits.

**`grants.reporting_frequency`** is a free-text label, editable through `agentPatch` (Grants FIELDS)
and `setInlineField('grant', …)` (the Reporting card's cadence **edit**,
`apps_script/modules/reporting_status.js`, which also holds the cancel dialog). It is not linked to
the dated rows: a series stores no frequency (`compliance.frequency` infers it from the spacing), so
changing the label moves nothing. Tests: `tests/test_cancel_and_reporting_api.py`.

## Google Tasks sync (`google_tasks_sync.py`, Nov 2026)
Opted-in members' open CRM tasks go into their own Google Tasks, in a list called **"Avanti CRM"**,
so they show on the phone and in the Gmail/Calendar side panel. CRM → Google carries everything;
the one thing that comes back is a **tick**: a task completed in Google is set to Done in the CRM.
Learn page: [tasks-in-google](help/tasks-in-google.md).

**Worked example.** Task T-91 "Send Q2 report", account Acme Trust, deadline 2026-11-20,
assignee TM-609183ea. The sync inserts a Google task titled "Send Q2 report · Acme Trust", due
20 Nov, with notes carrying account/grant/contact, the CRM notes, a `#donor/<account_id>` link and
the task id, and upserts `google_task_links(owner, task_id) = (gtask_id, list id, pushed_hash,
state=open)`. Next run: same hash → no API write. Deadline edited → `patch`. Ticked on the phone →
`tasks.status = Done`, `changelog` row "Done (ticked in Google Tasks)" with `source = google-tasks`,
link `state=completed`. Marked Done in the CRM → the Google task is completed; reopened → unticked.
Deleted in the CRM or reassigned → the Google task is deleted, link `state=removed`. Deleted by hand
in Google while still open in the CRM → recreated (the CRM is the list of record).

**Scope.** Only the `tasks` table (manual tasks, incl. ones added by the connector or a WhatsApp
sweep), assignee matched on the member's `team_id`, initials or name; any status but `done`
(case-insensitive) is open. `account_tasks` (the AI per-donor lane) is not synced.

**Who.** Opt-in: `google_tasks_sync.USERS` (the CRM owner), overridable by env `AVANTI_GTASKS_USERS`
(comma-separated emails). Opt-in because one member holds ~2,000 undated open tasks. A member also
needs a token with `https://www.googleapis.com/auth/tasks`, now part of the one Connect bundle
(`server.GMAIL_SCOPES`), so each user **re-consents once** at `/auth`; until then they are skipped
and the Tasks page shows **Connect Google Tasks**.

**When.** `vm/cron/tasks/google_tasks_sync.sh` at :05/:20/:35/:50, plus the Tasks page's
**↻ Google Tasks** button (`syncMyGoogleTasks`, caller only; `googleTasksStatus` paints it). A
per-owner `flock` on `/tmp/avanti-gtasks-<slug>.lock` stops the button and the cron inserting the
same tasks twice. At most `MAX_WRITES` (300) Google writes per owner per run; the rest go next run.

**Where it writes.** Google, and the tick-back into `tasks`, only when `AVANTI_ENV=production` and
not under pytest. Staging and local runs compute the same counts and write nothing: staging's link
table is a copy, so a live staging run would create every task a second time in the user's real list.

**Tables** (module-owned DDL, created on first use like `google_contacts`):
`google_tasks_state(owner, tasklist_id, last_run_at, last_ok_at, status, error, counts)` and
`google_task_links(owner, task_id, gtask_id, tasklist_id, pushed_hash, state, synced_at)`;
links are upserted, never deleted. Kill switch: `app_config google_tasks_disabled = 1`. The module
does not import `server` (the 15-minute cron would re-run every startup migration); the token-slug
and member-email rules it copies are pinned to server's by `tests/test_google_tasks_sync.py`.

## Reconciliation (Bank Recon)
Matches platform transactions (Stripe / Chase / Benevity / Razorpay…) to Chase
**bank deposits**, so every dollar received is traced to a donor. Three views —
**Bank deposits** (default, `getReconciliation`), **Transactions** (`getBankRecon`) and
The header boxes (`_reconCards`) add three records boxes, each with a count and total: **Bank credits**
(AF USA only; `getReconciliation` rows, the same set as its All pill), **All transactions**
(`getBankRecon`) and **Receipts sent** (`listReceiptQueue`'s `sent` items). The old Records text line is gone.

**Receipts** (AF USA, `receipt_queue.listReceiptQueue`) — rendered by
`apps_script/modules/bank_recon.js` (`renderBankRecon`, `_depDraw`, `_reconDraw`, `_rqDraw`).

**Void receipts (Dec 2026, `receipt_void.py`).** A row tagged Reimbursement (a Stripe/Razorpay
refund, or a Bank Recon retag) that holds `receipt_no` / `ack_receipt_no` gets
`donations.receipt_void = "<date> — <why>"` (number kept), its CRM-made PDF (appProperties
`af_receipt=1`) renamed `VOID …` on prod, and an account log line (`action='receipt void'`) saying
whether it had been emailed. No donor email. Claimed with a conditional UPDATE so the webhook
(`giving.handle_event` / `giving_india.handle_event` → `later`, prod only) and the money chain step
`void_receipts` (run with `AVANTI_ENV=production`) never double-handle a row; a Drive error releases
the claim. The queue lists them in a `void` state. **The reverse (16 Dec 2026):** `reinstate` clears
the stamp, takes `VOID ` off the PDF and logs `receipt reinstated` for a voided row whose tag is a
gift again (`due_back`: any tag outside `NON_DONATION_TAGS`).

**Failed refunds (16 Dec 2026).** Stripe returns a failed refund's charge to `amount_refunded: 0`
(checked in the sandbox with `pm_card_refundFail`) and sends `refund.failed`, up to 30 days later.
`refunds.py`, shared by the Stripe and Razorpay importers, logs the tag a refund replaces (changelog
action `stripe refund` / `razorpay refund`) and puts it back when the payment is no longer refunded; a
Reimbursement with no such log row is a person's and stays. It notes `refund failed` on the account.
`stripe_api_import.run()` also re-reads the charge behind every
refund of the last 60 days (`fetch_refunded_charges`), since its own window is 14 days from the
charge. A failed *partial* refund only corrects `net_amount`; nothing is noted.
Razorpay's docs do not say whether a full refund changes a payment's `status` to `refunded`, or
whether a failed one comes off `amount_refunded`, so `razorpay_api_import` accepts both statuses
(`PAID`) and recounts the refunded amount from the payment's own refunds, leaving out failed ones
(`with_refunds`). Its pull re-reads the payments behind the last 60 days of refunds too. If that
lookup fails, the gifts still come in and the step's result carries `refunds_error`.

**Redesign (Nov 2026).** One compact header (`_reconHeader`); a needs-you strip on Bank deposits
(credits to tag, pending, receipts to send) whose default filter is `needs` (untagged / needs
platform entry / pending / partial); five-column tables that fit the screen; 50 rows per page
(`CUR_RECON_LIMIT`, `_reconMore`); the platform chips became a dropdown. Receipt controls left
both tables: they live only in the **Receipts** view, by state (`ready` / `not_generated` /
`waiting` / `sent`), with bulk **Send selected** (sequential `sendReceipt`) and **✓ Check email**
(`startReceiptEmailCheck` / `getReceiptEmailCheck`, a background job): each filed receipt's
Drive file name is searched (`filename:"<exact name>"` from an Avanti address) in every connected
mailbox; found-but-unmarked → `receipt_sent_at` set + logged, marked-but-not-found → reported.
Gmail matches only the exact name (a `date_donor` fragment doesn't; a donor slug alone over-matches).
The three RPCs are in `agent_rpc.FINANCE`. The result is stored in `donations.receipt_verified`
(`found <date> in <mailbox>` / `missing (checked <date>)`; blank = unchecked); a found receipt is
not searched again, and `missing` is only written on a pass with no mailbox errors. The nightly
chain runs the same `check_sent("system", AUTOGEN_SINCE)` as `receipts_verify`, before `backup`.
The searches are batched (Nov 2026): one Gmail query per 15 file names (`_NAME_CHUNK`) or 10 donor
addresses (`_ADDR_CHUNK`) per mailbox, each hit credited back by its attachment names / To-Cc line,
with the old one-query-per-name search as the fallback when a hit matches nothing in its chunk
(35 min → a few, 22 Nov 2026)
but unable to cost it (flag, back up, then fail naming the step).

**Not a gift (Dec 2026).** One modal, `_notGiftModal`, opened from a Receipts-queue row (`_rqNotGift`) or a
Transactions row tagged as a gift (`_txnNotGift`, patches the cached row and redraws), editors only. It calls
`setTxnStatus(donationId, "Reimbursement"|"Not a donation", reason)`: the account is cleared, the
reason lands in `tag_reason`, and the row drops out of the queue (`variant_for` returns None for
`NON_DONATION_TAGS`; the queue needs an `account_id`). Two fixes make it stick: the six reconcile
passes (`stripe_fc_import._reconcile`, `chase_csv_import`, `importChasePDF`, `stripe_api_import`,
`razorpay_api_import`, `donations_ingest` orphan-deposit surfacing) read `constants.NOISE_TAG_SET`
instead of their own copies, which lacked "Not a donation" and re-credited the donor by name; and
`restore_manual_tags` re-applies a manual noise tag (which has no account, so the old
`account_id`-only branch skipped it) after `match_donation` on a CSV re-import.

**Who a receipt goes to and is copied to (Nov 2026, `receipt_recipient.py`).** Set once per
ACCOUNT in the Receipts view's Recipients popup and stored where it belongs: `contacts.receipt_role`
("to" / "cc" / blank) on each of the account's contacts, and `accounts.receipt_cc` (blank = the
standard `receipts.CC_EMAIL` list, "none" = no copies, else the addresses). To: contacts marked
"to" → `donor_email` (the payment platform's) → a contact on the gift (its `contact_id`, then the
account's unarchived contacts by name, the first with an email). Cc: contacts marked "cc", then the
account's list. While no role is set, `thank_you.addressing` adds the donor's partner (#655);
`chosen()` turns that off once roles exist. `sendReceipt` gets both through `_receipt_context`
(`cc_for`, `chosen`). `describe()` gives each queue item `to`, `to_name`, `to_source`
(contacts / gift / contact), `cc`, `cc_contacts`, `cc_custom`, `account_cc`, `chosen` and
`options` (`[{contact_id, name, email, role, shown}]`, shown = the role in effect now). The cell is
`_rqToCell`; the popup `_rqRecipients` / `_rqSaveRecipients` (via `_modal`) saves through
`setReceiptRecipients(accountId, roles, cc, donationIds)` (editors; `agent_rpc.FINANCE`; logged as
`receipt-role` / `receipt-cc`) and patches every row of that account in place. The per-gift
`donations.receipt_to` from #654 is retired (column kept, unread). The old helpers in `server.py`
(`_receipt_contact` / `_contact_email` / `_receipt_donor_email`) are aliases into this module.

**Receipts generated ahead (Nov 2026).** `receipt_queue.autogenerate` files the PDF for every
gift in the queue's `not_generated` state since `AUTOGEN_SINCE` (2025-01-01), plus a workplace
match's missing employee ack, as `system`, oldest first (numbers follow gift dates). The queue
skips a non-URL `receipt_link` sentinel (`platform-issued`: the platform receipted the donor). It runs as the money chain's last step
(`vm/cron/tasks/receipts_autogen.sh`, after reconcile; exit 1 on any failure). It calls
`server._generate_receipt`, the body of `generateReceipt` without its editor check (the RPC
still checks). The Receipts view folds any remaining `not_generated` into **Ready to send**;
Send files the PDF itself if needed.

**Receipt column (June 2026).** Each gift carries `donations.receipt_link`: a Drive
URL of the AF-issued donor receipt (bank wires/checks), the sentinel
`platform-issued` for Stripe/Benevity/Fidelity/DAF gifts (the platform issues the
receipt), or blank = a real gap shown as **⚠ missing**. Populated by
`webdb._migrate_receipt_links` from `qb/receipt_links.json`, which is built by the
`qb/` receipt tooling: `receipt_extract.py` reads each Drive receipt's date+donor+amount,
`receipt_plan.py` matches gift↔receipt on amount+donor+date (±75d) and emits the link
map + a rename plan, and `receipt_rename_apply.py` renames every receipt to the standard
`YYYY-MM-DD_<donor>_$<amount>` (reversible changelog; Drive IDs are stable so links
survive renames).


**Retired in Dec 2026 (summaries PR 6):** pipeline steps 7g
(`concerns.py` → `account_concerns`) and 7h (the status brief, `briefs.run` → `account_briefs`),
the housekeeping `dossiers` step, `enrich_donor_summaries.py` and its `donor_enrich` cron task,
and `summary` / `action_items` in `server._OVERLAY`. `briefs.py` keeps only `merge`, the open-item
rules the summaries use. `account_briefs` and `account_concerns` are in `webdb._RETIRED_TABLES`
(no longer re-imported) and stay in SQLite and GCS for 30 days as the rollback.
`summaries.clear_ai_next_steps` (CLI `--clear-ai-next-steps [--apply]`) clears the
`accounts.next_steps` text donor_enrich wrote, using the hash it kept in `donor_summary_state`;
text a person changed stays.

**Concern + Why (`compliance.why`).** `health_context` loads the live summary concerns
(`concern_tasks.live`); `flags` adds family `concern` to the grant it is `about`, or to every
committed grant when it is about giving in general; `health` lets a red concern redden a row but
excludes concern from the "two families" count; `why` builds the Why column from the same flags
(colour-driver first, concern labelled "From the channel:"), and `decorate` sets `row["why"]`.

**Closing a concern (`concern_tasks.py` → `concern_resolutions`).** `concern_tasks.live()` is
the one reader of summary concerns (Giving's `health_context` and the Tasks lane both call it):
it applies the summary's human overrides and drops an account's concern while the item it rests
on was last seen on or before the latest `resolved_at` for that account — which is what carries
the closes made against the old `account_concerns` over. `todo_items` adds one getTodos item per live concern (store `concern`, task_id
`CONCERN-<account_id>`, owner = FR POC); the SPA's `_taskDone` and `bulkTaskAction('done')` route
it to `resolveConcern`, which resolves the flagged item on the summary
(`setSummaryOverride(..., "resolve")`, so the AI cannot reopen it) and writes a
`concern_resolutions` row (human table, in `HUMAN_DDL`) and a changelog row.

**Freshness line (`budget_api.feed_status`).** `getDashboard` carries
`budget_feed` = `feed_status(_CC_FY)`: the newest `updated_at` of `grant_allocations`' live (`source='api'`)
Allocated rows and, separately, of its Committed rows (hand export), as ISO-8601 UTC. Two ages because the
two Budget flags read different measures — **No budget** asks `grant_guards.budget_codes()` (any row,
so the live pull), **Amount Mismatch** compares against Committed, which no budget-app endpoint serves.
The line turns amber when the live pull is >36h old (a failing nightly). There is no ↻ button since
18 Dec 2026 (Akshay: budget numbers arrive by the scheduled pulls only); `refreshBudgetFeeds` and
`refreshBudgetProjection` were removed.

### Workplace matches — donor-primary model (July 2026)
A workplace match is one payment with three views, on two different axes. **Giving credit**
(stewardship) belongs to the **employee** whose gift triggered the match; the **employer / its DAF**
is the **legal payer** of the match money. So a `Workplace-Match` donation is **credited to the
individual** (`account_id` = the employee) and records the employer as **text** (`legal_entity` /
`company`) — the employee's giving total includes the match, counted **once**, and the employer is
never credited the money (which would double-count it).

All three write paths now agree on this: the manual tag (`mapDonation`), the post-hoc normaliser
(`cleanWorkplaceMatches`, an idempotent batch fix following `parent_donation_id` to the matched
donor), and — as of this fix — the **nightly ingest** (`donations_ingest.match_donation`), which used
to credit the employer and so kept fighting the normaliser on every re-ingest. The paired Benevity
parser emits an Individual donation row (the employee's own gift) plus a `Workplace-Match` row
(the match), linked by `parent_donation_id`; the matcher credits the employee on both and keeps the
employer as text.

**Employer soft credit (phase 2A/2B, July 2026).** An explicit `donations.employer_account_id` FK
links a match to the **employer's account** (resolved from the employer text → a *live* account at
tag/ingest, plus a fill-only backfill `_migrate_wm_employer_account`). The employer's account page
(`getDonorFull.workplace_matches`) shows a **"Workplace matches — soft credit"** card: the employees,
dates and amounts of matches this org funded, **display-only and never summed** into the account's
giving. No double-count: the row's `account_id` stays the employee, so `getPipeline`'s institution
rollup (which keys on `account_id` + skips Individuals) never sees it, and `employer_account_id` is
read nowhere in the pipeline.

**Dual receipts (phase 2C, July 2026).** A workplace-match gift issues **two** documents from the one
row. The **primary** receipt (`receipt_no`/`receipt_link`) goes to the **employer/DAF** — the legal
payer — addressed via `employer_account_id` (its account + contact email), variant derived as usual
(`daf` for a Fidelity/DAF match, `tax` for a direct corporate match). A second **employee
acknowledgement** — a new `wmack` variant (series `AFU-WMACK`), non-deductible, naming the employer and
match amount — is stored in parallel `ack_receipt_no`/`ack_receipt_link`/`ack_receipt_sent_at` columns.
`generateReceipt`/`sendReceipt` take a `which` arg (`primary`|`employee`); Bank Recon shows two labelled
actions (Employer · Employee) on a match row. Only Workplace-Match rows use the `ack_*` set.

### Deploy button (`deploy_button.py`, `apps_script/modules/deploy.js`, `vm/deploy_from_vm.sh`, November 2026)
Page `#deploy` (a card on Settings & cleanup, and ⌘K) for the org-config `deployers` only (the CRM owner; must
also be an admin). RPCs `getDeployStatus` / `startDeploy(target)`
(target `staging` | `prod`), both on `agent_rpc.OUT`; `startDeploy` is refused off prod (`_is_prod()`;
unreleased code on staging must not ship itself) and off prod the status says `not_prod`. `startDeploy` writes `~/avanti-crm-deploy/<target>.request`
and runs `sudo -n systemctl start --no-block avanti-crm-deploy@<target>.service`; a second start while one runs is
a no-op. The unit runs `vm/deploy_from_vm.sh <target>`: reset `~/avanti-crm-deploy/src-<target>` to `origin/main`
(read-only deploy key, ssh alias `github-avanti-crm`), then `DEPLOY_IP=127.0.0.1 ./deploy.sh` or
`./deploy-staging.sh --refresh-db`. A prod failure after this run's "✓ code backup complete" and before
"✓ deploy done" rolls the code back from `/opt/avanti-crm.prev`. Status reads `systemctl show`, the log tail,
`<target>.deployed` (sha|subject|time of the last button deploy) and `git ls-remote` of main. Setup:
`vm/deploy_button_setup.sh` (internal runbook, "Deploy button").

### Staging (`staging.py`, `vm/run_staging.sh`, December 2026)
Everything the staging copy does differently, all no-ops off `AVANTI_ENV=staging`. **Sign-in:** the same as prod.
`server._is_public` → `staging.is_public` (sign-in pages, health, `/api/deploy-state`, the two payment webhooks);
`_email_allowed` also asks the live team table (`active_on_prod`, `AVANTI_TEAM_DB_PATH`, fail closed);
`_require_prod_secrets` refuses to boot without the OAuth client, the session secret and that path;
`web_security.open_mode` is never true. `loopback_bypass(req)` is the SSH tunnel's no-login way in
(`AVANTI_LOOPBACK_BYPASS=1` + loopback peer + no proxy header + localhost `Host`). **Cookie:** `cookie_name()` /
`session_secret()`, separate from prod's. **Outside:** `guard_outbound()` wraps requests, httpx, httplib2, aiohttp
and urllib at import, so a write raises `Blocked` (a `UserError`); `_allowed()` lists the exceptions. A new HTTP
library needs a `wrap()` line there. `refuse(what)` is for functions that swallow errors (`revokeGmail`);
`connect_off` turns off `/auth` and `/link`. **On screen:** `Banner` middleware (the orange strip, date from
`<database>.refreshed`) and `X-Robots-Tag` in `web_security.SecurityHeaders`. Details and the hostname steps:
`docs/STAGING-STRATEGY.md`. Learn page `staging`. Tests: `tests/test_staging.py`.

### Deploy pause (`deploy_pause.py`, `scripts/deploy_pause.sh`, `apps_script/modules/deploy_pause.js`, December 2026)
The CRM pauses while a deploy goes out. `deploy.sh` and `deploy-staging.sh` source `scripts/deploy_pause.sh`:
`pause_up "$REMOTE" "$COMMIT"` writes the flag `<remote tree>.deploying` on the VM
(`/opt/avanti-crm.deploying`, staging `/opt/avanti-crm-staging.deploying`) as JSON `{since, until, commit}`,
`until` = start + `DEPLOY_PAUSE_MINUTES` (default 20); `trap pause_down EXIT` (plus `INT TERM HUP` → exit) clears
it on every exit. Prod raises it after the code backup and before the first rsync; staging before
`--refresh-db`. Both lift it after the health gate. A flag that can't be raised or cleared is reported, never
fatal. Every deploy path runs these scripts (laptop, cloud session over IAP, the Deploy button's
`vm/deploy_from_vm.sh`), so all are covered.
**Server:** `deploy_pause.install(app)` (beside `giving.install`) adds `GET /api/deploy-state` →
`{deploying, since, until, boot}` (`boot` = a random id per process, `Cache-Control: no-store`; public in
`server._is_public`, so polling tabs don't count as user activity) and the ASGI middleware `PauseWrites`: while the flag is active, a POST to `/api/rpc` or
`/api/agent/rpc` whose method is not in `server._READ_OK` (or `ALSO_OK` = `getDeployStatus`) gets **503**
`{error, updating: true}` with `Retry-After: 30`, before the route runs. Flag rules (`state()`): absent →
not paused; past `until` → not paused; never honoured past `MAX_AGE` (1 h) after `since`/mtime; unreadable →
paused for `DEFAULT_TTL` from its mtime, logged. `AVANTI_DEPLOY_FLAG` overrides the path (tests, local).
**Tab:** `deploy_pause.js` polls `/api/deploy-state` every 15 s (3 s while paused; at once when an `/api/rpc`
fetch returns ≥502 or fails; on `visibilitychange`/`online`). Flag up → full-screen cover *Updating the CRM*;
two failed checks in a row → *The CRM is restarting*; a slim top bar instead on `#deploy`. Back with a new
`boot` and no flag → `location.reload()`, unless `editing()` (a changed text field / textarea / select outside
search boxes, or a focused contenteditable): then a bottom bar *The CRM has been updated… Reload*. Same `boot`
→ the cover is removed with no reload. Not covered: a fresh page load while the process is down gets
Cloudflare's error page (no Worker fronts crm.avantifellows.org). Learn page `crm-updating`.
Tests: `tests/test_deploy_pause.py` (flag rules, the 503, the shell helper against a fake VM, the tab under node).

### Fundraiser page and its editable pitch (`fundraiser_page.py`, `apps_script/modules/fundraiser_content.js`, Nov 2026)
`fundraisers.page_html` hands the public page to `fundraiser_page.page_html`: ONE charity per fundraiser
(`home` india|usa; the dollar/rupee second side is gone from page and form; `home` can't change once the
page has gifts), that charity's logo (`/give/logo/<home>.png`: `data/sources/fundraiser/logo-india.png`,
or `receipts._LOGO_PNG_B64`), nav, footer and tax note, the give form inline under the totals, then the
pitch. India form: radio `citizen` yes/no first; "no" hides the fields and links
`AF_USA_DONATE`; `fundraisers.checkout` refuses an India gift without `citizen=yes` (returns `redirect`).
**Pitch:** `PITCH_FIELDS` (flat keys) + `DEFAULTS[home]` (Kajal, Nov 2026); edits are rows in
`fundraiser_pitch(home, key, value)` (a value equal to the default deletes the row; blank hides the piece,
a blank heading its section); photos in `fundraiser_pitch_photos(home, slot)` over defaults in
`data/sources/fundraiser/<slot>.jpg`, served at `/give/pitch/<home>/<slot>.jpg`; deck PDF in GCS
`give/decks/<home>.pdf` (`gcs_sync`, 10-min cache, link hidden when absent), served at
`/give/deck/<home>.pdf`. RPCs `getFundraiserPitch`, `saveFundraiserPitch`, `setFundraiserPitchPhoto`,
`setFundraiserDeck` (edits need `fundraisers.can_approve`; all on `agent_rpc.OUT`). Per fundraiser
`show_pitch` ("1" default). CRM screen: Fundraisers › Page content (`#fundraiser-content/<home>`).

**Fundraiser preview, amounts, monthly (5 Dec 2026):** every fundraiser has a `preview_key`
(`fundraisers.preview_key` makes one for older pages); `/give/f/<id>?preview=<key>` on a pending or
rejected page renders `fundraiser_page.page_html(..., preview=key)`: a banner, the Give button off, the
photo through `/photo?preview=<key>`, `X-Robots-Tag: noindex`. `getFundraiser` returns `preview_url`
only before approval. Amount buttons: `fundraiser_page.gift_amounts(f, home)` → `{once, month}` from the
page's `amounts` / `amounts_month`, else the pitch's `amounts_once` / `amounts_month` (Page content),
else `DEFAULTS`; `parse_amounts` (comma always separates; limits from `giving_india.MIN/MAX_INR`,
`giving.MIN/MAX_USD`) validates both on save. Monthly is offered when the page's `monthly` = "1" (default
for new pages) or, on `/give/home/<home>`, when the pitch has monthly amounts. `fundraisers.checkout`
with `frequency=month`: ₹ → a Razorpay subscription (`giving_india._subscription(..., notes)`, notes
carry `fundraiser`; the webhook merges them onto each payment → `link_from_notes` with `sub`); $ → a
Stripe subscription session (`subscription_data[metadata][fundraiser]`), and `on_stripe_session` stores
the session's customer in `fundraiser_recurring` so `on_stripe_charge` ties every later charge of that
customer. `fundraiser_gifts.sub` = the subscription: `totals` drops a monthly payment dated after
`ends_on` (`_in_time`), `supporters` lists a monthly giver once, and `fundraiser_notify.on_gift` emails
only the first payment.

**India provisional receipts (`india_provisional_receipt.py`, 28 Nov 2026):** for Razorpay payments whose
notes say `source: crm-give`, the India webhook calls `on_payment(p)`: one email to the donor from `SENDER`
(the maintainer's mailbox for now, partnerships@ once connected) copying `CC` (equant@, partnerships@, the India FR lead), in the 80G
receipt's layout, marked provisional, with name, PAN, address, email, mobile, amount and words, mode, payment
id, purpose and fundraiser, so the accountants can issue the DSC-signed 80G receipt by hand. Sends are rows in
`india_provisional_receipts`; the `india_provisional` money-chain step retries unsent ones from the last 7 days
by re-fetching the payment from Razorpay.

**AF USA automatic receipts (`giving_receipts.py`, 8 Dec 2026):** a Stripe gift whose notes start
`giving page:` (only giving.py's customers carry the frequency that writes it), dated from `STARTED`, tied to
an account and given a document by `receipts.variant_for`, is receipted without a Send. `giving._record`
passes each webhook's rows to `later()` (a background thread, prod only). A card charge → `receipt_queue.send`
(the same PDF, numbering, sender and cc as the queue's Send, which `server.sendReceipt` now delegates to). An
ACH still pending → a provisional email (no PDF, no cc), then the tax receipt once the row turns `stripe_api`.
A gift already sent or skipped in the queue is left alone. Each send first claims `(donation_id, kind)` in
`giving_auto_receipts`, so the webhook, a replay and the `us_giving_receipts` money-chain step (after
`stripe_pull`; retries the last 14 days, frees claims over an hour old that never sent) never double-send.

**General donate pages + public sign-in (`give_home.py`, 28 Nov 2026):** `/give/home/<india|usa>` renders
the fundraiser design with a stand-in record (`_stand_in`: no fundraiser_id, so the gift links to no
page; `_base` for the form's post / return, `_desc` for the order description) through
`fundraisers.checkout`, plus a Start-a-fundraiser button. `/give/start` (GET and POST) needs
`give_home.signed_in(req)`: `session["give_user"]` from a Google sign-in (`/give/signin` → Google →
`/oauth/callback`, which hands back to `give_home.finish_signin` when `session["st_give"]` matches the
state; scopes openid + email + profile), or a CRM session. The POST takes the organiser email from the
session, never the form. `give_user` is separate from the CRM's `session["user"]`, so it never opens the CRM.

**Organiser emails (`fundraiser_notify.py`, 28 Nov 2026):** only for a page with `organiser_email`.
`on_gift(donation_id)`, called by the Razorpay webhook (`giving_india`) and Stripe `charge.succeeded`
(`giving`) after the gift is linked, emails the organiser once per counted gift (donor's full name,
amount, the match it adds, the running total; never contact details or PAN). `run()` is the
`fundraiser_digest` housekeeping step in the money chain: it retries gift emails still unsent (up to
3 days) and, from 18:00 IST (the 13:00 UTC run), sends each page one summary of the gifts linked since
its last one. Sent from the approver's mailbox (`reviewed_by`, `email_common.send_gmail`); every send
is a row in `fundraiser_notices(key = gift:<donation_id> | digest:<fid>:<IST date>)`, so replays and
re-runs never send twice.

### Fundraiser pages (`fundraisers.py`, `apps_script/modules/fundraisers.js`, November 2026)
One public page per fundraiser at **`/give/f/<id>`** (login-exempt under `/give/`), each with its
own goal, optional match and live **raised / matched / total**. No campaigns layer: a fundraiser
*is* the unit. Not embedded on the main sites yet. Table **`fundraisers`** (id = slug from the
title; `status` pending → live → closed, or rejected; `home` india|usa = which currency shows
first; `goal_inr/usd`; `match_name`, `match_ratio_*`, `match_cap_*`, `match_per_gift_*`, 0 =
none / no cap; `show_supporters` "1"/""). Created by `ensure_tables()` on first use (donation_pan
pattern). **Every page takes ₹ (AF India, Razorpay Order) and $ (AF USA, embedded Stripe
Checkout), never summed.** The ₹ form needs citizenship = India; any other moves the donor to
the $ form (browser, and `checkout()` returns `switch_to: "usa"`). One-time gifts only.
**Which gifts count:** table **`fundraiser_gifts(ref, fundraiser_id, donation_id, show_name)`**,
ref = Razorpay payment id / Stripe PaymentIntent id. ₹: the order's `notes.fundraiser` is
copied onto the payment, so `giving_india.handle_event` and `razorpay_api_import.run` call
`link_from_notes`. $: Stripe doesn't copy Session metadata onto the charge, so
`giving.handle_event` calls `on_stripe_session` (records the PI, then looks up its charges) and
`on_stripe_charge` (fills `DON-STRIPE-<charge>`): either order works. If the Stripe
`checkout.session.completed` webhook is missed, the nightly pull brings the gift in but does not
tie it to the page. Totals join to `donations`, excluding `NON_DONATION_TAGS` and
`PENDING_SOURCES` (unlike `account_gifts.counts` they don't need an account yet).
`matched = min(Σ min(gift, per_gift) × ratio, cap)`, computed per request, never stored.
**Giving for someone (14 Dec 2026):** the ₹ forms (`giving_india` page and fundraiser pages) ask for the
name "as on your PAN" plus an optional `gift_for`. `giving_india.check` / `_notes` carry it as
`notes.gift_for`; `razorpay_api_import._notes_text` appends `· given for …`; the provisional receipt
prints "Given for"; `fundraiser_gifts.gift_for` (GIFT_LATER_COLUMNS) is filled by `link_from_notes`,
and `supporters()` shows its first name instead of the payer's. Razorpay has no payer name to pull
(card `name` blank, UPI only `vpa`), so the form is the only source.
`fundraisers.is_match_payment(f, row)` (14 Dec 2026): a gift whose `account_id` is the page's
`match_account_id`, in a currency with a match, pays the match. `totals` leaves it out of `raised`,
`donors` and the match, and reports it as `match_paid`; `supporters(rows, f=f)` skips it.
`match_account_id` is set on the CRM form ("Matching donor's account") and must be an existing account.
**RPCs:** `listFundraisers`, `getFundraiser` (in `_READ_OK`), `saveFundraiser(id, values)`
(blank id = create as pending; edit merges only the fields sent; editing a non-pending page needs
`can_approve`), `setFundraiserStatus` (needs `can_approve` = admins + Fundraising editors,
`list_admin.can_edit`, the Lists-page rule; approving a pending page emails the organiser from the
approver's Gmail via `email_common.send_gmail`, never failing the approval), `setFundraiserPhoto`
(table `fundraiser_photos`: one JPEG per page, ≤1600px, EXIF dropped, served at `/give/f/<id>/photo`
only once live/closed). Validation (`_validate`, raises `apierrors.UserError` so the message reaches the
browser): ratio ∈ `RATIOS` {0, 0.5, 1, 2, 3}, goal in the home currency, per-gift cap ≤ total cap, a
match needs `match_name`, `ends_on` not in the past (IST). `usd_follows_inr` "1" (default on rupee
pages) derives the dollar goal/caps/ratio from the rupee side at `INR_PER_USD` = 88. After `ends_on`
the page shows closed and checkout refuses.
Both writes are on `agent_rpc.OUT` (publishing a page that takes money). **Public:**
`/give/start` (anyone proposes → pending; rate-limited), `/give/f/<id>/checkout` (JSON),
`/give/f/<id>/thanks`; Razorpay success reuses `/give/india/verify`. Learn page `fundraisers`.

### Fundraisers on the account pages (`fundraiser_links.py`, `apps_script/modules/fundraiser_links.js`, 9 Dec 2026)
Derived, never stored: every link is read from `fundraiser_gifts` ⨝ `donations` (gift → page → account),
so refunds, new gifts and account merges need no upkeep. Rejected pages are left out.
`fundraiser_links.for_account(acc_id, contact_ids)` → `getDonorFull`'s `p.fundraisers`:
`gave` (this account's page gifts; `counts` = `fundraisers._counts` and `_in_time`), `organised` (pages
whose `fundraisers.contact_id` is one of the account's contacts, with `fundraisers.totals`), `matched`
(pages whose `match_account_id` is this account), `by_donation` (donation_id → page, for the gift-row
"via" chip), `came_via` (set when the account's earliest `account_gifts.GIFT` donation is a page gift),
`count` (distinct pages; the tab shows only when > 0). Organiser "raised" is SOFT CREDIT, like
`workplace_matches`: never summed into the organiser's giving. `fundraiser_links.tag_rows` adds
`fundraisers` (titles) to `listDonors` rows for the Accounts list's "Came via fundraiser" filter, which
`fundraiser_links.js` injects by wrapping `_renderListView` for `key:'dnr'`. `fundraisers._gift_rows`
now returns `account_id`, so the Fundraisers page's gift list links each donor to their account.
Hooks: the account page (`account_page.js`) calls `_frTabBody` (its Fundraisers section) / `_frCameVia`; `account_gifts.js` `_giftTag`
calls `_frGiftChip`. Learn: `docs/help/fundraiser-donors.md`. Tests: `tests/test_fundraiser_links.py`.

### Public giving page — Stripe Checkout → donations (`giving.py`, October 2026)
**Where donors give:** the main sites' donate pages (avantifellowsusa.org on WordPress,
avantifellows.org on Webflow) **embed** the form (`giving_embed.py`, below); `/give` and
`/give/india` on the CRM host are plain stand-alone fallbacks (and the campaign-email link),
which link to `giving.DONATE_PAGES`. Return URLs use `WEB_BASE_URL`. (A give.* subdomain
layer was built and removed, Oct 2026: embedding keeps the sites' own pages and editors.)
**Recurring:**
`giving_recurring.py` lists an account's running page subscriptions on `/donor/<token>`
(found from `donations.notes` `· sub_…` + `platform`, live status from Stripe/Razorpay) and
`POST /donor/<token>/recurring/cancel` cancels one (Stripe `DELETE /subscriptions`, Razorpay
`/subscriptions/<id>/cancel`), refusing a sub that isn't on that account's donations.
**PAN:** `donation_pan.py` — table `donation_pan(donation_id, pan, address)`, written from the
Razorpay notes by the India webhook and `razorpay_api_import.run`, read only by the admin RPCs
`getDonationPan` / `listDonationPans` (contact_phones pattern; change log says "(set)").

Public, login-exempt **`/give`**: one-time / monthly / annual, preset or typed amount
($5–$25k). **In-page:** the form posts JSON to `/give/checkout/session`, which creates an
**embedded** Checkout Session (`ui_mode=embedded`, one `return_url`); the page mounts it with
Stripe.js `initEmbeddedCheckout` (publishable key: `stripe_fc.publishable_key()`). Without
JavaScript, or if that fails, the form posts to `POST /give/checkout`, which creates a hosted
**Stripe Checkout Session** with an inline
`price_data` (Payment Links can't do a donor-chosen amount *and* recurring), mode `payment`
or `subscription`, `us_bank_account` listed before `card`, billing address required, and
`metadata.source=crm-give` + `giving_frequency`. `/give/thanks` reads the session back.
**Into the CRM:** `POST /give/webhook` (signature checked against `STRIPE_WEBHOOK_SECRET`,
secret `avanti-stripe-webhook-secret`; 503 until set) handles `charge.succeeded` /
`charge.refunded` / `refund.failed` / `refund.updated` by re-fetching the charge and writing it through
`stripe_api_import._to_row` + `upsert` — the same rows (`DON-STRIPE-<charge>`) as the
import, so replays and the nightly pull never duplicate — then
`ensure_individual_accounts`. `checkout.session.completed` puts `giving_frequency` (+
`subscription`) on the Stripe **customer's** metadata and re-records that customer's
charges; `_to_row` turns it into `notes = "giving page: monthly · sub_…"`. Backstop: the
`money` chain's **`stripe_pull`** task (01:00 / 13:00 UTC) runs `stripe_api_import.run()`
with a 14-day overlap, wide enough for ACH (created ~4 business days before it settles).
Off prod, `giving._key()` refuses a live key, so staging can't open a live checkout.

**India twin — `giving_india.py` (`/give/india`).** Same shell (`giving._page` with an AF
India brand), INR presets, ₹100–₹5L one-time / ₹1L recurring. **Recurring is gated by
`giving_india.RECURRING` (False since 7 Dec 2026):** Razorpay Subscriptions is not enabled on the
account, so `offered()` is one-time only, both checkouts 400 a month/year post, and
`fundraiser_page.gift_amounts` returns no ₹ monthly amounts (hiding the fundraiser/charity-page
switch and making `fundraisers.checkout` refuse it). Flip it once Razorpay enables Subscriptions. **In-page:** `/give/india/checkout/session`
returns Razorpay Checkout options for an **Order** (one-time) or a **Subscription** (recurring);
checkout.js opens over the page and its success callback is checked by `/give/india/verify`
(`order_id|payment_id` or `payment_id|subscription_id`), which only picks the thank-you;
the webhook (`order.paid` added) records the gift. **Fallback (no JavaScript):** one-time →
`POST /v1/payment_links` (hosted, `callback_url=/give/india/thanks`, whose signature
`link_id|reference_id|status|payment_id` is checked); monthly/annual → a **plan per
(period, amount)**, made on first use and cached in `app_config.razorpay_give_plan_<f>_<paise>`,
then `POST /v1/subscriptions` (`total_count` 120 / 10) → its `short_url`. The donor's name,
frequency, citizenship and the **required** PAN + address (80G receipt, Form 10BD) go in Razorpay `notes`; the PAN + address land in `donation_pan`. **FCRA:** the form
requires an Indian-citizen declaration (foreign money may only enter the FCRA account;
Razorpay settles to the domestic one) and sends others to `/give`. **Webhook**
`/give/india/webhook` (`X-Razorpay-Signature` = HMAC of the raw body under
`RAZORPAY_WEBHOOK_SECRET`, secret `avanti-razorpay-webhook-secret`) handles
`payment_link.paid`, `subscription.charged`, `refund.processed`, `refund.failed`: re-fetch the payment, merge
the parent link/subscription notes onto it (a subscription's later debits carry none), then
`razorpay_api_import._to_row` + `upsert` + `ensure_individual_accounts`. `_notes_text` turns
page notes into `giving page: monthly · sub_…` — **PAN and address never reach
`donations.notes`** (they go to `donation_pan`). Backstop: the money chain's existing `razorpay_pull`.

**Embedding on the main sites — `giving_embed.py`.** One tag on a donate page,
`<script src="https://crm.avantifellows.org/give/embed.js" data-entity="usa|india" async>`,
loads `/give/embed/<entity>` (the form's markup + the giving pages' CSS + a JSON config) into a
shadow root and runs the same flow; Stripe's form mounts in the host page under it, Razorpay
opens over it, the donor lands on our thank-you page. `EmbedCORS` lets ONLY the donate sites
(`AVANTI_GIVE_EMBED_ORIGINS`, default avantifellowsusa.org, avantifellows.org, their www and
avantifellows.webflow.io) call the three JSON endpoints cross-origin.

### Stripe Financial Connections bank feed (admin, July 2026)
Auto-links AF USA's own Chase account so deposits flow into Bank Recon nightly
instead of a manual Chase CSV upload. Admin-only page **`/admin/stripe-fc`**
(`stripe_fc_link_page`) loads Stripe.js and drives the link:
`stripeFcStart` RPC → `stripe_fc.start_session` creates/reuses a Stripe Customer
("Avanti Fellows USA", id in `app_config.stripe_fc_customer`) and opens an FC Session
with `permissions:[transactions,balances]`; the browser runs
`stripe.collectFinancialConnectionsAccounts`; `stripeFcSave` → `stripe_fc.save_accounts`
stores the linked `fca_` account ids in `app_config.stripe_fc_accounts`. Both RPCs are
`_is_admin`-gated. Auth reuses the AF USA secret key from Secret Manager
(`avanti-crm-stripe`, via `stripe_api_import._load_key`); the publishable key
(`STRIPE_PUBLISHABLE_KEY` env or a live default) is safe in the browser.

**Reconcile ordering invariant.** `reconcile_bank_deposits` resets `bank_deposit_id` on
every non-Chase row and re-matches Stripe children by inferior date-greedy — so any
importer that runs it (`chase_csv_import`, `stripe_fc_import`) MUST call
`stripe_api_import.relink_stripe_payouts()` afterwards to restore Stripe's
ledger-accurate charge→deposit links (`link_payouts`). Otherwise a Chase CSV upload or
FC bank pull silently degrades Stripe reconciliation. (relink is guarded off under
`PYTEST_CURRENT_TEST` and tolerant of an offline Stripe key.)

**Bank pull (`stripe_fc_import.py`, every 6h in the `money` chain).** For each linked
account: subscribes to transactions, then **asks Stripe for a fresh fetch from Chase and
waits for it** (`_refresh`: `POST …/accounts/<id>/refresh`, polls `transaction_refresh.status`
every 5s for up to 2 min; never fatal — a rate-limited or failed refresh just lists what
Stripe already has, and the outcome per account is in the run's `refresh` stat), then lists
posted transactions since a watermark (newest `stripe_fc` row −7d),
inserts each as a donations row (`platform='Chase'`, `entity='AF USA'`, `source='stripe_fc'`)
— so they reconcile identically to `chase_csv` rows via the shared `donations_ingest`
tail (`_post_classify` / `match_donation` / `reconcile_bank_deposits` /
`backfill_contact_ids` / `auto_fee_adjustments`). **Idempotent**: `donation_id =
DON-STRIPEFC-<fctxn id>`, insert-only-new. **Cross-source guard**: the FC feed is the
WHOLE Chase bank feed (Benevity/Amer-Online payouts, wires — not just Stripe), so it
overlaps everything the manual Chase CSV/PDF import already has. Dedup matches
same-amount **within `CROSS_WINDOW_DAYS` (±5d)** of an existing `chase_%` row — NOT
exact date — because FC dates by `transacted_at` and the CSV by posting date, which
drift a day or two (an exact-date dedup let a $2839.49 Amer-Online payout in as a near-dup
and orphaned a sibling deposit). `purge_chase_duplicates()` (run at the start of every
pull) removes any untagged FC row that duplicates a Chase deposit — self-healing for
near-dups inserted before the window existed; never deletes a manually-tagged FC gift. **Transfer/CD guard**: CD/sweep/book-transfer/
maturity credits auto-tag `Reconciliation`, never a gift (the $1.52M Q2-2026 trap). Runs
only in the money chain (`vm/cron/tasks/bank_pull.sh`, 01/07/13/19 UTC — the web server's
daily loop no longer pulls it, since a second pull an hour later asked Chase for a refresh
it then failed) and on demand via the `importStripeFC` admin RPC
(and a **Pull transactions now** button on the link page). Donor tagging stays the one
manual step (gift credits land untagged in Bank Recon).

**Consent status (`stripeFcStatus` RPC, admin).** The link page fetches each linked
account's **live status** from Stripe (`stripe_fc.account_status` → `GET
financial_connections/accounts/{id}`): `status != active` (inactive / disconnected) →
consent lapsed → a red **re-consent** banner prompting a re-link (Chase expires it
~90 days). Also shows per-account status pills + **Last synced** (`app_config.stripe_fc_last_pull`,
stamped by each successful `stripe_fc_import.run`). Fetched client-side so a slow Stripe
call can't block the page render.

**Proactive re-consent nudge.** `account_status` and the nightly `run` persist a
`app_config.stripe_fc_needs_reconsent` flag ("1" when any account isn't active).
`webBootstrap` surfaces it (admin-only, cheap flag read — no per-load Stripe call) as
`ME.fc_needs_reconsent`, which drives a **⚠ reconnect** badge on the "Bank feed
(Stripe)" nav item and a red banner on **Bank Recon** (AF USA tab). The nightly `run`
also tolerates a lapsed account (per-account try/except, `errors` count) so one dead
consent doesn't abort the whole pull. Flag clears on the next healthy status check.

### Connector health check (`connector_health.py`, July 2026)
A nightly probe of every external feed, emailing the CRM owner a digest **only when something
is failing** (`AVANTI_ALERT_EMAIL`, default `owner@example.org`). Cron task
`vm/cron/tasks/connector_health.sh` at **02:30 UTC / 08:00 IST**, after the 01:00 money
chain so bank-feed freshness reflects the morning pull.

**Why it exists.** `vm/cron/guard.sh` catches a chain that *crashed*; it cannot catch a
connector that exits 0 while silently delivering nothing. On 2026-07-29 the Chase FC
account read `active` and `bank_pull` logged `fetched=10 inserted=0` three times a day,
but Chase was **failing every transaction refresh** — no new bank credits for ~12 days,
nothing flagged. The gap was that `account_status()` only inspected consent
(`status != active`), never `transaction_refresh.status`.

**Probes** (`PROBES` registry — append a function to add a connector; each returns
`{name, ok, detail}` and reports its own failure rather than raising):
- **Stripe FC (Chase bank)** — three distinct failures: consent lapsed; `refresh_status
  == 'failed'` on an otherwise-active account (the silent one); or `stripe_fc_last_pull`
  older than `FC_STALE_HOURS` (14h — the job itself stopped; the feed pulls every 6h).
- **Razorpay / Stripe API** — credentials resolve from Secret Manager *and* a 1-row
  authenticated read succeeds (catches a revoked key, not just a missing one).
- **Gmail sync** — runs `email_sync.check_all()` (below): every connected mailbox refreshes,
  answers Gmail, and has had a successful pull within 3 days. Lists each one that doesn't.
- **Golden student record** — not a CRM feed: data-assistant's golden-record refresh runs
  on the CRM owner's Mac under his gcloud login, so it stops whenever the login lapses or the Mac is
  away, and its own failure DM cannot fire for a run that never started. The probe reads
  `built_at` from the private data-cleanup build's `output/build.json` in GCS
  (as the VM's service account) and is down when the last publish is over 2 days old
  (`GOLDEN_STALE_DAYS`). Added after 2026-10-18 → 11-02, when TN's results sat outside
  every deck figure unnoticed.

`stripe_fc.account_status()` now also returns per-account **`refresh_status`**.
Deliberately NOT folded into `needs_reconsent`: a transient refresh blip (observed
recovering on its own overnight) would otherwise spam the nav badge and relink banner.
The email is what escalates a *persistent* failure — it re-sends each morning until fixed.

Results persist to `app_config.connector_health_last` + a changelog row. Sends as
`crm@avantifellowsusa.org` via `email_common.send_gmail` (token slug
`crm_avantifellowsusa` — non-primary domain, so `_token_slug` namespaces it), which
no-ops under staging/test so a health run there never emails. `--dry` probes without
emailing.

### Gmail sync health (`email_sync.py`, October 2026)
Per-mailbox answer to "is this inbox actually syncing?", because a token file existing is not that.
From 17 to 31 Oct 2026, 16 of 18 connected mailboxes failed every nightly pull and the CRM still
showed them as connected. Cause: the OAuth web client's secret was rotated on 17 Oct (old one deleted);
each `tokens/token_<slug>.json` carries the secret it was minted with and refreshed with it, so Google
answered `invalid_client`. The refresh tokens were fine. The connector check above did report it, but
its alert email is sent from crm@avantifellowsusa.org, which was one of the 16.

**Fixes that stop a repeat.**
- `email_common.load_user_credentials(path)` is the one way to load a user token (Gmail/Calendar pull,
  Contacts sync, health check, `send_gmail`, calendar invites). It authenticates with the CURRENT secret
  from `WEB_OAUTH_CLIENT_JSON` when the token belongs to that client, and keeps the file's `scopes`
  record (gmail_pull used to rewrite it to gmail.readonly, which hid Contacts/Calendar grants from
  `google_contacts.has_scope` and the calendar-invite gate).
- `gcs_sync.push` no longer uploads `tokens/`: /auth writes GCS directly, and the end-of-pipeline push
  overwrote any token reconnected while the pipeline ran.
- `/auth/callback` (`email_sync.save_token`) refuses a grant with no refresh token, stores the scopes
  Google actually granted, and shows an error page on a failed save instead of printing and
  redirecting as if connected.

**Table `email_sync_status`** (one row per token slug; created by the module, no migration): `status`,
`error`, `checked_at`, `last_ok_at` (last time the token worked), `last_pull_at` (the Gmail pull's
watermark, i.e. its last successful run), `broken_since`, `notified_at`. Statuses: `ok`,
`needs_reauth` (`invalid_grant` / `invalid_scope` / 403 insufficient scope: only the owner fixes it,
at /auth), `config_error` (`invalid_client`: the CRM's client config, admin), `error` (transient),
`stale` (token fine, no pull for `AVANTI_EMAIL_STALE_DAYS`=3 days).

**Who is told.** Only `needs_reauth` reaches the owner, once per breakage (`notified_at`; cleared on
recovery so a later breakage notifies again): a Discord DM from the CRM bot (`DISCORD_BOT_TOKEN`,
or `AVANTI_DM_BOT_TOKEN` if set; no-op under tests/staging; a failed DM is logged with its stack and
retried next run) to the member's `team.discord_id`, and a card in the CRM (`webBootstrap.email_sync`
→ `modules/email_sync.js`) until they reconnect; `mark_ok` clears it at /auth. The Avanti connector
reads the same table to warn the signed-in user. Admins see every status on **Team** (per-email tag
plus a Gmail sync table, `emailSyncStatus`) and in the connector-health email.

**Backfill.** `gmail_pull` writes a mailbox's watermark only after a successful pull, so a broken
mailbox's watermark stays at its last good run and the first good pull after the fix re-fetches from
two days before it. No manual `--start` is needed.

### Financial data map + tracker reconciliation (2026-07)
The canonical "where is every financial artifact + how money is modelled" reference is
**the internal FINANCE-DATA-MAP doc** (read it first for any money work). Key points: bank statements live
locally **and** in GCS `bank_statements/`; the QBO ledger in `qb/gl` + GCS `qb/`; aggregator deposits
carry donor **children** (judge split status by child count, not `tag_type`); the accounts' "Chase Bank
Credits" tracker is a **cross-check, not authoritative** (it has had phantom/duplicate rows and
legacy-sheet mis-tags — trust the bank statement + QBO). Reconciliation tooling lives in `scratchpad`
(`reconcile.py`, `build_compare.py`); the team-facing diff is `AF-USA_Tracker-vs-CRM_Compare.xlsx`.

### Donor receipts (AF USA, July 2026)
Generate + email a donor tax receipt / acknowledgement / confirmation from Bank Recon.
`receipts.py` renders the PDF (reportlab; AF USA wordmark embedded via svglib) in one of
four variants (`receipts.variant_for`): **tax** (Stripe + direct wires/checks — AF issues
the receipt, carries EIN + IRS "no goods or services"), **daf** (grant via a donor-advised
fund — acknowledgement, no deductibility, donor deducted at the fund sponsor), **ack**
(Benevity — donor's tax receipt came from Benevity, so a thank-you only), or **fdn**
(Foundation-type donor account — a plain **CONFIRMATION** + thank-you, NO tax/goods-services/
deductibility language; `variant_for` routes a Foundation account's direct gift here
instead of `tax`, using `account_type` injected on the row by the server from `accounts.type`).
Aggregator deposits / AF India / other processors → None. The derived type is overridable
per gift via `setReceiptType` (`tax|daf|ack|fdn|none`, blank = auto) — surfaced as a **type
dropdown in the Bank Recon Receipt cell** (Auto = inherit from the account; Regenerate to
apply). Handles the "Foundation account, but this one came through a DAF" case. Signed by the trust officer,
Board Chair. Numbers are sequential per year in `app_config`, one series per type
(`AFU-2026-0001` / `AFU-DAF-…` / `AFU-ACK-…` / `AFU-FDN-…`, stable once assigned). RPCs (editor-only):
`generateReceipt` (build → file to the entity's receipts archive `<year>` under
`drive_config.receipts_target(entity)` — AF USA = "Donation Receipts" in the AF USA
shared drive, AF India = "05. 80G Receipts" in Finance — via the runner SA → stamp
`donations.receipt_link` + `receipt_no`) and `sendReceipt` (email the PDF **as
`crm@avantifellowsusa.org`**, cc `grants@`, reply-to `contact@`, stamp
`receipt_sent_at`). `_file_receipt_pdf` overwrites in place only when the existing file
is already in the correct year folder — otherwise it re-creates, so a **Regenerate
migrates** a receipt that was mis-filed to the old Fundraising `05 · Receipts` folder.
Email send = `email_common.send_gmail(..., token_slug=_token_slug(sender))` using the
crm@ mailbox's GCS OAuth token (needs `gmail.send`; the mailbox grants it by re-authing
at `/auth`); guarded off under tests/staging. Filenames match the existing manual
archive: `YYYY-MM-DD_<donor>_$<amount>.pdf` (`_ack` suffix for acknowledgements/DAF,
`_confirmation` for Foundation confirmations). The
Bank Recon rows carry `receipt_variant`/`receipt_link`/`receipt_sent_at` so both views
show Generate → View · Regenerate · Send → ✓ sent · Resend. Tool-generated PDFs carry a
Drive `appProperties {af_receipt:"1"}` marker; Regenerate overwrites in place ONLY a
marked file (else creates fresh) so it can never clobber a manual/back-filled signed receipt.

**Payment-method line + Virtual Office check enrichment.** The receipt's method line is
derived (`receipts._method_label`): Check #n / Wire — <originator> / ACH — <originator>
from the bank record, with a manual override (`donations.receipt_method`, set via the ✎ /
`setReceiptMethod`) always winning. Remote-deposit checks have no payer in the Chase feed,
so `virtual_office.py` (admin `enrichChecks` RPC — dry-run then apply) reads the Virtual
Office check scans with Gemini (`llm_utils.gemini_read_pdf`, cached in `vo_checks`), matches
each to a gift by amount+date, and sets `receipt_method` = "Check #<no> — <payer>" +
`donations.check_scan_link` (a 📄 check link on the Bank Recon row). Idempotent; never
overwrites a manual method. **Undeposited checks** (no matching deposited gift) become a
taggable **pending** row (`platform=Check`, `source=vo-pending:<file_id>`) shown in Bank Recon's
"Checks (pending)" tab — excluded from giving totals + receipts. When the deposit later lands and
the check matches the real gift, the pending row's manual tag is carried onto that gift and the
pending row is deleted (counted once, never double). Folder id in `drive_config.VIRTUAL_OFFICE`.
See [Virtual Office](docs/help/virtual-office-archive.md).

**Stripe bank transfers still clearing (Nov 2026).** `stripe_api_import` also takes a `us_bank_account`
charge while it is `pending` (source `stripe_api-pending`) and, if it later fails, re-marks that row
`stripe_api-failed` + tag `Not a donation` (a failure never seen pending is skipped). The same
`server._is_pending_gift` rule as for checks keeps a pending row out of giving totals, receipts and
the donor portal, and gives it the Bank Recon `pending` status; when it settles, the same
`DON-STRIPE-<id>` row becomes `source=stripe_api` with its tag kept. Runs in the money chain
(`vm/cron/tasks/stripe_pull.sh`, 6-hourly). Bank Recon's Bank deposits view lists these and pending
cheques as childless `pending` rows (`recon_pending.rows`, added in `getReconciliation`).

**One money refresh (`money_refresh.refreshMoneyFeeds`, Nov 2026).** Bank Recon's **↻ Refresh bank,
Stripe & Razorpay** button (admins, both entities) runs the money chain's steps in its order:
`importStripeFC` → `importRazorpayAPI` → `importStripeAPI` → `fidelity_email_import.run` → `chariot_api_import.run` → `reconcile_only.run`. Each step's
stats or `{"error"}` come back separately; a failure is logged with a stack trace and doesn't stop
the rest. The import dialog no longer lists the Stripe / Razorpay "API sync" options (the RPCs stay,
for the connector's finance role). `refreshMoneyFeeds` is in `agent_rpc.OUT`. `receipts._NOISE_TAGS` is now
`constants.NON_DONATION_TAGS`, so a `Not a donation` row can't be receipted.

**Fidelity grant reports from the mailbox (`fidelity_email_import.py`, Nov 2026).** Fidelity Charitable
emails each Grant Details Report (CSV) to owner@example.org inside a Microsoft Purview encryption
envelope. The importer finds new reports (`from:reports@example.com`, last 45 days, report number from the subject),
opens each through the portal's own calls (`retrieve.ashx` → `otp/Send` → passcode read from the same mailbox
with the AF USA mailbox's Gmail token → `otp/verify` → `mail/<itemID>` → attachment), keeps the
CSV in GCS (`imports/fidelity/`) and inserts each grant via `fidelity_csv_import.build_row` as
`DON-FID-<Grant Id>`, `source=fidelity_email:<report no>`, skipping a grant already held. A Chase credit already
tagged to the donor by hand is adopted (one grant, tagged account names the report's donor): the gift takes the
account and the credit's receipt, the credit becomes `Bank-Deposit`; else it is reported (`on_tagged_credit`). A read report is a
`changelog` row (action `fidelity-report`), so each is decrypted once (one passcode email each). One report
per run, oldest first; the rest wait (`waiting`), because a run's second passcode email did not arrive (6 Nov 2026). Money chain:
`vm/cron/tasks/fidelity_pull.sh`, the LAST step (a break in Microsoft's page must not block reconcile), runs
`--reconcile` when it adds gifts. Staging skips it. Rows are platform `Fidelity` → `receipts.variant_for` = `daf`. A blank addressee goes to Anonymous
with the fund's name in `notes` (never auto-matched: fund names repeat). A Chase credit tagged `Individual`, `Institution` or
`Workplace-Match` with an account is itself the gift (`donations_ingest.DIRECT_GIFT_TAGS`): reconcile never makes it a `Bank-Deposit`.

**Chariot gifts from the API (`chariot_api_import.py`, Dec 2026).** Chariot holds AF USA's DAF and
workplace gifts in a Chariot Deposit Account (Column N.A.) and pays them to Chase only on a manual
transfer, which bundles deposits and names no donor. `fetch_donations` reads `GET /v1/donations`
(Bearer key from secret `avanti-crm-chariot` = `{"api_key": …}` or env `CHARIOT_API_KEY`; amounts in
cents; pages by `page_token`). Only `RECEIVED_IN_CHARIOT` becomes a gift: `INCOMING_*` waits, `*_OUTSIDE_CHARIOT`
is never imported (the bank already has it), and a held gift Chariot later marks `CANCELED` makes `run`
return an `error` until it is tagged `Reimbursement`. Rows: `DON-CHARIOT-<id>`, platform `Chariot`,
`source=chariot_api`, insert-only; `bank_ref` = Chariot deposit id, `period_end` = received in Chariot,
`net_amount` = `amount_net` (`Chariot` is in `constants.FEE_PLATFORMS`), `receipt_method` = "<sponsor>
grant" so `receipts.variant_for` gives `daf` (workplace gifts `ack`). Linking: `link_to_chase`, called by
`reconcile_bank_deposits` after Benevity's pass, walks Chariot Chase credits oldest first and gives each
the oldest unlinked whole deposits, received on or before it, whose net sum equals it to the cent; the
date-greedy pass skips Chariot, so a credit nothing adds up to stays childless (Gifts missing). The
Chase words are a guess (`chariot`, `givechariot` in `PLATFORM_BANK_KEYWORDS` and
`BANK_DEPOSIT_KEYWORDS`) until the first transfer shows the real descriptor. Money chain:
`vm/cron/tasks/chariot_pull.sh`, before `reconcile`; also a step of `money_refresh`. No key → `skipped`.
**Off by choice (16 Dec 2026):** the API needs a paid Chariot plan, so there is no key and Chariot credits are tagged by
hand (`view-bank-recon.md`). Before adding a key: the import reads every donation and `link_to_chase` skips a credit
already tagged to a donor, so gifts tagged by hand would count twice; clear those tags first.

**Historical back-fill (`webdb._migrate_receipt_backfill`, July 2026).** The ~80 pre-existing
manual receipts in the Donation Receipts drive were matched to their gifts (reviewed:
HIGH donor-name + tight amount+date; platform/DAF-batch excluded) and recorded in
`data/sources/receipt_backfill.json` (not in git: `gs://avantifellows-avanti-crm/data/sources/`; `links` + `numbers` + per-year `counters`). The
migration idempotently sets `receipt_link` + `receipt_no` and seeds the `receipt_seq_tax_<year>`
counters (raw SQL — `config_set` recurses via `ensure_schema`) so the live generator continues
past the historical block. Those Drive files were renamed to `AFU-YYYY-####_<date>_<donor>_$<amt>`
via the SA (reversible changelog at `qb/receipt_rename_changelog.csv`, gitignored — carries donor
names). File-id URLs are stable across rename, so links stay valid.

### AF India 80G receipts → donations (`india_80g_receipts.py`, Nov 2026)

AF India has no bank feed, so a gift paid by NEFT / RTGS / IMPS / cheque never reached `donations`
until the annual audited load (`india_donor_backfill.py`). In FY27 two receipted individuals
had no grant and no gift and missed the Diwali round.
An 80G receipt is issued only after the money lands, so it is the per-gift record.
Each PDF is parsed once: `receipt_pdf_cache` keys a Drive file by id + md5 and an email attachment
by message id + position + name, and stores only `parse_receipt`'s fields (no PAN, no address).
Re-reading all ~300 PDFs every day took 8 min for nothing new (22 Nov 2026).

- **Sources, merged by receipt number:** PDF attachments in the CRM owner's mailbox (`GMAIL_QUERY`; equant
  copies him on every receipt) + receipt-named PDFs on every shared drive the runner SA sees. On
  11 Nov 2026 ~40% of FY27 receipts were only in email.
- **Parse** (`parse_receipt`, pdfplumber): receipt no, payment + issue date, donor, amount, mode,
  purpose. Never PAN or address.
- **AF-RP… receipts** are Razorpay gifts: stamped onto the matching Razorpay row (`receipt_no`,
  `receipt_link`; same amount, ±10 days, same account) — never a second row.
- **Other receipts** → one `donations` row each, `platform='80G Receipts'`, `source='india_80g_receipts'`,
  id `DON-80G-<receipt no>` (idempotent). Account match: `donations_ingest.match_donation`
  (alias → contact → account), then `_fallback_account` (exactly one account whose distinctive
  name tokens are a subset either way). Unmatched rows are written with no account and show on
  Bank Recon's "80G Receipts" tab (AF India) for tagging with "remember", which adds a `donation_aliases` row.
- **Filing:** a copy goes to `drive_config.RECEIPTS['AF India']` ("05. 80G Receipts", Finance
  drive) › `FY 2026-27` › `AF027 2026-27.pdf`, unless that name is already there; a receipt with no
  account yet goes in `FY 2026-27/Unmatched` and is moved up (same file id, so `receipt_link` holds)
  on the first run after it is tagged. Donor-folder copies are untouched.
- **Report** (CLI dry run; in the money chain via `housekeeping step 80g_receipts`): rows to insert, RP stamps, receipts
  with no account, receipted accounts with **no grant that FY**, email-only receipts, numbering gaps.
- **Scope:** FY 2026-27 on (`MIN_FY`). `india_donor_backfill.plan` skips an (account, FY) that
  already has 80G rows, so the audited total never double-counts the receipts.

    ./venv/bin/python india_80g_receipts.py          # dry run
    ./venv/bin/python india_80g_receipts.py --apply

### Donor Giving page + gift receipts (`donor_portal.py`, `gift_receipts.py`, Nov 2026)

The public, no-login page at `/donor/<token>` (token = `accounts.public_token`, revocable via
`mintDonorToken(regenerate=True)`; `server._account_by_token`) covers **AF USA and AF India**.
`donor_portal.py` owns its routes (`/donor/<t>`, `/donor/<t>/receipt/<did>`), data and HTML;
`server.py` keeps only the token helpers and `_donor_rate_ok`.

The page refuses an archived account, and gifts still match to archived accounts, so
`donor_revive.revive(donation_ids)` (8 Dec 2026) unarchives an account when a gift
(`account_gifts.kind`: gift, match or pending) is dated on or after the day the changelog says it was
archived; no recorded archive date → left alone. Called from both giving webhooks
(`giving._record`, `giving_india`) before the receipt goes, and by the money chain step
`revive_donors` for imports and hand tagging. Logged on the account as `system`.

- `section(aid, entity)` → one organisation's gifts (with matches), pending, `total_str` and
  `matched_str`, from `account_gifts.for_account(..., entity=...)`. INR uses Indian grouping
  (`_inr`: ₹1,52,500). AF India method line = `payment_method` + "80G receipt <no>";
  AF USA = `receipts.derived_method`.
- `sections(acct)` → AF USA then AF India, each only if it has rows; none → the account's
  home entity from its grants (no entity = AF India, as the account page reads it).
- **Two entities = two sections, two totals, never summed across currencies.** Brand and
  footer follow the entities shown (`ORGS`: US 501(c)(3)/EIN; India 12A/80G); both = neutral
  "Avanti Fellows" header and both registration lines.
- `gift_receipts.py` streams a gift's PDF from Drive with the runner SA (`server._drive_svc`):
  `file_id(d)` = the Drive id in `receipt_link` (only `drive.google` links); `has_receipt(d)`
  is stamped on every `account_gifts.for_account` row. Drive failure → 502 + traceback, never
  an empty file. Routes: `/gift-receipt/<did>` (any signed-in user — `server._user`; the account
  page's **Receipt ↗** / **80G ↗** cell, `_giftReceiptCell` in `modules/account_gifts.js`) and the
  donor route above (token must own the gift, entity AF USA/AF India, `account_gifts.counts`).
- PDFs are passed through untouched: nothing reads or stores the PAN/address an 80G receipt
  carries, and no receipt ever gets a public Drive link.
- Tests: `tests/test_donor_portal.py`, `tests/test_donor_portal_india.py`.

### Canonical Drive reference (`drive_config.py`, July 2026)
One module holds every Drive drive-id + folder-id the CRM uses (mirrors `constants.py`'s
"one source of truth"; ships via `./*.py`): `SHARED_DRIVES` (fundraising / af_usa /
finance), `RECEIPTS` per entity + `receipts_target()`, `SHEETS`, `BACKUP_FOLDER`,
`DONORS_PARENT`, and `DONOR_ROOTS` (the reconciled union of the old `webdb.REPOINT` +
`reorg/donor_roots.json` + `reorg/_folder_links.json` (archived to `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/reorg/`) — the folder-link migration and
reorg tooling now read this single map). Import ids from here — never hardcode a literal.

### Same name, different email: a person confirms (`donor_match.py`, Dec 2026)
Importers find a gift's donor by email, then by name (alias, contact, account). A name match alone no
longer credits a person when the gift has an email and the donor has others: `People.differs`. The
gift stays untagged and the match goes in `donations.tag_hint` with `source: "email_differs"`,
`gift_email` and `known_email`; Bank Recon draws it as **Same person? <name>**
(`modules/donor_hints.js`) and the Tag dialog shows both addresses.
- **Emails known for a donor** = `primary_email` + `other_emails` of the contacts on their Individual
  account + the email of any gift tagged to them by hand (`tag_source` `manual*` / `tag_ui*`). So one
  yes or no is remembered, with nothing else to store. `norm_email` folds Gmail dots and `+tags`.
- **The email's own contact beats the name.** `contact_for` prefers a live contact with an Individual
  account, so a twin contact on the employer's account does not take the gift.
- **Never held:** no email on the gift, none known for the donor, or a company's name.
- **Where:** `donations_ingest.match_donation`, `webdb.ensure_individual_accounts` (returns
  `held_to_confirm`), and `mapDonation`'s alias propagation, which skips a `held` gift. A tag a person
  made is never changed. `india_80g_receipts` has no emails to compare and is unaffected.
- A gift held then tagged keeps its own `donor_name`, so "Asha Rao (Pune)" stays off the receipt, and
  `receipt_recipient` matches a contact's account by its whole name.

Tests: `tests/test_donor_match.py`. Learn: `docs/help/how-tag-bank-credit.md`.

### Donor hints on untagged AF USA credits (`donor_hints.py`, Dec 2026)
A Chase credit arrives as a bank memo ("ONLINE DEPOSIT", "FEDWIRE CREDIT VIA: …") that names no
donor. `donor_hints.py` proposes one, with its evidence, and stores it in `donations.tag_hint`
(JSON: `account_id`, `account_name`, `account_type`, `name`, `source`, `how`, `label`, `link`,
`others`, `at`; column added via `_COLUMN_MIGRATIONS`). **Suggestion only:** it never writes
`account_id`, `tag_type` or an alias. Bank Recon (`apps_script/modules/donor_hints.js`,
`_donorHintChip`) shows **Likely: <name>** on the untagged row, in Transactions and Bank deposits;
clicking it calls `_tagFromHint`, which opens the usual Tag dialog with that account picked and
"Suggested from …" in the reason, so a person still presses Tag (`mapDonation`). ↗ opens the
evidence. `getReconciliation` passes `tag_hint` through.

Two sources, in this order of trust:
1. **The accountant's weekly donation report** (Numera / MyStartupCFO, "Donation receipt report"),
   read from the AF USA and org mailboxes with the stored Gmail tokens. `parse_report` reads every
   HTML table by its header (date, bank ref name, donor name, the last Amount column = net),
   including quoted older weeks; copies are de-duplicated.
2. **Virtual Office cheque scans** (`vo_checks`: payer, DAF recommender, amount, cheque date).
   A scan already matched to another credit is skipped, and duplicate scans of one cheque share
   that match.

Matching: exact amount; report row within ±5 days, cheque date 5 days after to 60 days before the
credit; per source only the nearest date, and a tie between two different names is dropped.
`resolve_name` maps the name to a live account: alias → exact name (`donations_ingest._norm`) →
the name of a contact whose account is an Individual → the same words in another order → an
individual's name inside a longer one ("Meera Shah and Kiran Velu Family"), then the same two with
spelling differences (difflib ≥ 0.8). DAF sponsors, aggregators and generic descriptors
(`receipt_registry`, `constants.is_generic_descriptor`) are never a donor. More than one fitting
account means no answer. If the name fits no account the hint carries the bare name ("no account
yet"); if the two sources disagree, `others` lists the other name and the chip turns amber.

**Never-a-donor names.** The team's own exception list, in `app_config` key `donor_hint_never`
(JSON list; seeded with `NEVER_DEFAULT` = Example Charitable Foundation until first edited).
`is_intermediary` treats a name as never-a-donor when a listed name's words appear in it as whole
words. Kept apart from `receipt_registry.DAF_SPONSORS` because that list also words receipts.
Edited by editors through `getDonorHintNever` / `setDonorHintNever` (agent_rpc `OUT`: app only),
from the chip's ✕ or **Settings & cleanup → Never-a-donor names**; saving drops every shown hint
that rests on a listed name. A run also clears a hint whose evidence no longer yields one.

Runs in the `checks` cron chain (`vm/cron/tasks/donor_hints.sh`, after `checks_enrich`, 01:30 and
13:30 UTC) over the last 120 days of untagged credits. `python donor_hints.py` is a dry run;
`--apply` writes; `--no-gmail` skips the report. The rest of the CRM owner's mail is deliberately not
read: matched on amount and date, it named the wrong donor more often than the right one
(measured Dec 2026). Tests: `tests/test_donor_hints.py`. Learn: `docs/help/how-tag-bank-credit.md`.

## Drive integration (folder links + browser)
Each account and grant can carry a **`folder_link`** — a URL pointing to
its folder in the reorganised **AF Fundraising & Comms** shared drive
(`02 · Donors/<donor>/<grant>/…`). Renders as a **📁 Drive folder**
button on the account profile and a **📁 Grant folder** link on the
grant card.

A **Drive view** tab (folder icon in the left menu) provides a navigable
browser of the fundraising drive from inside the CRM
(`getDriveTree` → `renderDrive`), using the runner service account for
auth.

Links are populated by the reorg tool (`reorg/reorg.py wire`), set on the account
edit form, or, for a grant, **edited inline on its page**. Grant-level section links
(`proposal_link`, `budget_link`, `mou_link`, `reports_link`, `kpi_link`)
point at individual docs or section folders. (The KB's doc-dig proposer, `proposeGrantDocs`, that
suggested them from Drive was retired in Dec 2026; `doc_sweep.py` fills them now.) See
the internal DRIVE_REORG doc for the full reorg story.

## Email search (ad-hoc, across every authorized inbox)
A **Search inboxes** page (left nav → Documents) runs a live **Gmail search across
every authorized inbox** and shows the matches in-app — no CLI, no forwarding.
Gmail search syntax (e.g. `from:cisco.com OR to:cisco.com`), a 1y/3y/10y window,
and **1:1 mail is included** (`min_people=1`, unlike the nightly pull's 3+ filter).
- **Engine:** `EmailEngine.search()` loops the per-user OAuth tokens (auto-synced
  from GCS — see [SETUP_GMAIL.md](../SETUP_GMAIL.md)), tags each message with its
  inbox, sorts newest-first, and captures per-inbox errors (a stale token shows as
  an error, not a failure). `gmail_pull.search_messages` returns messages and
  **writes nothing** — it can't clobber the nightly dumps.
- **In-app:** `startEmailSearch` runs it as a **background job** (the pull
  paginates the API and can take ~a minute); `getEmailSearch` polls
  (`renderEmailSearch`). The web RPC is login-gated.
- **External / scripts:** `EmailEngine().search(query, users="all")` or
  `python email_engine.py --search --query "…" [--json]` — needs
  `AVANTI_GCS_BUCKET` + `gcloud` ADC so the tokens sync down. Gmail-only (the
  search is query-based).

## Virtual Office archive (auto-filed checks & documents, July 2026)
AF USA's outsourced finance team — **My Tax Filer** (the whole `mytaxfiler.com` domain) and
**MyStartupCFO**, now **Numera** (`office@example.com` + the whole
`numerafinance.com` domain, Nov 2026) — emails scanned donor **checks** and **documents**. `virtual_office_archive.py` sweeps every authorized inbox
for that correspondence and files each attachment into the AF USA shared-drive folder
**"11 - Virtual Office"** (`drive_config.VIRTUAL_OFFICE`) → `Checks/` + `Documents/`, plus
a `virtual_office_attachments.csv` index (email-chain link + Drive link + body).
- **Idempotent on attachment sha256.** Each uploaded file stores its content hash in Drive
  `appProperties`; every run reads those and skips anything already filed — so a re-run
  never duplicates, and the same check across five inboxes is filed once. (No local state.)
- **Classification** is filename-keyword first (My Tax Filer names files well), a PDF-content
  probe only for uninformative names (`noname`/`scan`), then the subject. The CSV records
  `Classified by` so a human can spot-check; manual fixes go in the module's small
  `OVERRIDE_DOCS` / `DROP_SHAS` maps (each keyed by sha, commented).
- **Reads Gmail** (per-user OAuth, synced from GCS), **writes only that one Drive folder** —
  no CRM table touched. Runs **12-hourly** as the `checks` chain (`vm/cron/tasks/checks_archive.sh`
  → `checks_enrich.sh`: `virtual_office_archive.run(upload=True, since_days=14)` — Sunday's 01:30
  run reads every thread, the others only threads with mail in the last 14 days — then `virtual_office.run` OCRs +
  enriches the matched gifts); CLI dry-run: `python virtual_office_archive.py` (add `--upload` to file).
- **A mailbox it can't read fails loudly** (Nov 2026): `checks_archive.sh` prints each
  `MAILBOX ERROR` and exits 1 (also when no mailbox could be read at all); `chains/checks.sh`
  still runs `checks_enrich`, then fails the chain as `STEP=checks_archive` → healthcheck alert.
  It used to drop `errors` from its log line; no cheque was filed 24 Oct – 5 Nov 2026 unnoticed.
- **Survives a dropped connection** (Nov 2026): every Google API call retries (`RETRIES`); a
  failure inside one mailbox or one upload is recorded and the sweep carries on; the CSV is
  written for whatever uploaded. Each run also re-indexes files it filed that the CSV lacks
  (`_missing_from_index`): the 31 Oct 2026 `ssl.SSLEOFError` died after uploading but before
  writing the CSV, and later runs skipped those files by sha, so the reader never saw them.
- **Pending cheques are never reconcile children** (Nov 2026): `donations_ingest`'s amount-match
  fallback skips `constants.PENDING_SOURCES`. It used to pair a pending cheque under its own
  deposit, flip the deposit to `Bank-Deposit` and clear its donor tag; `virtual_office.run` skips
  `Bank-Deposit` rows, so the cheque stayed pending forever (the $50K Oct 2026 cheque). The
  matcher now also claims such a deposit (`virtual_office._wrongly_flipped`: Chase, `Bank-Deposit`,
  no gift filed under it, no platform keyword in `bank_ref`) and restores its tag from the pending
  cheque, so deposits damaged before the fix heal on the next checks run.

## Admin lists — editable dropdown vocabularies (`list_admin.py`, July 2026)
The controlled vocabularies (grant status, types, categories, …) live in the
**`list_options`** table so an admin edits them without a deploy (**Admin → Lists**,
`renderLists`). One row per option: **`value`** (stable key logic matches — immutable) +
**`label`** (display). Seeded ADD-ONLY from the code `ENUMS` on startup
(`list_admin.seed(ENUMS)`), so code introduces new values but never clobbers an admin edit.
Three tiers (`LIST_META`): **free** (add/relabel/reorder/hide), **mapped** = `grant_status`
(addable, but each option must map to a funnel bucket + probability), **system** (entity /
roles / currency / statuses — relabel/reorder/hide only, value locked).
- **Data-driven funnel.** For `grant_status`, each option carries `funnel_bucket`
  (committed/pipeline/cultivation/out) + `probability` + `out_label`. `_funnel()` (server.py)
  overlays these rows on the code defaults, so `_account_stage` / `_ask_probability` /
  `_is_cultivation` are DERIVED from the list — a status added in the admin page classifies in
  the pipeline with no code change. An `out` status with an `out_label` surfaces as its own
  account chip (that is how **Deprioritized** works — data, not a special case). list_admin
  caches the derived maps; a list edit invalidates the cache.
- **Delivery.** `getFormConfig` + `saveRecord`/`setInlineField` validation read
  `_allowed_values` (code ENUMS ∪ active list values, so a custom value passes and a
  deactivated code value never false-rejects). `webBootstrap` ships `lists` = `{name:
  [{value,label}]}`; the grant page dropdowns (status/type/entity/currency/cadence) read it
  (#10 Phase B) so relabel/reorder/hide take effect there. Admin RPCs: `getLists`,
  `saveListOption`, `setListOptionActive`, `reorderList` (all `_is_admin`-gated).

## Bin
Archived accounts / contacts / grants are hidden, never hard-deleted, and
restorable from the **Bin** view (`getArchived` / `setArchived` → `renderBin`).

## Cash-flow sheet sync (June 2026)
`sheets_pull.py` reads the team's FY26-27 cash-flow Google Sheet (WIP tab) via the
`avanti-service-account` key (Secret Manager) — grid-data read so file **smart-chips
resolve to Drive URLs** (`values.get` only returns chip text). Two consumers:
- `build_model.run_build_finance` pulls the sheet for the **cashflows** table. Replaced each
  run — no duplicates. It used to build **budget_lines** from the "Consolidated Budgets" tab
  as well; that read was **removed 2026-09-16** (see "The Consolidated Budgets sheet is cut
  out" below).
**Grants are NOT sheet-synced.** Grants and grant reporting are DB-managed — created
and edited in the web app (the grant page is the source of truth), with reporting
deadlines added there too. The old `syncGrantsFromSheet` / `syncGrantReporting` cash-flow-
sheet sync was **removed 2026-07** (grant flexibility, cost centre, FY amounts, doc
links, cadence — all edited on the grant now).

**Reporting timelines + recurrence (`reporting_timelines`).** One row per obligation
(`report_type` free text, `report_format`, single `deadline`, `status`), hung off a grant
(account resolved from it) or an account directly. `addReporting` makes one; **`addReportingSeries`**
fans a recurring obligation into N dated rows in a single call (frequency ∈
one-off/monthly/quarterly/half-yearly/annual + a `start` and either a `count` or an `end`; capped at
`_REPORTING_SERIES_MAX`=60; occurrences anchored to the original start day via `_add_months`, so a
month-end series doesn't drift). Every row in a fan-out shares a **`series_id`** (added 2026-07 via
`_COLUMN_MIGRATIONS`); `updateReportingSeries` edits type/format across the whole series and
`deleteReportingSeries` removes it (`scope` = `all` or `future`-only, keeping already-filed history).
Each occurrence stays its own dated row, so per-period *mark done* and the deadline−`REPORTING_LEAD_DAYS`
(14d) nudge in `_reporting_items` are unchanged. UI: `_reportingCard` + `_openReportingForm`
(Frequency dropdown + recurrence bound; ↻ marks series rows).
**Input flags (Oct 2026, `reporting_inputs.py`):** `needs_program` / `needs_finance` (TEXT "1"/"") say
which teams a report needs input from. `needs_program` adds the grant's `ops_poc` as a co-owner of the
report task (`reporting_inputs.owners`); `needs_finance` is only a label on the FR owner's task
(Finance aren't CRM users). Still one task per report. Set via `setReportingInputs(target, program,
finance, series)` — one row, or every row of a `series_id`. A utilisation-certificate `report_type`
(`reporting_inputs.is_uc`: "UC" / "Utili[sz]ation" / "Financ") starts with `needs_finance="1"` on add
(`defaults()`), and the form pre-ticks it with the same regex.

## Budgets (grant cards + drawer, expense-head tagging — July 2026)
> **Planning a budget/cost-centre feature? Read the internal BUDGET-APP-INTEGRATION doc
> first.** It maps every CRM↔budget-app crossing, flags that the two inbound feeds
> (`cost_centre_budgets`, `budget_projection`) are still **hand-exported CSVs** whose freshness is a
> human step, documents the new token-auth `/api/v1/donor-centres` percentage endpoint (and the
> "never renormalise `pct_of_donor`" trap), and lists what's blocked on the CTO.

### The projection carries its twelve months (2026-09-16)

`budget_projection` stored `amount_inr` — the ANNUAL figure — and nothing else, while the feed
served the 12 monthly columns all along and `budget_api.normalise_rows` had always parsed them into
`m_apr..m_mar` for `derive_allocations`. They were then dropped on the floor, so any question
narrower than the year had to be **pro-rated**: JNV PMU's ₹91.3 L of untagged Sep–Mar spend in the
15 Sep reconciliation was 56% of the year applied to ₹1.63 cr, not a figure anyone could look up.

They are persisted now (`webdb.MONTH_COLS`, shared with `grant_allocations` — two lists that must
agree are one list; `ALLOC_MONTH_COLS` is kept as an alias). Added to `_COLUMN_MIGRATIONS` as well as
the DDL, because `CREATE TABLE IF NOT EXISTS` does not ALTER the table already on prod.

`server._proj_remaining(entry)` read what of a grant's projection was still ahead (the grant page's
old projection card, "Sep–Mar still ahead"). It went with `getGrantProjection` on 19 Dec 2026: the
card was replaced by *Budget and utilisation* on 18 Dec and nothing else called either. The monthly
columns stay, in `_projection_grant_index` (`months`).

### The Consolidated Budgets sheet is cut out (2026-09-16)

The "Consolidated Budgets" tab was the FY2026-27 **budgeting input** and was **locked on 31 March
2026**. `build_model` re-read it nightly into `budget_lines` and `budget_feed` shipped those rows to
the budget app as each grant's **Committed**, so six months on, a frozen March snapshot was being
presented as the CRM's live assertion of what each donor had committed — 21 of 44 committed grants
disagreed with the budget app and 13 carried **₹3.81 cr more Committed than the CRM had funds for**.
Rule 2 of the budget-app contract gives line items to the budget app. So:

- **`build_model` no longer reads the tab.** `_load_budget_lines` / `clean_budget_lines` /
  `BUDGET_LINE_COLS` are deleted, not flag-gated — there is no way to switch the re-read back on.
- **`budget_feed` no longer ships `line_items`.** Safe on the far side, and checked rather than
  assumed: `af_budget_app db/import_crm.go` ingests line items insert-or-update with **no delete**,
  then recomputes each grant's `committed_amount` from the rows it already holds. So the budget app
  keeps its own line items and the CRM stops overwriting them. Corollary: **the 13 over-committed
  grants do not self-heal** — they need zeroing budget-side (list 1a of the 15 Sep reconciliation).
- **`budget_lines` stays, frozen.** `webdb._migrate_freeze_budget_lines` adds `source` and stamps
  every row `sheet-fy27-lock` (`webdb.BUDGET_LINES_FROZEN_SOURCE`). It is still the record of what FR
  authored for FY27; the Budgets view banners it as a 31-Mar-2026 snapshot so nobody reads it as
  today's commitment.
- **The committed-budget check moved with it** (a gate until 2026-09-29, a flag since). `grant_guards.budget_codes` reads `grant_allocations`
  (the budget app's own line items, refreshed nightly) and falls back to the frozen sheet only where
  nothing has been ingested. Measured on prod 16 Sep: of 56 committed AF-India grants the frozen
  sheet knows **37**, the budget app knows **44**. (`server._budget_codes`, the retired KB
  checklist's advisory `in_mis`, delegated to the same function until Dec 2026.)
  **The fallback's semantics matter:** a source that cannot be READ returns `None` and disables the
  rule ("can't tell"); an empty or absent one returns an empty set and the gate FIRES. Collapsing
  those two would silently switch the gate off the first time an ingest produced no rows.

The **Finance → Budgets** view (`renderBudgets` → `listBudgetLines` + `getExpenseHeads`) over the
frozen donor budgets (`budget_lines` — the sheet's **"Consolidated Budgets"** tab as it stood on
31 Mar 2026, parquet → SQLite; amounts INR). Two pivots (`window._budView`): **By grant** (default) is a
**grid of grant cards** (`_budCards`) — total + Q1-Q4 + donor/owner + the projection ⚠ flag; clicking a
card opens **`_budOpenGrant`**, a drawer with that grant's line table (line · editable head-tag · Total ·
Q1-Q4 · P/NP · owner). **By line item** (head → grant → line items) stays the client-side 3-level tree
that `_budDraw` builds (`window._budExp` tracks expanded nodes). Search + a reconciliation dropdown filter
both views (`_budFilter`); CSV of the flat rows. The line-mode tree is a wide table in an `overflow-x-auto`
wrapper, `whitespace-nowrap` cells (no
column wrap). Amounts stay **read-only** (edit in the Budget app); viewer-readable (`_READ_OK`).

**Expense-head tagging** (replaces the old messy *Avanti Line Items* "cost head"): each raw line
(`line_item_for_mis_reporting`) maps to one of the 24 canonical heads via `expense_head_map`
(`source_value` = the raw line text, so a tag applies across every grant using that line). A keyword
fuzzy pass seeds it — `_fuzzy_expense_head` (rules in `_EHM_RULES`, `personnel_non_personnel` hint,
unmatched Non-Personnel left `''` = unmapped) via `_seed_expense_head_map` (never overwrites a
`source='manual'` row). `listBudgetLines` attaches `canonical_head`/`head_confidence`/`head_source`;
the leaf rows show an inline dropdown (`setExpenseHeadTag` RPC → `source='manual'`, sticky; amber ●
marks unmapped / low-confidence-fuzzy). `getExpenseHeads` feeds the dropdown.

### Budget-Dashboard projection + reconciliation (July 2026)
The Budget Dashboard's cost-centre **`export.csv`** (`?view=projection|annual` — identical output) is a
**monthly, per-line** allocation: one row per *cost centre × expense head × line item × employee ×
grant*, already tagged with the grant code (= `grants.grant_id`) and one of **24 canonical expense
heads**. It totals ≈₹44M for FY26-27 — **not** the ≈₹532M annual cost-centre budget, so it does **not**
feed `cost_centre_budgets`; it's a separate, additive layer. It loads into the **`budget_projection`**
SQLite table (`webdb.replace_budget_projection`, wholesale per FY) via `refresh_budget_projection`,
whose fetch lives in **`budget_api.py`** (Sept 2026): a token-authed live pull from the budget app
first, the `data/sources/` dump as the fallback — the dashboard's own export is behind Google OAuth
and the VM is headless, so the dump needed a human, which is why it went stale. **The endpoint went
live 2026-09-08**: `GET /api/v1/projection.csv?fy=…` with the budget app's own API key
(`AVANTI_BUDGET_READ_TOKEN` — *not* the outbound feed's `AVANTI_BUDGET_API_TOKEN`, which it rejects).
`python budget_api.py --probe` checks both live feeds from the VM. The same module now also pulls the
**annual** cost-centre budgets (`GET /api/v1/cost-centres.csv` → `cost_centre_budgets`, ask #1), so
`refresh_cost_centre_budgets` has the same live-first/CSV-fallback shape. Three modes: `api` (live first, CSV fallback — the ↻ button), `api-only`
(the nightly `/admin/refresh` hook; re-reading an unchanged CSV there would only restamp a stale
dump as fresh) and `csv` (boot + the empty-table bootstrap, which must stay offline because
`deploy.sh` health-gates `/healthz`). A payload that is empty, shapeless or all-zero is **refused**
(`budget_api._usable`) — the ingest deletes the FY's rows first, so failing safe means the previous
projection survives. Every ingest records its `source`, and `getProjectionStatus` reports it with an
age: the Budgets header and the grant card show "Live pull · 2h ago" or "⚠ Hand-exported dump ·
28 days old", and the refresh toast names the source it actually got. Lean, query-driven columns: the cost-centre
metadata the export now carries (business_unit / department / budget_owner) is kept so the layer is
self-describing and groupable by department; af_id / DLI / FC-NFC are dropped (FC/NFC is junk — real
FC/NFC lives in the source's *Donor Account* column).

`_projection_grant_index` (cached) is the single engine: per grant it computes the allocation **by
expense head** and **by cost centre**, plus **reconciliation flags** against the grant's CRM
`cost_centre` tag (**the CRM is source of truth — the projection is never adopted, only checked**):
*absent-from-projection* (grant has a `budget_lines` row but no projection allocation — 8 today),
*forward mismatch* (projection funds a **physical** centre — `_cc_is_physical` via `_cc_geo` — the grant
isn't tagged to), *inverse* (grant tagged to a physical centre with zero projection spend). Only
physical/program centres are reconciled: the projection spreads shared-service cost (Finance/HR/Tech/…)
across every grant, so checking those flags ~all of them (31/34) — noise. Consumed by `listBudgetLines` (per-line flag fields → the **⚠** chip + **Reconciliation** filter in the Budgets view).
It is re-ingested by the nightly pull (`budget_api.nightly_refresh`); there is no button.
Magnitude checks (allocation-vs-commitment) and %-of-line checks were **dropped** — the projection isn't
a clean fraction of commitment (per-grant ratio 10–33×) and the % column already sums to 100 everywhere.
The donor line-item → canonical-head mapping (plan §2–3) shipped in the **Budgets** module below.

## Grant budget and utilisation (`budget_utilisation.py` — Dec 2026)
The grant page's **Budget and utilisation** section (`apps_script/modules/grant_budget.js`,
`_grantBudgetHtml`, section key `funds`) sets the grant's own budget (the CRM's `fyNN_amount` +
`fyNN_carry`) against **actuals** (Tally, to the last closed month) and the **year-end** figure (actuals +
the Budget app's projection for the open months), per grant, per donor line item (`v_grant_line.funds` as
the line budget) and per expense head (`v_spend_line.category`). The Budget app's board budget is not
used (Akshay, 18 Dec 2026). The **Line items** columns (Akshay, 22 Dec 2026): Committed Budget
(`funds`), Actuals (till the pull's `actuals_through`, with `months_closed` of 12 and the FY under it),
Projections, their sum, the sum less Committed Budget (signed, over is positive), and % Overspend /
Underspend in words (`_gbVarCell`). Red and the words both follow `_gbOver`, the rounded %.
The **Total** row is the pull's grant totals, not the rows added up. Until 22 Dec 2026
the Budget app's `v_grant_line` put the grant-level spend on both rows of a grant with two grant-level
rows, so the rows came to more than the grant spent. That is fixed there; as a safeguard, a note still
shows when the two differ by more than rounding.

**Where it comes from.** Actuals are not on the budget app's token API, and the Avanti Budget connector
that has them needs a Google sign-in through Claude. So a Claude scheduled task on the maintainer's Mac
(`budget-utilisation-pull`, 08:20 daily; its files live on that Mac, not in git) runs three read-only
SQL queries on the connector, writes one text file, validates it with `budget_utilisation.py --check`
(taken from `origin/main`) and copies it to `/data/budget_exports/grant_utilisation_fy<FY>.txt`. The VM's
`committed_pickup.sh` (03:15, 05:15, 08:15, 12:15 UTC) loads it with `--pickup` (md5-gated; unchanged costs one hash).

**Integrity.** The file is copied out of a tool result by a model, so each section (`@grants`, `@lines`,
`@heads`) carries the connector's own row count and md5 over its rows; a mismatch, a missing section or an
unreadable header REFUSES the file loudly and keeps the previous snapshot. The actuals cut-off is not a
field anywhere: it is read from the connector's column name (`actuals_apr_oct` → through 2026-10, 7 of 12
months), so it moves by itself when finance closes a month.

**Storage and reads.** One JSON snapshot in `app_config` (`budget_util:<fy>`), replaced whole. `for_grant(code)`
matches the CRM grant code to the connector's `crm_code` and returns `found`, actuals, projection, lines and
expense heads; `getGrantFull.budget` carries it and `getGrantBudget(grant_id)` is the read RPC. A grant
not in the pull (`found: false`) keeps the hand-entered `utilised_amount` / `utilised_as_of`
(grant_mou_utilised.py). FY is a constant to bump each April with the Mac task.

**Giving's Utilised (19 Dec 2026).** `getPipeline` builds `utilised_context()` ONCE per request (the
pulled grants by CRM code, the pull's year `fy_year()`, the actuals cut-off) and puts
`utilised(g, _funds_available, ctx)` on every grant row: `utilised_source` (`budget_app` / `hand` /
''), `utilised_spent`, `utilised_through` (the pull's last closed month, else the hand as-of date) and
`utilised_year` / `_base` / `_pct`. A grant the pull carries reads actuals ÷ funds available for the
pull's year, rounded halves-up like `grant_budget.js` `_gbPct`; one it does not (the same match as
`for_grant`'s `found`) falls back to `grant_mou_utilised.view`. Until then Giving read the hand-entered
field for every grant, so Giving and the grant page could disagree. The Giving sheet shows it in a
grant row's hover (`giving_sheet.js` `_shUtilTip`); the raw `utilised_amount` / `utilised_as_of` still
ride the row as the editable fields.

**Committed line budgets (18 Dec 2026).** The same load writes each donor line's funds into
`grant_allocations` as the `Committed` measure (`committed_rows`, `source='connector'`, keyed on the CRM
code, lines with no funds left out), which Giving's *Budget mismatch* / *Under-allocated* flags compare
against CRM funds. It replaced a one-time hand export that had gone two months stale. A file whose lines
carry no funds at all is refused, so a bad pull cannot blank the measure; `--check` on the Mac refuses it too.

**FR's check against the MoU.** The record of what a donor committed to is the signed MoU or grant
document, not the Budget app (Akshay, 18 Dec 2026). So FR checks each grant's pulled line budgets against
that document on the grant page (`_gbCheckHtml`) and records a verdict with `setGrantBudgetCheck`:
**matches**, **differs** (with a note of what) or **no document** (the pulled figures stand). Stored in
`grant_budget_checks` (one row per grant, created on first use, history in the change log) with a
fingerprint of the lines it was given on, so a later change in the Budget app reads **changed since the
check**. `compliance.flags` raises it in the *budget* family: *Line budget not checked* (info, so ~50 grants
do not turn amber at once; info stays out of the issue counts, so the grant page's box is where it shows), *Line budget differs from MoU* and *Line budget changed since FR check* (amber).
The chat connector cannot set it (`agent_permissions.NEVER`): it is FR's own attestation.

## Grant line-item budgets (`grant_allocations` — Sept 2026)
The budget app's **second** inbound feed, and a different export from the projection above: grain is
**grant × line item × measure**, no cost centre and no expense head. Three measures per line —
`Committed` / `Allocated - Budget` / `Allocated - Projection` — each with an annual figure and the
12-month Apr–Mar split (`m_apr`…`m_mar`, fiscal order, same convention as `budget_feed._MONTH_COLS`).
**Two of the three measures are live (2026-09-15), derived from the projection feed:** every
grant-tagged projection row carries its donor line item (`DLI`, now stored as `budget_projection.dli`),
so `?view=budget` summed by grant × DLI *is* `Allocated - Budget` and `?view=projection` *is*
`Allocated - Projection` (tie to the hand export to the rupee). `budget_api.refresh_allocations_live`
fetches both views (both or nothing), `derive_allocations` sums annual + the 12 months, and
`webdb.replace_grant_allocations(..., measures=[…])` rewrites only those two measures with
`source='api'` — nightly via `/admin/refresh` and post-boot, with the other two feeds.
**`Committed` has no token endpoint.** Since 18 Dec 2026 it comes from the daily Budget connector pull
(`budget_utilisation.committed_rows`, `source='connector'`; previous section), and FR checks it against
each grant's MoU. Until then it was a one-time hand export (`--allocations`, `--allocations-pickup`),
retired with its loader, its cron step and the per-grant reader `grant_allocations()`, whose card left the
grant page the same day. The table is therefore **mixed by design** (connector Committed + api Allocated);
boot never touches it. Fail-safe: a payload with no `DLI` on any row is refused (it would collapse every
grant into one line), and one view failing writes neither measure. It now feeds only the Giving page's
Budget flags (`grant_budget_flags`) and `grant_guards.budget_codes`.
Joined on `grant_code`, case-insensitively (the budget app never sees `grant_id`).

**It is NOT merged into `budget_lines` and must not be.** That table is the FR-authored *Consolidated
Budgets* sheet — the CRM's own assertion, and the source of the **outbound** feed. This is the budget
app's assertion of the same thing and the two disagree: on the first export all 38 sheet codes were
present plus **8 the sheet has never carried** (₹85M, `ACX-ALM` alone ₹60.4M), and of the 38 shared
codes **26 matched to the rupee and 12 did not** (`AFU-MIRROR` ₹27.9M vs ₹4.55M; `SMX-NOD` exactly
double). Same posture as `budget_projection`: shown and compared, never adopted. Details are in the
internal BUDGET-APP-INTEGRATION doc.

`budget_api.reconcile_allocations(fy)` (CLI: `--reconcile`) answers the operational question — which
grants and donors the **budget app** is missing. It scopes "should be there" to `budget_feed`'s own
filter (live, AF India, Approved/Signed) rather than re-deriving *committed*, flags whose donor is
absent too, and lists budget-side codes with no CRM counterpart.

## Budget-tool grant feed (`GET /api/budget/grants` — July 2026)
The one **outbound** integration: a read-only, machine-to-machine JSON feed of the live
**AF-India Approved/Signed** grants for the Budget app's "Refresh Donors" pull (CRM → budget,
one direction; the CRM owns donor/grant identity + the FR-authored grant budget, the budget
tool owns finance's tagging + utilization). Logic in **`budget_feed.py`**; `server.py` holds
only the thin route + an `_is_public` exemption. Per grant: stable join keys (`crm_grant_id`
= `grants.grant_id`, `crm_account_id` resolved via the account *name*), status/entity/currency,
`cost_centres` as a JSON array (comma-containing CC names extracted whole against
`cost_centre_budgets` — never re-split the string), non-empty `fyXX` amounts (rupees), and
`line_items` from `budget_lines` with **12 explicit monthly figures Apr–Mar** (the monthly
sheet columns are back in `BUDGET_LINE_COLS` for this; all-zero months ship as `[]`, and the
budget tool ingests months as-is — no spreading on either side). Auth mirrors `/admin/refresh`:
shared bearer token `AVANTI_BUDGET_API_TOKEN` (Secret Manager `avanti-budget-api-token`),
fail-closed in prod. Contract doc: `budget_poc/docs/todo/CRM_INTEGRATION_PLAN.md`.
Not yet carried (awaits the Grants-form grant-budget build): per-line-item cost centres and
`utilization_cadence` (shipped as `""`/`null`).

## Calendar invites (June 2026)
`server.sendCalendarInvite` — a general "send a meeting from the CRM" module: the
signed-in user creates an event on **their own** Google calendar and invites attendees
(team initials resolved to emails, or any address). Needs the `calendar.events` scope,
added to `GMAIL_SCOPES` (**per-user consent** at `/auth`; gated on the token's *actual*
granted scopes). Grant page → **📅 Send invite** prefills ops + FR POC; records a
`grant_meetings` row. Reusable `_meetInvite` modal in `Preview.html`.

## Comms engagement (June 2026)
A **Comms** tab per account: AI-classified comms *opportunities* (visits, fireside chats, events,
student-success stories) from the L3 timeline (email + Discord). `detectCommsEngagements` (Gemini)
upserts `comms_engagements` rows — idempotent: AI `Suggested` rows regenerate each run, human
confirmed/edited/dismissed rows stick. Each row records the triggering message (`source_text` +
Gmail `source_link`) so a tile expands to show what it was classified from; low-confidence items
phrase their suggestion as a question. Meetings are *excluded* (they live on the Activity tab via
`grant_meetings` + `dismissed`). `getCommsEngagements` (read) hides Dismissed; `CommsEngagements` is
a saveRecord entity. Wired into the nightly cron.

**The grid** (`renderCommsGrid`, nav COMMS → Plan & deliverables) — Aug 2026, and it **replaced two
boards** (the old `renderCommsAll`/`getCommsBoard` engagements board and the first plan board; both
are deleted, and their route keys redirect here). One `_renderListView` over `getCommsGrid`, where
every row is a `comms_engagements` row and every **committed** grant (Approved/Signed — 55 on prod;
`scope='pipeline'` adds ~23 more, and the 67 Qualified leads stay out) with nothing planned gets a
synthetic `kind='blank'` row: an empty row is the prompt to plan something, an absent one says
nothing. Tabs: This quarter / Overdue / All planned / Nothing planned / Needs review / Has rules /
Done / All.

**Filters** cover donor (a `type:'multi'` pill, 50+ values), owner, FR POC, deliverable type,
quarter, **due-between**, status, donor engagement, source (plan/ai/manual), core-donor, has-rules and
Mine — plus an `addButton` so a deliverable can be created for any donor, not just one whose grant
happens to be blank (that gap is what made the first cut feel like it had no "add"). `type:'daterange'`
is a NEW generic filter kind added to `_renderListView` for this (two date inputs, either side
optional, one chip, state persisted like the rest) — reusable by any list view with a date column.
`comms_type` gained the deliverable vocabulary (SM post, press release, report, student story, …)
on top of the AI's moment types; it's a `list_admin` free-tier list, so the team extends it in
Settings without a deploy. Donor/Type/Engagement render as inline `type:'multi'` pills; the rest live
in the popover.

**Layout, learned the hard way.** Ten columns of editable controls do not fit an auto-layout table: a
`<select>` sizes to its widest option ("Partnership announcement", full team names) and a permanent
`<input type=date>` renders "dd/mm/yyyy" plus a calendar button in every row, which together pushed
the table ~300px past the viewport and buried Status and Type in horizontal scroll. Three fixes, all
reusable: `#cg_tbl{table-layout:fixed}` with per-column widths (CSS is the only thing that shrinks a
select — a max-width wrapper does nothing); `_inlineDateCell`, a compact date cell that shows
`dd/mm/yyyy` text and swaps in the picker on click (use it in any dense table); and
`cfg.splitToolbar`, which puts a view's tabs on their own row so eight tabs plus a search box plus
three pills plus Filters plus CSV stop wrapping into each other.

**It's editable like a spreadsheet**, because that's what the comms team is coming from: every cell
is an inline editor (`_inlineSel`/`_inlineSelKV`/`_inlineDate`/`_inlineText`) saving through
`setInlineField` under the `commseng` kind, plus Tab/arrow/Enter cell navigation (`_commsGridKeys`),
"+ plan a deliverable" turning a blank row into a real one (`_commsAddRow` → `saveRecord`), and
bulk-apply over a row selection (owner / quarter / due date / mark done) as the safe stand-in for
drag-fill. Two traps worth remembering: the owner dropdown's options ship **in the RPC payload** and
are read at *render* time — an option list built at config time is empty when the fetch returns, and
an empty `<select>` silently CLEARS the field it was meant to set; and the grid's table id is
`cg_tbl` (the engine names it `<key>_tbl`).

## Donor Files (July 2026)

A per-file index of every donor Drive document, surfaced as the **Documents → Donor Files** list view
(`renderDonorFiles` → `_renderListView`, `listDonorFiles` RPC). One web-owned table `donor_files`
(`HUMAN_DDL`, so the nightly refresh never clobbers the human classification columns). Each row: donor +
acc_id (from the Drive folder), grant_id/grant_source (CRM FY-match), fy/fy_source, type_section,
file_type (mime bucket), a Gemini `description`, `drive_url`, `orig_path`, plus editable
`review_status`/`tag`/`notes`. A derived `match` label (Matched / Needs-review / No-CRM-grant) drives a
filter without being stored.

Inline reclassify+tag via the standard `setInlineField` path (kind `donorfile`; grant/FY/type/review/tag
are free-vocab, fed by the managed lists `donor_file_type` / `donor_file_status`, pick-or-type like #295 —
not hard enums). Editing is a **classification layer only** — it never moves the Drive file or touches the
grant record.

**Data build (out of app):** `reorg/file-dumps/` — `file_index.sqlite` (durable index; `file_cache` =
Drive+Gemini outputs, `file_index` = CRM-aligned rows) built by `all_donors_dump.py` + the parallel
`run_fleet.py`/`desc_worker.py`. `seed_donor_files.py` turns that into `donor_files.parquet`; on prod
`webdb._seed_donor_files()` restores it when the table is empty, and `export_donor_files_to_parquet()`
snapshots edits back (the `team.parquet` durability pattern). Admin RPC `seedDonorFiles` is the one-time
populate. Hourly incremental sync (`reorg/file-dumps/refresh_live.py`, cron `vm/cron/tasks/donor_files_sync.sh`):
`files.list` by modifiedTime under the donor shared-drive → insert-only-new (never clobbers human edits) →
classify (folder→donor, path→FY/section via reorg.classify_section/year_label, CRM grant match, Gemini
description) → watermark in a `_dfsync` list_options row, cost-capped at 200/run.

**Typing / confidence (July 2026, `donor_file_classify.py` + `reorg.classify_section`).** Three
compounding defects made a laptop invoice (`avanti 11 laptop bill.pdf`, description: *"tax invoice
… for 11 Lenovo Laptops"*) store as `Agreement / Grant Letter`: (1) the description — the only
signal that knows what the document is — played no part in typing; (2) `classify_section` flattened
`path + name` into ONE haystack, so the ancestor folder `MoUs and FY docs` outvoted the leaf folder
`Laptop and chromebook shipments` and the filename; (3) `"bill"` was missing from the receipts
vocabulary, so it fell through to the MoU rule — while its sibling `71 laptop courier invoice.pdf`
matched `"invoice"` and filed correctly. `classify_section` now evaluates tiers **filename →
containing folder → ancestors** (`_path_tiers`), marks an ancestor-only decision `low` with the
reason, and matches keywords on **word boundaries with optional plural** (`_kw_re`) — a plain
substring let `"uc"` fire inside "produce" and would make a bare `"bill"` match the donor *Bill &
Melinda Example Global Foundation*. The image/video extension fallback moved OUT of the per-tier battery
(firing it on the filename tier would type every photo from its name alone) and runs once, after
all tiers miss, against the whole path. `donor_file_classify.reclassify` re-runs this over existing
rows, consults `type_from_description` (deterministic anchored phrases, no LLM — the description is
already paid for) wherever the path is inconclusive, and applies `_TYPE_OVERRIDES` for Utilization
Certificate, which reorg's section vocabulary structurally cannot produce; media files are exempt
from that override because a classroom photo in a `Fund utilisation certificate` folder is a photo.
`_path_tiers` offers ancestors **deepest-first, one segment at a time** (in
`.../Utilization, Reporting, 80G/Invoices/Books/JNV Sampleville.pdf` the nearest meaningful folder is
`Invoices`, and a grandparent listing three things must not outrank it) and **strips the leading donor
segment** — a donor's name is never evidence about a document, or *Bill & Melinda Example Global Foundation*
matches the `bill` keyword and an *Impact Foundation* turns its whole folder into Reporting.
`_override_tiered` runs the same tiers, and `reclassify` takes whichever of override/section is more
confident (ties to the override) so an ancestor `Consultant Invoices` folder can't retype
`TML addendum AF signed.pdf`. **`Invoice / Bill`** is a distinct type from `Receipt / 80G / 10BE`:
80G/10BE are receipts issued TO donors, a vendor bill is expense evidence, and the donor-facing
phrases are ordered first in `_TYPE_OVERRIDES` so a `Form 10BE` is never captured as an invoice.
That folder-level rule is what types the ~80 numbered PDFs (`881.pdf` … `901.pdf`) sitting in
`Laptop and chromebook shipments` — the folder always knew; no vocabulary had a word for shipments.
**`Govt MoU / Permission`** separates government-side paperwork (state/NVS MoUs, school permission
letters, govt circulars) from the donor's own grant agreement — decided by `govt_doc_type()` on the
FILENAME only, because `Permissions & Agreements` / `MoU + Govt permission` folders hold both kinds,
and excluded for `csr`/`grant agreement` names so a donor agreement naming its school (`Sample CSR Grant
Agreement_JNV Coaching`) stays donor-side. A loose folder/description rule matched 180 files; the
filename rule matches 13, all correct. `reclassify(min_confidence=)` (default `medium`) gates which
retypes are WRITTEN — a low verdict is a guess, so it is held and only `confidence`/`class_note` are
stamped, putting the row in the review queue instead of overwriting a legible type.
`confidence`/`class_note` are persisted (`_COLUMN_MIGRATIONS`) and surfaced as a Conf pill in both
views (`_dfConfPill`) plus a `?` badge + a
"Type confidence" filter — the classifier always computed them and the seed threw them away, so a
fallback guess looked identical to a certain match. **Human work is protected via the changelog**,
not `updated_by`: `setInlineField` leaves `updated_by='seed'` on donor_files, so any file with an
`inline-edit`/`dup-*` entry is skipped. `refresh_live.py` applies the same description fallback +
override so hourly arrivals carry the same confidence data. RPCs `previewReclassifyFiles` /
`reclassifyDonorFiles` (admin). Measured on the live snapshot: 1,260 of 6,695 retyped (4,730 high / 453 medium /
1,512 low — the low set IS the review queue), of which 347 become `Invoice / Bill`.

**Duplicate files (July 2026, `donor_file_dupes.py`).** The table holds one row per immutable Drive
`file_id`, so it has no duplicate rows — the duplication is in Drive (the same document filed several
times), and inline retagging cannot create rows. The module groups a donor's document rows on a
conservative key (extension, `Copy of ` prefix, ` (n)` suffix and case stripped — punctuation
deliberately NOT normalized, unlike a search key) and classifies each non-keeper: `exact-path` /
`numeric-suffix` / `copy-marked` are auto-marked; `copy-marked-other-folder` and `same-name` are
review-only; `format-pair` (same stem, different extension) is never a duplicate and a split pair only
yields a *move suggestion*. The two never-mark tiers exist because the false positives are real
documents — one grant-request letter filename across three FY folders, one proposal template under two
states, a `.docx`/`.pdf` draft+signed pair. Keeper = richest tagging (real grant > FY > type >
not-copy-named > shallowest path > file_id, so it's deterministic), and it **inherits only the fields it
was missing** from the copies before they're marked. Marking writes the existing inline-edit fields —
`review_status` = `Duplicate — delete` / `Keep (canonical)` (both on the `donor_file_status` list) and
`tag` = `dup-of:<keeper>` — then re-snapshots the parquet. **CRM-only: Drive is never touched.** Both
Donor Files views hide marked copies by default behind a **Duplicates** button (the list view via the
engine's `whenOff` default-on filter). RPCs `previewDuplicateFiles` (dry run) / `markDuplicateFiles`
(admin, apply), per-donor by design. Images and OS junk (`.DS_Store`) are excluded from the queue and
reported by `photo_report` / `junk_rows`. Deferred because they are Drive *writes*: co-locating split
format-pairs, and consolidating photos into one FY-organised folder.

## No in-app chat (removed 21 Dec 2026)
The CRM had a floating 💬 assistant and an **AI Chat** top-bar button (`assistantChat` → `helpChat` over
the Learn pages, or `donorChat` over a donor's KB), plus a **Chat** card on the KB page (`donorChat`,
with `scanDriveDir` / `ingestDriveFiles` to read more Drive files on request). The buttons, the panel,
the KB chat card and `donorChat` / `scanDriveDir` / `ingestDriveFiles` were removed because everyone
on the team has Claude with the Avanti connector, which reads the same records and can write through
`crm_call`. `assistantChat` and `helpChat` (with `help_passages.py`) stay on the server with no UI
caller, for the separate work that re-grounds the assistant's donor answers on CRM data; until then a
donor-named question is answered from the help docs with the account named. What stayed besides: the Learn pages and their semantic search (`searchHelp`
over the shared embedding index `_embed_docs`/`_embed_query`/`_cos`, `text-embedding-004`,
content-hash cache in `help_embeddings.json`, falling back to the client's keyword ranker when
Gemini is off), and `appendDonorKBFact` (a manual KB note). The `donor_chat` table is kept, unread.
Don't rebuild a chat in the CRM: point people at the connector.

## Discord: on-demand only (July 2026, PR-D1)
**The CRM makes no automated Discord writes.** The grant committed/signed alert
(`_notify_grant_status_change`), the nightly team "Today's priorities" post, the per-owner
priority DMs, and the pipeline-failure DM were all removed (the whole `notify.py` module is
gone). The one remaining primitive is `server._post_discord_channel(channel_id, message)` —
a fire-and-forget post to a channel/thread, called only when a human triggers it (suppressed
on staging/pytest). The message composers (`priorities.py`, `owner_summary.py`) are kept as
raw material for a future *configurable* on-demand message (PR-D2). The pipeline's failure
signal moves off Discord (PR-4A).

---

### Where data lives
The team's records are in `crm.sqlite` (web-owned). Derived activity lives as
`.parquet` in a cloud bucket. `webdb.py` is the SQLite layer:
`HUMAN_DDL` (table definitions) + `_COLUMN_MIGRATIONS` (non-destructive ALTERs on
startup). The SPA calls server methods through `run('method', [args], cb)` →
`POST /api/rpc`; the registry is `RPC = {…}` at the bottom of `server.py`.

**`ensure_schema()` is memoised per process per database** (Sept 2026). Every write path
calls it, and its body is the DDL plus ~77 migrations — several of them multi-table
rewrites, ~3s a pass on prod-sized data. Boot was making **five** passes (each `replace_*`
triggers another), so ~15s of a 23s boot was the same migrations repeating, and the boot log
printed each migration's summary five times. The memo is keyed on `DB_PATH`, not a plain
flag, because tests point it at a fresh tmp file each time; and it is re-checked with one
`sqlite_master` scan before being trusted, so a path already seen that now holds a **new or
partial** database is rebuilt rather than skipped — `tests/test_web_actions.py` deletes the
file between tests and depends on exactly that. **The intended semantic change:** a
migration fires once per boot rather than on every write. These are one-shot repairs of
historical data, so a row written later in the same process is the next boot's business;
a caller that genuinely needs a re-run passes `ensure_schema(force=True)`.

## Calendar → contacts + learnt account domains (Oct 2026)
`calendar_ingest.py` owns the calendar → CRM step that `ingestCalendar` runs each night (the `calendar`
step of the nightly cron chain, before promote / signature enrichment): (1) `contacts_from_events` adds a contact for each outside attendee of a
meeting with a team member on it (≤`MAX_ATTENDEES`=15; skips own/room addresses, existing emails,
and free-mail guests unless they are the meeting's only outsider; the meeting counts as two-way
contact for the gate, and the outsider count is its participant count, so a lone guest is judged
rather than passed on a title word), linked by exactly one account name in the title, else through `email_match` on `accounts.domain`,
screened by `person_gate`, written with `saveRecord`; (2) `account_domains.persist` fills a
BLANK `accounts.domain` on an ORGANISATION (never `type='Individual'` — a person's contacts carry
their employer's domain) when every linked contact at a person address shares one domain that is
not free-mail / personal ISP / a subdomain of one, no other account owns, and is recognisable from
the account name or shared by 2+ contacts (single-field update, changelog action `learn-domain`;
`undoLearntDomains(batch, apply)` re-judges a batch and blanks what the rules now reject); (3) `ingest_events` (was
`server._ingest_events`, still aliased) matches meetings to grants. `calendar_pull` now keeps each
attendee's `displayName`. `server._rows` no longer lets a blank/stale nightly `domain`/`legal_name`
overlay hide a typed one. `link_orphan_contacts.find_account` gained a 5th rule: the first part of
a hyphenated domain stem (`acme-rt` → "acme") as a word in the account/legal name, single match only.

## Connector bridge — editing the CRM from Claude (`agent_rpc.py`)

Design of record: `avantifellows/data-assistant` → `mcp-server/WRITE-ACCESS-PLAN.md` (reviewed
21 Sep 2026). The Avanti MCP connector reads `crm.sqlite` read-only and never writes it. To change
something it calls the CRM app on the same VM, as the person signed in to the connector:

```
POST http://127.0.0.1:8080/api/agent/rpc
Authorization: Bearer $AVANTI_AGENT_TOKEN          (Secret Manager avanti-agent-token)
X-Acting-User: owner@example.org             (the connector's OAuth subject)
{"method": "setEventAttendance", "args": ["EV-12", "C-345", "rsvped"]}
```

`GET /api/agent/methods` (same headers) lists what that person may call, with arguments and docs.

- **One dispatch.** The route hands off to `server.run_rpc`, which `/api/rpc` also uses: registry,
  `_rpc_allowed` (viewers read, editors write), the worker-thread offload, error shape.
- **Gates, all fail-closed:** loopback peer carrying no Cloudflare/proxy header (`_PROXY_HEADERS`;
  cloudflared on this VM hands every crm.avantifellows.org request to `localhost:8080`, so until 8 Dec 2026
  internet traffic WAS loopback and only the token stopped it) → bearer token (unset in prod → refused) →
  the acting email has an **active team row with `team.agent_write = "1"` or `team.role = "finance"`**
  (Team page; never backfilled; break-glass admins get no bypass; blank or `unknown` refused) →
  `agent_permissions.allowed(method, tier, plain_read)` → `_rpc_allowed`.
- **Permissions grid (`agent_permissions.py`, 8 Dec 2026).** Every RPC is a plain read (`_READ_OK` minus
  `DENY_READS`, plus `ALLOW_READS`), in exactly one of eleven groups (`GROUPS`: whatsapp, edits,
  more_edits, grant_money, bank_tagging, receipts, money_admin, cleanup, outbound, ai_jobs,
  admin_settings), or in `NEVER` (team/permission edits, `startDeploy`, Stripe bank-link consent, phones,
  PANs, `searchPrivateContacts`). Each group is on/off per tier; `agent_rpc.tier_of(row)` gives the tier:
  `finance` (role finance), `admin` (role admin + agent_write), `editor` (role editor/blank + agent_write),
  else none (reads only). Defaults live in `GROUPS`; admin overrides in the `agent_permissions` table
  (`grp, tier, allowed, updated_by, updated_at`), changed through `setAgentPermission` (admin-only, NEVER for
  the connector, `log_change('agent_permissions', 'grp:tier')`). `getAgentPermissions` feeds the Team page
  grid (`apps_script/modules/claude_permissions.js`). The website's own check still runs after, so an
  admin-gated RPC stays admin-only whatever the grid says. `tests/test_agent_rpc.py` fails when an RPC is
  in no group and not a plain read, or a group names a method that no longer exists.
- **Finance role (Nov 2026).** `team_role` gained `finance`: a website viewer (`_is_editor` is admin/editor
  only). Its tier's money RPCs check `_is_editor` themselves, so for one finance-tier call the bridge sets
  `agent_rpc.FINANCE_CALL` to the caller's email and `_is_editor` honours exactly that email
  (`finance_call_for`). `/api/agent/methods` reports `finance`. The finance lead holds it.
- **Edits: `agentPatch(table, id, patch, confirm=False, if_unchanged="")`.** Field-level: validates
  (enum, team ref, location) and writes ONLY the keys sent, then `log_change` per field. Not a
  `saveRecord` re-submit — that trips the enum gate on stale stored values the caller never touched
  (143 tasks `status='open'`, 19 accounts on prod). `confirm=False` returns the diff and a fingerprint
  of the touched fields' current values; `confirm=True` re-reads under `BEGIN IMMEDIATE` and refuses if
  the fingerprint moved. Per-table fields in `agent_rpc.FIELDS` — since 12 Nov 2026 nearly everything a
  person edits on the website. Validation per field: enums via `_allowed_values` (plus `comms_core_donor`
  as a `"1"`/`""` flag), SCHEMA-required fields can't be blanked, dates must be `YYYY-MM-DD`, team refs
  (`fr_poc`, `owner`, `ops_poc`, `assignee`) resolve a team_id, initials, full name, email/other_emails
  or a first name only one active member has, and refuse inactive members (`_team_id`); record links
  (a contact's `account` list, a task's `account` / `grant` / `contact`, a comms row's `account` →
  also `account_id`, `grant` → `grant_id`, `comms_poc`) take an id or exact name of a LIVE row
  (`_match`). `account_name` refuses commas and a name another account holds, then cascades through
  `webdb.rename_account` (grants, tasks, contacts, comms rows); `grant_name` carries the grant's tasks
  (`grant_rename.py`). Money is open to `agent_write` too (12 Nov 2026): `fy*_amount` / `fy*_carry`
  (`clean_amount`), `entity`, `currency`, `grant_code` (`require_code` + `assert_unique` on preview,
  `apply_code`'s archived-dup parking after the confirm), `cost_centre` (`assert_no_flex_conflict`),
  a grant's `account` (live account), account `type` / `fc_nfc`. **Money needs a specific
  confirmation** (`agent_rpc.MONEY`, `_money_phrase`): a preview touching any of those fields
  (minus grant_code / cost_centre) returns `money_confirmation` — "CONFIRM MONEY on grant X (G-…):
  fy27_amount 100 INR -> 600000 INR" — and `_patch` refuses confirm=True unless that exact phrase is
  sent back (also on `agentPatchGrantMoney`). A connector grant create with money gets a 409 carrying
  the phrase, resent as a top-level `money_confirmation` key. The phrase is the thing the chat must
  show and get an explicit yes to, and it lands on the tool-approval card. Excluded: identity with its own RPC (`full_name`,
  `partner_id`, `archived`), `institution`, derived/machine fields (`comm_status`, `champion_override`)
  and receipt / mailing / giving-vehicle fields. `/api/agent/methods` appends the field list to
  agentPatch's doc so a chat can see it. An unmatched
  place name is parked in `location_note`, as `saveRecord` does. The fingerprint also binds the new
  values, so a confirm cannot swap them. `next_steps` (accounts, contacts) is set here and replaces.
- **Creates:** `saveRecord` without an id, for Accounts, Contacts, Tasks, Events, CommsEngagements and
  Grants (saveRecord applies the code, funder-type and flexibility rules), with `FIELDS` plus `CREATE_EXTRA` (a contact's `full_name`),
  validated by the same `_clean_all(create=True)` — so links must name live records and a new account
  name must be free. With an id it is refused (use `agentPatch`).
- **Notes:** `agentAddNote(target_id, note)` — `ACC-…` → `donor_notes`, `C-…` → `contact_notes`; an
  identical note by the same person on the same record within 24 hours is not added twice.
- **Reads that write are refused** even though `_READ_OK` lets a website viewer call them:
  `assistantChat`, `helpChat`, `accountForInstitution`, `getDonorPageUrl`, and
  `searchPrivateContacts` (phone numbers). The registry test cannot see these; `DENY_READS` is manual.
- **Token:** required everywhere except a laptop or tests (`AVANTI_ENV` blank/`local`/`test`) — staging's
  DB is a prod copy with the real `agent_write` flags. It proves "a process running as `mcp` on this
  VM"; the public connector runs as the same user (accepted debt, see the plan).
- **Provenance:** `changelog.source` = `agent` for every row written during a bridge call, `web`
  otherwise (`webdb.CHANGE_SOURCE`, a ContextVar — concurrent RPCs run on worker threads, and
  `asyncio.to_thread` copies context). Edit log → **From Claude** tab.


**Account giving (Nov 2026).** `account_gifts.py` is the one rule for what an account has given:
`kind(d)` → `gift` / `match` (Workplace-Match) / `pending` (`constants.PENDING_SOURCES`) / None
(no account, `NON_DONATION_TAGS`); `counts(d)` = gift or match (`server._is_giving` delegates to
it). `for_account(aid, donations, entity)` returns the rows, gifts with their `matches`, pending,
and `received` / `pending_total` / `matched` by currency. Used by `getDonations` (account page —
rows carry `kind` and `has_receipt`, totals are received only, `pending_totals` alongside),
`donor_portal.section` (public Giving page), `getPipeline` (`pending` per entity → the Giving list's "Money on its way"
panel; the individual / institution rollups and `_giving_maps` use `counts`), the dossier totals
and `donor_renewal.index`. UI helpers: `apps_script/modules/account_gifts.js`.


**Bank Recon v3 (Nov 2026).** `apps_script/modules/bank_recon.js`: `_reconHeader()` draws the same
top on every view — entity toggle, a **⟳ Pull latest** menu (`_refreshBank` / `_enrichChecks` /
`_openImportModal`), the four work cards (`_reconCards`; counts filled after draw by
`_reconFillCards` from the cached `getReconciliation` / `listReceiptQueue`) and the record links
(`_reconRecords`). `_reconGo(view, key)` is the one navigation call. `_RECON_WORDS` is the single
vocabulary ([label, hover tip] per status; `txn_partial` is a gift's half-match, not a payout
that doesn't add up); `_statusLabel` / `_statusPillClass` / `_statusPill` moved here from
Preview.html. Negative amounts format as `−$1.5K` (`money()`). Stripe gifts are no longer stamped
`platform-issued` (`webdb._migrate_receipt_links`); `_migrate_stripe_receipts_ours` clears the
stamp so Donorbox gifts get AF's own receipt.
