"""kb_archive.py: the donor KB's summaries become account notes, its gate's tasks close, and the
tables go to the bucket with a manifest. Dry run writes nothing; a second run merges nothing new."""
import json

import gcs_sync
import kb_archive
import webdb


def _seed():
    webdb.insert("donor_kb", {"account_id": "ACC-EXAMPLE", "facts": "Funds two centres. Reports due each June.",
                              "facts_updated_at": "2026-11-24 03:33", "facts_by": "test"})
    webdb.insert("donor_kb", {"account_id": "ACC-GONE", "facts": "An account that no longer exists."})
    webdb.insert("tasks", {"task_id": "T-KB1", "title": "KB cleanup: Example Grant — add Budget link",
                           "account": "Example Foundation", "status": "Open"})
    webdb.insert("tasks", {"task_id": "T-KB2", "title": "KB cleanup: Done Grant — add MoU",
                           "account": "Example Foundation", "status": "Done"})


def _kb_notes():
    return [n for n in webdb.rows("donor_notes", "account_id=?", ("ACC-EXAMPLE",))
            if (n.get("note") or "").startswith(kb_archive.MARKER)]


def test_dry_run_writes_nothing(crm_full, monkeypatch):
    _seed()
    pushed = []
    monkeypatch.setattr(gcs_sync, "push_text", lambda *a, **k: pushed.append(a) or True)
    assert kb_archive.main(["--user", crm_full.user]) == 0
    assert pushed == [] and _kb_notes() == []
    assert webdb.one("tasks", "task_id", "T-KB1")["status"] == "Open"


def test_apply_merges_once_closes_tasks_and_archives(crm_full, monkeypatch):
    _seed()
    pushed = {}
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "example-bucket")
    monkeypatch.setattr(gcs_sync, "push_text", lambda path, text, **k: pushed.__setitem__(path, text) or True)
    assert kb_archive.main(["--user", crm_full.user, "--apply"]) == 0

    notes = _kb_notes()
    assert len(notes) == 1 and "Reports due each June" in notes[0]["note"] and "2026-11-24" in notes[0]["note"]
    t1 = webdb.one("tasks", "task_id", "T-KB1")
    assert t1["status"] == "Cancelled" and t1["close_note"].startswith("Not needed")
    assert webdb.one("tasks", "task_id", "T-KB2")["status"] == "Done"          # already closed: untouched

    man = json.loads(pushed[kb_archive.PREFIX + "manifest.json"])
    assert man["files"]["donor_kb.json"]["rows"] == 2
    assert len(json.loads(pushed[kb_archive.PREFIX + "donor_kb.json"])) == 2
    assert webdb.rows("donor_kb")                                               # archived, not deleted

    assert kb_archive.main(["--user", crm_full.user, "--apply"]) == 0           # second run: no new note
    assert len(_kb_notes()) == 1


def test_failed_upload_changes_nothing(crm_full, monkeypatch):
    _seed()
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "example-bucket")
    monkeypatch.setattr(gcs_sync, "push_text", lambda *a, **k: False)
    assert kb_archive.main(["--user", crm_full.user, "--apply"]) == 1
    assert _kb_notes() == [] and webdb.one("tasks", "task_id", "T-KB1")["status"] == "Open"
