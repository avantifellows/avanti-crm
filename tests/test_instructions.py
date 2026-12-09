import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import webdata as w


def test_classify_heuristic():
    assert w.classify_instruction_heuristic("dismiss the Acme reminder, handled") == "dismiss"
    assert w.classify_instruction_heuristic("stop chasing Sample Corp") == "dismiss"
    assert w.classify_instruction_heuristic("remind me to call Example Foundation") == "reminder"
    assert w.classify_instruction_heuristic("follow up with Acme Trust next week") == "reminder"
    assert w.classify_instruction_heuristic("Example Foundation was warm at the conference") == "note"


def test_match_entity_contact_fallback():
    accounts = pd.DataFrame(columns=["account_id", "account_name", "legal_name", "type"])
    contacts = pd.DataFrame([{"contact_id": "C1", "full_name": "Jane Doe"}])
    et, eid, disp = w.match_instruction_entity("jane", accounts, contacts)
    assert et == "contact" and eid == "C1"
    et2, _, disp2 = w.match_instruction_entity("nobody here", accounts, contacts)
    assert et2 is None and disp2 == "nobody here"
    assert w.match_instruction_entity("", accounts, contacts) == (None, None, "")
