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
- **Area 3 — Additions (header).** *＋ Add* / *＋ Import* in the title row. In the list engine
  this is `_lvHead`: the button group never shrinks and no label wraps, and under ~640px it
  drops below the title. Keep the subtitle to one line: put the long explanation in
  `subtitleTip` (a hover tooltip) and point `learn` at the page's Learn slug (a *How it works*
  link). Header buttons are 38px (`px-3 py-2 border text-sm`); a segmented switch beside them
  uses `p-[3px]` around `py-1.5` pills to match.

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
same list. Detail pages that render from a cached payload (the account page's task card) have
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

**Sorting: one engine, `apps_script/modules/table_sort.js`.** Every sortable table in the app
compares rows by one rule (`_tsCmp`): blanks last in both directions, numbers and number-text
(`₹4.27Cr`, `$1.3K`, `45,000`) by value with their unit, ISO dates in date order, other text
case-blind with numbers inside it in number order, ties kept in order. Three ways in:
the list engine and Bank Recon (`_sortArr` / `_wireSort`, `{sortKey, sortDir}` state, descending
first); every other `.modern` table (`_autoSortable` reorders the drawn rows; `no-sort` opts out);
and, for a **new hand-built table drawn from data**, its columns declared once:

```js
var cols=[{id:'name',label:'Account',val:function(r){return r.name;}},
          {id:'amt',label:'Amount',cls:'text-right',val:function(r){return r.amount;}}];
rows=_tsRows('my-table',rows,cols);                         // sorted, or as given
'<thead><tr>'+_tsHead('my-table',cols,{redraw:'myRedraw'})+'</tr></thead>'
```

A header click goes ascending → descending → the table's own order and calls `myRedraw`; the
state is held per table key in `window._tsState`, so it survives redraws and edits. `val` should
return a number for money and counts and an ISO string for dates, not the formatted cell. The
Giving sheet and its Money on its way table are built this way. Don't write a fourth sorter.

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
- **Next gift** = the forward-looking ask: the expected renewal (`donor_renewal.py`, individuals), the top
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

List pages share the three-area toolbar; **detail pages** share a different spine. Since
18 Dec 2026 both are **one column**: **header → sticky jump chips → Issues and tasks → Details →
the rest**, each part a collapsible section. There is no KPI strip, no tab row and no right rail.
An action sits in the section it acts on, not in a bar at the top. New detail pages should follow
this shape.

**The grant page is one column (18 Dec 2026)** (`renderGrant`, `apps_script/modules/grant_page.js`):
header (*← Back*, the **Grant** label with *in <account>*, the name inline-editable, a meta line
with status, entity, code, money and end date, and an **Open account →** button) → jump
chips → **Issues and tasks** → **Details** (Status · Term and people · Classification · Renewal,
two groups to a row on a wide screen; this was the right rail) → Funds · Budget by year · Line items
· Projection → Documents · Reporting · Meetings · Comms plan · Notes · AI read → **MoU summary** last.
There is no stat strip and no rail. An action sits in the section it acts on (the Renewal field
in Renewal), not in a bar at the top.

**The account page is one column too (18 Dec 2026)** (`renderDonor` / `_drawDonor`,
`apps_script/modules/account_page.js`): header (name, stage and engagement chips, a meta line
with type · funder type · FR POC · Board POC · location · last contact, and **one summary line of
links**, *Given · live grants and this year's available · open ask · next task*, that replaced the five KPI
tiles; Drive / Merge / Archive or Unarchive beside the name, which is itself click-to-edit) → **Needs attention** (grouped by grant, below) →
**Tasks** (the task card `id="dTasks"`) → **Details** (a three-column grid,
each label above its control, one column on a phone; the rare fields under *Show 3 more fields*) → **People** (the contacts table with the Role dropdown, + Contact and Assign
existing, then the *Who to talk to* card) → **Grants** (+ Add grant; a `ui_table.js` table
whose rows link to their grant, with a Flags column and an **Open grant →** button) → **Giving**
(for a donor with no live grant, their Renewal box first; Giving page ↗, donations, workplace matches) → Fundraisers · Reporting · Meetings and events ·
Comms · Notes → **Summary** and **Activity**. An individual's page puts Giving before Grants and drops
People, Reporting and Comms when empty.

Both pages are built from the same parts (grant page redesign PR 4, account page PR 8, Dec 2026):
every section is an open `box(key, title, html, opts)` (`box.js`; no folding, nothing kept in
`localStorage`), and `page_rail.js` draws **On this page** beside them (a **Jump to** select under
1100px). `go(where, id, '#box')` opens a page at a box. `grant_sections.js` (the chip strip and
folding sections) is gone.

**Needs attention on the account page is grouped by grant** (`account_issues.js`, data from
`getAccountIssues`). One group per grant with something open, worst first: a header with the
grant's link, status, total · term and an "N red · N amber" tally, then a `ui_table.js` table of
its flags, each with a link to the grant **box** that fixes it (`go('grant', gid, '#reporting')`),
so the reader lands on the red box, not the top of the grant. What belongs to the whole funder (the
AI concern, an account-level overdue report) is one last group, **Whole account**, whose links jump
within the page. The foot names the live grants with nothing open and folds the switched-off flags
into a `<details>` with their notes. The counts are the server's, equal to Giving's.

- **Inline edit on the view, not a form.** Both pages edit their fields in place
  (`setInlineField`, whitelisted in `_INLINE_EDIT`; the account's type, giving vehicle and
  cultivation fields through their own RPCs; its name, domain, Drive folder, location note, Discord
  channel and imported notes through `account_edit.py`). Neither page has an Edit button: every form
  field has a place on the page (`tests/test_field_stages.py` and `tests/test_account_page_render.py` fail
  when one does not), and the forms only add records.
- **A change with side effects asks first, and the server writes the words.** Moving a grant to
  another account and changing a won grant's code open a dialog (`grant_move.js`): a preview RPC
  returns what moves, stays and changes, the dialog prints it, and the write takes the preview's
  fingerprint, so what was confirmed is what is written. A refusal lists every reason at once, with no
  button to go on. Errors show inside the dialog, not as a toast behind its cover.
- **The page says what it is.** Above the h1, `_pageKind(kind, extra)` (`page_kind.js`) draws the
  type label: Grant purple `#5b2a6e`, Account green `#115e59`, Contact blue `#1e3a5f`. These three
  colours mean the record type and nothing else; the same chip (`_kindChip`) marks search results.
- **A fact lives in one place.** The engagement score is in Details, not repeated in a section.

### The client-side engine (no refetch on redraw)

The account page fetches once and redraws from the cached payload.

| Symbol | Role |
|---|---|
| `renderDonor(aid)` | the route entry: `run('getDonorFull',…)` → cache → draw |
| `window._dP` | the cached payload (`._aid` stamps which account it's for) |
| `_drawDonor()` | builds the whole page from `_dP` and calls `setView` — **no fetch** |
| `window._dTab` | a one-shot deep link: an old tab name (`'comms'`, `'giving'`, `'activity'`…) set before the route; the next draw jumps to that section (`_A_TAB`) and clears it |
| `_dTabSet(t)` | kept for old callers: jumps to the section for tab `t` |

A ✓ Done in the task card (`id="dTasks"`) or an Assign redraws from the cache and keeps the
scroll position.

### Detail-page builders

| Helper | Purpose |
|---|---|
| `_gSec` · `_gSecStrip` · `_gSecInit` · `_gSecJump` | sections, the chip strip, wiring after `setView`, jump to a section |
| `_aHead(title, sub, buttons)` | an account section's heading (the collapse handle) with its buttons on the right |
| `_inlineText` · `_inlineSel` · `_inlineSelKV` · `_inlineDate` · `_inlineArea` · `_inlineGeo` | inline editors → `setInlineField` (free text · dropdown · value/label dropdown · native date · markdown textarea · location) |
| `_stageChip(s)` · `_stageSelect(aid, …)` | derived funnel-position chip · its setter (auto once there is an ask) |

Long sub-cards inside a section are `<details class="card ring-soft">` — keep the
`event.stopPropagation()` on any button inside a `<summary>` so the click doesn't toggle the card.

`apps_script/modules/fit_rail.js` (`data-fit-rail`, `_fitRails()`) fitted the old sticky rails to
the window. Neither detail page has a rail since 18 Dec 2026.

Same palette rules as everywhere: **teal-700** accent, **zinc** neutrals,
`.card.ring-soft` surfaces, no new colors (the amber action tile reuses the
existing amber tokens).

## Bank Recon — action flags stay visible

Recon's status filter lives in the Filters popover like everywhere else, **except**
the action-needed flags (**needs platform entry**, **untagged/needs tag**), which
render as visible red quick-pills (`_reconFlagPills`) so the work to do is never
hidden. Platform tabs remain the page's primary navigation.
