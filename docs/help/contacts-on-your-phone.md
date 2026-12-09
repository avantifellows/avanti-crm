# CRM contacts on your phone (Google Contacts push)

Every CRM contact can appear in your own Google Contacts, in a contact group called
**"Avanti CRM"**. On your phone you then see each person's LinkedIn name, their current title and
company, their work emails, their LinkedIn link and the CRM's short profile note. Admins also get
phone numbers.

## How you get it

1. Connect Google with the **Contacts** permission (see [My contacts](page:private-contacts)).
2. The CRM runs a **dry run** for your account once a day (or straight away, with **Run a dry run
   now**). It writes nothing and records what it would do. On the **Team** page (admins), or from **Report** next to your own account, you can read
   it: how many contacts it would **link** to ones already in your book, how many it would **create**,
   how many it would **update**, and any **possible duplicates**, with sample before/after changes.
3. An admin switches your account **live** once the report looks right. From then on, the hourly run
   writes. A first push of about 4,900 contacts takes a few hours, about 1,000 an hour.

## What happens to contacts already on your phone

- **No duplicates.** If someone is already in your book with the same email, that contact is linked
  and updated in place. Admins' books are also matched on phone number, but only when the names agree,
  so a number saved as "Mom" is never renamed. Only people with no match are created, and those go into
  "Avanti CRM" only. If one entry in your book matches two CRM contacts (a duplicate in the CRM), it is
  listed in the report and left alone.
- **Name, title and company follow LinkedIn.** If yours differ, the CRM's version wins. Your old name is
  kept as the contact's **Nickname** (so search still finds it), a "Dr." or other prefix stays, and your
  old company and title stay as a second, past organisation.
- **Emails, phones and links are only added.** Nothing you had is removed.
- **Your notes stay.** The CRM writes its note between two lines, `── Avanti CRM ──` and
  `── end Avanti CRM ──`, and only ever changes the text between them.
- **Everything else is untouched:** addresses, birthdays, photos, other labels, custom fields.
- **Nothing is ever deleted.** A contact that leaves the CRM (archived, or on a binned account) is only
  taken out of the "Avanti CRM" group.
- **Every change can be undone.** The whole contact is saved before each change. An admin can take the
  sync's changes back out (`python google_contacts.py restore --owner <you> --all`): names and companies
  return to what they were, and what sync added is removed, while anything you added since stays. Google Contacts also has
  **Settings → Undo changes**, which rolls your book back to any point in the last 30 days. Exporting
  your book once before going live (Contacts → Export → vCard) gives you a copy of your own.

## Deleting a CRM contact on your phone

It comes back on the next hourly run, because everyone gets every CRM contact. To take someone off
everyone's phone, archive them in the CRM; they then leave the "Avanti CRM" group.

## Editing on your phone

If you change a name, title or company on your phone, the next run puts the LinkedIn version back:
LinkedIn is the rule. Fix the CRM contact instead. Emails and numbers you add on your phone are kept.

## Who sees what

- Everyone gets every CRM contact. **Phone numbers go only to admins' phones.**
- Your dry-run report shows entries from your own book, so only you can open it. Admins see the counts.
