"""Removing a target gift ("ask"), and the removal surviving the nightly recompute.

An ask created by mistake could not be removed at all: `skipped` only greys the card, `manual='1'`
made a hand-created row survive the recompute, and no delete RPC existed. The properties that matter
are that the row really goes (so all six readers of `target_gifts` stop showing it without each
having to remember), that the nightly job does not put it back, and that the suppression EXPIRES —
a donation after the deletion is new information and deserves a fresh ask.
"""
from __future__ import annotations

import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402
import target_gifts as TG  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return p


def _ask(tid="ACC-1:AF India", manual="0", basis_date="2026-01-10", status="open"):
    aid, ent = TG._split(tid)
    webdb.insert("target_gifts", {
        "target_id": tid, "account_id": aid, "contact_id": "", "amount": 500000.0,
        "currency": "INR" if "India" in ent else "USD", "entity": ent,
        "expected_date": "2027-01-10", "basis_date": basis_date, "basis_amount": 500000.0,
        "status": status, "owner": "SA", "manual": manual,
        "updated_by": "seed", "updated_at": webdb.now_iso()})


def test_the_row_is_really_gone(db):
    """Not a status: six places read target_gifts, and a hidden-by-status row would keep showing up
    in whichever of them forgot to filter."""
    _ask()
    res = TG.deleteTargetGift("owner", "ACC-1:AF India")
    assert res["action"] == "deleted"
    assert webdb.one("target_gifts", "target_id", "ACC-1:AF India") is None


def test_a_hand_created_ask_can_be_removed(db):
    """The reported case: an ask created by mistake. manual='1' made it survive every recompute, and
    Skip only greyed the card."""
    _ask(manual="1")
    res = TG.deleteTargetGift("owner", "ACC-1:AF India")
    assert res["action"] == "deleted" and res["manual"] is True
    assert webdb.one("target_gifts", "target_id", "ACC-1:AF India") is None


def test_deleting_what_is_already_gone_is_not_an_error(db):
    """A double-click must not 500. It reports what happened rather than a bare ok."""
    res = TG.deleteTargetGift("owner", "ACC-1:AF India")
    assert res == {"ok": True, "action": "already-gone", "target_id": "ACC-1:AF India"}


def test_an_empty_target_id_is_loud(db):
    with pytest.raises(ValueError):
        TG.deleteTargetGift("owner", "")


def test_the_removal_is_recorded_against_the_account_and_entity(db):
    _ask("ACC-1:AF USA")
    TG.deleteTargetGift("owner", "ACC-1:AF USA")
    assert set(TG.deleted_since()) == {("ACC-1", "AF USA")}


def test_the_recompute_does_not_recreate_the_deleted_ask(db):
    """Deleting alone was futile: the nightly job rebuilds an ask for any donor who has given and has
    no live grant, so a deleted ask came back the same night."""
    _ask(basis_date="2026-01-10")
    TG.deleteTargetGift("owner", "ACC-1:AF India")
    deleted = TG.deleted_since()
    # the gift the ask was based on predates the deletion → still suppressed
    assert TG.suppressed(deleted, "ACC-1", "AF India", "2026-01-10") is True


def test_a_later_donation_revives_the_ask(db):
    """The suppression is per-gift, not forever. A donation after the deletion is new information —
    and it means a mistaken deletion self-heals instead of needing a hidden un-delete."""
    _ask(basis_date="2026-01-10")
    TG.deleteTargetGift("owner", "ACC-1:AF India")
    deleted = TG.deleted_since()
    assert TG.suppressed(deleted, "ACC-1", "AF India", "2030-06-01") is False


def test_one_entity_is_suppressed_without_touching_the_other(db):
    """A two-entity donor carries an AF India and an AF USA ask; removing one must leave the other."""
    _ask("ACC-1:AF India")
    _ask("ACC-1:AF USA")
    TG.deleteTargetGift("owner", "ACC-1:AF India")
    deleted = TG.deleted_since()
    assert TG.suppressed(deleted, "ACC-1", "AF India", "2026-01-10") is True
    assert TG.suppressed(deleted, "ACC-1", "AF USA", "2026-01-10") is False
    assert webdb.one("target_gifts", "target_id", "ACC-1:AF USA") is not None


def test_an_untouched_account_is_never_suppressed(db):
    assert TG.suppressed(TG.deleted_since(), "ACC-9", "AF India", "2026-01-10") is False


def test_the_status_rpc_still_rejects_an_unknown_status(db):
    _ask()
    with pytest.raises(ValueError):
        TG.setTargetGiftStatus("owner", "ACC-1:AF India", "dismissed")
    TG.setTargetGiftStatus("owner", "ACC-1:AF India", "asked")
    assert webdb.one("target_gifts", "target_id", "ACC-1:AF India")["status"] == "asked"


def test_the_delete_rpc_is_registered_and_editor_only(db):
    """Registered by __name__ from the module, and NOT in the read-only allowlist — a delete must
    require edit rights (the gate default-denies unknown methods, so this is belt and braces)."""
    import server
    assert server.RPC.get("deleteTargetGift") is TG.deleteTargetGift
    assert server.RPC.get("setTargetGiftStatus") is TG.setTargetGiftStatus
    assert "deleteTargetGift" not in server._READ_OK
