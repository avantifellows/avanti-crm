"""briefs.merge: the open-item rules the account summaries use every night.

They decide what disappears from a co-CEO's view:
  * an item leaves the open list only on a dated, unhedged resolution;
  * an item the model forgets is kept;
  * resolved items stay visible for RESOLVED_KEEP_DAYS, then go;
  * past key dates are filtered by code.
"""
import pytest

import briefs

TODAY = "2026-09-24"


def _prior(*items, resolved=()):
    return {"needs_attention": [dict(i) for i in items], "resolved": list(resolved)}


ITEM = {"id": "N1", "text": "Boards not placed at Kurnool", "since": "2026-08-03",
        "last_seen": "2026-08-13"}


def test_dated_resolution_moves_an_item_to_resolved():
    r = briefs.merge(_prior(ITEM), {"prior_items": [
        {"id": "N1", "status": "resolved", "resolved_on": "2026-09-02", "how": "Boards placed"}]},
        TODAY)
    assert r["needs_attention"] == []
    assert r["resolved"][0]["how"] == "Boards placed"


@pytest.mark.parametrize("verdict", [
    {"id": "N1", "status": "resolved", "how": "Boards placed"},                        # no date
    {"id": "N1", "status": "resolved", "resolved_on": "2026-09-02", "how": ""},        # no how
    {"id": "N1", "status": "resolved", "resolved_on": "2026-09-02",
     "how": "Procurement email sent; unclear if placed"},                               # hedged
    {"id": "N1", "status": "resolved", "resolved_on": "2026-07-01", "how": "Placed"},  # before since
])
def test_an_unproven_resolution_keeps_the_item_open(verdict):
    r = briefs.merge(_prior(ITEM), {"prior_items": [verdict]}, TODAY)
    assert [i["id"] for i in r["needs_attention"]] == ["N1"] and r["resolved"] == []


def test_a_forgotten_item_is_kept_and_open_updates_text_and_last_seen():
    other = dict(ITEM, id="N2", text="NEET results pending")
    r = briefs.merge(_prior(ITEM, other), {"prior_items": [
        {"id": "N2", "status": "open", "text": "NEET results still pending", "last_seen": "2026-09-20"}]},
        TODAY)
    by = {i["id"]: i for i in r["needs_attention"]}
    assert set(by) == {"N1", "N2"}
    assert by["N2"]["text"] == "NEET results still pending" and by["N2"]["last_seen"] == "2026-09-20"


def test_new_items_get_fresh_ids_and_near_duplicates_are_dropped():
    r = briefs.merge(_prior(ITEM), {"new_items": [
        {"text": "Boards not placed at Kurnool.", "since": "2026-09-01"},              # dup
        {"text": "Separate grant asked for laptops", "since": "2026-09-21", "last_seen": "2026-09-21"}]},
        TODAY)
    assert [i["id"] for i in r["needs_attention"]] == ["N2", "N1"]   # newest mention first


def test_stale_is_marked_not_dropped():
    old = dict(ITEM, last_seen="2026-07-01")
    r = briefs.merge(_prior(old), {}, TODAY)
    assert r["needs_attention"][0]["stale"] is True


def test_resolved_expire_and_past_key_dates_are_filtered():
    r = briefs.merge(_prior(resolved=[
        {"id": "N7", "text": "a", "resolved_on": "2026-08-01", "how": "x"},
        {"id": "N8", "text": "b", "resolved_on": "2026-09-20", "how": "y"}]),
        {"key_dates": [{"date": "2026-10-05", "what": "Cuttack visit"},
                       {"date": "2026-09-01", "what": "past"}, {"date": "soon", "what": "junk"}]},
        TODAY)
    assert [x["id"] for x in r["resolved"]] == ["N8"]
    assert r["key_dates"] == [{"date": "2026-10-05", "what": "Cuttack visit"}]


def test_list_items_that_come_back_as_objects_are_flattened():
    r = briefs.merge({}, {"going_well": [{"what": "Memento presented", "date": "19 Aug"}]}, TODAY)
    assert r["going_well"] == ["Memento presented — 19 Aug"]
