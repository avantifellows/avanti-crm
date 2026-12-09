# The pipeline & funnel

The most important page in these guides. Two ideas run the whole CRM — get these and everything
else is detail.

## Idea 1 — entities vs the ask

- **Entities** are *who*: an **account** (a funder — foundation, CSR, or individual) and the
  **contacts** at it.
- **The ask** is *what you're chasing*: a **grant** (organisation) or a **target gift**
  (individual). The ask carries the **amount**, the **stage**, and the **probability**. The
  account does not.

One funder can have several asks over the years; each is tracked separately, so history is never
flattened into a single number on the account.

## Idea 2 — the funnel is derived, never typed

You never set a donor's funnel position by hand. The CRM works it out from their asks and giving,
every time. Highest applicable wins:

| Funnel position | What puts the account here |
|---|---|
| **Committed** | An Approved/Signed grant live this period, or an individual who gave this year |
| **Pipeline** | A live proposal out (*Sent* / *Final stages*), a donor's next grant to set up (*Renewal due*), or an individual actively solicited (*asked*) |
| **Cultivation** | An early ask being worked (*Qualified lead → Concept note*), or an individual you intend to ask (*open* target gift) |
| **Lapsed** | Committed/gave before, but the term ended and nothing new is live |
| **Deprioritized** | We decided *not* to pursue this funder (a grant marked *Deprioritized*) |
| **Contact** | On the books, no ask yet |

To move a donor through the funnel, **move the ask's stage** — the funnel follows automatically.
That's why there's no "set stage" button.

## The ask stages, in detail

Each grant has a **status** (its stage). The status decides two things: the **funnel position**
it produces, and its **weight** in the forecast (the probability the money lands). Walk the ladder:

### Cultivation stages (early — being worked)
- **Qualified lead** · weight **0%** — a funder worth pursuing; the chase has started but nothing
  has gone out. This is what **Mark for outreach** creates. Amount usually blank.
- **Outreach made** · **0%** — you've reached out (intro email, first touch), awaiting traction.
- **In conversation** · **20%** — a live two-way dialogue about a possible grant.
- **Concept note** · **40%** — a concept/short proposal shared; the ask is taking shape with a
  real number.

### Pipeline stages (live proposal out)
- **Sent** · **60%** — a full proposal/application has gone to the funder; awaiting decision.
- **Renewal due** · **70%** — an existing donor's current grant is ending and the next one still has
  to be initiated. Likely, because renewals usually come through. See [Renewal due](page:renewal-due).
- **Final stages of approval** · **80%** — verbal yes, board/committee sign-off, or contracting in
  progress. Very likely to land.

### Committed (won)
- **Approved** · **100%** — the grant is approved for the period.
- **Signed** · **100%** — MoU/grant agreement signed.
- **Grant Complete / Ended** · **100%** — the grant ran its course; its money is realised.
  (This status was called *Closed* until August 2026.)

### Out of the pipeline
- **On hold** · **0%** — paused; not forecast.
- **Rejected** · **0%** — *they* declined us. Record the reason; the account can then be re-cultivated.
- **Deprioritized** · **0%** — *we* decided not to pursue them (for now). Different from Rejected: the
  choice was ours. The account shows a **Deprioritized** funnel chip (not a plain Contact) so funders
  we've consciously parked — e.g. DIV, Dharma, Elevate — stay visible and filterable, and the reason
  ("why we passed") is recorded on the grant. Move the ask off Deprioritized to bring them back.

### Individuals (target gifts) and awards
Individual asks use simpler statuses — **open** (0%, intend to ask), **asked** (60%, actively
solicited), **given** (100%), **skipped** (0%). Award/competition grants may use **submitted**
(40%), **shortlisted** (60%), **awarded** (100%), **not selected** (0%).

An individual with a **live** target gift (*open* or *asked*) shows in the Giving dashboard's
Individuals list — and in the funnel — **even before their first donation**. So someone you've met
and are cultivating (say, an HNI you're mid-conversation with) is never hidden just because no money
has landed yet. Give them a target ask via **+ Add ask → Individual gift** on their profile. This
also lets you carry the *same* person as an AF India donor and an AF USA prospect at once — one
target gift per entity — so a donor who gives to AF India can be worked in the AF USA pipeline by
adding an *AF USA* ask. (A *skipped* or *given* ask does not by itself keep them in the pipeline.)

## How the weighted pipeline uses the weights

The [Giving dashboard](page:view-giving) shows **Pipeline (weighted)** = the sum, over every open
(not-yet-committed) ask, of **amount × the stage's weight above**. It's a risk-adjusted forecast,
not a wish-list total. The small **raw** figure beside it is the same asks at face value (100%
each). Committed money (Approved/Signed) sits in its own bucket at 100% and is never double-counted
in the pipeline.

> **Worked example.** A ₹50L ask:
> - at *In conversation* (20%) → contributes **₹10L** to weighted pipeline
> - at *Concept note* (40%) → **₹20L**
> - at *Sent* (60%) → **₹30L**
> - at *Final stages* (80%) → **₹40L**
> - at *Approved* → leaves the pipeline; **₹50L** lands in Committed.
>
> So as you advance the status, the same ask is counted more confidently — the forecast tightens
> on its own. That's why keeping status honest matters more than any other single habit.

## Common mistakes

- **Stale status.** The funnel and the forecast are only as honest as the ask's stage. The day a
  proposal actually goes out, set it to *Sent* — otherwise it's under-counted at 40% or less.
- **Hunting for a stage field on the account.** There isn't one — change the ask.
- **A funder with no ask, expected in the pipeline.** No ask → it sits at *Contact*. Use
  [Mark for outreach](page:how-mark-outreach) to put it in play.

## Next

- [Contact → grant: the funnel, step by step](page:funnel) — the same idea as a worked example.
- [Donor engagement score](page:engagement) — the *other* number on a donor (how warm the
  relationship is), separate from the pipeline.
- [The Giving dashboard](page:view-giving) — where weighted/committed live.
