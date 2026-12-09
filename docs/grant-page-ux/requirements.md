# Grant page navigation — requirements

Source: FR team feedback (30 Nov 2026) on the grant detail page (e.g. Sample Engineering → JNV Bharuch Nodal school).

## Goals
1. The right rail (Stage, Term, Key dates, Classification, People) is reachable without scrolling
   past every middle card.
2. The page is less bulky: long or AI-written cards can be hidden until needed.
3. Jump links to each middle card, so nobody scrolls and searches.
4. (1 Dec 2026) The account page's rail gets the same fit: its last card (Institution) was
   unreachable on short tabs. Chips/collapsing are not added there; it already has tabs.

5. (1 Dec 2026) Marking a report done (or any reporting/meeting card action) keeps the page where it was
   instead of jumping to the top, so several can be marked in a row.

## Constraints
- Frontend only; no schema, RPC or data change.
- New code in a module (`apps_script/modules/`), not appended to the 7.7k-line `Preview.html`.
- Card helpers (`_reportingCard`, `_summaryCard`, …) are shared with the account page and must
  render unchanged there.
- Cards that redraw themselves (the AI read loads async) must keep working when collapsed.

## Success criteria
- On a 1710×958 window the People card is visible without scrolling to the page end (was cut off:
  rail 1041px vs 958px viewport, middle column ~5,000px).
- Every middle card has a chip; clicking it opens the card and scrolls it under the sticky strip.
- Collapse choices persist per person across grants.
