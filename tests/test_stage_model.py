"""Stage model (the internal stage-model plan, not in this repo) — the derived funnel position helper and
the prospects→accounts fold migration."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
import webdb

T = "2026-06-21"
F = {"type": "Foundation"}
I = {"type": "Individual"}


def test_is_cultivation():
    # In cultivation: an early-stage ask grant, and no live grant. (Stored posture retired —
    # the ask carries cultivation now.)
    assert server._is_cultivation({"account_name": "B"}, {"B": {"qualified lead"}}) is True
    assert server._is_cultivation({"account_name": "C"}, {"C": {"in conversation"}}) is True
    # A live (pipeline/committed) grant means it's a donor/in-pipeline, not cultivation.
    assert server._is_cultivation({"account_name": "D", "stage": "Prospect"}, {"D": {"sent"}}) is False
    assert server._is_cultivation({"account_name": "E"}, {"E": {"signed"}}) is False
    # A stored posture alone no longer counts; nothing → not in cultivation.
    assert server._is_cultivation({"account_name": "A", "stage": "Prospect"}, {}) is False
    assert server._is_cultivation({"account_name": "F"}, {}) is False


def test_account_stage_derivation():
    # Committed: current Approved/Signed grant, blank end_date counts as current,
    # or (Individual) gave in the current window.
    assert server._account_stage(F, [{"status": "Approved", "end_date": "2027-03-31"}], today=T) == "Committed"
    assert server._account_stage(F, [{"status": "Approved", "end_date": ""}], today=T) == "Committed"
    assert server._account_stage(I, [], cur_fy=5000, today=T) == "Committed"
    # Pipeline: live but uncommitted (a live proposal, or an individual actively solicited).
    assert server._account_stage(F, [{"status": "Sent"}], today=T) == "Pipeline"
    assert server._account_stage(I, [], today=T, ind_ask="asked") == "Pipeline"
    # Cultivation: an early-stage ask is being worked (outreach/conversation/concept), or an
    # individual we intend to ask (open target gift). Outranks Lapsed — being re-worked.
    assert server._account_stage(F, [{"status": "Qualified lead"}], today=T) == "Cultivation"
    assert server._account_stage(F, [{"status": "In conversation"}], today=T) == "Cultivation"
    assert server._account_stage(I, [], today=T, ind_ask="open") == "Cultivation"
    assert server._account_stage(I, [], prev_fy=3000, cur_fy=0, today=T, ind_ask="open") == "Cultivation"
    # Lapsed: org whose committed grant's term has ended; individual who gave last
    # window but not this one.
    assert server._account_stage(F, [{"status": "Signed", "end_date": "2024-03-31"}], today=T) == "Lapsed"
    assert server._account_stage(I, [], prev_fy=3000, cur_fy=0, today=T) == "Lapsed"
    # Stored posture retired — with nothing live/lapsed/cultivation it's a plain Contact.
    assert server._account_stage({"type": "Foundation", "stage": "Prospect"}, [], today=T) == "Contact"
    assert server._account_stage({"type": "Foundation", "stage": "Nurture"}, [], today=T) == "Contact"
    assert server._account_stage(F, [], today=T) == "Contact"
    # Archived grants are ignored.
    assert server._account_stage(F, [{"status": "Approved", "archived": "1", "end_date": ""}], today=T) == "Contact"


def test_account_stage_deprioritized():
    # "Deprioritized" (we decided not to pursue) is its own account state — visible, above
    # Contact — and distinct from Rejected (they declined us; no dedicated account state).
    assert server._account_stage(F, [{"status": "Deprioritized"}], today=T) == "Deprioritized"
    assert server._account_stage(F, [{"status": "Rejected"}], today=T) == "Contact"
    # A live ask outranks a deprioritised one (still being worked via another ask).
    assert server._account_stage(F, [{"status": "Deprioritized"}, {"status": "Sent"}], today=T) == "Pipeline"
    # A real past donor still reads Lapsed, not Deprioritized.
    assert server._account_stage(F, [{"status": "Signed", "end_date": "2024-03-31"},
                                     {"status": "Deprioritized"}], today=T) == "Lapsed"
    # Archived deprioritised grant is ignored.
    assert server._account_stage(F, [{"status": "Deprioritized", "archived": "1"}], today=T) == "Contact"
    # It's a valid grant_status enum value (saveRecord validates against ENUMS).
    assert "Deprioritized" in server.ENUMS["grant_status"]
