# How we track donors in the pipeline

*A proposed cleanup to the CRM · please react · the CRM owner · June 2026*

Quick one. The CRM has a small but real muddle in how it tracks where a donor sits. I want your input before we change it - two minutes to read.

> **The thing that prompted this.** Zoya Eapen is already a donor. But on his page the CRM still offers a button "Mark as prospect" - and clicking it does nothing useful. The system can't hold two true things at once: **he is a donor**, and **we are also chasing him for this year's gift**. One field is trying to do two jobs.

## The fix: track two separate things, not one

Every serious CRM (HubSpot, Salesforce, the nonprofit tools) splits this into two:

**1. Where the relationship stands** — sticky, changes slowly, lives on the donor.

> Nurturing → Donor → Lapsed, or Do-not-chase.
> Once someone is a donor, they stay a donor. We don't demote them.

**2. The ask we're working** — one per gift / per year, has its own stages.

> A grant: proposal → approved → signed. A gift: asked → committed → received.
> Each year's ask is a **new** ask. A donor can have many over time.

So for a lapsed donor: he stays a **Donor**. To chase him for a new gift, we open **this year's ask** against him. There is no "mark him a prospect" - that idea simply goes away.

## What the leading software does

| Tool | How they separate it | How a repeat gift works |
|---|---|---|
| **HubSpot** | A "lifecycle stage" on the person (Lead → Customer), separate from a "deal stage" on each deal. | A repeat customer **stays "Customer"**. You open a new deal. HubSpot refuses to reset them. |
| **Salesforce** | One Account can have many "Opportunities" (deals), each with its own stage. | A renewal is a **new Opportunity** (marked "Renewal"). The account stays a customer. |
| **Nonprofit tools** (Salesforce, Raiser's Edge, Bloomerang) | Every gift or grant is its own record. The donor carries a cultivation status (Identify → Cultivate → Solicit → Steward). | Each year's gift is a **separate record**. "Lapsed" = gave last year, not this year. |

## What this means for us

- **Individuals** we re-ask each year: each year's chase is a "target gift" marked against them. They stay a donor in between.
- **Companies and foundations**: nurture, then submit a grant; the grant moves through its stages. Same idea, different ask.
- **Gone cold or dead**: we mark *that specific ask* as dead, or flag the whole relationship "do-not-chase". We never demote a real donor by accident.
- One tidy **"Asks" list** would show grants and individual gifts together, instead of two separate, slightly different flows.

## What I need from you

**Five questions - reply with whatever you think:**

1. What words do *you* actually use for these stages? Is it "nurturing", "cultivating", "warm"? And for the end: "cold", "dead", "do-not-chase"?
2. For individuals we ask every year - is "target gift" the right name, or do you call it something else?
3. Do any **individuals** ever get a formal grant (not just a gift)? Or is it always companies / foundations for grants?
4. Anyone in your book we should mark "do not chase"? How do you note that today?
5. Would one combined "Asks" list (gifts + grants together) help you, or do you prefer them kept apart?

No rush, but the sooner I hear back the sooner this gets cleaner. Reply on the thread or grab me directly.

---

*Internal working note · Avanti Fellows fundraising CRM · for discussion, not a decision yet.*
