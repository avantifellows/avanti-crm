# Donor engagement score

Every **account** and **contact** carries a **0–100 engagement score** and a
tier — **Champion (70+) · Engaged (40–69) · Peripheral (1–39) · Cold (0)**. It
answers one question at a glance: *how warm is this relationship right now?*

It is grounded in standard fundraising practice — a blend of **RFM** (Recency /
Frequency / Monetary of giving) and **touchpoint scoring** (meetings and events
weighted by effort). All logic lives in `server.py` (`recomputeEngagement` and
the `_eng_*` helpers); scores are stored on `accounts.engagement` /
`contacts.engagement` (+ `…_tier`) and recomputed nightly (the `engagement`
step in the nightly cron chain, after the day's imports).

## The formula

```
score = 0.50 · Generosity  +  0.30 · Relationship  +  0.20 · Participation
```

Each pillar is scored 0–100, **relative to peers** (individuals ranked against
individuals, organisations against organisations), then weighted and rounded.

### Generosity (50%) — RFM of giving
Only counts if they have ever given; otherwise 0.
```
Generosity = 0.4·Recency + 0.3·Frequency + 0.3·Monetary
```
- **Recency** — decays with time since the last gift: ≤1y→100, ≤2y→70, ≤3y→45,
  ≤4y→25, ≤5y→12, older→5. *A big gift years ago does not keep you a Champion.*
- **Frequency** — number of gifts: 1→40, 2→60, 3→75, 4→88, 5+→100.
- **Monetary** — percentile of lifetime giving within the peer group. Amounts
  are converted to a USD-equivalent (₹83/$ — **ranking only, never finance**) so
  mixed-currency donors can be ranked together. For institutions, **grant**
  amounts count, and an active (non-rejected) grant reads as recent giving.

### Relationship (30%) — cultivation
```
Relationship = 0.55·Meetings + 0.45·LastContactRecency  (+10 if board/trustee)
```
- **Meetings** — count of *attended* cultivation events (name matches
  board / lunch / dinner / coffee / 1:1 / visit / call): 1→50, 2→75, 3→90, 4+→100.
- **Last-contact recency** — from `last_contact_on`: ≤30d→100, ≤90d→80,
  ≤180d→55, ≤365d→30, ≤730d→15, older→5.
- **Board bonus** — +10 if a contact's title contains board/trustee/director.

### Participation (20%) — breadth
Distinct *broad* events attended (talks, summits — i.e. not cultivation
meetings): 1→45, 2→70, 3→90, 4+→100, plus a small bump for invited-but-no-show
(capped). Cultivation events count under Relationship, broad events here — never
both.

## Account vs contact

- **Contact** — scored from that person's own giving, meetings, events and
  last-contact date.
- **Account** — giving from the account's donations + grants; Relationship and
  Participation rolled up across its contacts; last-contact = the most recent
  across the account and its people.

## Worked example

*Michael & Susan Sample Hardware Foundation* (institution, active grant, a board member on
Avanti's advisory board, several attended events) → **59, Engaged**. A donor who
gave $300k five years ago but with no contact since lands ~27 (Peripheral) — the
recency decay does its job. A relationship-only contact (met 3×, no gift) reaches
~42 (Engaged) on the Relationship pillar alone.

## Why this replaced the old "Warm/Cold" status

The hand-set `comm_status` ("Warm" etc.) was subjective and went stale. The
engagement score is computed from real activity and refreshes nightly, so the
old status field was removed from the list and profile views.
