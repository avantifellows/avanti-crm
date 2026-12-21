# Tasks

What needs doing — yours and the team's. **This is the one place every pending task is
visible.** Anything that shows on an account's Tasks card, and everything behind the ⚠ badge
on Giving and Accounts, comes from this same list — so if it isn't here, it isn't pending.

![The Tasks view](img/tasks.png)

## What it's for

To-dos with context. Everything pending lands here:

- **Tasks and reminders you add** yourself.
- **Report deadlines**: due in the next 14 days on My focus; further out under **Later dates too**.
- **Annual asks** (target gifts) as their expected date approaches.
- **Grant submission deadlines** on live Foundation / CSR / Award grants.
- **Update meetings** — prep and invite before, "did it happen?" after.
- **Tracked follow-ups** from the daily summary.
- **Tagging triage** — an email or `-fr` channel the nightly job couldn't place.
- **Donor concerns** (the **Concern** tab) — the concern from an account's
  [AI summary](page:ai-summaries), the same one that shows as a **Donor:** flag on
  [Giving](page:view-giving). Mark it done once it is handled: it leaves both pages and is marked
  resolved on the summary card; it is raised again only by a newer message.

When you have anything overdue the page opens on the **Overdue** tab, which comes first: open tasks and
reports past their due date, each with an **Nd late** pill ([more](page:tasks-overdue-grid)).
Otherwise it opens on **My focus**: your work, in three sections.

- **Reporting due**: reports overdue or due in the next 14 days.
- **My action items**: tasks you added or were given, update meetings, and grant submission
  deadlines.
- **Asks due**: annual asks whose expected date is close.

What the AI picks up from email, Discord, the notes you write on account and contact pages, and
WhatsApp chats with donors (its suggested to-dos), donor concerns, follow-ups and tagging are on
the **Suggestions** tab. A next step you write in a note after a call ("we will
send the report", "we'll arrange a visit") becomes a suggested task the next morning, unless a
task for it already exists on that account. These work exactly as before; they just
don't crowd the morning list. **All** shows everything, grouped by account, and the category tabs
(Reporting, Manual, Asks, …) are still there.

The **My tasks / Everyone's tasks** switch at the left of the toolbar shows the whole team's, and
**Later dates too** (in **Filters**) widens the list to asks, deadlines, meetings and reports
further out. Category tabs with no tasks are hidden. *(The old separate "My tasks" page is now
this default view.)*

## How to use it

1. **Add a task / reminder** — **+ Task** at the top of this page, the **+** quick action, or **+ Task** on an account page; tie it to an
   account or contact so it shows in context there too. Once you pick an account, the **Grant** and
   **Contact** lists offer only that account's grants and people. After you save, the page stays
   where it was.
2. **Whose list** — the two buttons at the left of the toolbar: **My tasks** (the default) or
   **Everyone's tasks**. A task is yours if you own it — by transfer, as the account's FR POC,
   or (on an account with no FR POC) by the inbox its email arrived in.
3. **Work the list** — mark done (the row just clears, no page reload, and the counts follow), or
   click through to the linked account to act.
4. **Expand for context** — click **⋯** on a task to see the email or Discord message it came from,
   inline.
5. **Transfer** a task to someone else — select rows and use **Transfer**; it sticks through the
   nightly job.
6. **Filter** — **Filters** narrows the list you're on: by owner, source, event attended, or due
   within 14 days.

## Who owns a task

- A task on an account is owned by **the account's FR POC**, whichever inbox the email landed
  in. Change the account's FR POC and its AI-raised tasks move with it.
- On an account with **no FR POC**, a task raised from an email goes to **whoever's inbox the email
  arrived in**.
- A **Transfer** you make always wins over both. Tasks someone added by hand keep the assignee
  they were given; change it on the task.
- **No task is left without an owner.** A task added without an assignee goes to its account's FR
  POC. If the account has no FR POC either (and, for an AI-raised task, no inbox to go by), it goes
  to the team's default FR owner, set by an admin. This fills the task's owner only: the account
  still shows a blank FR POC until someone sets one.

## When to use it

- Start of day: **My focus** is your action list. Glance at **Suggestions** when you have time
  to triage what the AI picked up.
- After a call: add a dated follow-up reminder so it doesn't slip.

## Watch out

- **Dated items clear themselves** when the underlying thing resolves — log a meeting and its
  "did it happen?" task goes; the report deadline drops off once the row is marked done. You
  don't tick those off, you fix the cause.
- **Cancelled** is for a task that should never have been there (a wrong entry, a duplicate).
  Set it from the task's Status. It leaves every list and count, including the done count, and
  the nightly job won't bring it back. Don't mark a wrong task done: that counts it as finished work.
- A task you mark done **stays done** — the nightly job won't bring it back even if the wording of
  the underlying item changes.
- **Later dates too** is off by default on purpose. An ask nine months out is real, but leading
  with it buries what is actually due this week. The ⚠ badge counts the near-term ones only,
  for the same reason — so a badge of 3 with 5 rows on the page is the toggle, not a bug.
- **"Awaiting reply" items are gone** (September 2026). The nightly job used to raise one per
  unanswered inbound email; they were never shown on this page, and most of them weren't donor
  mail at all — invoices, bank alerts, newsletters. That lane is retired.

## Related

- [The nightly routine](page:nightly-routine) — the job behind the dated and tagging items.
- [The assistant](page:assistant) — ask about an account without leaving the page.
- [Overdue tasks, the Monday email and Grid mode](page:tasks-overdue-grid): the **Overdue** tab, the Monday email, and typing updates into a grid.
- [CRM tasks in Google Tasks](page:tasks-in-google) — your open tasks on your phone and in Gmail; **↻ Google Tasks** syncs now.
