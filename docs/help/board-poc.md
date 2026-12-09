# Owners and Board POC

Every account and contact can carry **two** relationship leads, and they answer different
questions:

- **Owner (FR)** — the fundraising team member who *runs* the relationship day to day (the
  initials you already see in the Owner column: SA, SP, RK, PC, DS…).
- **Board POC** — the **India or US board member or advisor** who sponsors the relationship from
  the board side. They don't need to be CRM users.

They are independent. A contact owned by **SA** can have **VG** as its Board POC; another owned by
**SP** can have **AS**. The two never collapse into one field.

## Worked example

Take **Yamini Iyengar** (Demo Bank Foundation), an attendee from the May 2026 annual event.

- His **Owner** is **SP** — the FR team member who runs the SBI relationship day to day.
- His **Board POC** is **VG** — the co-CEO is the board sponsor for SBI.
- Demo Bank Foundation is also an **account** in the CRM, so the *same pair* (`fr_poc = SP`,
  `board_poc = VG`) sits on the account too.

Now take **Chirag Oberoi** (Balisto), who has **no account** — she's just a contact. She
still gets **Owner = SA, Board POC = AS** written directly on her contact record. There's nothing to
inherit from, so the contact holds the mapping itself.

## Contact level vs account level

- If a contact **belongs to an account**, set the pair on **both** — the account is the durable home,
  the contact copy lets you see it without opening the account.
- If a contact has **no account**, the pair lives **only on the contact**.
- In analysis, a contact with **no** Board POC of its own **inherits** the Board POC of its account.
  So you only need to set it on the contact when it *differs* from the account, or when there's no
  account at all.

## Where you set them

Both are **pick-from-a-list** fields (initials stored, names shown), on the contact form and the
account detail page — see [editing inline](page:how-inline-edit) and
[adding records](page:how-add-records).

- **Owner (FR)** lists the **Fundraising** team.
- **Board POC** lists only team members marked **board-eligible**.

## Who shows up in the Board POC picker

The picker reads the **Board POC** list on the [Lists page](page:admin-lists) (Settings & cleanup →
Lists). Anyone in the Fundraising team can manage it:

- **Add a board member or advisor** — **+ Add option**, type their name as the label (leave Value
  blank and it uses the name). They're pickable straight away; they do **not** need a CRM login.
- **Rename** — **edit** the label. Records already pointing at them follow automatically.
- **Retire someone** — **hide** them. They drop out of the picker, and contacts already assigned
  to them keep the assignment. Nothing is ever deleted.

Team members with a **Board role** on the [Team page](page:view-team) (the CRM owner and the co-CEO today)
are added to the list automatically.

## Pulling a board member's list

On **Contacts**, the **Board POC** filter shows everyone a board member sponsors (including
contacts they share with someone else), and the **Board POC** column can be set inline. To assign
many at once — say every AF USA individual donor in one city to the same board member — tick them
and use **Set Board POC** in the bulk-actions bar.
