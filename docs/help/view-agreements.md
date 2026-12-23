# Agreements

**COMPLIANCE → Agreements.** One row per committed grant, with the four documents the finance
team is always asked for — **MoU / agreement, proposal, budget, reports** — as direct links, a
red flag wherever one is missing, and **what we owe the donor when**. It is the page to open when
someone asks "do we have a signed MoU for this?" or "what am I due to report this quarter?".

## What it's for

Every one of those documents already lived in the CRM, but on the grant's own page — so answering a
question across the portfolio meant opening fifty-five grant pages one at a time. This is the same
data, flattened, sortable and exportable. The CFO can pull the whole book in one **⤓ CSV**.

## What's in a row

- **Donor / Grant** — with the entity (AF India or AF USA), the grant code and its cost centre.
  Click any row to open the grant itself, which is where you fix a gap.
- **Stage** — Approved or Signed. Money that is committed; pipeline grants are deliberately excluded,
  since they have no paperwork yet by definition. **"Signed" claims we hold an executed agreement**,
  so a grant whose MoU cannot be found is **Approved**, not Signed — six were corrected on
  2026-08-11. If you mark one Signed, the MoU link should be there too.
- **Term** — the grant's period, or its start → end dates when no period is set.
- **Amount** — the current year's committed figure. AF USA books on the **calendar** year, AF India
  on the **fiscal** year, and the small grey label under each number says which one you're reading.
- **MoU · Proposal · Budget · Reports** — one column each, so reading *down* a column answers
  "who has no budget?" at a glance. A ✓ link where we hold the document, a red **—** where we
  don't; the link opens the file in Drive directly.
- **Gaps** — how many of the four are missing, or a green *complete*. Sorted by this on load, so the
  worst-documented grants are at the top.
- **Reporting** — the cadence the grant commits to (from the grant's reporting frequency, or from
  whichever monthly / quarterly / half-yearly / annual report dates are filled in), and the **next
  report due** with its type. An amber *nothing scheduled* means no reporting timeline exists at all
  — a real gap, not a display quirk. Overdue reports get a red count.
- **FR POC** — who to ask.

Thirteen columns is wider than most screens, so **Donor and Grant stay frozen** while everything
else scrolls under them — you never lose track of which grant a row belongs to.

A next report marked **account-level** comes from a timeline row filed against the donor rather than
a specific grant. It's still something we owe, so it shows against each of that donor's live grants.

## Tabs

**Missing docs** *(default)* · **No MoU** · **Reporting due** · **No schedule** · **Complete** ·
**All**. Filter further by entity, donor, stage, FR POC, which document is missing, overdue-only, or
a due-date range — then export exactly that set.

## Fixing a gap without leaving the page

The four document links and the FR POC **edit in place**, the same way the comms grid does — you
close a gap where you spot it instead of opening the grant, scrolling to Documents and coming back.

- **A document link** — click the **✎** next to it, paste the Drive URL, press Enter (Escape
  cancels). The red **— MoU** becomes a ✓ link, the Gaps count drops and the tab counts above
  re-count immediately, so the queue shrinks as you work it.
- **FR POC** — a dropdown that saves on change.

Every edit goes through the same validated, change-logged path the grant page uses
(`setInlineField`), so it shows in the Edit log like any other change and viewers — anyone
without edit rights — still see a plain read-only table.

Everything else is **derived** and edits elsewhere: the amount and term live on the grant, and the
**cadence comes from the cash-flow sheet**, so typing over it here would only be undone by the next
sync. If a document exists in Drive but isn't linked anywhere, the grant page's **Find documents**
action proposes links from the donor's folder for you to review.

## Sweeping email for the missing pieces

Most gaps on this page are documents that were emailed and never filed. An admin can run **Grant documents** in [Search email](page:search-email-paperwork). It searches **every mailbox that has authorised Gmail**, matches each attachment to a
grant and a specific field, skips anything Drive already holds, files the rest into the donor's
**_From email** folder, and fills the empty link — so the row here goes green without anyone
copying a URL by hand.

Reports are the exception to "link the file": `reports_link` stays a **folder** link, because a
grant accumulates reports for years and a link to one quarter is wrong by the next. Everything
else links the document itself.

It prints its whole plan and writes nothing until it's run with `--apply`, and it declines rather
than guesses: a draft, a template, an unsigned copy, a vendor contract, or an attachment it can't
pin to exactly one grant is set aside with the reason shown. Files land in a staging folder rather
than the donor's curated sections, because nobody has filed them by hand yet.

## Related

- [Grant detail](page:view-grant-detail) — the full record behind each row.
- [Donor Files](page:donor-files) — every file in a donor's Drive folder, classified.
- [Reporting](page:reporting) — how reporting timelines and deadlines work.
