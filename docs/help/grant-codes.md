# Grant codes, and why a grant needs a budget

Every grant carries a **grant code** — a short human key like `EXG-SCH`, `DMO-ORG` or
`USA-EXFUND-UNRESTRICTED`. It is not decoration. It is the only thing that joins a grant in
this CRM to its money in the budget system: the donor budget MIS and the Budget-app projection
both key on the code, never on the internal id in the URL.

So a grant without a real code is a grant the budget side cannot see.

## The code is now required when you create a grant

Both places that create a grant ask for one:

- the **New grant** popup on a donor page — it prefills a suggestion and won't create without a code;
- the **+ Grant** form — **Grant code** sits under the grant name, marked required.

The suggestion follows the shape the donor already uses. Codes read
`<DONOR>-<PURPOSE>` on AF India (`EXF-MUM`, `EXG-SCH`, `ACM-DAK`) and `USA-<DONOR>-<PURPOSE>` on
AF USA. The donor half is taken from the account's existing grants and from the budget MIS's own
donor code — so a second Sample Consumer grant is offered `GDJ-…`, matching the MIS, rather than a freshly
invented prefix that would join to nothing. Overwrite it freely; you just can't leave it blank.

Before this, a new grant silently took its internal id (`GR-5db3b23b`) as its code. In September
2026 an audit found **13 live Approved / Signed / Sent grants** still carrying one — about ₹10.5 cr
of committed and pipeline money, none of it matching a single budget line.

## One code, one live grant

A code has exactly one live owner. Set a code another **live** grant already holds and the edit is
refused, naming the grant that has it.

An **archived** grant never blocks a live one. When you give a live grant a code an archived grant
was holding, the archived one is moved aside automatically — to its own id where that differs, and
otherwise to a parked name (`MIX-COE` → `MIX-COE-OLD`). The renaming is recorded in the grant's
history.

*That last case is the one that used to fail.* The old check tried to free a squatter by resetting
its code to its own id — which does nothing when the archived grant's id **is** the code. `MIX-COE`
and `CRX-COE` each had two owners for weeks, and the budget-owner mapping picked whichever came
last.

## Changing the code of a grant we won

Once a grant is won its code is read-only in **Details**, with **Change code** beside it. That asks for
the new code, then tells you whether the Budget app holds the old one or the new one before anything is
saved. If the Budget app still uses the old code, the grant's actuals, projections and line items stop
showing until the code changes there too, so agree it with finance first.

## A grant can be approved before its budget exists, and it's flagged until then

Moving a grant to **Approved** or **Signed** does not wait for its budget. The approval is a fact
about the donor; the line items are finance's follow-up. So the status change goes through, and the
grant is **flagged** from that moment until the budget exists:

- a red **No budget** flag in Giving's Health and Why columns, and on the account page;
- a red banner on the grant page's Budget-Dashboard card.

The flag clears on its own once the **Budget app** holds line items under the grant's code. It picks
them up nightly, after every deploy, or at once when an editor presses **↻ Refresh** on Giving.

(Until 29 Sep 2026 this was a hard block: the status change was refused until the budget existed.)

**A flexible grant still needs one line.** Unrestricted money still has to be reported against
something, so a flexible grant is flagged like any other. The fix is cheap: a single "General Funds"
line in the Budget app is enough.

**AF USA grants are never flagged.** The Budget app budgets AF India only, so an AF USA grant has
nowhere to be budgeted that the CRM reads. That is a gap in where US money is budgeted, not a
judgement that it needn't be.

## Renaming a code is safe

The internal `grant_id` in the URL is immutable and is what every link, task and file points at.
The code is the editable, outward-facing key. Change it inline under **Classification** on the
grant page whenever the donor's convention changes.

One thing to know: the budget MIS and the projection are matched **on the code**, so a code you
change stops matching the old budget lines and starts matching the new ones. If the budget sheet
still carries the old code, update it there too — otherwise a correctly-coded grant will show the
"no donor budget" banner.

See also [The grant page](page:view-grant-detail) and [Budgets](page:view-budgets).
