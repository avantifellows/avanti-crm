# Donor Files

Every donor document we hold in Google Drive, in one searchable list — with the donor, grant, financial
year, a plain-English description of what each file is, and where it originally sat. You can **reclassify
and tag a file in place** so the whole team shares one view of what's on file for each funder.

## Where it lives

**Documents → Donor Files** in the left nav. Two ways to look at the same data — switch with the
**Tree / List** toggle (top right):

- **Tree** (default) — a **Donor → Grant → Type** folder tree that mirrors the target Drive structure.
  Every branch shows a file count and a **⚠ needs-review** badge, so you can see at a glance what's not
  yet placed. Reclassifying a file (its grant/type) moves it to the right branch — a live preview of the
  re-org. Expand down to the files; click one to open it in Drive.
- **List** — the flat, filterable table (search, column sort, CSV export) for bulk work.

Both share the same inline editing and the filters below.

## What each row shows

- **File** — the document name; **click any row to open the file** in Google Drive (new tab).
- **Donor** — the account the file belongs to, taken from its Drive folder.
- **Match** — a status pill for how confidently the file is tied to a grant:
  - **Matched** — linked to a grant in the CRM.
  - **Needs-review** — we couldn't pick a single grant automatically (e.g. the donor had more than one
    active grant that year). Yours to resolve.
  - **No-CRM-grant** — the donor has no grant record in the CRM at all.
- **Grant · FY · Type · Review · Tag** — editable classification (see below).
- **Format** — the file format (PDF / Doc / Sheet / Slides / Image), read-only.
- **Description** — a one-line summary of the document's contents.
- **Original location** — the file's **pre-reorg folder path** (donor folder + its original
  sub-folders, captured before any Drive reorganisation) — the basis for planning a re-org.

## Filter, search, export

- **Donor** filter — a multi-select pill: tick one or many donors (with its own search box + *Select all*).
- **Match status**, **Review**, **File type** and **FY** dropdowns narrow the list further.
- The **search box** matches file name, description, original path, donor, grant and tag.
- **Export** (top right) downloads the currently filtered list as CSV.

## Reclassify a file — then press Save

Edits **stage**: change what you like on a row and nothing is written until you press **Save** at
the end of that line. Pick the **Type first** — it narrows the Sub-type list to the ones that
belong to it, and a stale Sub-type the new Type doesn't offer is cleared rather than carried over.
Save lights up only when something has actually changed.

- **Grant** — the grant code the file belongs to (free text; use it to fix a Needs-review file).
- **FY (span)** — the year the document covers. An **AF USA** donor's files are offered
  **calendar** years (*CY 2026*), an AF India donor's **fiscal** years (*FY 2026-27*) — the same
  rule the grant page uses. A file whose donor has grants in both entities, or none, keeps the
  fiscal list. Two boxes: set only the first for an ordinary
  single-year document, and the second as well when it genuinely spans — a three-year MoU reads
  **FY 2025-26 → FY 2027-28**. Everything that matches a file to a grant still reads the first
  year, so a span never changes where a document belongs.
- **Type** — a **dropdown** of what kind of document it is: *Proposal & Budget, Agreement / Grant
  Letter, Report / Update, Receipt / 80G / 10BE, Due Diligence, Research…* The options come from the
  **Admin → Lists** *Donor file type* list (admins add/relabel there).
- **Review** — a **dropdown** for your workflow state: *Unreviewed → Reviewed → Reclassify → Not
  relevant* (managed list *Donor file review status*).
- **Sub-type** — the finer class within the Type (*80G, Utilization Certificate, MoU, Budget,
  Organisation information form…*), from the managed list *Donor file sub-type*.
- **Grant** — which of *this donor's* grants the document belongs to. Only that donor's live grants
  are offered, so a file can't be attached to someone else's by mistyping a code. Three other
  choices: **Donor-level** for a document covering several of the donor's grants (an annual report
  across two projects, a combined budget) — it keeps its Type, so the tree reads *Donor-level →
  Report / Update*; **Needs a grant** and **No grant in the CRM** for the states in between.
  A branch showing `SOME-CODE — no such grant in the CRM` means the file points at a grant that has
  since been removed.
- **Notes** — free text, for anything a label can't carry: "raw expense sheet", "Example Family Fund's format".

**Tag is not yours to set** — it's shown, not editable. The tools write it and the tools read it
back: `dup-of:<file id>` from the duplicate finder, `superseded-by:<file id>` from the revision
pass, `model-disagreement` and `low-confidence-promote` from the classifier. Typing into it used to
be possible and it put the placeholder text itself into two files. Use **Notes**.

> **"There are still files to tag"** means: set a file's **Type**, **Sub-type** and **grant**. The
> *Tag* column above is a separate, optional label — it is not what that phrase refers to.

In the **tree**, the folders you have opened stay open when you edit a file, and the page keeps your
scroll position. Changing **Review, Sub-type, FY, Tag or Notes** updates just that row. Only a change
of **grant** or **Type** re-files the document, because the tree is grouped donor → grant → type.

> Reclassifying here builds toward a **re-org**: once files are correctly typed and their full paths
> are visible, we can plan how to restructure the donor folders in Drive.

> Editing here is a **classification layer** — it records what a file *is*. It does **not** move the file
> in Drive or change the grant record; it only updates this index.

## How the Type is decided — and when it's a guess

The **Type** comes from three signals, most specific first:

1. **The filename.**
2. **The folder the file actually sits in.** A well-named subfolder is good evidence — a
   `Laptop and chromebook shipments` or `Consultant Invoices` folder is treated as knowing what
   its contents are, and that alone types files whose names are just numbers (`896.pdf`).
3. **Folders further up the path, nearest first** — each step away from the file counts for
   less, and an ancestor-decided Type is marked **low confidence**, because a folder five levels
   up describes a file's neighbours rather than the file. A clear filename beats a distant
   folder: `TML addendum AF signed.pdf` stays an agreement even inside a `Consultant Invoices`
   folder.
4. **The file's own description**, when the path is inconclusive. That's how a file called
   `811.pdf` gets typed at all — its description says it's a tax invoice for a Lenovo laptop.

Every row shows its **Conf** — `high` / `medium` / `low` — in both the List and Tree views;
hover it for the reason the Type was chosen. Filter on **Type confidence → low** to work through
the guesses. `high` means the filename or its own folder
said so; `medium` means it was read off the description.

**Government paperwork is its own Type — `Govt MoU / Permission`.** There are two kinds of
agreement in a donor folder and they are not the same thing: the one signed with the **donor**
(the CSR grant agreement, its addenda, the grant letter) and the one signed with **government**
— an MoU with a state or with Navodaya Vidyalaya Samiti, a school permission letter, a govt
circular. One is funding, the other is permission to operate.

This is decided from the **filename only**, never the folder: folders like
`Permissions & Agreements` and `MoU + Govt permission` hold both kinds, so a folder rule would
retype real donor addenda as government documents. A donor agreement that merely names the
school it runs in — `Sample CSR Grant Agreement_JNV Coaching` — stays donor-side.

**Vendor bills are their own Type — `Invoice / Bill`** — deliberately separate from
`Receipt / 80G / 10BE`. 80G and 10BE are tax receipts issued *to donors*; a laptop or consultant
invoice is expense evidence. Keeping them apart means finance can find either without wading
through the other. The donor-facing tax documents always win a tie, so a `Form 10BE` file is
never retyped as an invoice even when it sits in an invoices folder.

This replaced a flat rule that mashed the whole path into one string, so an ancestor folder
outvoted everything else. Real example: `avanti 11 laptop bill.pdf` — a laptop invoice — sat in
`.../MoUs and FY docs/Laptop and chromebook shipments/`, matched "MoU" from that ancestor folder,
and filed as an **Agreement / Grant Letter**. Its neighbour `71 laptop courier invoice.pdf` filed
correctly as a receipt, purely because it said "invoice" and "bill" wasn't in the vocabulary.

Nobody's edits are touched by a re-run: any file a person has reclassified, or that carries a
review status, is skipped.

## Duplicate files

The same document is often filed several times in Drive — the same name twice in one folder, a
`Copy of …`, a `… (1)` download artifact. The CRM never duplicates a file (one row per Drive file), so
these are real Drive duplicates.

**Marked duplicates are hidden by default** in both the Tree and List views, so a donor reads as one row
per document. Press **Duplicates** (top right) to bring them back into view; the surviving row carries
the review status **Keep (canonical)** and each copy carries **Duplicate — delete** plus a
`dup-of:<file id>` tag pointing at the one that was kept.

Only three patterns are ever marked automatically:

- the **same filename twice in the same folder**,
- names that are **identical once a trailing `(1)` / `(2)` is removed**,
- a **`Copy of X` sitting in the same folder as `X`**.

Everything else is deliberately left alone, because it usually isn't a duplicate:

- **A `.docx` and a `.pdf` of the same document** — a draft and its signed version. Both are wanted.
- **The same filename in a different year or project folder** — e.g. a grant-request letter that exists
  in the Year 4, Year 5 and Year 6 folders is three different letters, and one proposal template filed
  under two states is two different proposals.
- **A `Copy of …` in a *different* folder** — an 80G receipt filed under a second grant year may well be
  deliberate.

Those cases are listed as **needs human review** instead, for someone to judge.

Marking is a **CRM record only — nothing is deleted from or moved in Google Drive.** Removing the copies
in Drive stays a deliberate manual step. Before the copies are marked, the surviving row inherits any
grant, FY, type or sub-type it was missing from them, so the classification isn't lost with the copy.

Admins run it one donor at a time: `previewDuplicateFiles` for the dry run, then `markDuplicateFiles` to
apply. **Photos are excluded** — student and event images duplicate heavily across visit sub-folders and
are handled separately.

## Where the data comes from

Files are indexed from Drive, described with AI, and matched to CRM grants by folder + financial year.
**New files created in any donor Drive folder are picked up automatically every hour** — classified the
same way (donor from the folder, FY + type from the path, grant from the CRM, AI description) and added
here, landing as **Needs-review** when the grant can't be resolved unambiguously. The hourly sync only
*adds* new files; it never overwrites your reclassification of existing ones. If the list is ever empty on
a fresh environment, an admin runs a one-time `seedDonorFiles` to load the snapshot.
