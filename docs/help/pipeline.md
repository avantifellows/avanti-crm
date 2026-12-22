# The pipeline & funnel

The most important page in these guides. Two ideas run the whole CRM — get these and everything
else is detail.

## Idea 1 — entities vs the ask

- **Entities** are *who*: an **account** (a funder — foundation, CSR, or individual) and the
  **contacts** at it.
- **The ask** is *what you're chasing*: a **grant**, whether it is to an organisation or to a
  person. The ask carries the **amount**, the **stage**, and the **probability**. The
  account does not.

One funder can have several asks over the years; each is tracked separately, so history is never
flattened into a single number on the account.

## Idea 2 — the funnel is derived, never typed

You never set a donor's funnel position by hand. The CRM works it out from their asks and giving,
every time. Highest applicable wins:

| Funnel position | What puts the account here |
|---|---|
| **Committed** | An Approved/Signed grant live this period, or an individual who gave this year |
| **Pipeline** | A live proposal out (*Sent* / *Final stages*) |
| **Cultivation** | An early ask being worked (*Qualified lead → Concept note*) |
| **Renewals** | An individual who gave last year and has not given yet this year |
| **Lapsed** | Committed/gave before, but the term ended and nothing new is live; or an individual who last gave before last year, or is marked *Not renewing* |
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
- **Final stages of approval** · **80%** — verbal yes, board/committee sign-off, or contracting in
  progress. Very likely to land.

An open grant that **renews an earlier one** weighs at least **70%** at any of these stages, because
the donor already funds us. See [Renewals](page:renewal-due).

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
  we've consciously parked stay visible and filterable, and the reason
  ("why we passed") is recorded on the grant. Move the ask off Deprioritized to bring them back.

### Individuals and awards
An ask to a **person** does not need a grant. Click **Mark for outreach** on their account, say whether
India or USA is asking, and pick a stage. They show on Giving from that day.

| Their stage | On Giving | Weight |
|---|---|---|
| Qualified lead, Outreach made | Prospecting | 0% |
| In conversation | Cultivation | 20% |
| Asked | Pipeline | 60% |
| Not now | Off the page; the account stays | none |

The amount is optional: with one, it counts in the forecast at the weight above. When their gift
arrives the ask ends by itself, and they move by what they gave.

#### When a person also has a grant

Use a **grant** for a person who is funding something specific or signing an agreement: **+ Add grant**
on their account. The ask is always in **one place**, on their account or in a grant, so they are
never counted twice. The CRM moves it for you:

| What happens | Where the ask goes |
|---|---|
| You add a grant | Into the grant, with its stage and amount |
| You add a second grant | Each grant shows at its own stage |
| The grant is approved or signed | They said yes: **Committed**, and the ask is over |
| Their last open grant is rejected, paused, archived or moved | Back to their account, and the CRM asks **Where do they stand now?** |
| You archive a grant that was already closed | Nothing changes |
| You reopen or unarchive a grant as an open ask | Back into the grant |
| Their gift arrives | An ask on the account ends. An open grant stays open until someone updates it |

Until someone answers **Where do they stand now?** they are at *In conversation* with no amount, so nobody
drops off Giving and no old amount goes back into the forecast. If they gave after the ask began, the
gift ended it and the CRM does not ask.

To stop asking someone, set **Not now** rather than archiving.

A **past donor** needs no ask. The CRM works out when they are due to renew, and for how much, from
what they gave: see [Renewals due, and lapsed donors](page:view-giving).

Award/competition grants may use **submitted** (40%), **shortlisted** (60%), **awarded** (100%),
**not selected** (0%).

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
