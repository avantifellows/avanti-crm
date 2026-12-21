# The assistant

A chat you can open from anywhere — the **💬** button in the bottom-right corner. One smart box:
just ask. It figures out whether you mean a donor or a how-to question.

## What it's for

- **Name a donor in your question** and it answers from that donor's record in the CRM: its grants
  (status, amounts, term, each grant's MoU summary, reports due), recent gifts, the pinned note and
  recent notes, the people at the funder, upcoming meetings, its comms engagements and the AI summary
  of the relationship. It shows you *which* donor it used, so you can see it grounded the right one.
  "How much has Sample IT committed?", "What's the latest with Sample Finance?".
- **Ask about several donors** (an ambiguous name like "Sample Consumer") and it asks which one before
  answering, with buttons to pick.
- **No donor named** (a how-to question) and it answers from these Learn pages, wherever on a page
  the answer is, and links the page it used. "How do I add a grant?", "What is comms engagement?". A how-to question is answered from the
  docs even when it contains a word that also appears in a donor's name (e.g. "giving") — you won't get
  a spurious "which donor?" prompt; name a donor *exactly* to force a donor-grounded answer instead.
- **Weak match recovery** — if it only *weakly* matched a donor (your wording happened to contain one of
  the donor's name-words), it flags that with a "📍 <donor> · **weak name match**" note and offers a
  one-click **"ask the help docs instead"** — so a mis-guess is one tap to re-answer from the Learn pages.

## How to use it

1. Click **💬** (bottom-right, on every page).
2. Type your question in plain language — name the donor if you want a donor-grounded answer.
3. If it's unsure which donor you mean, tap one of the suggested names.

The conversation stays for your session.

## When to use it

- Before a call — name the donor and ask "catch me up" without opening their file.
- Anytime you're unsure how something in the CRM works — faster than hunting the Learn pages.

## Watch out

- A donor answer is only as good as that donor's CRM record. If the grants, notes or MoU summaries
  are thin, so is the answer: fill them in on the [account page](page:view-account-detail).
- It does not read the donor's documents. For a question about what an agreement, proposal or report
  actually says ("what does the MoU say about reporting?"), ask the Avanti connector in Claude, which
  reads the donor's Drive files (see [Editing the CRM from Claude](page:edit-from-claude)).
- It answers from what's in the CRM and these docs; it won't invent facts. If it doesn't know, it
  says so — or asks you a clarifying question.

## Related

- [AI summaries](page:ai-summaries) — the relationship summary a donor answer also reads.
- [Comms engagement](page:view-comms-engagement) — AI-detected comms opportunities per donor.
- [The account page](page:view-account-detail).
