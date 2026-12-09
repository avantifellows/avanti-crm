"""Unified notes + dossier enrichment inputs.

Pins: one pinned 'steer' note per account (pinNote unpins siblings); setSummary backs
the top 'Team note' with a pinned donor_note; the dossier context feeds the pinned
note (authoritative) + the recent thread; the fingerprint moves when notes change; and
the summary_override → pinned-note migration is idempotent.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
import webdb

ACC = "ACC-EXAMPLE"
NM = "Example Foundation"


def _note(ts, text):
    webdb.insert("donor_notes", {"account_id": ACC, "ts": ts, "user": "x", "note": text})


def test_pin_unpin_single_steer(crm_full):
    _note("2026-01-01T00:00:00", "first")
    _note("2026-02-01T00:00:00", "second")
    server.pinNote(crm_full.user, ACC, "2026-01-01T00:00:00", True)
    assert server._pinned_note(ACC) == "first"
    # pinning another unpins the first — at most one steer
    server.pinNote(crm_full.user, ACC, "2026-02-01T00:00:00", True)
    assert server._pinned_note(ACC) == "second"
    pinned = [n for n in server._notes("donor_notes", "account_id", ACC) if n["pinned"] == "1"]
    assert len(pinned) == 1
    # unpin
    server.pinNote(crm_full.user, ACC, "2026-02-01T00:00:00", False)
    assert server._pinned_note(ACC) == ""


def test_set_summary_upserts_pinned_note(crm_full):
    server.setSummary(crm_full.user, ACC, "standing guidance")
    assert server._pinned_note(ACC) == "standing guidance"
    server.setSummary(crm_full.user, ACC, "revised guidance")     # edits the same pinned note
    assert server._pinned_note(ACC) == "revised guidance"
    assert len([n for n in server._notes("donor_notes", "account_id", ACC) if n["pinned"] == "1"]) == 1
    server.setSummary(crm_full.user, ACC, "")                     # clear removes it
    assert server._pinned_note(ACC) == ""


def test_dossier_context_feeds_pinned_and_thread(crm_full):
    server.setSummary(crm_full.user, ACC, "be patient — board intro pending")
    _note("2026-03-01T00:00:00", "met them at the gala")
    _acc, ctx = server._dossier_context(ACC)
    # The pinned note now reaches the prompt as team CONTEXT, not "AUTHORITATIVE — the truth"
    # (item 4b): the steer still appears, just not labelled as fact.
    assert "AUTHORITATIVE" not in ctx and "board intro pending" in ctx and "not verified fact" in ctx
    assert "Recent team notes" in ctx and "met them at the gala" in ctx


def test_override_to_pinned_migration_idempotent(crm_full):
    webdb.update_fields("accounts", "account_id", ACC, {"summary_override": "legacy steer"})
    webdb._migrate_override_to_pinned_note()
    assert server._pinned_note(ACC) == "legacy steer"
    webdb._migrate_override_to_pinned_note()                      # second run: no duplicate
    assert len([n for n in server._notes("donor_notes", "account_id", ACC) if n["pinned"] == "1"]) == 1
