"""Tier B: LLM classifier that flags genuine field updates + picks centre/donor
(constrained vocab), cached in comms_classify. Runs offline via AVANTI_FAKE_LLM
(deterministic caption heuristic stub) so no network.
"""
import os
import tempfile

os.environ["AVANTI_FAKE_LLM"] = "1"
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402

CENTRES = ["JNV Bundi", "EMRS Bhopal"]
DONORS = ["Acmefin", "Samplesys"]

FIELD = {"post_id": "P1", "channel": "#field-photos",
         "text": "Today we ran a science bootcamp at the centre, 100 students showcased projects."}
CHIT = {"post_id": "P2", "channel": "#field-photos", "text": "please share this sheet with me!"}
MANUAL = {"post_id": "P3", "channel": "#field-photos", "text": "class photos"}


def test_classify_flags_field_vs_chitchat():
    fu = server._classify_comms_post(FIELD, CENTRES, DONORS)
    ch = server._classify_comms_post(CHIT, CENTRES, DONORS)
    assert fu["is_field_update"] == "1"
    assert ch["is_field_update"] == ""       # short "please share" → chit-chat


def test_classify_constrains_vocab():
    # stub returns null centre/donor → validated to "" (never invents)
    c = server._classify_comms_post(FIELD, CENTRES, DONORS)
    assert c["cost_centre"] in ("", *CENTRES)
    assert c["donor"] in ("", *DONORS)


def test_batch_is_idempotent_and_skips_manual(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    webdb.ensure_schema()
    # seed one account so donor vocab builds
    webdb.insert("accounts", {"account_id": "ACC-C", "account_name": "Acmefin", "type": "Corporate",
                              "created_by": "t", "created_at": webdb.now_iso()})
    monkeypatch.setattr(server, "_comms_posts", lambda: [FIELD, CHIT, MANUAL])
    monkeypatch.setattr(server, "_centre_targets", lambda: [{"cc": c} for c in CENTRES])
    # P3 is manually tagged → must be skipped by the batch
    monkeypatch.setattr(server, "_comms_tag_map", lambda: {"P3": {"centres": ["JNV Bundi"]}})

    r1 = server.classifyCommsPosts("u@avantifellows.org")
    assert r1["classified"] == 2 and r1["manual_skipped"] == 1
    rows = {x["post_id"]: x for x in webdb.rows("comms_classify")}
    assert set(rows) == {"P1", "P2"}                       # P3 skipped
    assert rows["P1"]["is_field_update"] == "1" and rows["P2"]["is_field_update"] == ""

    r2 = server.classifyCommsPosts("u@avantifellows.org")  # re-run: nothing new
    assert r2["classified"] == 0
