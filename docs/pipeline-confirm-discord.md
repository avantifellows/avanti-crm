# 📋 CRM pipeline — please confirm how this should work

We're cleaning up how the CRM tracks a funder from "interesting name" → "donor".
Right now "Prospect" is confusing (it's half a stage, half a separate list). Proposed
simpler model below — **please react ✅ if this matches how you work, or comment what's
off.**

## The idea: one journey, lived on the **Account**

**Contacts** = people. **Account** = the funder (a foundation, company, or an
individual). **Grants** = anything we apply for — a grant, a CSR ask, *or an award*.

An account moves through these stages:

| Stage | What it means | Who sets it |
|---|---|---|
| **Contact** | We know them, haven't pitched yet | — (default) |
| **Prospect** | We're actively chasing them | You ("Chase →" button) |
| **On hold** | Chasing, but paused for now (timing, waiting on them) | You |
| **Nurture** | Parked — keep warm, re-engage later | You |
| **Pipeline** | A grant/application is live (Sent / In approval) | Automatic |
| **Committed** *(= Donor)* | Grant Approved/Signed, or a gift landed this year | Automatic |
| **Lapsed** | Used to give, but not in the current year | Automatic |

The bottom three set **themselves** from grants + giving — you never tag those by hand.

## What changes for you day-to-day
- **"Chase this"** is now one button on the account (no separate "make a prospect"
  step). Sets the stage to **Prospect**.
- A funder who **said no** isn't a dead end — the rejection lives on *that grant* (with
  a reason). To chase them again later, just set them back to **Prospect**. History stays.
- **On hold** vs **Nurture**: use *On hold* when you're mid-chase and paused; *Nurture*
  when there's no active push but you want to keep them warm.

## Two asks for the team
1. **Rejections:** when a grant is rejected, please add a short **reason** (no budget /
   chose someone else / bad fit). Helps us re-approach smartly.
2. **Grant dates:** to know who's *Lapsed*, each grant needs a **start + end date**.
   We'll pull these from MoUs where we can; for the rest you'll get a quick task to fill
   them in.

## 👉 Please confirm
- ✅ if the stages above match your mental model
- 💬 comment if a stage is missing, named wrong, or the auto-rules look off

(Individuals already work this way for giving; this just makes orgs/awards consistent.)
