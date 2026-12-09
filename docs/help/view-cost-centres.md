# Cost Centres

Which centres and line items are funded, by whom, and where the gaps are — the bridge between the
budget and the donors.

![The Cost Centres funding view](img/cost-centres.png)

## What it's for

Every cost centre for the year (from the budget dashboard) with its budget and the **grants tagged
to it**. For each centre you see **Confirmed** funding, **Proposal** (money still in a live ask),
the gap, the status, and its owner. This mirrors the [Giving page](page:view-giving) funnel:
**Confirmed** = Approved / Signed grants; **Proposal** = grants still out (Sent / Proposal stage /
Final stages). Grants that are neither (cultivation, rejected, deprioritized) don't count.

## How to use it

1. **Filter** — start from the **Filters** button, which lists every filter: **Donor**, **Grant
   name**, **Cost centre**, **Unit**, **Department**, **Owner**, **State**, **Status**. Add one and
   it becomes a **pill** in the toolbar with its own search box + **Select all / Clear**; the filters
   you're not using stay tucked under the button (declutter). Filters **cascade**: once you pick a
   value, every other filter's options narrow to only what's still present (e.g. pick **Unit =
   Program** and **Department** shows only Program departments) — so you never build a dead
   combination. A chip shows each active choice; **Clear all** resets. The search box matches centre / owner.
   The page **opens on a default lens** — **Unit = Program**, **Department = Physical Centres**,
   **Status = Partial + Unfunded** (where the funding gaps are) — change or **Clear all** any time; your
   choice sticks for the session.
2. **Expand a row** — click a centre to open its **grants**: each grant's name (links to the grant),
   funder, confirmed/pipeline status, and amount.
3. **Read the table** — budget, **Confirmed** (with % of budget), **Proposal**, gap, status, owner.
   **Gap and status key off confirmed money only** — a centre backed only by an open proposal shows
   **In proposal**, not Funded, so the coverage picture stays honest. Statuses, each a distinct
   colour: **Funded** (green — confirmed ≥ budget), **Partial** (amber — some confirmed, short of
   budget), **In proposal** (violet — no confirmed, a live ask out), **Unfunded** (red — neither).
   Confirmed money and the Confirmed column read green; proposal money and the Proposal column read
   violet. The **Funding status** filter includes each. The **summary tiles** count centres by
   status — **Total budget**, **Funded** (N centres + ₹ confirmed), **Partially funded** (N + ₹ gap),
   **Unfunded** (N + ₹, with a *· N in proposal* note for centres backed only by an open ask).
4. **Flexible funding** — below the table, a **Flexible funding** panel holds grants whose money
   isn't committed to one physical centre but to a **class** of them (or the whole org). Each
   sub-type shows its total and the grants behind it. This money is a **separate pool** — it is
   *not* spread onto the physical centres above, so their funded/unfunded picture stays honest.
5. **Fix unmatched tags** — a grant whose cost-centre tag doesn't match a budget centre (and isn't
   a flexible class) is flagged at the bottom. Open that [grant](page:view-grant-detail) and pick a
   real centre or a **Flexible — …** class from the picker.

## Flexible grants

When a grant's money can go to a class of centres rather than one, tag it with a flexible class in
the grant's cost-centre picker (they lead the list, under **Flexible — …**):

- **Flexible — CoEs** · **Flexible — Nodals** · **Flexible — All Centres** · **Flexible — STP** ·
  **Flexible — Org Wide**

Flexible grants roll up into the Flexible funding panel by sub-type instead of being attributed to a
single centre. Restricted, centre-specific grants keep their physical cost-centre tag as before.

## When to use it

- Planning coverage: filter **Funding status = unfunded** to see what still needs a donor.
- Following a donor: pick one or more in the **Donor** filter to see which centres they cover.
- Reconciling with finance: expand a centre and check its grants + amounts match the budget.

## Watch out

- This view is only as accurate as the **cost-centre tags on grants**. An untagged grant makes a
  funded centre look unfunded; a mistagged one mis-attributes money. See
  [tag cost centres](page:how-tag-cost-centres).
- Budgets refresh from the budget dashboard on each deploy — if a centre's budget looks stale, the
  source sheet may have changed since the last refresh.

## Related

- [The grant page](page:view-grant-detail) — where cost-centre tags are set.
