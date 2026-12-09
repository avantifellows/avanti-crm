import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import webdata as w


def test_parse_clean_json():
    d = w.parse_account_summary('{"summary":"Warm donor.","actions":["Send MoU","Confirm payment entity"]}')
    assert d["summary"] == "Warm donor."
    assert d["actions"] == ["Send MoU", "Confirm payment entity"]


def test_parse_fenced_json():
    d = w.parse_account_summary('```json\n{"summary":"X","actions":[]}\n```')
    assert d["summary"] == "X" and d["actions"] == []


def test_parse_garbage_falls_back_to_summary():
    d = w.parse_account_summary("just some prose, no json")
    assert d["summary"] == "just some prose, no json" and d["actions"] == []


def test_parse_embedded_json():
    d = w.parse_account_summary('noise {"summary":"Y","actions":["do thing"]} trailing')
    assert d["summary"] == "Y" and d["actions"] == ["do thing"]
