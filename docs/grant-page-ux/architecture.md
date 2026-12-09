# Grant page navigation — architecture

`renderGrant` (`apps_script/Preview.html`) builds the page as one HTML string; the new module
`apps_script/modules/grant_sections.js` (inlined into the SPA shell like every module) adds:

| Symbol | Role |
|---|---|
| `_gSecStrip()` | Placeholder for the sticky chip strip; resets the section list for this render. |
| `_gSec(key,title,html,opts)` | Wraps one middle card in `<section id="gsec-<key>">` with a one-line collapsed bar + the card body. Empty html → nothing (no chip). `opts`: `count`, `closed` (default), `hint`. |
| `_gSecInit()` | After `setView`: fills the strip, marks each card's title as the collapse handle, sets sticky offsets (CSS vars `--gsec-hdr`, `--gsec-top`), watches `#gMain` with a MutationObserver so async-redrawn cards get re-marked. |
| `_gSecToggle/_gSecJump/_gSecAll/_gSecJumpRail` | Open/close, jump (opens then scrolls), expand/collapse all, jump to rail on narrow screens. |

Rail fitting is shared with the account page in `apps_script/modules/fit_rail.js`: any element
with `data-fit-rail` is fitted by `_fitRails()` (called by `_gSecInit` and after `_drawDonor`'s setView).

Data flow: none server-side. State = `localStorage['crm.gsec.<key>']` (`'1'` open, `'0'` closed);
absent → the section's default. Read/write wrapped in try/catch, so a blocked storage just means defaults.

Layout: app header (sticky top-0) → chip strip (sticky at header height) → grid. At `lg` the rail
`#gRail` is sticky at `--gsec-top` with its own scroll; `fitRail()` sets its max-height to
"window height − where the rail starts on screen" on render, scroll, resize, toggle and any
layout size change (ResizeObserver — the Tailwind CDN applies the two-column grid after render), so its
bottom is always on screen — including at the top of the page before it sticks, and when every
card is collapsed and the page is too short to scroll. Below `lg`
the rail stacks under the cards; the "Details & people" chip reaches it.

## Failure scenarios
- localStorage unavailable → defaults every load; nothing breaks.
- A card helper returns `''` (no data) → no section, no chip.
- A card redraws itself (AI read, reporting add) → the collapse wrapper is outside the redrawn
  element, so collapsed state survives; the title handle is re-marked by the observer.
