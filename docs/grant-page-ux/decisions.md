# Grant page navigation — decisions

## D1. Jump chips + collapsible cards, not tabs
- **Decision:** keep one scrolling page; add a sticky chip strip and make every card collapsible.
- **Rationale:** what the FR team asked for; keeps everything one click away and changes no habits.
- **Alternatives:** tabs (Overview / Budget / Reporting / Documents) like the account page — hides more, bigger change.
- **Consequences:** page can still be long when everything is open; chips make that navigable.

## D2. Long read-only cards start collapsed
- **Decision:** Line items, Projection and the AI read default to collapsed; everything else open.
- **Rationale:** they are the tallest (1040px, 720px) or AI-written pointers, and are edited elsewhere.
- **Alternatives:** collapse MoU summary too (584px) — kept open as it is the team's own text.
- **Consequences:** a person's own toggle overrides the default from then on.

## D3. Collapse state per person, per section, in localStorage
- **Decision:** `crm.gsec.<key>`, applying to every grant.
- **Rationale:** a viewing preference, not a record; no server state needed.
- **Alternatives:** per-grant state; a server-side preference table.
- **Consequences:** not shared across devices; clearing site data resets to defaults.

## D4. Rail scrolls on its own at lg
- **Decision:** cap the sticky rail at the viewport height with `overflow-y: auto`.
- **Rationale:** a sticky element taller than the viewport can never show its bottom until its container ends.
- **Alternatives:** shrink rail content to fit (not enough: 1041px vs ~850px available).
- **Refinement (1 Dec 2026):** the cap follows the rail's live position, not the sticky top: a
  fixed `100vh − top` left People off-screen at the top of the page (feedback with screenshots).
- **Consequences:** a second scroll area on large screens.

## D6. Card actions refresh in place by restoring the position, not by redrawing one card
- **Decision:** `_routeKeep()` (modules/keep_place.js) re-renders the page with `route()` and `setView` restores the
  clicked card's on-screen position (fallback: scrollY); used by the reporting and meeting actions.
- **Rationale:** the full refresh keeps stat strip, compliance flags and counts correct; one small, generic helper.
- **Alternatives:** re-render only the Reporting card from an RPC result — more code per card, and the rest of the page goes stale.
- **Consequences:** the page still reloads its data on each action (~0.1–0.3 s); position is re-applied for 0.7 s, stopping if the person scrolls.

## D5. Same rail fit on the account page; no chips there
- **Decision:** move rail fitting to `modules/fit_rail.js` (`data-fit-rail`) and use it on the account page too.
- **Rationale:** same bug (rail ~1,000px, Institution unreachable on short tabs); one implementation.
- **Alternatives:** chips + collapsible cards on the account page — rejected for now: it already has tabs.
- **Consequences:** the account rail now sticks below the app header (was `top-4`, partly under it).

## D7. An AI read that loads empty hides its section and chip
- **Decision:** `_gSec(..., {hideIfEmpty:true})` on the AI read; once `summaries.js` marks the card
  `data-loaded`, an empty card hides the section and its chip.
- **Rationale:** the card fills in after render, so "empty html → no section" never applied; a
  read-only viewer of a grant with no AI read got a chip and a bar that opened to nothing.
- **Alternatives:** hide for everyone with no AI read — rejected: editors need the Generate card.
- **Consequences:** none for editors or for grants with an AI read.
