# Contacts

Every person the team knows, across all funders — kept separate from the accounts they belong to.

![The Contacts list](img/contacts.png)

## What it's for

The people layer. A contact has a name, organisation, role, email, location, and the account it's
attached to. A contact's page has a blue **Contact** label above the name, and the browser tab reads
*Meera Sample (Contact)*. **Admins** also see a **Phone** on the contact page, marked *admins only*: nobody else
can see it, and it never appears in lists, exports or the Claude connector. Type in the box to add
one, as the person gave it ("+91 90000 00080"); separate several numbers with commas. **Call**, beside the
label, starts the call on a phone. Most contacts arrive **automatically**: the nightly job discovers them from your
email and tags them to an account by email domain (e.g. `@cisco.com` → the Sample Networks account), by
an account whose name the domain spells (`@tata.org` → Acme Trust), or by their colleagues: when
most of the other contacts at that domain are on one account, the newcomer joins it. Someone none of
that places is added untagged, and a **Tag contact** task is made only when one of the team has
written to them (never for a university, a government address or a shared mailbox). The
people **you meet** arrive too: every morning the CRM reads the team's calendars and adds each
outside attendee of a meeting a team member was in, tagged to the account by email domain, or by
the account's name in the meeting title ("Acme Research & Technologies <> Avanti Fellows").
A personal (Gmail etc.) guest is added when they are the meeting's only outsider — that is a
meeting with an individual, like a donor call; personal guests among a company's people, meeting
rooms and meetings of more than 15 people are skipped. You can also add or correct them by hand.

**An organisation learns its domain from its people.** When an organisation's account has no domain
and its contacts share one work domain that is clearly its own (it matches the name, like
`acme-rt.com` for Acme Research & Technologies, or two or more contacts use it), the CRM fills the
domain in for you. Individual donors never get one: their contacts' addresses are their employer's. Their emails then attach
to the account from the next nightly run. A domain someone typed is never changed.

## How to use it

1. **Search / filter** — by name, organisation, owner, comm status, location, and **Event** +
   **Event status** (e.g. everyone who *Attended* a given event). Opening an event and clicking a
   status count lands you here with those two filters preset — see [Events](page:view-events).
2. **Kind** — each contact carries a derived **Kind** badge (staff · donor · event · correspondent ·
   imported) and a matching filter. `correspondent` = email-derived or has some interaction (a real
   contact). `imported` = a raw bulk load (CSV / donation platform) with no donation, event, or
   interaction — the only bucket to keep out of a mailing.
   **Segment** — the six-way newsletter split (India/US donors, India/US prospects, collaborators,
   untagged), as a column and a filter; see [Contact segments](page:contact-segments).
3. **Open a contact** — click a row for the detail page (their account, recent emails, events,
   comm history).
3. **Edit on the page.** Every detail is a box you can type in, in three cards: **Role and
   ownership** (account, role, priority, owner, board POC, institution), **How to reach them** (email,
   phone, LinkedIn, location) and **Background** (introduced by, partner, collaborator, profile
   summary, work history, education, notes). There is no Edit button and no Save button: change a
   box and click away, or press Enter in a one-line box, and it is saved. **Esc** puts the old value
   back. Click the **name** at the top to change it.
   - Five fields that are rarely filled sit behind **Show more fields**: goes by, talking point,
     travels to, Avanti alum and EA to. One that already holds something is always shown.
   - **Account** takes several. Type to add one; **×** takes the person off one.
   - Change the account or an email address and their past emails are filed under the right account
     straight away.
   - Change the name and the tasks that name them follow.
   - If an address is already on another contact, or an institution is new, the CRM asks before it saves.
   - A box that could not be saved turns red, says why, and keeps what you typed.
   - With view-only access you see the same details as text.
4. **Mark for outreach** — from a contact who isn't yet tracked, start a chase on their
   organisation or on them as an individual; see [how](page:how-mark-outreach).
   **Make individual account** — for someone at a company who might give their own money. They get
   an account of their own, linked to the company's institution, with the company's FR and Board
   POC. The box shows the open tasks about them, ticked to move along; untick any that are the
   company's. If they also work with us on the company's grants, tick **Also keep them as a
   contact**. If they already have an account, it moves them to that one. No grant is added: do that
   on the account page when there is an ask. The button is not shown once they have an account.
5. **Add** — **+ Contact** or the **+** quick-add; attach to an account if you know it.
6. **Partner** — on the contact page, under **Background**, click **Set** (or **Change**) and search
   for their partner (each shown with their organisation or email, so two people with one name can be told apart). If the
   partner isn't in the CRM yet, type their full name and choose **+ Create**: they are added on the
   same account. **Unlink** removes the link. The link works both ways and appears as a link on both contact pages. A partner
   shown as "(not linked)" is an old typed name that matched no one, or two people; pick the right
   contact to link it. Thank-yous go to both partners: a receipt email copies the linked partner,
   and Claude drafts a message for each. A typed partner who isn't linked is never addressed.
7. **Travels to, alum, collaborator, introduced by** — four fields under **Background** on the
   contact page:
   - **Travels to** (**Often in** on the form for a new contact): places they travel to often, as plain text ("Delhi, Mumbai"). A US donor who is in
     Delhi every winter is someone to meet there; search or ask Claude "who is often in Delhi".
   - **Avanti alum**: Yes for a former Avanti student (Meera Sample, say). Shows as a tag on event
     guest lists.
   - **Collaborator (not a prospect)**: Yes for someone who works *with* us — a researcher, a partner
     organisation's lead — rather than someone we would ask for money. They are listed under
     **Collaborators**, not Prospects, in an event's guest book, and should be left off ask lists.
   - **Introduced by**: who made the introduction, as text.
8. **Goes by** — the name you greet them by in an email or WhatsApp, when it isn't their first
   name: "Shar" for Bina Sethi, "Charu" for Mira Gill. It is under
   **Show more fields** on the contact page. Leave it blank and messages use their first
   name. Claude reads it too, so a thank-you or invitation drafted from chat opens with "Hi Shar",
   not "Hi Bina". Receipt emails use it as well ("Dear Shar"); the receipt PDF keeps the
   full name.

9. **Archive** — the button at the top of the contact page, for someone who has left or was added by
   mistake. It asks first, and nothing is deleted: **Unarchive** in the same place brings them back.
   See [archive/restore](page:how-archive-restore).

## When to use it

- "Who do I know at this funder?" → open the account's **Contacts** tab (a filtered view of this).
- A new person emailed you and isn't here yet → they'll usually appear after tonight's run; add
  them manually if you need them now.

## Which people become contacts

Not everyone who appears in our mail is a person worth tracking, so new addresses are **screened
before** a contact is created. Rejected outright: shared mailboxes (`hr@`, `finance@`,
`community@`, `core-diligence@`), bulk-mail and campaign senders, bounce addresses, and the
machine addresses vendors send from. Those rejections are remembered, so the same address isn't
proposed again on the next run.

To be created, the person should be on our **fundraising or partner side**: a donor or prospect,
a funder or CSR contact, a partner, a guest at our events, a mentor or volunteer. Vendors who bill
us, students, job applicants and people pitching us are left out. A one-way automated notice or a
200-recipient blast doesn't count. A personal address (Gmail, Yahoo…) counts the same as a work
one, since many of our donors are individuals, and whether **someone on our team wrote to them or
met them** is taken into account. Borderline cases are checked more carefully rather than waved
through, and a person turned away as "not work" is looked at again when the conversation
continues, rather than being shut out for good.

Two things the CRM deliberately **won't guess** any more:

- **A name it can't read.** `anjana.oza@…` becomes "Anjana Oza", but `anjanaoza98@…` is left blank —
  it used to become the name "Anjanaoza98". Digits from an address are stripped ("Kumar37" →
  "Kumar"), and initials are never removed: `Varun G Qureshi` and `Bela Bose` are left exactly as written.
- **An organisation it can't name.** A company domain gives "Google" or "Sample Chips", but a
  jammed-together one is left empty rather than becoming "Justjobsnetwork" or "Povertyactionlab"
  (which is really J-PAL).

Blank is deliberate — a wrong name or employer gets emailed to a donor, so the field is left for a
person to fill in.

**LinkedIn profile, photo, education and recent roles.** A contact can carry their LinkedIn profile
saved as a PDF and their profile photo. The contact page then shows the photo beside the name, and
**Education**, **Work history** and a **Profile PDF** link beside LinkedIn. Education and
work history are read from the PDF when it is added, fill only empty fields, and can be edited on the
contact page like any other field. The files are private: only people signed in to the CRM can open
them. Editors add or replace the photo by clicking the circle beside the name, see
[Contact photos](page:contact-photos).

**Profile summary and talking point.** Above education, a contact can carry a **Profile summary** (a
few sentences on who they are and their history with us) and a **Talking point**, called **Open with** on the form for a new contact (what to talk
about when you meet them). A first summary is drafted from the LinkedIn PDF when it is added; edit
both on the contact page. They are what the event guest book prints, see [Events](page:view-events).

**Titles and organisations from email signatures.** Each night the CRM looks at contacts with a blank
job title, organisation or LinkedIn, reads the signature at the bottom of the newest email from them
that the CRM already keeps under Activity, and fills in what the signature says: title, organisation, LinkedIn, phone and location. It only
fills blanks, never changes something a person typed, and the change log shows these edits as made
by "signature". A phone number goes to the admin-only phone field. The email itself is not kept. New
contacts are done first; older ones are worked through a few dozen a night. Addresses that were already in the CRM as non-people have been moved to the
[Bin](page:view-bin).

## Watch out

- A contact with no account, or tagged to the wrong one, weakens the donor's activity feed. Fix
  the **organisation / account** field so their email rolls up correctly. The contact's own page
  still shows its email either way: its **Activity** box lists the email we exchanged with the
  contact's addresses alongside the account's timeline, each message once.
- A person you expected to be auto-added and wasn't may have been screened out. Add them by hand —
  that sticks, and the screen never removes an existing contact.
- Two entries for the same person → merge in [Duplicates](page:view-duplicates). A **Possible duplicate** line on the contact page names the twin.

## Related

- [Accounts](page:view-accounts) — the organisations contacts belong to.
- [Contact segments](page:contact-segments) — the Segment column and filter.
- [The nightly routine](page:nightly-routine) — how contacts get discovered.
