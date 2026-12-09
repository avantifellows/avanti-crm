"""Incremental Gmail/Calendar watermark (email_common). Prefers an explicit
<prefix>_<label>.watermark (pull END time, advances even for inactive users);
falls back to the max email date across ALL dumps (not the old buggy last-3-by-
filename, which mis-resolved to an old batch → full re-pull, e.g. one staff mailbox's 2019).
"""
import json
from datetime import datetime, timezone

import email_common as ec


def _dump(dir, label, batch, page, dates):
    p = dir / f"gmail_{label}_{batch}_p{page}.json"
    p.write_text(json.dumps({"threads": [{"messages": [{"date": d} for d in dates]}]}))


def test_prefers_watermark_file(tmp_path):
    _dump(tmp_path, "u", "201901", 1, ["2019-01-15T00:00:00+00:00"])   # old data on disk
    ec.write_watermark("u", "gmail", datetime(2026, 6, 1, tzinfo=timezone.utc), str(tmp_path))
    got = ec.latest_pull_date_for("u", "gmail", str(tmp_path))
    assert got.year == 2026 and got.month == 6          # watermark wins over old dump dates


def test_fallback_scans_all_files_not_last_three(tmp_path):
    # A big old batch (many pages) + a small recent one. Old code's paths[-3:] +
    # lexical sort missed the recent file; scanning ALL must find 2026.
    for pg in range(1, 6):
        _dump(tmp_path, "u", "201901", pg, ["2019-01-0%dT00:00:00+00:00" % pg])
    _dump(tmp_path, "u", "202606", 1, ["2026-06-20T00:00:00+00:00"])
    got = ec.latest_pull_date_for("u", "gmail", str(tmp_path))   # no watermark yet
    assert got.year == 2026 and got.month == 6


def test_none_when_empty(tmp_path):
    assert ec.latest_pull_date_for("nobody", "gmail", str(tmp_path)) is None


def test_write_then_read_roundtrip(tmp_path):
    dt = datetime(2026, 7, 7, 3, 30, tzinfo=timezone.utc)
    ec.write_watermark("u", "gmail", dt, str(tmp_path))
    assert ec.latest_pull_date_for("u", "gmail", str(tmp_path)) == dt
