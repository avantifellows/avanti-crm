"""The grant-code and grant-budget guards (`grant_guards`).

Each test pins a failure that actually happened in prod, not a hypothetical:

  * 13 live Approved/Signed/Sent grants sat on their auto `GR-xxxxxxxx` id, so the
    budget MIS join found nothing for ~Rs 10.5 cr of committed + pipeline money.
  * `EXA-COE` and `ACM-COE` were each owned by two grants, because the old guard
    "freed" an archived squatter by resetting its code to its own `grant_id` — a
    no-op when the squatter's id *was* the code.
  * A second grant for a known donor got the invented prefix `SAM-` while the MIS keys
    the donor on `SMP-`, which would have left the new grant unjoinable again.
"""
from __future__ import annotations

import pytest

import grant_guards as gg


def _g(gid, code=None, status="Approved", archived="", cost_centre="", account="A", name="",
       entity="AF India", flexibility=""):
    return {"grant_id": gid, "grant_code": gid if code is None else code, "status": status,
            "archived": archived, "cost_centre": cost_centre, "account": account,
            "grant_name": name, "entity": entity, "grant_flexibility": flexibility}


# --- required + human -----------------------------------------------------------------
def test_blank_code_is_rejected():
    with pytest.raises(ValueError):
        gg.require_code("")
    with pytest.raises(ValueError):
        gg.require_code("   ")


def test_auto_id_is_not_a_code():
    """The whole reason 13 grants were unjoinable: the auto id passed as a 'code'."""
    assert gg.is_auto("GR-5db3b23b")
    assert gg.is_auto("gr-ee59a46a")
    with pytest.raises(ValueError):
        gg.require_code("GR-5db3b23b")
    # a real code that merely starts with the letters is fine
    assert not gg.is_auto("GRE-COE")
    assert gg.require_code("  SMP-ORG ") == "SMP-ORG"


# --- one live owner -------------------------------------------------------------------
def test_live_duplicate_is_rejected_archived_one_is_not():
    grants = [_g("EXA-COE", archived="1"), _g("GR-5db3b23b", code="EXA-COE")]
    # the archived grant must not block a live grant taking the code
    assert gg.live_owner(grants, "EXA-COE", exclude_id="GR-5db3b23b") is None
    with pytest.raises(ValueError):
        gg.assert_unique(grants, "EXA-COE", "GR-new")


def test_archived_squatter_is_parked_by_suffix_when_its_id_is_the_code():
    """The squatter bug: reset-to-its-own-id changed nothing."""
    grants = [_g("EXA-COE", archived="1"), _g("GR-5db3b23b", code="EXA-COE")]
    assert gg.park_plan(grants, "EXA-COE", keep_id="GR-5db3b23b") == [("EXA-COE", "EXA-COE-OLD")]


def test_archived_squatter_moves_to_its_own_id_when_that_differs():
    grants = [_g("GR-dead", code="ACM-JNV", archived="1"), _g("ACM-JNV")]
    assert gg.park_plan(grants, "ACM-JNV", keep_id="ACM-JNV") == [("GR-dead", "GR-dead")]


def test_parking_skips_a_suffix_already_taken():
    grants = [_g("EXA-COE", archived="1"), _g("EXA-COE-OLD", archived="1", code="EXA-COE-OLD"),
              _g("GR-live", code="EXA-COE")]
    assert gg.park_plan(grants, "EXA-COE", keep_id="GR-live") == [("EXA-COE", "EXA-COE-OLD2")]


def test_parking_leaves_the_keeper_alone():
    grants = [_g("EXA-COE", archived="1")]
    assert gg.park_plan(grants, "EXA-COE", keep_id="EXA-COE") == []


# --- committed grants need a budget ---------------------------------------------------
def test_committed_grant_without_budget_lines_is_flagged():
    g = _g("ACM-SCH", cost_centre="JNV Adilabad -  CoE")
    assert gg.budget_gap(g, set(), "committed")


def test_a_flexible_grant_still_owes_a_budget_but_only_one_line():
    """The exemption ended 16 Sep 2026: five flexible grants carry DLIs the budget app
    reports against, so "no budget needed" could leave a commitment with no plan behind it.
    A flexible grant budgets like any other — it may just do it in ONE line."""
    for v in ("Flexible", "Flexible to be used within CoEs", "Flexible org wide"):
        gap = gg.budget_gap(_g("DMB-ORG", flexibility=v), set(), "committed")
        assert gap and "General Funds" in gap, v
    # …and with that one line present, it is satisfied like any other grant.
    assert gg.budget_gap(_g("DMB-ORG", flexibility="Flexible"), {"DMB-ORG"}, "committed") == ""


def test_a_restricted_grant_is_not_offered_the_one_line_shortcut():
    gap = gg.budget_gap(_g("ACM-SCH", flexibility="Restricted"), set(), "committed")
    assert gap and "General Funds" not in gap


def test_not_flexible_flexibility_text_does_not_exempt():
    """`grant_flexibility` holds the literal 'Not Flexible' — 'flex' alone is not enough."""
    for v in ("Not Flexible", "Non-flexible", "not flexible"):
        assert gg.budget_gap(_g("ACM-SCH", flexibility=v), set(), "committed"), v


def test_a_blank_flexibility_is_not_flexible():
    """An unanswered question is not permission to skip a budget."""
    assert gg.budget_gap(_g("ACM-SCH", flexibility=""), set(), "committed")


def test_a_flexible_cost_centre_tag_no_longer_exempts_on_its_own():
    """A funder's ORG grant: 36 named centres, 6 DLIs, and a tag reading 'Flexible'. The tag names
    budget-app cost centres; what the grant is FOR is the CRM's (the contract, rule 4)."""
    assert gg.budget_gap(_g("FLX-ORG", cost_centre="Flexible — Org Wide"), set(), "committed")


# --- the tag may not contradict the field ---------------------------------------------
def test_flex_tag_on_a_restricted_grant_is_a_conflict():
    """Two grants live on 15 Sep 2026: field Restricted, tag 'Flexible — …'."""
    assert gg.flex_tag_conflict(_g("TST-GIS", cost_centre="Flexible — Org Wide",
                                   flexibility="Restricted"))
    with pytest.raises(ValueError):
        gg.assert_no_flex_conflict(_g("TST-DEV", cost_centre="Flexible — CoEs",
                                      flexibility="Restricted"))


def test_a_blank_field_under_a_flexible_tag_is_also_a_conflict():
    assert gg.flex_tag_conflict(_g("SMP-DAK", cost_centre="Flexible — Org Wide"))


def test_agreeing_tag_and_field_are_fine():
    assert gg.flex_tag_conflict(_g("DMB-ORG", cost_centre="Flexible", flexibility="Flexible")) == ""
    assert gg.flex_tag_conflict(_g("ACM-SCH", cost_centre="JNV Bundi -  CoE",
                                   flexibility="Restricted")) == ""


# --- money stores as plain digits -----------------------------------------------------
def test_grouping_commas_are_stripped():
    """A grant stored '6,03,66,800'; every SQL consumer read Rs 6."""
    assert gg.clean_amount("fy27_amount", "6,03,66,800") == "60366800"
    assert gg.clean_amount("fy27_carry", " 1,000 ") == "1000"
    assert gg.clean_amount("fy27_amount", "\u20b9 12,34,567") == "1234567"


def test_a_clean_amount_and_a_blank_survive_untouched():
    assert gg.clean_amount("fy27_amount", "60366800") == "60366800"
    assert gg.clean_amount("fy27_amount", "") == ""
    assert gg.clean_amount("fy27_amount", "1234.5") == "1234.5"


def test_a_non_money_field_is_never_touched():
    assert gg.clean_amount("grant_name", "Sample Corp, Phase 2") == "Sample Corp, Phase 2"
    assert gg.clean_amount("cost_centre", "Mumbai - Dadar, Flexible") == "Mumbai - Dadar, Flexible"


def test_money_that_is_not_a_number_is_refused_loudly():
    with pytest.raises(ValueError):
        gg.clean_amount("fy27_amount", "about 6 crore")


def test_af_usa_is_exempt_because_the_mis_is_af_india_only():
    """58 live AF USA grants, exactly one with a budget line — gating them would block every
    US approval with no legitimate way out."""
    g = _g("USA-SAMPLECORP-UNRESTRICTED", cost_centre="", entity="AF USA")
    assert gg.budget_gap(g, set(), "committed") == ""
    assert gg.budget_gap(dict(g, entity="AF India"), set(), "committed")


def test_pipeline_and_archived_grants_are_not_flagged():
    g = _g("DMO-GIS", status="Sent", cost_centre="JNV Bundi -  CoE")
    assert gg.budget_gap(g, set(), "proposal") == ""
    assert gg.budget_gap(_g("X", archived="1"), set(), "committed") == ""


def test_grant_with_budget_lines_is_clean_case_insensitively():
    g = _g("ACM-SCH", cost_centre="JNV Adilabad -  CoE")
    assert gg.budget_gap(g, {"ACM-SCH"}, "committed") == ""
    assert gg.budget_gap(_g("acm-sch", cost_centre="X"), {"ACM-SCH"}, "committed") == ""


# --- suggestion -----------------------------------------------------------------------
def test_suggestion_reuses_the_donors_existing_prefix():
    """The donor's MIS code is SMP; a new grant for it must not invent SAM-."""
    grants = [_g("SMP-ORG", account="Sample Corp", status="Grant Complete / Ended"),
              _g("SMP-DAK", account="Sample Corp", status="Signed")]
    assert gg.suggest_code(grants, "Sample Corp", "Sample Corp CoE Phase 2").startswith("SMP-")


def test_suggestion_never_collides_with_a_live_code():
    grants = [_g("SMP-COE", account="Sample Corp")]
    assert gg.suggest_code(grants, "Sample Corp", "CoE Bundi") == "SMP-COE2"


def test_suggestion_falls_back_to_initials_for_an_unknown_donor():
    assert gg.suggest_code([], "Ravi Test", "Durgapur COE") == "RT-COE"


def test_af_usa_suggestion_uses_the_usa_slug_shape():
    code = gg.suggest_code([], "Sample Corp", "Unrestricted", entity="AF USA")
    assert code.startswith("USA-") and code.endswith("-ORG")


def test_purpose_suffix_reads_the_grant_name():
    assert gg.purpose_suffix("Girls Scholarship Program") == "GIS"
    assert gg.purpose_suffix("CoE Ramanagara") == "COE"
    assert gg.purpose_suffix("Flexible org wide funding") == "ORG"
    assert gg.purpose_suffix("Tablets + Books") == "DEV"


def test_a_blank_entity_is_gated_not_exempted():
    """saveRecord on edit is full-record, so a partial dict can arrive with entity=''. An
    unknown entity must fail SAFE — gated — rather than exempt itself from the rule."""
    assert gg.budget_gap(_g("X-COE", cost_centre="JNV Bundi -  CoE", entity=""), set(), "committed")


# --- the message has to survive the RPC layer -----------------------------------------
def test_refusals_are_user_errors_so_the_rpc_layer_passes_the_message_through():
    """/api/rpc replaces every exception message with a generic "(ref …)" so raw errors
    can't leak. That once swallowed a refusal's reason on prod: the block worked and the
    user was told nothing. UserError is the marked type the handler passes through verbatim."""
    from apierrors import UserError

    with pytest.raises(UserError):
        gg.require_code("")
    with pytest.raises(UserError):
        gg.assert_unique([_g("A", code="DUP")], "DUP", "B")
    # still a ValueError, so every existing `except ValueError` keeps working
    assert issubclass(UserError, ValueError)


def test_an_af_usa_grant_in_rupees_is_a_conflict():
    """A grant (Nov 2026): a $50k AF USA grant entered as Rs 43,23,000 / INR read as $4.3M."""
    assert gg.currency_conflict({"entity": "AF USA", "currency": "INR"})
    assert not gg.currency_conflict({"entity": "AF USA", "currency": "USD"})
    assert not gg.currency_conflict({"entity": "AF USA", "currency": ""})     # blank reads as USD
    assert not gg.currency_conflict({"entity": "AF India", "currency": "USD"})  # India may take dollars
    with pytest.raises(gg.UserError, match="USD"):
        gg.assert_grant_rules({"grant_code": "SMP-ALM", "entity": "AF USA", "currency": "INR"})
