# UI design language — the three-area action pattern

Every list page in the web app (`apps_script/Preview.html`) presents the same
three control areas, in the same positions, so a user who learns one page knows
them all. This is the canonical reference (ingested from the original design
handoff). The app is **vanilla JS + Tailwind CDN** — each page is a `renderX()`
function that builds an HTML string and calls `setView(html)`.

```
┌───────────────────────────────────────────────────────────────────────┐
│ PAGE HEADER   Title (count)                          [＋ Add] [＋ Import] │ ← Area 3
├───────────────────────────────────────────────────────────────────────┤
│ [view tabs] [🔍 search] [⚲ Filters ②]   …spacer…   [chip ✕][chip ✕] [Clear all] │
│  └────────── Area 1: search + filters ──────────┘     └─ Area 2: active tags ─┘   │
├───────────────────────────────────────────────────────────────────────┤
│ TABLE / LIST                                                            │
└───────────────────────────────────────────────────────────────────────┘
```

- **Area 1 — Search + Filters (left).** The search field, then one **Filters**
  button. Every *secondary* control (status, location, owner, "needs
  attention", "show archived"…) lives **inside the Filters popover** — never
  loose in the row.
- **Area 2 — Active tags (right).** Each applied filter is a removable chip on
  the right of the same row; **Clear all** appears at 2+ chips. Empty when
  nothing is filtered.
- **Area 3 — Additions (header).** *＋ Add* / *＋ Import* in the title row.

**View-switching tabs are not filters.** Segmented controls that change *what
you're looking at* (AF India/USA, Institutional/Individual, Transactions/Bank
deposits, task categories) stay as leading segmented tabs and produce no chips.
That includes a **two-state switch a page is *about*** — Tasks' *My tasks /
Everyone's tasks*: it decides whose list you are reading, so it is a visible pair
of segmented buttons in the toolbar, not a checkbox in the popover. Burying one
there reads as a missing feature (Tasks' own subtitle said "flip on Everyone's
tasks" for a control that had no button). In the engine that's `seg` on a toggle
filter (below); a filter that merely *narrows* the same list stays in the popover.

## The shared helpers (in `Preview.html`)

A small set of pure string-builders + one global popover toggle, defined once
near the other top-level helpers (`esc`, `icon`, `statusPill`):

| Helper | Purpose |
|---|---|
| `tbToggle(key)` | open/close popover `<key>_pop`; one open at a time; closes on outside-click / Esc |
| `tbFiltersBtn(key, count)` | the Filters button (opens `.relative` wrapper) with a count badge |
| `tbPopover(key, inner, foot)` | the popover body (closes the wrapper); pair it **immediately after** `tbFiltersBtn` |
| `tbField(label, ctrl)` · `tbSelect(id, opts, val, onChange)` · `tbToggleRow(id, label, checked, onChange)` | popover controls |
| `tbChips(chips, clearAllExpr)` | the right-side chip row from `[{label, onClear}]` |
| `tbClearAllLink(expr)` | the in-popover "Clear all" |
| `tbRow(leftHtml, rightHtml)` | the toolbar container (`.card.ring-soft`, flex, spacer) |
| `tbBadge(key, count)` | swap just the Filters `<button>` so the badge updates without a full re-render |

## How a page wires it

1. **Header** (Area 3): title + `＋ Add`.
2. **Toolbar**: `h += tbRow(viewTabs + search + tbFiltersBtn(key,0) + tbPopover(key, fields, foot), '<span id="…Chips"></span>')`.
3. In the page's **filter function** (which already re-renders rows on change),
   after filtering: build the chip list, set `…Chips` innerHTML via `tbChips`,
   call `tbBadge(key, chips.length)`, and update the popover result count.
4. Add a `…ClearAll()` that resets every control and re-filters.

Pages re-rendering fully on filter change (Dashboard, Bank Recon) build the
chips/badge **inline** in the toolbar string each render instead.

## Rules

- Accent **teal-700**, neutrals **zinc**, surfaces `.card.ring-soft`. No new
  colors, no gradients, no left-border callouts.
- The **badge** counts active filters only (not search, not view tabs); hidden
  at zero. Every active filter has exactly one chip. Search is never a chip.
- **Preserve tour-referenced ids** (`#dq`, `#txnSearch`, `#bdSearch`) — the
  guided tour (`window._TOURS`) targets them.
- Don't change *what* a filter filters; only where its control lives.

## The list-view engine (`_renderListView`)

Most list pages are now a **declarative config** handed to one engine
(`_renderListView(cfg)`) instead of a bespoke `renderX()`. The engine builds the
whole three-area toolbar + sortable table + chips + live counts from the config,
so adding a list is a config object, not ~100 lines of glue. Every engine list also
gets a **⤓ CSV** button for free — it exports the currently filtered+sorted rows
(not row-capped), columns and values taken straight from the rendered cells
(`_lvCellText` reads a `<select>`'s value / inline-edit text / cell text), so the
file matches exactly what's on screen.

**On the engine:** Institutions · Events · Opportunities (`renderOpportunities`) · Contacts (`renderContactsList`)
· Accounts (`renderDonors`) · Edit log (`renderChangelog`) · Tasks·needs-attention
(`renderNeedsPage`) — the single task list; it defaults to the signed-in user's tasks,
with a visible **My tasks / Everyone's tasks** switch in the toolbar (a `seg` toggle —
it was a popover checkbox until Sep 2026, i.e. a switch with no button; My tasks was
merged in here in U5c).

**Removing a row in place.** An action that removes one row (✓ Done) must also drop it from
the engine's stored list — `_lvDrop(row, match)` flags it `_lvGone` and re-filters, so the
header total, tab counts and CSV export all follow, and the row doesn't come back on the next
keystroke. The item is **flagged, never spliced**: `_uid` row handlers are indexes into that
same list. Detail pages that render from a cached payload (the account page's Tasks tab) have
to mark their cache too — see `_taskDone`.

**On phones (≤768px):** the engine's `.modern` table doesn't shrink a wide desktop
table — a CSS rule stacks each row into a **card** (cells block-flow, the last/Action
cell drops to its own right-aligned row) so the mark-done / transfer / resolve controls
are never scrolled off-screen. Same media query that carries every list view. Companion
mobile rules: record/form modals are bounded to `w-[min(42rem,94vw)]`, the two floating
buttons (assistant 💬 + quick-add ＋) stack instead of colliding and sit *below* modals
(`z-30`), and `select{max-width:100%}` stops a long-option dropdown (e.g. Field stream's
centre/donor filters) pushing the page wider than the screen.

**Config slots:**
- `rpc` / `rpcArgs` / `extract` — data source (`extract` unwraps `{items}`/`{rows}`)
- `prefetch:{rpc, store}` — a second RPC loaded into a global before the main one
- `columns:[{key, label, align, cell, nosort}]` — `cell(r)` returns the `<td>…</td>`
- `filters:[{id, label, type:'select'|'toggle', options|optionsFrom, match, chip, whenOff, allLabel, seg}]`
  — `whenOff` = a default-ON filter (e.g. "Show archived" hides archived unless ticked)
  — `seg:{off,on}` on a **toggle** = the page's headline switch: two visible buttons in the
    toolbar (`_lvSeg`), no popover row, no chip, no Filters badge (Tasks' *My tasks /
    Everyone's tasks*). State still lives on the toggle's (hidden) checkbox, so filtering,
    persistence and **Clear all** are unchanged
- `tabs:[{key, label, filter, alert}]` — leading segmented tabs with **live counts** that
  reflect the active search + filters (Accounts Institutional/Individual, Needs categories).
  `alert:true` paints the count rose while it is non-zero and the tab isn't selected (Tasks' Overdue)
- `grid:true` — spreadsheet behaviour (`modules/list_grid.js`): Tab / Shift-Tab across editable
  cells, Enter / ↑ / ↓ down and up a column, Enter / F2 / a typed character opens a text cell,
  and a pasted TSV block fills right and down and saves in one `setInlineCells` call. A cell is
  pasteable when its editor carries `data-cell="kind|id|field"`, which `_inlineSel` /
  `_inlineSelKV` / `_inlineText` / `_inlineDateCell` stamp themselves. Used by the comms grid
  (its old private `_commsGridKeys` handler is gone) and Tasks' Grid mode
- `selection:{id}` (adds the checkbox column + bulk bar) · `sort` (fixed) or sortable
  headers · `defaultSort` · `rowCap` · `searchText(r)` · `searchPlaceholder`
  · `rowClick(r)` (omit → non-clickable rows) · `addButton` · `extraHtml(list)` · `emptyMsg`

Row handlers that need the **row object** (not just an id) get a synthetic `_uid`
(its index in the engine's stored `window._lv_<key>` list) stamped in `extract`, and
call a small by-`_uid` adapter — robust for rows with no stable id (e.g. tagging rows).

**Deliberately still bespoke** — folding these in would bloat the engine for
one-off use: **Dashboard** (expandable rows + lazy-load + entity/FY switcher + sub-tabs),
**Bank Recon/Deposits** (parent-child grouping + platform tabs + tag action),
**Cost Centres** (funded/gap recompute on row selection), **Bin** (three heterogeneous
datasets with different columns per tab). These stay hand-written `renderX()`.

## Pages on the pattern

Accounts (`renderDonors`) · Contacts (`renderContactsList`) · Tasks
(`renderNeedsPage`) · Dashboard/Giving
(`renderDash`) · Bank Recon transactions + deposits (`renderBankRecon` /
`renderBankDeposits`) · Opportunities (`renderOpportunities`).

## The shared relationship-list spine

The three relationship views (**Accounts · Contacts · Opportunities**) are lifecycle
phases of one relationship, so they share one column spine in the same order:

```
☑ · Name · Owner · Priority▾ · Heat · Next gift · [Giving to date] · Location · Next action
```

- **Heat** = the engagement badge (accounts/contacts) or the **cultivation Stage**
  (Opportunities) — same slot.
- **Next gift** = the forward-looking ask: a target gift (individuals), the top
  live grant + stage + FY (institutions), or potential + timeline (cultivation).
- **Giving to date** = actuals (donors only).
- Entity-specific detail beyond the spine lives on the detail page, not the table.

**Every column has a filter** in the popover (selects · money buckets
*Any/Has/≥$10k/≥$50k* via `_bkt` · toggles). **Inline edit:** dropdown cells
(`_inlineSel`) and free-text cells (`_inlineText`, hover ✎) save through
`setInlineField`. **Bulk edit:** a select-all + per-row checkbox column
(`_selCb`/`_selAllCb`) reveals a config-driven action bar — see below.

### Config-driven bulk actions (`cfg.selection.actions`)

One reusable engine drives every multi-select bar (it replaced the old hardcoded
priority/location bar and a one-off tagging-ignore). A view opts in via
`cfg.selection = { id(r), show?(r), actions:[ action ] }` where each `action` =
`{ key, label, cls?, rowFilter?(r), input?, confirm?, toast?, run(rows, value, done) }`.
`_lvBulk(K)` renders the bar — each action whose `rowFilter` matches ≥1 selected row,
with its optional input (`select` | `date` | `text`+datalist); `_lvRun` hands the
applicable rows + input value to `run()`. The engine stashes `window._lvCfg[K]` so the
bar reads the active view's config.

- **Accounts / Contacts** → `_relBulkActions(kind)`: Set priority, Set location
  (`bulkSetInlineField`).
- **Tasks / My tasks** → `_taskBulkActions()`: ✓ Mark done · Reassign · Set due · Delete
  (real tasks) · 🚫 Ignore as non-donor · 🔗 Link to suggested (tagging), each gated by
  `rowFilter`, all through one `bulkTaskAction` RPC.

### Form fields — one picker for every large list

`renderForm(cfg)` builds the add/edit modal from `getFormConfig`. Field types map to one
widget each, and **every large-list picker is the same component, `_acField`** — a
text box + filtered suggestion menu that **stores the value on a hidden `[data-name]`
input and shows the label** in the box (so it handles plain strings *and* `{value,label}`
refs like a team POC = `initials`/`name`). With `allowCreate` it adds a visible
**"+ Create '<typed>'"** row; the typed value is saved and the server turns it into a
record (`_resolve_institution`, which reports `created_institution` → a confirm toast).
Selection is via `pointerdown` so taps register on touch.

| field `type` | widget |
|---|---|
| `ref` (account · team POC · …) | `_acField` (pick existing, no create) |
| `combo` (institution · partner · location) | `_acField` with `allowCreate` |
| `enum` (priority · status · type · entity) | native `<select>` (small fixed list) |
| `multiselect` (cost centres) | chips + datalist |

So accounts, contacts, team members, institutions and locations all pick the same way
across every form. (The bespoke full-screen pickers — institution map/merge, tag-donation,
add-contact-to-institution — are separate action modals, not form fields.)

## The detail-page pattern (account · grant)

List pages share the three-area toolbar; **detail pages** share a different
spine: **header → KPI/stat strip → two columns (working area + sticky context
rail)**. The account page (`renderDonor`) is the canonical instance.

**The grant page is one column (18 Dec 2026)** (`renderGrant`, `apps_script/modules/grant_page.js`):
header (breadcrumb *← Back | Account: <name> › this grant*, the name inline-editable, a meta line
with status, account, entity, code, money and end date, and an **Open account →** button) → jump
chips → **Issues and tasks** → **Details** (Status · Term and people · Classification · Renewal,
two groups to a row on a wide screen; this was the right rail) → Funds · Budget by year · Line items
· Projection → Documents · Reporting · Meetings · Comms plan · Notes · AI read → **MoU summary** last.
There is no stat strip and no rail. An action sits in the section it acts on (Start renewal and Not
renewing in Renewal), not in a bar at the top.

It has no tabs, so it navigates with `apps_script/modules/grant_sections.js`: each section is
wrapped in `_gSec(key, title, html, {count, closed, hint})`, a sticky strip of **jump chips**
(`_gSecStrip`) sits under the header, and clicking a section's title collapses it to a one-line
bar. Collapse state is per person, per section key, in `localStorage` (`crm.gsec.<key>`); long
read-only sections (line items, projection, AI read) default to collapsed.

**Rails that fit the window (the account page).** Mark a sticky rail `data-fit-rail` and call
`_fitRails()` after `setView` (`apps_script/modules/fit_rail.js`). At `lg` it gets its own scroll and
a max-height of "window height − where the rail starts on screen", recomputed on scroll, resize
and layout size changes, so the last rail card is reachable at the top of the page, on a short tab,
and on a page too short to scroll. Rails stick under the app header (`--rail-hdr`).

```
┌──────────────────────────────────────────────────────────────┐
│ ← back · NAME + heat badge · meta (type · POC · location · FC) │  header
│ [action buttons, wrap inline — no "More ▾"]                    │
├───────────────────────────────────────┬──────────────────────┤
│ [KPI tile][KPI tile][KPI tile]…        │                      │  KPI strip (clickable → tab)
│ ───────────────────────────────────────┤   STICKY RAIL        │
│ [Overview][Tasks][Grants]… ← tabs       │   Details            │
│                                         │   Engagement         │  ← context, scrolls with page
│   active tab body                       │   Institution        │
└───────────────────────────────────────┴──────────────────────┘
```

- **KPI strip** surfaces money/status above the fold: each tile is **clickable**
  and routes to the tab that explains it (Lifetime giving / Last gift / Live
  grants → Giving; Open ask → Overview; Next action → Tasks). The one needing
  action (Next action) gets the amber accent; the rest are neutral.
- **Tabbed working area** (left) holds the deep content; **sticky rail** (right)
  holds at-a-glance context. A fact lives in **one** place — engagement is in the
  rail only, never duplicated in a tab.
- **Rail order = Details → Engagement → Institution.** Details pins the
  clickable cost-centre chips on top, then a **Cultivation** stage setter
  (`_stageSelect` → Prospect/On hold/Nurture, sets `accounts.stage`), owner,
  location, compliance, last contact. The header also shows the **derived stage
  chip** (`_stageChip(derived_stage)`) next to the engagement badge.
- **Inline edit on the view, not a form.** The grant page edits every field inline
  (`setInlineField`, whitelisted in `_INLINE_EDIT["grant"]`); the Grants form is
  create-only. `rejection_reason` shows inline in the rail Stage section only when
  status = Rejected.

### The client-side tab engine (no refetch on tab switch)

Detail pages fetch once and re-render tabs from the cached payload — switching
tabs must not re-hit the server.

| Symbol | Role |
|---|---|
| `renderDonor(aid)` | the route entry: `run('getDonorFull',…)` → cache → draw |
| `window._dP` | the cached payload (`._aid` stamps which account it's for) |
| `window._dTab` | the active tab key (persists across `_drawDonor`, resets to `'overview'` on a new `_aid`) |
| `_drawDonor()` | builds the whole page from `_dP` + `_dTab` and calls `setView` — **no fetch** |
| `_dTabSet(t)` | `window._dTab=t; _drawDonor()` — the only thing a tab click or KPI tile does |

So a tab click / KPI click is pure client state: set `_dTab`, redraw from cache.
Deep-link into a tab by setting a flag before the route (e.g.
`window._scrollToActivity` → opens the Activity tab on load).

### Detail-page builders

| Helper | Purpose |
|---|---|
| `kpi(label, big, sub, onc, accent)` | one KPI tile (`onc` = onclick, usually `_dTabSet(...)`; `accent` = amber action tile) |
| `tb(k, label, count)` | one tab button (teal text + 2px teal underline when active; optional count) |
| `_inlineText` · `_inlineSel` · `_inlineDate` · `_inlineArea` | inline editors → `setInlineField` (free text · dropdown · native date · markdown textarea) |
| `_stageChip(s)` · `_stageSelect(aid, stored)` | derived funnel-position chip · cultivation-stage setter (saveProspect/deleteProspect) |

Long sub-cards (Tasks, Activity) are `<details class="card ring-soft">` with an
`open` param so a tab can force them expanded while they stay collapsible
elsewhere — keep the `event.stopPropagation()` on any button inside a
`<summary>` so the click doesn't toggle the card.

Same palette rules as everywhere: **teal-700** accent, **zinc** neutrals,
`.card.ring-soft` surfaces, no new colors (the amber action tile reuses the
existing amber tokens).

## Bank Recon — action flags stay visible

Recon's status filter lives in the Filters popover like everywhere else, **except**
the action-needed flags (**needs platform entry**, **untagged/needs tag**), which
render as visible red quick-pills (`_reconFlagPills`) so the work to do is never
hidden. Platform tabs remain the page's primary navigation.
