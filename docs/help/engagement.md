# Donor engagement score

Every **account** and **contact** carries a **0–100 engagement score** and a tier. It answers one
question at a glance: *how warm is this relationship right now?* It's separate from the
[pipeline](page:pipeline) — the pipeline is about *money in motion*; engagement is about *the
strength of the relationship*.

## The tiers

| Score | Tier |
|---|---|
| 70–100 | **Champion** |
| 40–69 | **Engaged** |
| 1–39 | **Peripheral** |
| 0 | **Cold** |

The score is **computed from real activity** — giving, meetings, events, last contact — and
recomputed automatically every night, after the day's imports. You don't
set it by hand; it can't go stale. It replaced the old subjective "Warm/Cold" status.

## The formula

```
score = 0.50 · Generosity  +  0.30 · Relationship  +  0.20 · Participation
```

Each pillar is scored 0–100 **relative to peers** (individuals ranked against individuals,
organisations against organisations), then weighted and rounded. So a score is "how this donor
compares to similar donors", not an absolute.

### Generosity — 50% (have they given, recently, often, a lot?)
Zero if they've never given. Otherwise an **RFM** blend:
```
Generosity = 0.4 · Recency  +  0.3 · Frequency  +  0.3 · Monetary
```
- **Recency** — decays with time since the last gift: ≤1y → 100, ≤2y → 70, ≤3y → 45, ≤4y → 25,
  ≤5y → 12, older → 5. *A big gift years ago does not keep you a Champion.*
- **Frequency** — number of gifts: 1 → 40, 2 → 60, 3 → 75, 4 → 88, 5+ → 100.
- **Monetary** — percentile of lifetime giving within the peer group. Mixed currencies are
  converted to a USD-equivalent (₹83/$) **for ranking only — never for finance**. For
  institutions, **grant** amounts count, and an active (non-rejected) grant reads as recent
  giving.

### Relationship — 30% (are we cultivating them?)
```
Relationship = 0.55 · Meetings  +  0.45 · Last-contact recency   (+10 if board/trustee)
```
- **Meetings** — count of *attended* cultivation events (board / lunch / dinner / coffee / 1:1 /
  visit / call): 1 → 50, 2 → 75, 3 → 90, 4+ → 100.
- **Last-contact recency** — from the last-contact date: ≤30d → 100, ≤90d → 80, ≤180d → 55,
  ≤365d → 30, ≤730d → 15, older → 5.
- **Board bonus** — +10 if a contact's title contains board / trustee / director.

### Participation — 20% (do they show up?)
Distinct *broad* events attended (talks, summits — i.e. **not** the 1:1 cultivation meetings
counted above): 1 → 45, 2 → 70, 3 → 90, 4+ → 100, plus a small bump for invited-but-no-show
(capped). Cultivation meetings count under Relationship, broad events here — never both.

## Account vs contact

- **Contact** — scored from that person's own giving, meetings, events, and last-contact date.
- **Account** — giving from the account's donations + grants; Relationship and Participation
  rolled up across its contacts; last-contact = the most recent across the account and its people.

## Worked examples

- **Example Foundation** (institution, active grant, an advisory-board member, several attended events) →
  **59, Engaged**.
- A donor who gave **$300k five years ago** but no contact since → **~27, Peripheral** — recency
  decay does its job.
- A **relationship-only** contact (met 3×, never gave) → **~42, Engaged** on the Relationship
  pillar alone.

## How to use it

- **Sort Accounts/Contacts by engagement** to find who's warm (steward them) vs cooling
  (re-engage before they lapse).
- **Champion ≠ committed.** A warm relationship with no live ask is still a chase waiting to
  happen — [mark them for outreach](page:how-mark-outreach).
- A score that looks low usually means **thin data**: giving not tagged in
  [Bank Recon](page:view-bank-recon), or meetings missing because the
  [calendar isn't connected](page:how-link-email). Fix the inputs and the score follows.

## Related

- [The pipeline & funnel](page:pipeline) — the money side (distinct from engagement).
