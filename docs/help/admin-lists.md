# Lists

The dropdown vocabularies used across the CRM — grant statuses, types, categories, the Board POC
roster — live in one page so you can add, relabel, reorder, or hide options **without a code
change**. Open to admins and the **Fundraising team** (**Settings & cleanup → Lists**).

## What you can change, per list

Each list has a tier, shown as a badge:

- **Free** — add / relabel / reorder / hide options freely (e.g. Grant type, Comms type, Board role,
  **Board POC** — the India and US board members and advisors offered as a contact's or account's
  Board POC; see [Owners and Board POC](page:board-poc)).
- **Grant status** — you can *add* a status, but each one **must map to a funnel bucket + a
  probability** (see below). Existing values can't be renamed (logic keys on them) but you can relabel
  how they *display*.
- **System** — wired into the app's logic (Entity, Team role, Currency, the various statuses). You can
  relabel, reorder, or hide, but **not add or remove** values — their keys are fixed in code.

Every option has a **value** (the stable key stored on records and matched by logic — set once, never
changes) and a **label** (what people see — freely editable). Relabelling only changes the display, so
it's always safe.

## Adding a grant status (the funnel mapping)

Because the pipeline is driven by these statuses, adding one **forces you to say what it means**:

- **Funnel bucket** — one of **committed / pipeline / cultivation / out**. This decides the account's
  funnel position and whether the ask counts as *live*.
- **Probability %** — the ask's landing weight, used in the weighted pipeline forecast.
- **Account chip** (only for a **bucket = out** status) — a label to show on the account (e.g.
  *Deprioritized*). Leave blank and an *out* status just drops the account back to *Contact*.

So a new status like *Verbal yes* → bucket **pipeline**, probability **75** classifies correctly the
moment you save it — no engineering needed. (*Deprioritized* is itself just a seeded *out* status with
the chip "Deprioritized".)

## Hiding vs deleting

There's no hard delete — **hide** an option instead. Hidden options disappear from dropdowns but any
record already using that value stays valid (so you never orphan historical data). Show it again
anytime.

## Where the lists show up

The **grant page** dropdowns — status, type, entity, currency, meeting cadence — read from here, so a
relabel / reorder / hide shows up there on the next page load. Other dropdowns across the app are being
migrated to read from the lists too.

## Related

- [The pipeline & funnel](page:pipeline) — how the grant-status funnel buckets drive the funnel.
