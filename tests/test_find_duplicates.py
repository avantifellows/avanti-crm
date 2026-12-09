"""Unit tests for the shared duplicate-candidate grouper (server._find_duplicates),
which backs getDuplicateAccounts / getDuplicateContacts.
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import pytest

import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture(autouse=True)
def _no_ignore(monkeypatch):
    # Isolate from the on-disk merge-ignore list.
    monkeypatch.setattr(webdb, "merge_ignore_keys", lambda ns: set())
    monkeypatch.setattr(webdb, "dup_key", lambda ns, ids: "|".join(ids))


def _run(rows):
    return server._find_duplicates(
        rows, id_field="id", member_key="members", ignore_ns="x",
        lite=lambda r: {"id": r["id"], "name": r["name"]},
        signals=[("domain", lambda r: (r.get("domain") or "").lower().strip()),
                 ("name", lambda r: server._name_sig(r.get("name")))])


def test_groups_by_strong_then_name():
    rows = [
        {"id": "1", "name": "Acme Robotics", "domain": "acme.org"},
        {"id": "2", "name": "Acme Robotics Inc", "domain": "acme.org"},   # same domain
        {"id": "3", "name": "Quantum Dynamics", "domain": ""},
        {"id": "4", "name": "Quantum Dynamics", "domain": ""},            # same name sig
        {"id": "5", "name": "Lonely Org", "domain": "solo.org"},          # alone
    ]
    groups = _run(rows)["groups"]
    assert len(groups) == 2
    # Strong (domain) group sorts first.
    assert groups[0]["signal"] == "domain"
    assert set(groups[0]["ids"]) == {"1", "2"}
    assert groups[1]["signal"] == "name"
    assert set(groups[1]["ids"]) == {"3", "4"}


def test_singletons_make_no_group():
    rows = [{"id": "1", "name": "A One", "domain": "a.org"},
            {"id": "2", "name": "B Two", "domain": "b.org"}]
    assert _run(rows)["groups"] == []


def test_archived_excluded():
    rows = [
        {"id": "1", "name": "Acme Robotics", "domain": "acme.org"},
        {"id": "2", "name": "Acme Robotics", "domain": "acme.org", "archived": "1"},
    ]
    assert _run(rows)["groups"] == []   # the only sibling is archived → no pair


def test_dedup_same_idset_across_signals():
    # Two rows share BOTH domain and name-signature → one group only (strong wins).
    rows = [
        {"id": "1", "name": "Quantum Dynamics", "domain": "qd.org"},
        {"id": "2", "name": "Quantum Dynamics", "domain": "qd.org"},
    ]
    groups = _run(rows)["groups"]
    assert len(groups) == 1
    assert groups[0]["signal"] == "domain"


def test_ignore_list_suppresses_group(monkeypatch):
    monkeypatch.setattr(webdb, "merge_ignore_keys", lambda ns: {"1|2"})
    rows = [{"id": "1", "name": "Acme Robotics", "domain": "acme.org"},
            {"id": "2", "name": "Acme Robotics", "domain": "acme.org"}]
    assert _run(rows)["groups"] == []


def test_grants_grouped_by_account_and_amount(monkeypatch):
    # Same grantor + same total amount → flagged even when the grant names differ
    # (the real Sample Capital case: two ₹52.6M rows named differently).
    grants = [
        {"grant_id": "ACM-ALM", "account": "Sample Capital", "grant_name": "Sample Capital India Futures Fellowship",
         "fy27_amount": "52600000"},
        {"grant_id": "GR-DUP", "account": "Sample Capital", "grant_name": "Funding for CoEs across India",
         "fy27_amount": "52600000"},
        {"grant_id": "OTHER", "account": "Sample Capital", "grant_name": "Something else", "fy27_amount": "9000"},
    ]
    monkeypatch.setattr(server, "_rows", lambda t: grants if t == "grants" else [])
    groups = server.getDuplicateGrants("system")["groups"]
    ids = {tuple(sorted(g["ids"])) for g in groups}
    assert ("ACM-ALM", "GR-DUP") in ids                 # the dup pair is flagged
    assert all("OTHER" not in g["ids"] for g in groups)  # the different-amount grant isn't
