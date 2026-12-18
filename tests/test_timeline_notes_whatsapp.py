"""The task step's timeline now carries notes and WhatsApp, not only email and Discord.

Regression for a call write-up whose next steps (arrange a visit, follow up on a topic)
showed as open in the AI summary while no task was ever made: notes never reached
account_events, which is all reconcile reads. All data here is fake.
"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

import account_events
import org_config
import reconcile
import webdb
import whatsapp_events

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime.now(timezone.utc)
RECENT = (NOW - timedelta(days=2)).isoformat()
OLD = (NOW - timedelta(days=400)).isoformat()

ACCOUNTS = pd.DataFrame([
    {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation"},
    {"account_id": "ACC-ASHA", "account_name": "Asha Example"},
])


def _load_export():
    spec = importlib.util.spec_from_file_location("whatsapp_export", ROOT / "scripts" / "whatsapp_export.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    with sqlite3.connect(webdb.DB_PATH) as c:
        for t in ("contacts", "donor_notes", "contact_notes", "tasks"):
            c.execute(f"DELETE FROM {t}")
    webdb.rows_cache_clear()
    for row in [
        {"contact_id": "C-ASHA", "full_name": "Asha Example", "account": "Asha Example", "goes_by": "Ash"},
        {"contact_id": "C-RAVI", "full_name": "Ravi Test", "account": "Example Foundation"},
        {"contact_id": "C-LOOSE", "full_name": "Loose Test", "account": ""},
        {"contact_id": "C-GONE", "full_name": "Gone Test", "account": "Example Foundation", "archived": "1"},
    ]:
        webdb.insert("contacts", row)
    webdb.insert("donor_notes", {"account_id": "ACC-ASHA", "ts": RECENT, "user": "staff@example.org",
                                 "note": "Call: the team will arrange a centre visit over the holidays."})
    webdb.insert("donor_notes", {"account_id": "ACC-ASHA", "ts": RECENT, "user": "email-scan",
                                 "note": "Last email 2026-08-10 (staff inbox)"})
    webdb.insert("donor_notes", {"account_id": "ACC-ASHA", "ts": OLD, "user": "staff@example.org",
                                 "note": "An old note, past the window."})
    webdb.insert("donor_notes", {"account_id": "ACC-DEAD", "ts": RECENT, "user": "staff@example.org",
                                 "note": "On an account that no longer exists."})
    webdb.insert("contact_notes", {"contact_id": "C-RAVI", "ts": RECENT, "user": "staff@example.org",
                                   "note": "WhatsApp: Ravi asked for the annual report."})
    webdb.insert("contact_notes", {"contact_id": "C-LOOSE", "ts": RECENT, "user": "staff@example.org",
                                   "note": "On no account, so on no timeline."})
    webdb.rows_cache_clear()
    monkeypatch.setenv("AVANTI_WHATSAPP_DIR", str(tmp_path / "wa"))
    yield
    webdb.rows_cache_clear()


# --- notes -------------------------------------------------------------------------------

def test_contact_accounts_resolves_by_account_name(seeded):
    got = account_events.contact_accounts(ACCOUNTS)
    assert got == {"C-ASHA": ("ACC-ASHA", "Asha Example"), "C-RAVI": ("ACC-EXAMPLE", "Ravi Test")}


def test_notes_become_web_events(seeded):
    ev = account_events._note_events(ACCOUNTS)
    assert set(ev["source"]) == {"web"}
    by_acct = ev.groupby("account_id")["content"].apply(list).to_dict()
    # A person's note on the account goes in; the job's stub, the old note and the dead
    # account's note do not.
    assert by_acct["ACC-ASHA"] == ["Call: the team will arrange a centre visit over the holidays."]
    # A contact note goes on the contact's account, naming the contact.
    assert by_acct["ACC-EXAMPLE"] == ["[note on Ravi Test] WhatsApp: Ravi asked for the annual report."]
    assert ev["event_id"].is_unique


def test_long_note_is_capped(seeded):
    webdb.insert("donor_notes", {"account_id": "ACC-EXAMPLE", "ts": RECENT, "user": "staff@example.org",
                                 "note": "x" * 10_000})
    webdb.rows_cache_clear()
    ev = account_events._note_events(ACCOUNTS)
    assert ev["content"].str.len().max() == account_events.NOTE_MAX_CHARS


def test_run_build_rebuilds_every_slice(seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(account_events, "PATH", str(tmp_path / "account_events.parquet"))
    monkeypatch.setattr(account_events, "CHANNEL_DIR", tmp_path / "no_discord")
    monkeypatch.setattr(account_events.datastore, "path",
                        lambda n: str(tmp_path / f"{n}.parquet"))
    ACCOUNTS.to_parquet(tmp_path / "accounts.parquet", index=False)
    # A stale web row from a note since deleted must not survive the rebuild.
    pd.DataFrame([{"event_id": "web:ACC-ASHA:account:gone", "account_id": "ACC-ASHA", "ts": RECENT,
                   "source": "web", "channel": "", "author": "", "content": "deleted note",
                   "ref_id": "", "mailbox": ""}]).to_parquet(account_events.PATH, index=False)
    account_events.run_build()
    out = pd.read_parquet(account_events.PATH)
    assert "deleted note" not in set(out["content"])
    assert (out["source"] == "web").sum() == 2
    # targets.json is written for the Macs on the same run.
    t = json.loads((tmp_path / "wa" / "targets.json").read_text())
    assert {x["contact_id"] for x in t["targets"]} == {"C-ASHA", "C-RAVI"}


# --- WhatsApp, VM side ---------------------------------------------------------------------

def _push(tmp_path, rows):
    d = tmp_path / "wa"
    d.mkdir(exist_ok=True)
    (d / "messages-staff.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + "{not json\n")


def test_whatsapp_events_from_push(seeded, tmp_path):
    contacts = account_events.contact_accounts(ACCOUNTS)
    _push(tmp_path, [
        {"contact_id": "C-ASHA", "chat": "Asha <> Avanti", "msg_id": "1:a", "ts": RECENT,
         "sender": "Avanti (sent)", "text": "We can host you at the centre on the 26th.", "owner": "staff@example.org"},
        {"contact_id": "C-LOOSE", "chat": "Loose Test", "msg_id": "2:b", "ts": RECENT,
         "sender": "Loose Test", "text": "Not a target any more.", "owner": "staff@example.org"},
        {"contact_id": "C-ASHA", "chat": "Asha Example", "msg_id": "3:c", "ts": RECENT,
         "sender": "Asha Example", "text": "   ", "owner": "staff@example.org"},
    ])
    ev = whatsapp_events.events(contacts)
    assert list(ev["account_id"]) == ["ACC-ASHA"]
    assert ev.iloc[0]["source"] == "whatsapp"
    assert ev.iloc[0]["channel"] == "whatsapp: Asha <> Avanti"


def test_whatsapp_exclusion_holds_on_the_vm(seeded, tmp_path):
    contacts = account_events.contact_accounts(ACCOUNTS)
    _push(tmp_path, [{"contact_id": "C-ASHA", "chat": "Asha Example", "msg_id": "1:a", "ts": RECENT,
                      "sender": "Asha Example", "text": "Personal.", "owner": "staff@example.org"}])
    with org_config.override(whatsapp_exclude=["C-ASHA"]):
        assert whatsapp_events.events(contacts).empty
        assert [t["contact_id"] for t in whatsapp_events.targets(contacts)] == ["C-RAVI"]


def test_no_push_is_no_events(seeded):
    assert whatsapp_events.events(account_events.contact_accounts(ACCOUNTS)).empty


# --- WhatsApp, Mac side --------------------------------------------------------------------

def _chat_db(path: Path):
    c = sqlite3.connect(path)
    c.executescript("""
      CREATE TABLE ZWACHATSESSION (Z_PK INTEGER PRIMARY KEY, ZSESSIONTYPE INTEGER, ZPARTNERNAME TEXT, ZCONTACTJID TEXT);
      CREATE TABLE ZWAGROUPMEMBER (Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INTEGER, ZISACTIVE INTEGER, ZMEMBERJID TEXT);
      CREATE TABLE ZWAMESSAGE (Z_PK INTEGER PRIMARY KEY, ZCHATSESSION INTEGER, ZSTANZAID TEXT, ZISFROMME INTEGER,
                               ZMESSAGEDATE REAL, ZTEXT TEXT, ZFROMJID TEXT);
      CREATE TABLE ZWAPROFILEPUSHNAME (Z_PK INTEGER PRIMARY KEY, ZJID TEXT, ZPUSHNAME TEXT);
    """)
    sessions = [
        (1, 0, "Asha Example", "111@lid"),        # 1:1 with a target
        (2, 1, "Asha <> Avanti", "222@g.us"),      # small group titled with her first name
        (3, 0, "Family Member", "333@lid"),        # not a target: never exported
        (4, 1, "Ravi Test fan club", "444@g.us"),  # names a target, but 50 members
        (5, 0, "Ash Example", "555@lid"),          # goes_by + surname matches too
        (6, 0, "Example News", "666@newsletter"),  # a channel
    ]
    c.executemany("INSERT INTO ZWACHATSESSION VALUES (?,?,?,?)", sessions)
    c.executemany("INSERT INTO ZWAGROUPMEMBER (ZCHATSESSION, ZISACTIVE, ZMEMBERJID) VALUES (?,?,?)",
                  [(2, 1, f"m{i}@lid") for i in range(4)] + [(4, 1, f"n{i}@lid") for i in range(50)])
    apple_now = NOW.timestamp() - 978307200
    msgs = [(1, "s1", 0, apple_now - 3600, "Happy to visit the centre over Christmas."),
            (1, "s2", 1, apple_now - 1800, "Wonderful, we'll set it up."),
            (1, "s3", 0, apple_now - 200 * 86400, "Too old for the window."),
            (2, "s4", 0, apple_now - 600, "Shall we fix the 26th?"),
            (3, "s5", 0, apple_now - 60, "Dinner at 8?"),
            (4, "s6", 0, apple_now - 60, "Big group chatter."),
            (5, "s7", 0, apple_now - 60, "Sent from the nickname chat."),
            (6, "s8", 0, apple_now - 60, "Newsletter post.")]
    c.executemany("INSERT INTO ZWAMESSAGE (ZCHATSESSION, ZSTANZAID, ZISFROMME, ZMESSAGEDATE, ZTEXT) "
                  "VALUES (?,?,?,?,?)", msgs)
    c.commit()
    c.close()


TARGETS = [{"contact_id": "C-ASHA", "full_name": "Asha Example", "goes_by": "Ash", "account_id": "ACC-ASHA"},
           {"contact_id": "C-RAVI", "full_name": "Ravi Test", "goes_by": "", "account_id": "ACC-EXAMPLE"}]


def test_export_keeps_only_target_chats(tmp_path):
    wx = _load_export()
    db = tmp_path / "ChatStorage.sqlite"
    _chat_db(db)
    rows, summary = wx.export(db, TARGETS, "staff@example.org", days=90)
    texts = {r["text"] for r in rows}
    assert texts == {"Happy to visit the centre over Christmas.", "Wonderful, we'll set it up.",
                     "Shall we fix the 26th?", "Sent from the nickname chat."}
    assert {r["contact_id"] for r in rows} == {"C-ASHA"}
    assert set(summary) == {"Asha Example", "Asha <> Avanti", "Ash Example"}
    sent = [r for r in rows if r["text"] == "Wonderful, we'll set it up."][0]
    assert sent["sender"] == "Avanti (sent)"
    assert len({r["msg_id"] for r in rows}) == len(rows)


def test_export_opens_the_database_read_only(tmp_path):
    wx = _load_export()
    db = tmp_path / "ChatStorage.sqlite"
    _chat_db(db)
    before = db.read_bytes()
    wx.export(db, TARGETS, "staff@example.org", days=90)
    assert db.read_bytes() == before


def test_group_title_matching():
    wx = _load_export()
    idx = wx.Index(TARGETS + [{"contact_id": "C-ASHA2", "full_name": "Asha Sample", "goes_by": "",
                               "account_id": "ACC-X"}])
    # A full name anywhere in the title is enough.
    assert idx.group("Ravi Test & AF team", set())["contact_id"] == "C-RAVI"
    # A first name alone needs a 1:1 chat to say which Asha.
    assert idx.group("Asha <> Avanti", set()) is None
    assert idx.group("Asha <> Avanti", {"C-ASHA"})["contact_id"] == "C-ASHA"
    assert idx.group("Avanti x Asha", {"C-ASHA"})["contact_id"] == "C-ASHA"
    # Two people named, or no org in the title: not anyone's chat.
    assert idx.group("Asha Example and Ravi Test", set()) is None
    assert idx.group("Asha's birthday", {"C-ASHA"}) is None


def test_dm_matching_refuses_ambiguous_names():
    wx = _load_export()
    idx = wx.Index(TARGETS + [{"contact_id": "C-DUP", "full_name": "Asha Example", "goes_by": "",
                               "account_id": "ACC-Y"}])
    assert idx.dm("Asha Example") is None
    assert idx.dm("Ravi  TEST")["contact_id"] == "C-RAVI"


# --- reconcile does not repeat a hand-made task ---------------------------------------------

def test_reconcile_skips_tasks_the_team_already_tracks(seeded, monkeypatch):
    webdb.insert("tasks", {"task_id": "TASK-1", "title": "Arrange Asha's centre visit over the holidays",
                           "account": "Asha Example", "assignee": "TM-1", "status": "Open"})
    webdb.insert("tasks", {"task_id": "TASK-2", "title": "Closed one", "account": "Asha Example",
                           "assignee": "TM-1", "status": "Done"})
    webdb.rows_cache_clear()
    team = reconcile.team_open_tasks()
    assert team == {"asha example": ["Arrange Asha's centre visit over the holidays"]}

    seen = {}

    def fake_llm(kind, key, fn, stub):
        seen["msg"] = key[1]
        return json.dumps({"updates": [], "tasks": [
            {"text": "Arrange Asha's centre visit over the holidays", "status": "open"},
            {"text": "Send Asha the annual report", "status": "open"}]})

    monkeypatch.setattr(reconcile.llm_utils, "_llm_cached", fake_llm)
    ev = account_events._note_events(ACCOUNTS)
    tasks, _ = reconcile._reconcile_account(
        "ACC-ASHA", "Asha Example", "SA", ev[ev["account_id"] == "ACC-ASHA"],
        pd.DataFrame(columns=reconcile.TASK_COLS), pd.DataFrame(columns=reconcile.UPDATE_COLS),
        team["asha example"])
    assert "Tasks the team already tracks by hand" in seen["msg"]
    assert "arrange a centre visit" in seen["msg"]          # the note reached the prompt
    assert [t["text"] for t in tasks] == ["Send Asha the annual report"]


# --- prod shape: the pipeline's own DB is an empty mirror ----------------------------------

def test_pipeline_mirror_reads_the_live_db(seeded, tmp_path, monkeypatch):
    """On the VM, pipeline.sh points AVANTI_SQLITE_PATH (and so webdb) at an emptied /tmp mirror.
    Notes, contacts, hand-made tasks and the WhatsApp exclusion must come from the live DB,
    and the WhatsApp folder must sit beside it, not in /tmp."""
    import live_db
    live = webdb.DB_PATH                                   # the seeded DB plays /data/crm.sqlite
    webdb.insert("tasks", {"task_id": "TASK-9", "title": "Send the annual report",
                           "account": "Asha Example", "assignee": "TM-1", "status": "Open"})
    with sqlite3.connect(live) as c:
        c.execute("INSERT INTO app_config (key, value) VALUES (?, ?)",
                  ("org:whatsapp_exclude", json.dumps(["C-RAVI"])))
    mirror = tmp_path / "pipeline_mirror.sqlite"
    sqlite3.connect(mirror).close()                        # empty, like the real mirror
    monkeypatch.setenv("AVANTI_CANONICAL_PATH", live)
    monkeypatch.delenv("AVANTI_WHATSAPP_DIR", raising=False)
    monkeypatch.setattr(webdb, "DB_PATH", str(mirror))
    webdb.rows_cache_clear()

    assert live_db.path() == live
    contacts = account_events.contact_accounts(ACCOUNTS)
    assert set(contacts) == {"C-ASHA", "C-RAVI"}
    assert len(account_events._note_events(ACCOUNTS, contacts)) == 2
    assert reconcile.team_open_tasks() == {"asha example": ["Send the annual report"]}
    assert whatsapp_events.excluded() == {"C-RAVI"}
    assert whatsapp_events.export_dir().parent == Path(live).parent
    with sqlite3.connect(live) as c:
        c.execute("DELETE FROM app_config WHERE key = 'org:whatsapp_exclude'")


def test_live_db_missing_is_loud(monkeypatch, tmp_path):
    import live_db
    monkeypatch.setenv("AVANTI_CANONICAL_PATH", str(tmp_path / "nope.sqlite"))
    with pytest.raises(FileNotFoundError):
        live_db.rows("contacts")
