#!/usr/bin/env python3
"""Export WhatsApp messages with CRM contacts from this Mac's WhatsApp desktop app.

Runs on a team member's Mac, never on the VM. Reads the app's local ChatStorage database
READ-ONLY and writes one JSON line per message, for chats that belong to a CRM contact:

  * a 1:1 chat whose saved name is a target's full name (or "<goes by> <surname>"),
    when exactly one target has that name;
  * a small group (at most --max-group active members) whose title names a target:
    their full name ("Asha Example & AF team"), or a single first name in a
    "<name> <> Avanti" style title when that name belongs to exactly one target
    already matched by a 1:1 chat ("Asha <> Avanti").

Everything else on the phone (family, friends, big groups, channels) is never read past its
chat name. Targets come from the VM (`targets.json`, written nightly by whatsapp_events.py),
so the CRM decides who counts, and `whatsapp_exclude` in org config keeps someone out.

  python3 scripts/whatsapp_export.py --targets targets.json --out messages-me.jsonl \\
      --owner me@example.org [--days 90]

scripts/whatsapp_push.sh wraps this with the copies to and from the VM.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

CHAT_DB = (Path.home() / "Library" / "Group Containers"
           / "group.net.whatsapp.WhatsApp.shared" / "ChatStorage.sqlite")
APPLE_EPOCH = 978307200          # ZMESSAGEDATE is seconds since 2001-01-01
DM, GROUP = 0, 1                 # ZWACHATSESSION.ZSESSIONTYPE (4 = community, skipped)
MAX_GROUP = 10
MAX_CHARS = 1000
# "<name> <> Avanti", "<name> | AF", "Avanti x <name>", "<name> & Avanti Fellows" ...
_SEP = r"\s*(?:<>|<->|&|\||/|\bx\b|\+|-)\s*"
_ORG = r"(?:avanti(?: fellows)?|af)"
_GROUP_TITLE = [re.compile(r"^(?P<who>.+?)" + _SEP + _ORG + r"\b.*$", re.I),
                re.compile(r"^" + _ORG + _SEP + r"(?P<who>.+?)$", re.I)]


def norm(name: str) -> str:
    """Lower case, accents and punctuation off, one space between words."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z ]+", " ", s.lower()).split())


class Index:
    """Targets by the names a chat might carry."""

    def __init__(self, targets: list[dict]):
        self.by_full: dict[str, list[dict]] = {}
        self.by_first: dict[str, list[dict]] = {}
        for t in targets:
            full = norm(t.get("full_name"))
            if not full:
                continue
            keys = {full}
            parts = full.split()
            gb = norm(t.get("goes_by"))
            if gb and len(parts) > 1:
                keys.add(f"{gb} {parts[-1]}")
            for k in keys:
                self.by_full.setdefault(k, []).append(t)
            for first in {parts[0], gb} - {""}:
                self.by_first.setdefault(first, []).append(t)

    def dm(self, partner_name: str) -> dict | None:
        hits = self.by_full.get(norm(partner_name), [])
        return hits[0] if len(hits) == 1 else None

    def group(self, title: str, dm_matched: set) -> dict | None:
        t = norm(title)
        if not t:
            return None
        padded = f" {t} "
        full_hits = {id(x): x for k, xs in self.by_full.items()
                     if len(k.split()) > 1 and f" {k} " in padded for x in xs}
        if len(full_hits) == 1:
            return next(iter(full_hits.values()))
        if full_hits:
            return None                     # two people named: whose chat is it? skip
        for pat in _GROUP_TITLE:
            m = pat.match(str(title).strip())
            if not m:
                continue
            who = norm(m.group("who"))
            if len(who.split()) != 1:
                continue
            hits = [x for x in self.by_first.get(who, []) if x["contact_id"] in dm_matched]
            if len(hits) == 1:
                return hits[0]
        return None


def _iso(apple_ts) -> str:
    return datetime.fromtimestamp(float(apple_ts) + APPLE_EPOCH, tz=timezone.utc).isoformat()


def export(db: Path, targets: list[dict], owner: str, days: int,
           max_group: int = MAX_GROUP) -> tuple[list[dict], dict]:
    """(message rows, per-chat summary). Pure read: the database is opened read-only."""
    idx = Index(targets)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    sessions = con.execute(
        "SELECT Z_PK pk, ZSESSIONTYPE kind, ZPARTNERNAME name, ZCONTACTJID jid "
        "FROM ZWACHATSESSION WHERE ZSESSIONTYPE IN (?, ?)", (DM, GROUP)).fetchall()
    members = dict(con.execute(
        "SELECT ZCHATSESSION, COUNT(*) FROM ZWAGROUPMEMBER WHERE IFNULL(ZISACTIVE,1)=1 "
        "GROUP BY ZCHATSESSION").fetchall())

    chats: dict[int, tuple[dict, str, int]] = {}
    for s in sessions:
        jid = str(s["jid"] or "")
        if s["kind"] == DM and not jid.endswith(("@newsletter", "@broadcast", "@bot")):
            t = idx.dm(s["name"])
            if t:
                chats[s["pk"]] = (t, str(s["name"]), DM)
    dm_matched = {t["contact_id"] for t, _, _ in chats.values()}
    for s in sessions:
        if s["kind"] == GROUP and 0 < members.get(s["pk"], 0) <= max_group:
            t = idx.group(s["name"], dm_matched)
            if t:
                chats[s["pk"]] = (t, str(s["name"]), GROUP)

    since = (datetime.now(timezone.utc) - timedelta(days=days)).timestamp() - APPLE_EPOCH
    rows, summary = [], {}
    if not chats:
        return rows, summary
    marks = ",".join("?" * len(chats))
    q = (f"SELECT m.ZCHATSESSION chat, m.ZSTANZAID sid, m.Z_PK pk, m.ZISFROMME me, "
         f"m.ZMESSAGEDATE d, m.ZTEXT text, p.ZPUSHNAME push "
         f"FROM ZWAMESSAGE m LEFT JOIN ZWAPROFILEPUSHNAME p ON p.ZJID = m.ZFROMJID "
         f"WHERE m.ZCHATSESSION IN ({marks}) AND m.ZMESSAGEDATE >= ? "
         f"AND IFNULL(TRIM(m.ZTEXT),'') <> '' ORDER BY m.ZMESSAGEDATE")
    for m in con.execute(q, [*chats.keys(), since]):
        t, title, kind = chats[m["chat"]]
        if m["me"]:
            sender = "Avanti (sent)"
        elif kind == DM:
            sender = t["full_name"]
        else:
            sender = str(m["push"] or "group member")
        rows.append({"contact_id": t["contact_id"], "chat": title,
                     "kind": "dm" if kind == DM else "group",
                     "msg_id": f"{m['chat']}:{m['sid'] or 'pk' + str(m['pk'])}", "ts": _iso(m["d"]),
                     "sender": sender, "text": str(m["text"])[:MAX_CHARS], "owner": owner})
        summary[title] = summary.get(title, 0) + 1
    con.close()
    return rows, summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--targets", required=True, help="targets.json from the VM")
    ap.add_argument("--out", required=True, help="where to write the JSONL")
    ap.add_argument("--owner", required=True, help="whose WhatsApp this is (their email)")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--max-group", type=int, default=MAX_GROUP)
    ap.add_argument("--db", default=str(CHAT_DB))
    a = ap.parse_args(argv)

    db = Path(a.db)
    if not db.exists():
        print(f"✗ no WhatsApp database at {db}", file=sys.stderr)
        return 2
    targets = json.loads(Path(a.targets).read_text()).get("targets", [])
    if not targets:
        print("✗ targets.json lists no contacts — refusing to export", file=sys.stderr)
        return 2
    rows, summary = export(db, targets, a.owner, a.days, a.max_group)
    out = Path(a.out)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"✓ {len(rows)} message(s) from {len(summary)} chat(s) with CRM contacts → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
