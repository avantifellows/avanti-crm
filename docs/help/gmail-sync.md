# When your Gmail stops syncing

Connecting Gmail once is meant to be enough: every night the CRM pulls your group threads and
matches them to donors. If that pull starts failing for your inbox, the CRM now tells you, and an
admin can see it on the Team page.

## How you find out

You hear about it once per breakage, in three places:

- **In the CRM:** a red card, "Your Gmail stopped syncing", with a **Reconnect Gmail** button. It
  shows on every visit until the inbox works again.
- **On Discord:** a direct message from the CRM bot with the same link,
  https://crm.avantifellows.org/auth. It comes once, not every day. If your inbox recovers and later
  breaks again, you get a new one.
- **In Claude:** when you use the Avanti connector, its answers carry a one-line warning with the
  link while your own inbox is broken.

## What to do

Click **Reconnect Gmail** (or open https://crm.avantifellows.org/auth), pick the same Google account
and approve. The card disappears straight away. The next nightly pull fetches everything you missed,
back to the day the sync stopped, because the pull resumes from its last successful run.

## What counts as broken

The check runs every morning at 08:00 IST, after the nightly pull. For each connected inbox it asks
Google for a fresh token and asks Gmail which mailbox it is. The result is one of:

| Status on the Team page | What it means | Who fixes it |
|---|---|---|
| ✉ Gmail · pulled *date* | Working; *date* is the last successful pull | nobody |
| needs reconnect | Google refused your permission: you revoked it, changed a security setting, or unticked Gmail | you, at /auth |
| CRM client error | Google refused the CRM's own sign-in setup (`invalid_client`) | an admin; reconnecting won't help |
| not pulling | Your permission works, but no pull has succeeded for 3 days | an admin |
| error | Something else (Google timing out, a quota). Retried the next morning | nobody, unless it persists |

Only **needs reconnect** sends you the card and the message, because it is the only one you can fix.

## For admins

**Team** shows each email's Gmail status, and a **Gmail sync** table below the members lists every
connected mailbox, including shared ones like crm@avantifellowsusa.org: status, last pull, last time
it worked, when the owner was told, and the error. The morning connector check (the email to
The CRM owner) lists any mailbox that is not syncing.

## Why this exists

From 17 to 31 October 2026, 16 of the 18 connected inboxes stopped syncing and the CRM still showed
them as connected. The cause was a rotated Google sign-in secret: each saved connection carried the
old one. The CRM now always uses the current secret, so a rotation no longer breaks anyone, and the
check above catches the next thing that does.

1:1 mail is never pulled (only threads with 3 or more people, or with an outside organisation), so a
missing one-to-one email is not a sync problem.
