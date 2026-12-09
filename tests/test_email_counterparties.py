"""Our own addresses must never decide which donor a thread belongs to.

`link_profiles.run_process_emails` attributes each message to an account by four passes —
human link, exact contact address, contact domain, donor name in the subject. All four used
to run over every address on the message, ourselves included. Because Avanti's own US staff
are contacts on `ACC-AFUSA` (the AF USA entity — eleven of them, owner@avantifellows.org
among them), the `email:` pass matched our own addresses out of `email_to_account` and
attached 695 threads to that account: Notion invoices, Chase balance alerts, PitchBook
newsletters, Google Docs share notices. 47% of every auto-todo in the CRM, on an account
with 2 real open tasks.

`GENERIC_DOMAINS` already folded in `AVANTI_DOMAINS`, but only the `domain:` pass consulted
it. `counterparties()` now applies the rule once, for all four.
"""
import link_profiles as lp

from tests.conftest import USER as OURS  # noqa: E402
OURS_USA = "neha@avantifellowsusa.org"
THEM = "steven@example.org"
THEM2 = "grants@example-fdn.test"


def test_our_own_addresses_are_dropped():
    assert lp.counterparties(OURS, [OURS_USA], []) == []


def test_a_donor_writing_to_us_leaves_only_the_donor():
    assert lp.counterparties(THEM, [OURS], [OURS_USA]) == [THEM]


def test_our_reply_still_matches_the_donor_we_replied_to():
    """A SENT message is ours by definition — attribution has to come from the recipients."""
    assert lp.counterparties(OURS, [THEM], [THEM2]) == [THEM, THEM2]


def test_both_our_domains_count_as_ours():
    """avantifellowsusa.org is the one that mattered: ACC-AFUSA's contacts live on it."""
    assert lp.counterparties(THEM, [OURS_USA], [OURS]) == [THEM]
    assert lp.AVANTI_DOMAINS <= lp.GENERIC_DOMAINS, \
        "the domain: pass must keep skipping them too"


def test_a_malformed_address_is_dropped():
    """It can match nothing, and counting it would let a message past the
    "no counterparty" guard on nothing at all."""
    assert lp.counterparties("not-an-address", ["", None], []) == []


def test_an_internal_only_thread_has_no_counterparty():
    """The 695 were overwhelmingly these — mail that concerns no donor. Matching nothing
    is the honest answer, not attributing it to whichever account we are contacts of."""
    assert not lp.counterparties(OURS, [OURS_USA, "tara@avantifellows.org"], [OURS])


def test_every_matching_pass_runs_over_the_counterparties():
    """The bug was one pass out of four reading the raw address list. Guard all of them —
    a fifth pass added later against `[sender] + tos + ccs` would reintroduce it."""
    import inspect
    src = inspect.getsource(lp.run_process_emails)
    body = src[src.index("external = counterparties("):src.index("rows.append(")]
    assert "[sender] + tos + ccs" not in body, \
        "a match pass is reading our own addresses again — use `external`"
    assert body.count("for e in external:") == 3, \
        "link:, email: and domain: passes all iterate the counterparties"
