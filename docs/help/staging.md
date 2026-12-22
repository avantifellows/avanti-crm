# The staging copy

Staging is a second copy of the CRM, used to try a new version before it goes live. Its address is **staging-crm.avantifellows.org**.

## How to tell which one you are on

Every page on staging has an **orange strip** across the top: *STAGING, not the live CRM*. It says when the data was copied, and has a link to the live CRM. If there is no orange strip, you are on the live CRM.

## Signing in

Use the same Google account as on the live CRM. If you can sign in there, you can sign in here, with the same permissions. The two sign-ins are separate, so signing out of one leaves the other alone. Someone taken off the team on the live CRM loses staging within a minute.

## The data

Staging has a **copy of the real data**, taken at the last refresh. Treat it as you treat the live CRM: don't share screenshots or exports of donor details.

- Changes you make on staging **never reach the live CRM**.
- They are **wiped at the next refresh**, when a new copy replaces everything.
- Changes made on the live CRM since the last refresh don't show on staging. That includes a changed permission.

Do your real work on the live CRM. Use staging to look at something new, or to try something out.

## What does not work there, on purpose

Staging can read from outside but can't send or change anything there. If you try, the page says *This is staging, so nothing is sent to or changed in …*.

- No emails, receipts or digests go out.
- No calendar invites, Google Contacts or Google Tasks changes.
- No Discord messages.
- No files or photos are saved to Drive.
- Payments on the giving pages use test cards only.
- You can't connect or disconnect a Google account. Do that on the live CRM.

## For admins

Staging is refreshed and updated from **Settings & cleanup → Deploy** on the live CRM, or from a laptop.
