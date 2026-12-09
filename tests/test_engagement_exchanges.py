"""Email exchanges feed the engagement Relationship score."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import server  # noqa: E402


def test_exchanges_score_curve():
    assert server._eng_exchanges(0, 0) == 0
    assert server._eng_exchanges(1, 0) < server._eng_exchanges(6, 0)
    # a two-way exchange (we replied) beats the same volume inbound-only
    assert server._eng_exchanges(4, 2) > server._eng_exchanges(4, 0)
    assert server._eng_exchanges(10, 5) == 100


def test_exchanges_lift_relationship():
    base = server._eng_score(None, 0, 0, 0, 0, None, False)
    withx = server._eng_score(None, 0, 0, 0, 0, None, False, exch_n=8, exch_out=3)
    assert withx[0] > base[0]      # total lifts
    assert withx[2] > base[2]      # relationship component lifts
    # email-only correspondent is no longer stone-cold Cold
    assert withx[0] >= 1
