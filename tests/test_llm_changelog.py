"""Items 4 & 6: LLM/agent write paths must leave a changelog trace, and stored note text
must not be labelled AUTHORITATIVE in the dossier prompt."""
import server
import webdb


def _clog(row_id, action=None):
    return [r for r in webdb.rows("changelog")
            if r.get("row_id") == row_id and (action is None or r.get("action") == action)]


def test_writeGrantFields_logs_old_and_new_per_field(crm_full):
    # item 6: was a flat webdb.log (field='', no old). Now per-field with the previous value.
    server.writeGrantFields(crm_full.user, "GR-1", {"mou_link": "https://drive/mou-v1"})
    rows = [r for r in _clog("GR-1", "inline-edit") if r.get("field") == "mou_link"]
    assert rows, "no per-field changelog row for mou_link"
    assert rows[-1]["new"] == "https://drive/mou-v1"
    # overwrite → the OLD value is now recorded (impossible to reverse before this fix)
    server.writeGrantFields(crm_full.user, "GR-1", {"mou_link": "https://drive/mou-v2"})
    last = [r for r in _clog("GR-1", "inline-edit") if r.get("field") == "mou_link"][-1]
    assert last["old"] == "https://drive/mou-v1" and last["new"] == "https://drive/mou-v2"


def test_dossier_context_does_not_label_notes_authoritative(crm_full):
    # item 4b: a pinned note reaches the dossier prompt as team CONTEXT, not "the truth".
    with webdb._conn() as c:
        c.execute('INSERT INTO donor_notes(account_id, ts, "user", note, pinned) VALUES(?,?,?,?,?)',
                  ("ACC-EXAMPLE", webdb.now_iso(), "u", "Call before Diwali; prefers email.", "1"))
    _acc, ctx = server._dossier_context("ACC-EXAMPLE")
    assert "AUTHORITATIVE" not in ctx and "treat as the truth" not in ctx
    assert "Call before Diwali" in ctx          # the note still informs the dossier
    assert "not verified fact" in ctx           # framed as team input, not fact
