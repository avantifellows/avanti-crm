# Edit a record inline

Most fields edit in place — no form, no save button. This is how you update almost everything
after a record exists.

![The grant page edits inline](img/grant-detail.png)

## Steps

1. **Hover** the value — an editable field shows a light border and a text/edit cursor.
2. **Click** it. It becomes the right control: a text box, a dropdown, a date picker, or a
   chip-picker, depending on the field.
3. **Change** it and click away (or press Enter). It saves immediately and is recorded in the
   **Edit log**.

## Where it works

- **Account page** — every field, including the **name** (click the heading), website domain, Drive
  folder link and imported notes. There is no account edit form; the form is for adding an account.
- **Contact page** — every field, name included. The boxes are always open: change one and click
  away. See [Contacts](page:view-contacts).
- **Accounts & Contacts lists** — the **Owner** column is a dropdown; reassign right from the list.
  The owner picker lists the whole team, so anyone can be assigned.
- **Grant page** — every field: status, amounts per year, term dates, owners, document links, cost
  centres. There is no grant edit form. Two changes ask you to confirm first: moving the grant to
  [another account](page:view-grant-detail), and changing its code once won.
- **List views** — some columns (status, priority) edit straight from the row via a dropdown.

## Why lookups, not free text

For fields like owner, entity, and cost centre you **pick from a list** rather than typing. That
keeps values consistent so filters, the cost-centre matcher, and the people pickers all work. If
you can't find a value, it usually means the underlying record (a team member, a budget centre)
needs adding first.

## Tips

- Changes are logged — the **Edit log** shows who changed what, when. Nothing is silently lost.
- Editing is for correcting facts; to *archive* a record use Archive, not by blanking fields (see
  [archive/restore](page:how-archive-restore)).
