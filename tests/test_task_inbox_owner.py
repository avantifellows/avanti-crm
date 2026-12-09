"""2d — a task is owned by whoever's inbox it arrived in. Pins the email→mailbox
match (reconcile), the mailbox carry-forward, and the web effective-owner precedence
(manual transfer > account FR POC > inbox > baked owner — FR POC moved ahead of the inbox
on 9 Dec 2026) + slug→initials resolution."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="crm_inbox_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
webdb.ensure_schema()
import reconcile  # noqa: E402
import server  # noqa: E402
from reconcile import TASK_COLS, _process_tasks  # noqa: E402


def test_effective_owner_precedence():
    sm = {"owner": "AS"}
    t = {"owner_override": "", "mailbox": "owner", "owner": "OLD"}
    # A manual transfer beats everything.
    assert server._effective_owner(dict(t, owner_override="VG"), sm, "TM-dev") == "VG"
    # The account's FR POC beats the inbox the mail landed in (9 Dec 2026: the FR POC's
    # account, mail in the owner's inbox -> the task is the FR POC's).
    assert server._effective_owner(t, sm, "TM-dev") == "TM-dev"
    # No FR POC: the inbox decides.
    assert server._effective_owner(t, sm, "") == "AS"
    # No FR POC, unknown or blank inbox: the owner baked in at reconcile.
    assert server._effective_owner(dict(t, mailbox="x"), sm, "") == "OLD"
    assert server._effective_owner(dict(t, mailbox=""), sm, "") == "OLD"


def test_mailbox_initials_map_uses_token_slug(monkeypatch):
    import discovery_owner
    monkeypatch.setattr(discovery_owner, "_PRIMARY_DOMAIN", "example.org")   # the primary domain keeps the bare local part
    webdb.insert("team", {"initials": "SP", "name": "Meera",
                          "email": "meera@example.org", "active": "1"})
    assert server._mailbox_initials_map().get("meera") == "SP"


def test_email_mailbox_match():
    ee = [("meera", set("send updated acme indicator sheet to ravi".split())),
          ("owner", set("entirely unrelated other words here".split()))]
    assert reconcile._email_mailbox_for("Send the updated Acme indicator sheet to Ravi", ee) == "meera"
    assert reconcile._email_mailbox_for("xyz totally different foobar task quux", ee) == ""


def test_mailbox_carried_forward():
    row = {c: "" for c in TASK_COLS}
    row.update(task_id="ACC-X:s", account_id="ACC-X", text="Send report", status="open",
               mailbox="meera", created_at="2026-06-01T00:00:00+00:00",
               updated_at="2026-06-20T00:00:00+00:00")
    out = _process_tasks("ACC-X", "X", "SP", [{"text": "Send report", "status": "open"}],
                         pd.DataFrame([row], columns=TASK_COLS), "2026-06-25T00:00:00+00:00")
    assert out[0]["mailbox"] == "meera", "a carried-forward task keeps its inbox"


def test_my_tasks_follow_current_fr_poc(monkeypatch):
    """An AI task on Dev's account whose mail landed in the owner's inbox is on Dev's
    personal list, not the owner's; with no FR POC it falls to the inbox, matched by initials."""
    tables = {
        "tasks": [],
        "accounts": [{"account_id": "ACC-EXF", "account_name": "Example Foundation", "fr_poc": "TM-dev"},
                     {"account_id": "ACC-NONE", "account_name": "No POC", "fr_poc": ""}],
        "account_tasks": [
            {"task_id": "ACC-EXF:t", "account_id": "ACC-EXF", "text": "Follow up", "mailbox": "owner",
             "owner": "", "owner_override": "", "status": "open"},
            {"task_id": "ACC-NONE:t", "account_id": "ACC-NONE", "text": "Reply", "mailbox": "owner",
             "owner": "", "owner_override": "", "status": "open"}],
    }
    members = {"dev@x.org": {"team_id": "TM-dev", "initials": "MD"},
               "owner@x.org": {"team_id": "TM-owner", "initials": "AS"}}
    monkeypatch.setattr(server, "_rows", lambda name: tables.get(name, []))
    monkeypatch.setattr(server, "_mailbox_initials_map", lambda: {"owner": "AS"})
    monkeypatch.setattr(server, "member_for_email", lambda u: members.get(u, {}))
    import open_questions
    monkeypatch.setattr(open_questions, "open_items", lambda: pd.DataFrame())

    def ids(user):
        return {t["task_id"] for t in server.getMyTasks(user) if t.get("store") == "account_tasks"}

    assert ids("dev@x.org") == {"ACC-EXF:t"}
    assert ids("owner@x.org") == {"ACC-NONE:t"}
