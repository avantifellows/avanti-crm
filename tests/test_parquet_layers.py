"""Exercises the parquet-derived layers via the `crm_full` fixture — the paths
that had no test coverage because the harness couldn't seed them:

  - the accounts/contacts/grants OVERLAY (the entity-serializer enrich net)
  - getTodos's `followup` lane + getMyTasks's `tagging` lane (from open_questions)

These are the pins that make the deferred refactors (entity `_enrich_*`,
getTodos/getMyTasks unify) safe to do later.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---- OVERLAY: derived columns merge onto canonical rows ----------------------
def test_account_overlay_merges(crm_full):
    import server
    a = {r["account_id"]: r for r in server._rows("accounts")}[crm_full.account_id]
    assert a.get("summary") != "Long-time supporter."    # retired from the overlay (Dec 2026)
    assert a["comm_status"] == "Active"
    assert a["domain"] == "example.org"
    assert a["account_name"] == "Example Foundation"   # base SQLite field intact


def test_contact_and_grant_overlay_merge(crm_full):
    import server
    c = {r["contact_id"]: r for r in server._rows("contacts")}[crm_full.contact_id]
    assert c["summary"] == "Warm intro." and c["comm_status"] == "Active"
    g = {r["grant_id"]: r for r in server._rows("grants")}[crm_full.grant_id]
    assert g["summary"] == "On track."


def test_overlay_absent_without_parquet(tmp_path, monkeypatch):
    """Sanity: with no parquet, _overlay_map is empty (the real prod-overlay-missing
    case) — so the merge is genuinely coming from the seeded parquet above."""
    import datastore, server
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    assert server._overlay_map("accounts") == {}


# ---- open_questions lanes ----------------------------------------------------
def test_get_todos_followup_lane(crm_full):
    import server
    items = server.getTodos(crm_full.user)["items"]
    fol = [t for t in items if t.get("store") == "followup"]
    assert any(t.get("text") == "Send Example the deck" for t in fol)
    one = next(t for t in fol if t["text"] == "Send Example the deck")
    assert one["account_id"] == "ACC-EXAMPLE" and one["owner"] == "AS"


def test_get_my_tasks_tagging_lane(crm_full):
    import server
    rows = server.getMyTasks(crm_full.user)
    tagging = [r for r in rows if r.get("store") == "tagging"]
    assert any(r.get("kind") == "ambiguous_donor" for r in tagging)
    # followup also routes to getMyTasks for the owner
    assert any(r.get("store") == "followup" for r in rows)


# ---- serializer nets: overlay + giving flow through the list RPCs ------------
# These lock the already-shared enrich path (overlay via _rows, giving via
# _giving_maps) end-to-end through listDonors / listContacts — the §2A serializer
# behaviour the plan wanted pinned. No refactor: the shared helpers already exist;
# this is the safety net so a future change can't silently drop a derived field.
def test_list_donors_enrich(crm_full):
    import server
    d = {x["id"]: x for x in server.listDonors(crm_full.user)}[crm_full.account_id]
    assert d["type"] == "Foundation"
    assert d["status"] == "Active"                    # comm_status from overlay parquet
    assert d["giving_usd"] == 50000.0                 # CY2026 donation via _giving_maps
    assert d["total_giving_usd"] == 50000.0           # lifetime


def test_list_contacts_enrich(crm_full):
    import server
    c = {x["id"]: x for x in server.listContacts(crm_full.user)}[crm_full.contact_id]
    assert c["status"] == "Active"                    # comm_status from overlay
    assert c["giving_usd"] == 0                       # an employee doesn't carry their Foundation's giving
    assert c["donor"] is False                        # no contact-level / individual gift


def test_get_donor_full_carries_overlay(crm_full):
    import server
    p = server.getDonorFull(crm_full.user, crm_full.account_id)
    assert p["account"]["comm_status"] == "Active"   # overlay on the raw account row
