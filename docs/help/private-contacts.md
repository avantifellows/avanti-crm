# My contacts (your private address book)

You can keep a **personal** address book inside the CRM — imported from your own Google Contacts —
that **only you** can see. It never mixes into the shared donor Contacts, and no teammate can find
or export it.

## Using it

On the **Contacts** page, click **🔒 My contacts**. A search box opens — type a name, company,
email, or phone and it finds matches from your private list. Results show the person's role,
company, emails, phones and city.

## What's private about it

- These contacts live in a separate, owner-locked store. The shared Contacts list, search, exports,
  and the Claude connector never see them.
- Every teammate has their own "My contacts" — you only ever see your own. Someone else searching
  finds nothing of yours.

## Getting your contacts in

Your Google Contacts sync in automatically once you connect Google with the **Contacts**
permission. If you connected before October 2026, a **Sync your contacts** card asks you to
reconnect once. You can also use **Sync your Google contacts** under *Your account* in the menu.

- The first sync copies your whole Google address book. After that the CRM checks every hour and
  picks up only what changed: a new contact, an edited number, a deletion.
- It only reads from Google. Nothing in your Google Contacts is changed.
- If your book was imported from a CSV before, the live sync replaces it. Contacts you imported from
  somewhere else, such as a LinkedIn list, stay.

**Phone numbers for CRM contacts.** If someone in your book has the same email as a contact in the
shared CRM, their phone numbers can be added to that CRM contact. These are work contacts, so the
numbers are useful to the team. They go into the admin-only phone field, which only CRM admins can
see. An admin reviews the list first, numbers are only ever added (never replaced), and the rest of
your book stays private.

## A note on privacy

This is real personal data (emails, phones, home cities), so it's held to the same protection as the
rest of the CRM database — access-controlled, backed up to the private bucket, never in source
control. Keep it to contacts you're comfortable storing in the CRM's database.
