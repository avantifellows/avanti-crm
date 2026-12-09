"""Tests for donor-engagement scoring, annual target gifts, and dossier parsing.

Covers the pure scoring/parse helpers (no DB) plus the DB-backed recompute
passes (engagement scores written to accounts/contacts; target gifts generated
from giving history).
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="crm_engtest_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
import server  # noqa: E402

webdb.ensure_schema()
USER = "staff@example.org"


# ───────────────────────── pure scoring helpers ─────────────────────────
def test_eng_step_thresholds():
    steps = [(1, 40), (2, 60), (3, 75), (4, 100)]
    assert server._eng_step(0, steps) == 0
    assert server._eng_step(1, steps) == 40
    assert server._eng_step(3, steps) == 75
    assert server._eng_step(9, steps) == 100  # past the top threshold


def test_gift_recency_decays_with_age():
    assert server._eng_gift_recency(30) == 100      # gave this year
    assert server._eng_gift_recency(700) == 70      # ~2y
    assert server._eng_gift_recency(2000) == 5      # very old
    assert server._eng_gift_recency(None) == 0      # never gave


def test_contact_recency_decays():
    assert server._eng_contact_recency(10) == 100
    assert server._eng_contact_recency(150) == 55   # within 180d band
    assert server._eng_contact_recency(200) == 30   # 180–365d band
    assert server._eng_contact_recency(None) == 0


def test_percentile_ranks_within_pool():
    pct = server._eng_percentile({"a": 100.0, "b": 10.0, "c": 50.0})
    assert pct["b"] == 0.0 and pct["a"] == 100.0   # smallest 0, largest 100
    assert 0 < pct["c"] < 100
    # zero / absent givers are not in the map
    assert server._eng_percentile({"x": 0.0}) == {}


def test_eng_score_and_tier_span_the_range():
    # big recent donor + meetings → Champion
    big = server._eng_score({"usd": 5e5, "last": 120, "n": 4}, 100, 2, 3, 0, 40, True)
    assert big[0] >= 70 and server._eng_tier(big[0]) == "Champion"
    # never gave, no activity → Cold
    cold = server._eng_score(None, 0, 0, 0, 0, None, False)
    assert cold[0] == 0 and server._eng_tier(cold[0]) == "Cold"
    # lapsed major (big but old, no contact) demoted well below Champion
    lapsed = server._eng_score({"usd": 3e5, "last": 2200, "n": 3}, 95, 0, 0, 0, 900, False)
    assert lapsed[0] < big[0]


# ───────────────────────── target-gift renewal date ─────────────────────
def test_plus_one_year_is_fixed_twelve_months():
    # The renewal ask is exactly 12 months after the last gift — kept fixed
    # (not rolled to the next future occurrence) so an overdue ask stays in its
    # real window. Day-of-month is clamped to 28 to dodge month-length edges.
    assert server._plus_one_year("2025-03-10") == "2026-03-10"
    assert server._plus_one_year("2025-09-10") == "2026-09-10"
    assert server._plus_one_year("2024-02-29") == "2025-02-28"   # clamp to 28
    assert server._plus_one_year("2025-03-10T12:00:00Z") == "2026-03-10"  # ts ok
    assert server._plus_one_year("") is None
    assert server._plus_one_year("garbage") is None


# ───────────────────────── dossier JSON parsing ─────────────────────────
def _seed_donation(account_id, contact_id, amount, date_iso, currency="USD", entity="AF USA"):
    webdb.insert("donations", {
        "donation_id": f"D-{account_id}-{date_iso}", "account_id": account_id,
        "contact_id": contact_id, "amount": amount, "currency": currency,
        "date": date_iso, "entity": entity, "tag_type": "Donation"})


def test_recompute_engagement_writes_score():
    server.saveRecord(USER, {"table": "Accounts",
                             "values": {"account_name": "EngCo", "type": "Corporate", "fr_poc": "AK"}})
    acc = next(a for a in webdb.rows("accounts") if a["account_name"] == "EngCo")
    _seed_donation(acc["account_id"], "", 250000, "2026-04-01")
    out = server.recomputeEngagement(USER)
    assert out["accounts"] >= 1
    row = webdb.one("accounts", "account_id", acc["account_id"])
    assert row.get("engagement") is not None and int(row["engagement"]) > 0
    assert row.get("engagement_tier") in ("Champion", "Engaged", "Peripheral", "Cold")


def test_recompute_target_gifts_from_history():
    server.saveRecord(USER, {"table": "Accounts",
                             "values": {"account_name": "Jane Donor", "type": "Individual", "fr_poc": "AK"}})
    acc = next(a for a in webdb.rows("accounts") if a["account_name"] == "Jane Donor")
    _seed_donation(acc["account_id"], "C-JANE", 5000, "2025-09-10", currency="USD", entity="AF USA")
    server.recomputeTargetGifts(USER)
    tg = next((t for t in webdb.rows("target_gifts") if t["account_id"] == acc["account_id"]), None)
    assert tg is not None
    assert float(tg["amount"]) == 5000.0          # same as last year
    assert tg["owner"] == "VDP"                   # AF USA → its default owner (initials token)
    assert str(tg["expected_date"]).endswith("-09-10")  # anniversary month/day preserved
    assert tg["status"] == "open"
