# Overdue tasks, the Monday email and Grid mode

Three things on the Tasks page help you keep your own list current: an **Overdue** tab that shows what
is past its date, an email every Monday listing it, and a **Grid** mode where you update tasks by
typing into cells, as in a spreadsheet.

## What counts as overdue

A task or report is overdue when all three are true:

1. It is **a task someone added** (on the Tasks page, an account page, from Claude or a WhatsApp
   sweep) or **a report owed on a grant** (a reporting row).
2. It is **still open**: not Done, dismissed or Cancelled.
3. Its **due date is before today**, India time.

For example, Example Analytics' FY 26-27 programme report was due on 23 November and is still open. On
5 December it shows on the Overdue tab under its owner with a rose **12d late** pill, and it is on
that owner's Monday email.

Some things are never on the Overdue tab, however late their date:

- **The AI's suggestions** (to-dos it read from email and Discord, donor concerns, follow-ups). The
  AI guesses those dates. A late suggestion still shows its **Nd late** pill on the other tabs.
- **Annual asks.** An ask past its expected date usually means a donor has lapsed, not that someone
  is late with a piece of work. On 5 December 2026, 227 asks were past their date, some back to 2012.
- **Update meetings.** These clear themselves when the meeting is logged.

## The Overdue tab

The Overdue tab comes first on the Tasks page. Its count shows in rose when you have anything overdue,
and the page opens on it. When you have nothing overdue, the page opens on **My focus** as before.

On **Everyone's tasks**, the Overdue tab is grouped by owner, and the owner with the oldest item comes
first. Each group's header reads like "Asha Example · 2 overdue · oldest 12 days". It shows the whole
team's late work on one screen.

To clear an item from the list:

- **Done.** Mark it done. A report still needs its proof of submission.
- **The date moved.** Change its due date.
- **No longer needed.** Cancel it: set its Status to Cancelled in the grid, or select rows in List mode and press **Cancel**. A cancelled task leaves every list and is not counted as done.

## The Monday email

Every Monday morning (about 3am India time) the CRM emails each person who has anything overdue,
from the CRM's own address, crm@avantifellowsusa.org (the one donor receipts come from). The subject is "You have N overdue items in the
CRM". The email lists each item with its account, its due date and how many days late it is. The
**Fix them in the grid →** button opens the Tasks page on the Overdue tab in Grid mode.

Nobody gets an empty email: no overdue items, no email that week. Each person gets at most one email
a week, even if the job runs twice.

A task can be owned by someone who has left Avanti, or by a name that matches nobody on the
[Team](page:view-team) page. Those items go on the CRM owner's email under **No live owner**, so they get
reassigned instead of forgotten.

## Grid mode

The **List | Grid** switch sits at the top of the Tasks page. The CRM remembers your choice on your
computer.

Grid shows only the rows you can type into: tasks someone added, and reporting rows. Each cell saves
as soon as you leave it, with no Save button.

| Column | What you can change |
|---|---|
| Task | the title (a reporting row's title comes from the grant, so it is fixed) |
| Owner | who the task is assigned to (a report's owner is the account's, so it is fixed) |
| Due | the due date |
| Status | Open, Doing, Done or Cancelled. Done or Cancelled removes the row; a report's Done asks for proof |
| Notes | a note. On a reporting row this is the report's own note, which also shows on the grant page |

**Keys.** These work as they do in Sheets:

| Key | What it does |
|---|---|
| Tab | the next cell |
| Shift-Tab | the previous cell |
| Enter or ↓ | the cell below |
| ↑ | the cell above |
| Enter or F2 | opens a text cell for editing |
| Any letter | opens a text cell and replaces its value with what you type |

**Paste from a sheet.** Copy a block of cells in Google Sheets or Excel, click the cell where it should
start, and paste. It fills right and down from there and saves everything at once.

- **Dates** can be typed as 12/12/2026 (day first) or 2026-12-12.
- **Status** must be one of the options, such as Open or Done.
- **Bad values.** A value that can't go in its cell, such as "next week" in a Due cell, is outlined
  in rose and the cell keeps its old value. Hover over it to see why. The other cells still save.

**Add a task.** Type a title in the box above the grid and press Enter. The task is yours, with no due
date: set one in the grid.

## Watch out

- **Grid hides the AI's suggestions, asks and meetings**, because there is nothing to type into on
  them. Switch back to **List** to see everything.
- **A report's due date can be changed in the grid.** Its status can't be changed by typing: Done
  always goes through the proof dialog.
- **Someone else's task.** If you can edit the CRM, the grid lets you change any task you can see.
  Every change is logged.

## Related

- [Tasks](page:view-tasks): the page itself, its tabs and who owns a task.
- [Reporting](page:reporting): report deadlines, and why Done needs proof.
- [Edit in place](page:how-inline-edit): the inline editing the grid is built on.
