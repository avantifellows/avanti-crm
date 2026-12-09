"""plan_dedup: keep the tagged copy (chase_activity 'Copy A' preferred), never drop a
unique donor attribution, flag ambiguous groups for review."""
import dedup_chase_deposits as d


def _r(did, date, amt, fname, acct=""):
    return {"donation_id": did, "date": date, "amount": amt,
            "source": f"chase_csv:{fname}", "account_id": acct}


A = "chase_activity.csv"
B = "Chase2194_Activity_20260630.CSV"


def test_clean_dup_keeps_tagged_copy_A():
    rows = [_r("a", "2026-04-24", 25000, A, "ACC-NH"), _r("b", "2026-04-24", 25000, B)]
    drop, review, repoint, viol = d.plan_dedup(rows)
    assert [x["donation_id"] for x in drop] == ["b"] and not review
    assert repoint["b"] == "a" and not viol


def test_tag_only_on_copy_B_is_preserved():
    # A untagged, B tagged → must keep B (dropping it would lose attribution)
    rows = [_r("a", "2026-05-14", 10000, A), _r("b", "2026-05-14", 10000, B, "ACC-X")]
    drop, review, _, viol = d.plan_dedup(rows)
    assert [x["donation_id"] for x in drop] == ["a"]


def test_conflict_multi_account_keeps_copy_A():
    rows = [_r("a", "2026-04-22", 1500, A, "ACC-EXAMPLE2"),
            _r("b", "2026-04-22", 1500, B, "ACC-JOE")]
    drop, review, _, viol = d.plan_dedup(rows)
    assert [x["donation_id"] for x in drop] == ["b"] and not review   # keep A per decision


def test_two_real_deposits_same_day_amount_each_dropped_once():
    rows = [_r("a1", "2026-02-05", 3704, A, "ACC-1"), _r("a2", "2026-02-05", 3704, A, "ACC-2"),
            _r("b1", "2026-02-05", 3704, B), _r("b2", "2026-02-05", 3704, B)]
    drop, review, _, viol = d.plan_dedup(rows)
    assert len(drop) == 2 and not review                              # R=2: keep 2, drop 2
    assert {x["donation_id"] for x in drop} == {"b1", "b2"}           # keep the tagged A pair


def test_single_file_untouched():
    rows = [_r("a", "2026-06-01", 9.16, A)]
    drop, review, _, viol = d.plan_dedup(rows)
    assert not drop and not review


def test_count_mismatch_flagged_for_review_not_dropped():
    rows = [_r("a1", "2026-03-01", 500, A), _r("a2", "2026-03-01", 500, A),
            _r("b1", "2026-03-01", 500, B)]
    drop, review, _, viol = d.plan_dedup(rows)
    assert not drop and len(review) == 1
