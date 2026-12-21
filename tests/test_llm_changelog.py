"""Item 6: LLM/agent write paths must leave a changelog trace. (Item 4, the dossier prompt's
note labelling, went with the donor KB in Dec 2026.)"""
import grant_fields
import webdb


def _clog(row_id, action=None):
    return [r for r in webdb.rows("changelog")
            if r.get("row_id") == row_id and (action is None or r.get("action") == action)]


def test_writeGrantFields_logs_old_and_new_per_field(crm_full):
    # item 6: was a flat webdb.log (field='', no old). Now per-field with the previous value.
    grant_fields.writeGrantFields(crm_full.user, "GR-1", {"mou_link": "https://drive/mou-v1"})
    rows = [r for r in _clog("GR-1", "inline-edit") if r.get("field") == "mou_link"]
    assert rows, "no per-field changelog row for mou_link"
    assert rows[-1]["new"] == "https://drive/mou-v1"
    # overwrite → the OLD value is now recorded (impossible to reverse before this fix)
    grant_fields.writeGrantFields(crm_full.user, "GR-1", {"mou_link": "https://drive/mou-v2"})
    last = [r for r in _clog("GR-1", "inline-edit") if r.get("field") == "mou_link"][-1]
    assert last["old"] == "https://drive/mou-v1" and last["new"] == "https://drive/mou-v2"

