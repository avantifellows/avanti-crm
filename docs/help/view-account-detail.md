# The account page

Everything about one funder, in tabs. Open it by clicking any account in a list, from the top
search, or from a grant/deposit that links to it.

![An account detail page](img/account-detail.png)

## The header

The funder's name with its **derived stage chip** (Committed / Pipeline / Cultivation / Lapsed /
Contact — worked out from the asks, not set by hand), the owner, and quick actions. A
**Contact**-stage account shows **+ Mark for outreach** to start a chase.

The **Type** next to the POC (Corporate / Foundation / Individual / Other) is an **editable
dropdown** — pick a value and it saves immediately. Type drives receipt classification: a
**Foundation** account's direct gifts get the [confirmation letter](page:receipts) instead of a
tax receipt. (Editors only; read-only users see it as text.)

Beside it sits the **funder type** — **CSR / Corporate / Foundation / Individual / Award** — which is *not*
the same field. It is the **grant type**, rolled up from this account's grants, and it is what the
[Giving](page:view-giving) page and the [Accounts](page:view-accounts) list column on: the account
type is what the funder **is**, the funder type is what the **money** is (a Corporate account's
grant reads Corporate until finance confirms it as CSR). It's read-only here — set it on the grant, under *Stage* on the
[grant page](page:view-grant-detail) — and a grant created without one inherits it from the account
type. **Mixed** means this account's grants carry different types, which is why Giving lists it
once per type.

## Issues and needs

The **Overview** opens with an **Issues and needs** card, so you see what is wrong and what is
owed without hunting for a tab:

- **Issues**: three counts across the account's grants: **documents missing**, **reports
  overdue** and **other issues** (a Budget-app problem, a report due soon, a concern from the
  donor's channel). Click a count to list those issues, each with its grant and the reason; click
  the grant to open it. A concern or an account-level report counts once, not once per grant.
- **Open needs**: the account's tasks and follow-ups, one line each. **To do** (the team's own,
  and meeting outcomes to log) comes first; **Suggested from email and Discord (AI)** after it.
  An overdue one says so in red. Click a line for the evidence, **Open** and **✓ Done**; a Done
  updates the Tasks tab count and the Next action tile too. Asks due months away are left out;
  the Tasks tab lists everything.

The *N needs* count on [Giving](page:view-giving) opens this page, on this card.

## Where things stand

At the top of the **Overview**, the **Where things stand** card is the account's AI summary
(marked **AI**): the state of the relationship, the **open items** carried from night to night,
next moves, the dates coming up, sensitivities and how we know the funder. Each line cites the
messages, notes or gifts behind it, and **✓ resolved** on an item beats the AI. If the funder has
a live concern, it shows at the top of the card and on [Giving](page:view-giving). See
[AI summaries](page:ai-summaries) for how it is written and how to correct it.

(Until December 2026 an older **status brief** sat here. The summary replaced it, along with
the dossier and the old profile text.)

## Who to talk to

The first card in the right-hand column answers "who do I message at this funder, and how?", so
nobody has to ask the CRM owner again before a thank-you round or an update.

- **Tagged people.** **+ Tag a person** picks one of the account's contacts and tags what they do
  in the decision:
  - **Decision maker**: approves or renews the money, and signs.
  - **Executive sponsor**: a senior leader whose backing matters, even if they don't run the grant.
  - **Champion**: an inside advocate, such as Acme Capital's deal team.
  - **Programme / CSR**: day-to-day contact for reporting and visits.
  - **EA**: an executive assistant, the way in to someone (the EA at a donor's office). Whose EA they are is set on their contact page (**EA to**), and shows under their name here. See [EA to](page:ea-to).
  - **Finance / compliance**: receipts, utilisation certificates, FCRA paperwork.

  Two markers sit on top of the roles:
  - **Grant Lead**: the one person you go to first. An account has at most one, so tagging a new lead
    moves it.
  - **Cultivate as Individual Donor**: someone at the funder to cultivate as an individual donor.

  A person can carry several tags (a decision maker who is also the lead), and each tag can
  carry a one-line note ("book his time through her"). ✎ edits the note and × removes the tag.
  On the **Contacts** tab, **Title** is the person's job title and **Role** is a dropdown of the six
  roles: pick one to set it, or **—** to clear it. Picking a new role replaces the old one and keeps
  its note. Grant Lead and Cultivate as Individual Donor show as small chips beside the name; set them with
  **+ Tag a person**.
- **The thank-you list.** A green ● marks everyone a thank-you or festival message goes to:
  decision makers, executive sponsors, champions and programme / CSR contacts. Finance /
  compliance contacts are never on it, and an EA is messaged only when they are the only way to
  reach the person behind them.
- **How to reach them.** Free text for anything that is not a tag: "Citadel's gift came through
  Charlotte; Gustaf is the relationship." Click it to edit.

Claude reads all of this through the connector before drafting a message to an organisation. You
can also set it from chat: "these seven are Acme Capital's champions", "Leela Kohli is Sample Finance's
decision maker and lead". Claude shows the change first and makes it when you confirm. Every
change is in the account's history.

## Cultivation

Below **Who to talk to**, the **Cultivation** card holds four things about how much we want this
funder, which the Giving page's Cultivation tile shows on every ask:

- **Priority**, H / M / L, and a **reason** picked from a list: *Size of potential gift*, *Strong
  fit*, *Warm intro*, *Timing*, *Low fit*, *Unresponsive*, *Small ticket*.
- **Introduced by**: who brought us to them, a board member, a donor or a team member.
- **Funder interests**: what they fund, in your own words (geography, theme, grade, ticket size).

Each saves when you leave the box. The next step and its owner are not typed here: they are the
account's open tasks.

## The tabs

- **Overview** — the **Issues and needs** card (above), the KB summary (what the team knows about this funder), any **pinned note**, and
  — if grant records are thin — a **🧹 Cleanup to-dos** card listing what's missing, each linking
  to the grant to fix. (The KB is never locked; cleanup is just a nudge.)
- **Asks & Giving** — the grants and target gifts (the asks) plus actual donations received. A gift not in the bank yet carries an amber **on its way** tag and sits outside the lifetime total (shown next to it as "$X on its way"); an employer match sits under the gift it matched. A gift with a filed receipt has a **Receipt ↗** link (**80G ↗** for an AF India 80G receipt) in the Donations table's last column: it opens the PDF in a new tab, through the CRM, so you don't need access to the Finance drive. An AF India row marked **Year total (audited accounts)** is not a single payment: it is that donor's total for one fiscal year (dated 31 March) from AF India's audited accounts, which is how giving before FY27 got into the CRM. This
  is where you add an ask or move its stage. If the funder **received a gift but has no grant
  record** (e.g. a DAF gift that rolled up on Giving), an **amber flag** here nudges you to
  **+ Add grant** so it's tracked. A **Show archived grants** toggle at the bottom reveals archived
  grants (dead duplicates / closed-out) — useful for finding a lost dup or a grant code held by an
  old record.
- **Reporting** — a **read-only roll-up** of every reporting deadline across this funder's grants,
  each linking to its grant. Editing happens **on the grant** ([grant page](page:view-grant-detail)).
- **Events** — meetings and visits (inherited from the contacts).
- **Comms** — AI-detected **comms opportunities** for this funder (visits, fireside chats, events,
  student-success stories) with suggested posts; confirm / dismiss / add your own. See
  [Comms engagement](page:view-comms-engagement).
- **Contacts** — the people attached to this account, each with their [tags](#who-to-talk-to) (lead, decision maker, champion…). **Assign existing** (or **Assign** in the
  header) opens a search box straight away: it lists contacts with no account first, and narrows as
  you type name, organisation, email or another account they sit on. People already on this account
  are left out, and the first 60 matches show, with a count of the rest. Click one and it joins the
  card without the page reloading. A contact can sit on several accounts, so assigning never takes
  them off another one. **+ Contact** creates a new person instead.

- **Activity** — the email/Discord feed the nightly job builds, plus a **Meetings** section:
  scheduled meetings and **calendar-pulled** ones across this funder's grants. Mark a meeting
  held/missed, **edit** it, **dismiss** a wrongly-matched one (stays hidden through the nightly
  calendar re-pull), or **+ Meeting** (pick the grant).

## Common actions

- **Mark for outreach** — start a chase (creates a blank Qualified-lead ask). See
  [how](page:how-mark-outreach).
- **Edit inline** — hover a field, click, change. No form. See
  [edit inline](page:how-inline-edit).
- **Open KB** — the donor knowledge base (deeper context and the source documents). See
  [the KB](page:view-kb).
- **Pin a note** — pins steer what the KB emphasises.
- **🔗 Giving page** — open the donor's public [giving page](page:donor-giving-page) (a no-login
  link showing their giving + receipt downloads). Works for AF USA and AF India donors.
- **Ask the assistant** — the **💬** button (bottom-right) answers questions about this account from
  its KB. See [the assistant](page:assistant).

## Watch out

- The stage chip says **auto** because it's derived. To change it, change the ask.
- If giving looks low, a bank deposit may be untagged — check
  [Bank Recon](page:view-bank-recon).

## Related

- [The grant page](page:view-grant-detail) · [The donor KB](page:view-kb) ·
  [The pipeline & funnel](page:pipeline)
