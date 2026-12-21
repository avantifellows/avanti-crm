# Tasks on the grant page: tick done, edit, close with a note, and tasks from flags

The grant page's **Tasks** box is a working list. You can mark a task done, change who owns it and
when it is due, edit it, or close it with a note, without leaving the grant. A flag can make its own
task, and the task follows the flag: when the thing the flag points at is fixed, the task closes
itself and says who fixed it.

## What the box lists

This grant's open tasks, soonest first:

- tasks from the Tasks page whose **Grant** is this grant,
- this grant's reporting rows that are coming due (*Annual report due*),
- its meetings and its submission deadline, if any.

The account's other tasks stay on the account page. At the top, the box says how many are open and
has **+ Task on this grant**, which opens the task form with the account and grant filled in.

On a phone each task is a card.

## Marking a task done

Tick the box at the start of the row. The task drops out of the list, and a bar at the bottom says
**Done** with **Undo** for five seconds. Undo puts the task back as it was.

- **A reporting row** asks for its proof first: the link to the report that was sent. It is marked
  done with that link, as on the Reporting box.
- **A task made from a flag that is still on** asks before it closes: the flag stays until what it
  points at is fixed, so ticking the task does not clear it. Choose **Mark done anyway**, or
  **Don't flag…** if the flag is wrong for this grant (it then needs its own note).
- Meetings and the submission deadline have no tick: **Go ↓** takes you to their box.

## Owner, due date and Edit

**Owner** is a menu of the team and **Due** a date: change either in the row and it saves. **Edit**
opens the full task form. Only people with edit access see these controls.

## Close… with a note

**Close…** is for a task that will not be done as written. Pick why:

- **Cancelled**: not doing it.
- **Not needed**: it turned out not to be needed.
- **Done elsewhere**: already done, somewhere else (it is recorded as Done).

A note is required, and it stays on the task, so the next person can see why it closed.
**Show done** at the bottom of the box lists the closed tasks with their notes, who closed them and
when, and **Reopen**.

## Tasks from flags

Each line in **Needs attention**, and each flag in a red box's banner, has **+ Task**. It makes a
task for that flag on this grant, owned by the grant's FR POC (or, when the account has none, the team's
default FR owner). There is only ever one open task per
flag: press **+ Task** again and you get the same task, and if it was closed it is reopened. Once a
flag has its task, the link reads **Task ↓** and takes you to it.

Two flags already have a task of their own, so **+ Task** takes you there instead:

- a **report overdue or due soon** flag: its task is the reporting row, marked done with its proof;
- the **AI read** concern about a donor: its task is the concern task on the account.

### The task follows the flag

Each time the grant page loads, it checks the tasks made from flags:

- **The flag cleared because someone fixed it** (linked the MoU, added the budget document, checked
  the line budgets, started the renewal): the task closes as **Done**, with a note naming the fix,
  who made it and when, for example *MoU link added by Asha Example on 2026-12-21*.
- **The flag cleared but no edit is behind it**: the task stays open and is marked
  **Flag cleared: check**. Close it yourself if the work is done.
- **The flag was switched off** with Don't flag or Not needed: the task closes as **Cancelled**,
  with that note.
- **The flag fires again** after its task closed by itself: the same task reopens. A fix made before
  it reopened does not count.

Some things never close a task:

- the grant moving to **Ended**;
- the Budget app being unreadable for a day (the budget flags read *unknown*, not *fixed*);
- ticking the task done, which does not clear a flag that still fires.

Changes the page makes by itself are recorded as made by **flag check**, in the task's history.

## Not yet

- The account page gets the same list later.
- Flag tasks are checked when the grant page loads, not overnight.
