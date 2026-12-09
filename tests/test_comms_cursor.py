"""comms_pull._after_for — where each channel resumes reading.

This is the fix for permanent gaps in the Field stream. The old cursor was a single
global "newest post stored anywhere", so a channel that timed out (CHANNEL_TIMEOUT
skips the rest of it) or a run that died was resumed from a point AFTER the posts it
never read — sealing the gap forever. Observed on #chalo-school-chalein: 1 and 4 Sept
present, 2-3 Sept missing, with no error anyone would ever see.

The tests below are the two properties that matter: a busy channel must not drag a
quiet one's cursor forward, and every cursor must be rewound so a failed night is
retried rather than lost.
"""
import os
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")  # required at import

import comms_pull  # noqa: E402

WINDOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
LOOKBACK = timedelta(days=10)


def after(label, latest):
    return comms_pull._after_for(label, latest, WINDOW, LOOKBACK)


def test_never_seen_label_reads_the_whole_window():
    assert after("#brand-new", {}) == WINDOW
    assert after("#brand-new", {"#other": "2026-09-07T18:20:00+00:00"}) == WINDOW


def test_cursor_is_rewound_by_the_lookback():
    latest = {"#field-photos": "2026-09-07T18:20:00+00:00"}
    assert after("#field-photos", latest) == datetime(2026, 8, 28, 18, 20, tzinfo=timezone.utc)


def test_a_busy_channel_does_not_drag_a_quiet_one_forward():
    """The actual bug. #chalo stops at 1 Sept because it timed out; #field-photos
    keeps posting. The old global cursor resumed #chalo from 7 Sept and 2-6 Sept were
    lost for good. Per-label, #chalo resumes from its own last post, minus lookback."""
    latest = {
        "#chalo-school-chalein": "2026-09-01T12:00:00+00:00",
        "#field-photos": "2026-09-07T18:20:00+00:00",
    }
    chalo = after("#chalo-school-chalein", latest)
    assert chalo == datetime(2026, 8, 22, 12, 0, tzinfo=timezone.utc)
    assert chalo < datetime(2026, 9, 2, tzinfo=timezone.utc), "must re-read 2 Sept onwards"


def test_threads_carry_their_own_cursor():
    """_drain labels a thread '#chan›thread', and that is what gets stored, so a
    thread resumes independently of its parent channel."""
    latest = {
        "#field-photos": "2026-09-07T00:00:00+00:00",
        "#field-photos›Asha - Sample Nagar": "2026-08-20T00:00:00+00:00",
    }
    assert after("#field-photos›Asha - Sample Nagar", latest) == datetime(
        2026, 8, 10, tzinfo=timezone.utc)


def test_cursor_never_predates_the_retention_window():
    """Rewinding must not walk off the end of the rolling DAYS window — there is
    nothing stored back there to dedup against, so it would re-mirror everything."""
    latest = {"#old": "2026-01-03T00:00:00+00:00"}          # 2 days into the window
    assert after("#old", latest) == WINDOW


def test_unparseable_timestamp_re_reads_rather_than_skipping():
    """A bad stored ts must not be read as 'nothing to do' — that is the silent
    failure this whole function exists to remove."""
    assert after("#odd", {"#odd": "not-a-timestamp"}) == WINDOW
    assert after("#odd", {"#odd": ""}) == WINDOW
