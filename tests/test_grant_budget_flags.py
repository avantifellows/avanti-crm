"""The two budget-app warnings a grant carries: "No budget" and "Amount Mismatch"."""
import grant_budget_flags as gbf

CODES = {"HAS-BUDGET"}          # what the budget app holds line items for
COMMITTED = {"HAS-BUDGET": 100000.0}


def _g(**kw):
    base = {"grant_id": "G1", "grant_code": "HAS-BUDGET", "entity": "AF India",
            "status": "Signed", "archived": ""}
    base.update(kw)
    return base


def _f(grant, phase="committed", funds=100000.0, codes=CODES, committed=COMMITTED):
    return gbf.flags(grant, phase, funds, codes, committed)


def test_no_budget_when_committed_and_unbudgeted():
    f = _f(_g(grant_code="NOT-IN-BUDGET-APP"))
    assert [x["label"] for x in f] == ["No budget"]
    # it delegates the reason to grant_guards rather than writing its own
    assert "Budget app" in f[0]["detail"]


def test_agreeing_amounts_are_silent():
    assert _f(_g(), funds=100000.0) == []
    assert _f(_g(), funds=100000.5) == []    # float residue
    # One grant showed "Under-allocated · ₹106" next to a ₹3 lakh gap and went amber over it
    # (Nov 2026). Under the ₹1,000 materiality threshold a gap is not flagged.
    assert _f(_g(), funds=100106.0) == []
    assert _f(_g(), funds=99100.0) == []


def test_mismatch_both_directions():
    over = _f(_g(), funds=40000.0)           # budget app commits 1L, grant holds 40k
    # The label says WHICH problem and how big: over = a budget mismatch (usually a duplicated
    # line), under = an allocation gap. Both used to read "Amount Mismatch".
    assert [x["label"] for x in over] == ["Budget mismatch · ₹60,000 over"]
    assert over[0]["direction"] == "over" and over[0]["delta"] == 60000.0
    under = _f(_g(), funds=250000.0)         # grant holds 2.5L, only 1L budgeted
    assert [x["label"] for x in under] == ["Under-allocated · ₹1.5L"]
    assert under[0]["direction"] == "under" and under[0]["delta"] == -150000.0
    assert "LESS" in under[0]["detail"] and "₹1.5L" in under[0]["detail"]


def test_scope_matches_the_budget_gate():
    """Out of the gate's scope ⇒ no flags at all, not a mismatch against a budget nobody owes."""
    assert _f(_g(), phase="proposal", funds=1.0) == []        # open ask
    assert _f(_g(archived="1"), funds=1.0) == []              # archived
    assert _f(_g(entity="AF USA"), funds=1.0) == []           # entity exempt
    assert _f(_g(), funds=1.0, codes=None) == []              # rule disabled: can't tell


def test_committed_by_code_sums_only_the_committed_measure():
    rows = [
        {"grant_code": "a-b", "measure": "Committed", "annual_inr": "100"},
        {"grant_code": "A-B", "measure": "Committed", "annual_inr": "50"},   # same code, cased
        {"grant_code": "A-B", "measure": "Allocated - Budget", "annual_inr": "999"},
        {"grant_code": "", "measure": "Committed", "annual_inr": "7"},       # no code, dropped
    ]
    assert gbf.committed_by_code(rows) == {"A-B": 150.0}
