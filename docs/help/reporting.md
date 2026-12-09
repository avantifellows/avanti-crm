# Reporting deadlines

Track what each funder needs from us and by when — narrative reports, audited utilisation
certificates, program updates — so nothing is filed late.

## Where it lives

Every **grant** has a **Reporting timeline** card (its own section on the grant page). An **account**
also shows a read-only roll-up of every reporting obligation across all its grants, so you can see a
funder's whole reporting picture in one place. You add and edit obligations on the **grant**.

## Add a deadline

On a grant, **+ Reporting** opens a short form:

- **Report type** — pick a standard kind (Program Update Reports · Finance / Utilization Reports ·
  Compliance Reports · Utilization Certificate — Company Certified · Utilization Certificate — Audited),
  or type your own. The standard list is editable in **Admin → Lists**. *How often* is the separate
  **Frequency** field below — the type is just the kind of report.
- **Report format** — optional; a note on the format, or paste a Google Drive link to the template.
- **Needs input from** — tick **Program update** and/or **Financial update** when the report needs
  them (see below).
- **Deadline** — the due date.

It becomes a **task 2 weeks before** it's due (in [My tasks](page:view-tasks) and the morning nudge),
and you **mark it done** from the card or the task. Done obligations drop to the bottom and stop nudging.

## Who needs to give input

Most reports need a program update from Ops, numbers from Finance, or both. Tick what this one needs:

- **Program update** — the grant's **Ops PoC** is added to the report's task, so it shows on their
  Tasks page 2 weeks ahead, the same day it shows for the FR owner.
- **Financial update** — the task says **"needs Finance input"**. Finance staff aren't CRM users, so
  the FR owner asks them. **Utilisation certificates and finance reports** (any type with "UC", "Utilisation" or
  "Financial" in it) tick this automatically; untick it if a particular one doesn't need Finance.

The ticks show as small **Program** / **Finance** tags under the report type. There is still **one task per report**: whoever marks it done closes it for everyone. A report on an account with no grant has no
Ops PoC, so a Program tick there only adds the label.

## Recurring reports — add once, not twelve times

For anything that repeats — a monthly program update, a quarterly UC — set **Frequency** to
**Monthly / Quarterly / Half-yearly / Annual** instead of *One-off*. Then give:

- the **first deadline** (the start date), and
- **either** a **number of reports** (e.g. 12) **or** an **end date**.

The CRM creates one dated row per occurrence — so a monthly report for a year is **one entry that fans
out into 12 deadlines**, each with its own task and its own *mark done*. Recurring rows show a small
**↻** next to the type.

A series that starts on a month-end (say the 31st) stays on month-end — it clamps to 30th/28th where a
month is shorter, and never drifts earlier.

## Cancel a deadline

If a deadline was added by mistake (entered twice, on the wrong grant) or the donor no longer wants
that report, press **cancel** on its row, on the grant or on the [Compliance Tracker](page:view-compliance-tracker),
and say why in one line. A cancelled deadline:

- stays on the grant, greyed out, with its reason under the status;
- stops counting as **open, overdue or due**, and does **not** count as **done** either;
- raises no task and no nudge;
- can be **reopened**, which clears the reason.

Don't mark a report done to get rid of it: done means it was submitted, with proof.

## Reporting cadence

The **cadence** next to the card's title ("Quarterly Report, Annual Report") is what the donor asks for, as a
label. **edit** (or **+ cadence** when there is none) changes it. It does **not** move any dated
deadline: those are rows of their own. To change the actual dates, edit the rows, or cancel the
remaining ones and add a new recurring series at the new frequency.

## Edit or delete a whole series

- **Edit one occurrence** — the row's **edit** changes just that date/type/format. If it's part of a
  series, tick **"Apply this type, format & inputs to every report in the series"** to change them all at once
  (dates stay per-occurrence).
- **Delete one** — **delete** removes just that row.
- **Delete the series** — **del series** removes every occurrence in that recurring series.

## Related

- [Grant detail](page:view-grant-detail) — where the Reporting timeline card lives.
- [My tasks](page:view-tasks) — where a due report shows up as a task.
