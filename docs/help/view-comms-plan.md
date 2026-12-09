# Comms — plan & deliverables

**What we owe each donor this year, when it's due, who owns it, and the rules we owe it under.**
The comms team plans the year in a spreadsheet — *Donor Comms Requirements* — one row per grant:
whether the donor is a **core donor**, how much comms work the relationship carries, the donor's
**official LinkedIn/Instagram handles**, the **deliverables per quarter**, and the donor's own **ask**
in their words. All of that now lives in the CRM as editable rows, so an FR looking at a grant sees
what comms promised, and comms works a dated list instead of a spreadsheet nobody else reads.

> **The plan and the engagements are now the same rows.** A deliverable from the sheet and a
> moment the AI spotted in email or Discord are both rows in this one grid — the sheet ones
> arrive Confirmed, the AI ones arrive Suggested and wait under **Needs review**. The per-donor
> [Comms tab](page:view-comms-engagement) is the same data filtered to one donor. The
> [Field stream](page:view-field-stream) is separate: that's the feed of field photos.

## The important part: donor comms rules

Some donors restrict what we may post. **Example Analytics' MoU forbids social-media mentions entirely.**
**Sample IT** requires written PR-team approval, an Sample IT-led or joint release, approved quotes, the
horizontal logo, and email sign-off before anything is reshared. **Example Foundation** wants a draft and a tag
check routed through their comms person. **Example Bank** wants no comms at all.

Those rules land in the donor's **ask**, and anything that reads like a restriction is shown as an
**amber ⚠ banner** on both the grant and the account — not a quiet field you have to go looking for.
The **Has rules** tab in the Comms plan view lists every such donor. Read it before you post.

## Where each piece lives

Each deliverable is its own row, tied to the **grant** that promised it — one row per thing we owe,
carrying its quarter, due date, owner and status. The donor-level settings sit on the **account**,
because a donor has one set of handles and one comms POC however many grants they fund.

| Per deliverable (tied to a grant) | On the account (donor) |
|---|---|
| Quarter · **due date** · owner · status | Core donor (yes/no) |
| What we owe, and the post link once it's out | Comms engagement (H / M / L / NA / TBD) |
| The grant also holds the donor's ask + restrictions | Official SM handles (LinkedIn / Instagram) |
| | Comms POC — the donor-side person we route through |

The **account's Comms tab** rolls up every deliverable across the donor's grants, each line labelled
with the grant it came from — so a donor funding four grants reads as one plan. **NA** means the donor wants no comms;
**TBD** means the level hasn't been decided yet. Both are real answers, not blanks.

## The grid — edit it like a spreadsheet

**Comms → Plan & deliverables** is one editable table, and it replaced the old separate Engagements
board. Each row is one deliverable. Every cell with an underline edits in place — quarter, deliverable
text, due date, owner, status, type, post link — and saves on the spot. No form, no drill-in, no Save
button.

- **Tab / Shift-Tab** move across a row; **↑ ↓ / Enter** move down a column. Fill a column the way
  you would in Excel.
- **Tick rows** to set owner, quarter or due date on all of them at once, or mark them done. That's
  the safe version of drag-fill.
- **Every committed grant has a row**, even with nothing planned — those show **+ plan a deliverable**,
  which creates a real row you then edit. That's the gap list: if a grant is blank, nobody has promised
  the donor anything this year.
- **+ Deliverable** (top right) adds one for any donor — pick the donor and grant in the form. Use
  this when a grant already has deliverables; the blank-row button only appears on grants with none.
- **Tabs**: This quarter · Overdue · All planned · Nothing planned · Needs review (the AI's
  suggestions, kept out of the way) · Has rules · Done · All.
- **Donor**, **Type** and **Engagement** sit next to the search box as **clickable pill lists** —
  each opens a searchable checklist, so you can pick several at once. Everything else is under
  **Filters**: owner, FR POC, quarter, **due between** (a date range), status, source (from the
  sheet / AI-detected / added by hand), core donors only, donors with comms rules, and **Mine**.
  Filters stack, and each shows a chip you can clear.
- **Dates read dd/mm/yyyy** and only turn into a picker when you click them, so the Due column
  stays narrow enough to keep Owner, Status and Type on screen.

**Deliverable types** are a managed list: SM post, press release, partnership announcement, student
story, photo story, video, newsletter, report, event post, volunteer engagement, office visit, plus
the moment types the AI uses (field visit, donor visit, fireside chat, event, students at office,
results story). Add your own under **Settings → Lists → Comms type** — no deploy needed.

Scope is the **committed** grants (Approved or Signed) — 55 of them. Cold leads are deliberately left
out so the grid stays a work list.

## Where a deliverable shows up

There's one table behind all of this, so an edit in the grid is the same row the donor page shows:

- **Grant page → Comms plan card**: that grant's deliverables, grouped by quarter, with the due date
  and status editable there too, plus **+ deliverable**.
- **Donor page → Comms tab**: every deliverable across the donor's grants, each labelled with the
  grant it came from, above the donor's settings (core donor, engagement, handles, POC).

Overdue anything — past its due date and not Done — shows in red, and has its own tab.

## Where the data comes from

`comms_plan.py` pulls the comms sheet and writes only the comms columns onto accounts and grants that
already exist. It is **re-runnable** — a second run writes nothing — and it never creates or deletes
an account or grant. Rows it cannot place (a grant code the CRM doesn't have, e.g. a funder still
unconfirmed) are **skipped and listed**, never guessed into the nearest match.

A few sheet-vs-CRM mismatches are reconciled by name, because the sheet's grant codes and the CRM's
don't always agree: one code is a typo (the sheet reuses Sample Insurance's CoE code for the Nagaland grant),
and the AF USA re-grants need care. Acme Capital and Example Family Fund now carry their deliverables on their **own**
grants (`USA-ACMEOPP-UNRESTRICTED` and the other's own record), alongside their handles and
POC; only **Sample Impact Fund** still sits under the AF USA account, because its sheet row points at the AF
USA mirror grant. So Sample Impact Fund's donor page shows its settings while its one Q2 deliverable appears
under AF USA.

Two related rules keep the import honest. A code that names **two** grants — an archived original and
its live successor, which happens with Sample Finance and Sample Chips — always resolves to the live one. And a
plan is never written onto an **archived** grant, because the grid and the donor rollup both hide
archived rows, so it would vanish without a word; those rows are skipped and listed instead.

The sheet stays the comms team's working surface; the CRM is where the rest of the org reads it. Run
the pull again after a planning session to bring changes across.
