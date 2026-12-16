# Team (admin)

Manage who's on the fundraising team, their roles, and access. Admin-only — it appears in the nav
just for admins.

![The Team view](img/team.png)

## What it's for

The roster behind the CRM: each member's name, initials, department (Fundraising /
Operations / Finance / Comms / Technology / HR / Both), role (admin / editor / viewer / finance), and
active status. Roles decide what someone can do:

- **Viewer** — read-only CRM.
- **Editor** — can create and change records.
- **Admin** — everything an editor can, plus managing the team here.
- **Finance** — a viewer on the website who can do money through Claude. See
  [Edit the CRM from Claude](page:edit-from-claude).

## How to use it

1. **Review** members, roles, and departments.
2. **Add or edit** a member; set their role and department.
3. Mark someone **inactive** when they leave (rather than deleting).

## Why departments matter

Department drives the people pickers elsewhere — e.g. a grant's **FR POC** picker pulls from
Fundraising, the **Ops POC** picker from Ops. If a colleague isn't showing in a picker, check their
department and active status here.

**Finance** is for the finance and accounts team. Its members are not offered as an FR POC or an Ops
POC. The department and the **finance** role are separate: the department says which team someone is
on, the role says what they may do, so set both for someone who handles money.

Editors in **Fundraising** (or **Both**) can also change the dropdown lists under **Settings &
cleanup → Lists**. An editor moved to another department loses that page's edit buttons.

## AI summaries switch

Admins see an **AI summaries** card at the top of the page. It shows whether the nightly
refresh is on, who last switched it, the last 24 hours of summary writing (attempts and
failures by kind), how many summaries exist, and how the last nightly step went. **Turn off**
stops all new AI summaries (existing ones stay on the pages); **Turn on** starts them again.
See [AI summaries](page:ai-summaries).

## Is everyone's Gmail syncing?

Each email on a member shows its Gmail status: **✉ Gmail · pulled** *date* when it works, or red
**needs reconnect** / **CRM client error**, amber **not pulling** / **error** when it doesn't (hover
for the error). Below the members, a **Gmail sync** table lists every connected mailbox, including
shared ones, with its last pull, the last time it worked and when its owner was told. See
[When your Gmail stops syncing](page:gmail-sync).

## Related

- [Connect your email & calendar](page:how-link-email) — how members link their own inboxes.
