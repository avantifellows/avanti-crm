# Email search

Search across every authorised inbox — including one-to-one mail — using Gmail's own search syntax.

**Admins only.** It reads the team's own mail, so only admins see it in the menu or can run it. Each
search answers only the admin who started it.

**Not an admin?** Open the donor's account page: **Activity** lists its latest emails, Discord messages
and notes, with a link to open each email in Gmail. There is no search over those yet. For anything
older, search your own Gmail or ask an admin.

![Email search](img/email-search.png)

## What it's for

The nightly job only pulls *group* threads for donor context. This view lets you search **all**
authorised mailboxes directly when you need a specific message — including 1:1 mail the pipeline
deliberately doesn't ingest.

## How to use it

1. Type a **Gmail-syntax query** — e.g. `from:cisco.com OR to:cisco.com`, `subject:proposal`,
   `"grant agreement"`, `after:2026/01/01`.
2. Pick a **time window** (defaults wide).
3. **Search** → matching threads list out.

## When to use it

- Hunting a specific commitment or attachment a donor sent.
- Finding 1:1 correspondence that won't appear in the account's Activity feed.

## Email search vs the top search (⌘K)

- **Top search (⌘K)** finds *records* (accounts, grants, contacts, help pages) by name — instant
  navigation.
- **Email search** finds *messages* inside Gmail by content — a different job. Don't confuse the
  two.

## Related

- [Connect your email & calendar](page:how-link-email) — the inboxes this searches.
