"""Admin-managed dropdown lists + the data-driven funnel (item 10 of the internal master plan, not in this repo)."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
import list_admin  # noqa: E402
import server  # noqa: E402

USER = "asha@example.org"


@pytest.fixture
def db(monkeypatch):
    """Fresh DB, schema, seeded lists, funnel cache reset — isolated per test."""
    d = tempfile.mkdtemp(prefix="crm_lists_")
    path = os.path.join(d, "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    webdb.ensure_schema()
    list_admin._invalidate()
    list_admin.seed(server.ENUMS)
    yield
    list_admin._invalidate()


def test_seed_is_idempotent_and_add_only(db):
    before = len(webdb.rows("list_options"))
    # an admin relabels an option, then a restart re-seeds
    list_admin.save_option(USER, "grant_type", "CSR", label="Corporate CSR")
    list_admin.seed(server.ENUMS)
    after = webdb.rows("list_options")
    assert len(after) == before                       # no duplicate rows
    csr = next(r for r in after if r["list_name"] == "grant_type" and r["value"] == "CSR")
    assert csr["label"] == "Corporate CSR"            # seed did NOT clobber the admin edit


def test_grant_status_seeded_with_mapping_matches_code(db):
    f = server._funnel()
    assert f["committed"] == {"approved", "signed"}
    assert f["pipeline"] == {"sent", "renewal due", "final stages of approval"}
    assert f["cultivation"] == {"qualified lead", "outreach made", "in conversation", "concept note"}
    assert f["out_labels"].get("deprioritized") == "Deprioritized"
    assert f["prob"]["concept note"] == 0.40 and f["prob"]["sent"] == 0.60


def test_system_list_rejects_new_value_but_allows_relabel(db):
    with pytest.raises(ValueError):
        list_admin.save_option(USER, "entity", "AF UK")          # can't add to a system list
    list_admin.save_option(USER, "entity", "AF USA", label="Avanti USA")   # relabel is fine
    assert {o["value"]: o["label"] for o in list_admin.options("entity")}["AF USA"] == "Avanti USA"


def test_grant_status_add_forces_a_mapping(db):
    with pytest.raises(ValueError):
        list_admin.save_option(USER, "grant_status", "In due diligence")   # no bucket/prob
    with pytest.raises(ValueError):
        list_admin.save_option(USER, "grant_status", "In due diligence", funnel_bucket="pipeline")
    # provide the mapping → succeeds and the funnel picks it up
    list_admin.save_option(USER, "grant_status", "In due diligence",
                           funnel_bucket="pipeline", probability=50)
    f = server._funnel()
    assert "in due diligence" in f["pipeline"]
    assert f["prob"]["in due diligence"] == 0.50


def test_new_status_classifies_without_code_change(db):
    list_admin.save_option(USER, "grant_status", "Verbal yes",
                           funnel_bucket="pipeline", probability=75)
    acct = {"type": "Foundation"}
    assert server._account_stage(acct, [{"status": "Verbal yes"}], today="2026-06-21") == "Pipeline"
    assert server._ask_probability("Verbal yes") == 0.75
    # a new 'out'-with-label status shows its own chip
    list_admin.save_option(USER, "grant_status", "Parked",
                           funnel_bucket="out", probability=0, out_label="Parked")
    assert server._account_stage(acct, [{"status": "Parked"}], today="2026-06-21") == "Parked"


def test_deactivated_value_still_validates_but_hidden_from_dropdown(db):
    list_admin.set_active(USER, "grant_type", "Award", active=False)
    assert "Award" not in list_admin.values("grant_type")        # hidden from the dropdown
    assert "Award" in server._allowed_values("grant_type")        # but still a valid stored value


def test_report_type_seeded_from_extra_source(db):
    """report_type isn't a code ENUM — it seeds from list_admin._SEED_EXTRA (#2)."""
    vals = list_admin.values("report_type")
    assert "Program Update Reports" in vals
    assert "Utilization Certificate (Audited)" in vals
    assert len(vals) == 5
    # free-vocab: an admin can add a new report type
    list_admin.save_option(USER, "report_type", "Board-approved budget")
    assert "Board-approved budget" in list_admin.values("report_type")


def test_client_lists_payload_shape(db):
    lists = list_admin.client_lists()
    assert "grant_status" in lists and "entity" in lists
    assert all(isinstance(o, dict) and "value" in o and "label" in o
               for o in lists["grant_status"])
