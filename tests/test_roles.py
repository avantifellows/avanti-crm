"""Role gate: editors (FR team) write; everyone else (allowed-domain login) reads.

The /api/rpc handler enforces `_rpc_allowed(method, user)` — default-deny, so a
new/unknown RPC is editor-only until whitelisted in `_READ_OK`. These pin that
decision + that the whitelist has no typos.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server

VIEWER = "someone@avantifellows.org"   # allowed domain, NOT in the team table


def test_read_whitelist_are_real_rpcs():
    # every name in _READ_OK must be a registered RPC (catches typos / renames)
    missing = server._READ_OK - set(server.RPC)
    assert not missing, f"_READ_OK names not in RPC: {missing}"


def test_editor_vs_viewer(crm_full):
    assert server._is_editor(crm_full.user) is True      # the owner is in the seeded team
    assert server._is_editor(VIEWER) is False             # allowed domain, not on the team


def test_gate_reads_open_writes_editor_only(crm_full):
    ed = crm_full.user
    # viewer: reads allowed, writes denied
    assert server._rpc_allowed("listDonors", VIEWER)
    assert server._rpc_allowed("getDashboard", VIEWER)
    assert not server._rpc_allowed("saveRecord", VIEWER)
    assert not server._rpc_allowed("setInlineField", VIEWER)
    assert not server._rpc_allowed("importChaseCSV", VIEWER)
    # editor: everything
    assert server._rpc_allowed("saveRecord", ed)
    assert server._rpc_allowed("listDonors", ed)


def test_default_deny_unknown_method(crm_full):
    # a method not in _READ_OK is editor-only — a new write RPC can't leak to viewers
    assert not server._rpc_allowed("someNewRpc", VIEWER)
    assert server._rpc_allowed("someNewRpc", crm_full.user)
