# Automatic bank feed (Stripe Financial Connections)

*Admin-only.* Links AF USA's own bank account (Chase) to the CRM so deposits flow into
[Bank Recon](page:view-bank-recon) **automatically** each night — replacing the manual
Chase CSV upload.

## How it works

The CRM uses **Stripe Financial Connections** to read AF USA's bank transactions. You
log in to the bank once, inside Stripe's own secure window — the CRM never sees your
bank username or password, only the resulting transactions (deposits in, for
reconciliation). Money can't move; this is read-only.

## Linking the account (one-time, admin)

1. Go to **`/admin/stripe-fc`** (type it after the site address). Admins only.
2. Click **Link a bank account**.
3. Stripe's secure window opens. Pick AF USA's bank (Chase), log in, choose the
   operating account.
4. Done — the page confirms how many accounts linked. The nightly pull picks them up
   from then on.

Chase asks you to re-confirm the connection roughly every 90 days (one click on the
same page).

## Checking status / re-consent

The `/admin/stripe-fc` page shows the **live status** of the linked account when it
loads:
- **✓ Bank connected — transactions sync nightly.** — all good, nothing to do.
- **⚠ Bank consent has lapsed** — Chase expired the connection (happens ~every 90
  days). Click **Link a bank account** and log in again to reconnect. It also shows
  each account's status (`active` / `inactive` / `disconnected`) and **Last synced**
  time, so you can tell at a glance whether the feed is healthy.

You don't have to visit this page to catch a lapse: when the nightly pull finds the
feed disconnected, admins see a **⚠ reconnect** badge on the **Bank feed (Stripe)**
menu item and a red banner on **[Bank Recon](page:view-bank-recon)** (AF USA), each
linking straight here. The badge clears automatically once you reconnect.

## The morning health email

Every morning at **08:00 IST** the CRM probes every connector it depends on — this bank
feed, Razorpay (AF India), the Stripe card feed, and the Gmail mailbox tokens — and
emails the CRM owner **only if something is failing**. No email means everything is healthy.

It exists because a feed can look fine and still be dead. In July 2026 the Chase link
stayed `active` and the nightly job kept exiting cleanly, but Chase was **failing every
transaction refresh** behind the scenes — so no new bank credits arrived for ~12 days
and nothing flagged it. The check catches three distinct ways this feed can fail:

- **Consent lapsed** — the ~90-day Chase expiry (also shown as the ⚠ badge above).
- **Refresh failing** — connected, but the bank hasn't completed a transaction refresh
  in over 14 hours (two pulls in a row). This is the silent one. If it persists,
  reconnect at `/admin/stripe-fc`.
- **Stale pull** — no successful pull in over 14 hours, meaning the pull job itself
  stopped running (a VM/cron problem, not a bank problem).

A one-off refresh blip is normal: it raises neither the in-app ⚠ badge nor the email,
because the check looks at when the last refresh *succeeded*, not just the latest
attempt. The email re-sends each morning until a persistent failure is fixed.

## After linking

- The CRM pulls bank credits **every 6 hours** automatically. To pull immediately, click
  **Pull transactions now** on the same `/admin/stripe-fc` page.
- New bank deposits appear as **untagged rows in [Bank Recon](page:view-bank-recon)**,
  the same place Chase-CSV rows landed. Tagging each deposit to a donor stays the one
  manual step.
- Transfers, CD/sweep movements, maturities, and internal credits are **not** gifts —
  the importer auto-tags them **Reconciliation** so they never count toward a donor. It
  errs toward flagging; if a real gift got mis-flagged, re-tag it in Bank Recon.
- A credit already imported from a manual Chase CSV/PDF for the same date + amount is
  **skipped**, so overlapping the old CSV upload never double-counts.

## What's stored

Only identifiers — the linked account's Stripe id, its bank name and last-4. The
credential that authorizes reads is AF USA's Stripe secret key, which lives in Google
Secret Manager, never in the CRM database or the browser.
