# Flexible or restricted, and what it decides

Every grant answers one question about its money: **can we spend it where we choose, or did the
donor say what it buys?** The answer lives in one place — the grant's own **Flexibility** field.

**Either way, the grant needs a budget.** A flexible grant is not excused one; it can simply have
**a single line, "General Funds"**, which is also what its deliverable-linked indicator hangs off in
the Budget app. Six of the ten committed flexible grants already look exactly like that — one line
reading *Flexible*, *General* or *Flexible use*.

So what Flexibility actually decides is how much detail the budget needs, not whether there is one.
(A separate field, **Line-item adherence**, records whether the donor holds us to each line once the
budget exists. See [The grant page](page:view-grant-detail).)
A restricted grant's budget names what the money buys; a flexible one's can be a single line.

## Reserves and surplus is a separate question

Flexible money is not the same as money we can put into reserves. Sample Consumer's org-wide grant and
Example Foundation's are flexible about **which centres** the money funds, but it still has to be spent on the
programme. So the grant page carries a second field, **Reserves & surplus**, which asks the
narrower question: **may this money be kept as surplus or added to reserves?**

- **Yes** means the money can go to surplus or reserves.
- **No** means it is spent on the programme.
- **Blank** means nobody has said yet.

Only a few grants say Yes today: Acme Capital and Wally Test's grants in AF USA, Wally Test's grants that
reach AF India through AF USA, and AF USA's direct flexible grant to India (AFU-MIRROR). Individual
gifts that come in without a grant are surplus money too, but they have no grant to carry the field.

The fundraising projection reads this field to split what each year raises into money for the
programme and money that can build reserves. Set it from the agreement, the same way as flexibility:
click it on the grant page and pick.

## It is the field, not the cost centre

A grant also carries **cost centres** — the centres its money is meant to fund. Some of those
centres are themselves called "Flexible — Org Wide", "Flexible — CoEs" and so on, because that is
how the Budget app names its unrestricted buckets.

Those names used to decide flexibility, and it went wrong. **SAM-ORG** named 36 specific centres,
carried six deliverable-linked indicators we report against, and still counted as flexible — because
somebody had typed "Flexible" into its cost-centre tag. The CRM was reading the Budget app's name for
a bucket to answer a question about what a *donor agreed to*.

So, since 16 September 2026: the **Flexibility field is the answer**, always. Cost centres say where
the money goes; flexibility says how tied it is.

## If the two disagree, the CRM now says so

If you tag a grant to a "Flexible — …" cost centre while its Flexibility field says *Restricted* (or
is blank), the save is refused with a message naming the grant. Two ways out, and which one is right
is a question about the grant, not about the CRM:

- the money really is unrestricted → set **Flexibility** to *Flexible*;
- it isn't → tag the **real cost centres** the grant funds, and leave Flexibility as it is.

Two grants were living in exactly that contradiction — **DEM-GIS** and **SMP-DEV**, both marked
Restricted while tagged to a flexible centre. Their fields were kept and the tags cleared, so they
now show no cost centre until somebody tags the centres they actually fund.

## Editing it

Flexibility is a dropdown **on the grant page**, with two answers: **Flexible** and **Restricted**.
Leave it on **—** until somebody has read the agreement: blank means nobody has said yet, and the CRM
never fills it in for you. *Flexible* is our word for unrestricted money. It used to be reachable only through a separate edit form, which is a good part of why SAM-ORG
stayed mis-flagged: the person who spotted it could not fix it where they saw it.

Until December 2026 this was a box you typed in, so one answer could be stored two ways. Anything
longer than the one word goes in the line below it.

## What it can be used for

Once Flexibility is set, a free-text line appears under it: **What it can be used for**. It shows for
flexible and restricted grants alike, and stays there while it is blank so you can see it still needs
filling in.

- **Flexible grant:** say how far the freedom goes: "flexible within the CoEs", "unrestricted, annual
  report only".
- **Restricted grant:** say what the donor tied the money to, in one or two sentences. Put the kind of
  restriction first (programme, place, budget lines, a group of students, a time period), then the
  specifics: "Place: only the CoE at the example school. Any other use needs the donor's written
  approval first."

Take it from the signed agreement. If there isn't one on file, say where the text came from. "Not
flexible" on its own tells nobody anything the Flexibility field doesn't already say.

## Why flexible stopped being an exemption

Until 16 September 2026 a flexible grant was excused a budget entirely, on the reasoning that
unrestricted money has nothing to allocate in advance. That turned out not to be safe: **five
flexible grants carry deliverable-linked indicators in the Budget app that we report against** —
SAM-ORG, AFU-MIRROR, SAM-ONL, DMO-ORG, AFU-EXF-COE. A grant can be flexible about *where* the money
goes and still be committed to *what* it buys, so "no budget needed" could leave a reporting promise
with no plan behind it.

The rule now: every committed grant has a budget, and a flexible one may do it in one line. Four
flexible grants still have no line at all — **ACM-DAK ₹2.62 cr, AFU-EXFLEX-FY26 ₹1.34 cr,
DEM-CORPINT ₹1.26 cr, NFX-UNRES ₹35 L** — and each needs a *General Funds* line in the Budget app.

See also: [Grant codes, and why a grant needs a budget](page:grant-codes) ·
[Grant detail](page:view-grant-detail)
