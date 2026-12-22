"""Contact page Activity card: the contact's own email (p.activity) is shown with its account's
timeline (p.feed), each message once (apps_script/modules/contact_activity.js, run under node)."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOD = (ROOT / "apps_script" / "modules" / "contact_activity.js").read_text()
PAGE = (ROOT / "apps_script" / "modules" / "contact_page.js").read_text()
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _feed(p: dict, limit: int | None = None) -> list[dict]:
    call = f"_contactFeed({json.dumps(p)}{', ' + str(limit) if limit else ''})"
    js = MOD + f"\nprocess.stdout.write(JSON.stringify({call}));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _act(ts, subject, who="Test Donor", direction="in", snippet="Hello"):
    return {"entity_type": "contact", "entity_id": "C-TEST01", "ts": ts, "source": "email",
            "direction": direction, "who": who, "subject": subject, "snippet": snippet}


def _ev(ts, subject, author="Asha Example", source="email", snippet="Hello"):
    return {"ts": ts, "source": source, "channel": "thread:t1", "author": author,
            "content": f"{subject} — {snippet}", "link": "https://mail.google.com/mail/u/0/#all/m1"}


def test_contact_without_account_timeline_shows_its_own_email():
    # The reported case: no account timeline yet, the contact's own mail must still show.
    items = _feed({"feed": [], "activity": [_act("2026-10-11 13:23", "Re: Proposal"),
                                            _act("2026-10-07 09:24", "Re: Proposal")]})
    assert [i["ts"] for i in items] == ["2026-10-11 13:23", "2026-10-07 09:24"]
    assert items[0]["source"] == "email" and items[0]["author"] == "Test Donor"
    assert items[0]["content"] == "Re: Proposal — Hello"


def test_same_message_from_two_mailboxes_shows_once():
    # The sender's sent copy and a colleague's inbox copy: same minute, same subject.
    items = _feed({"activity": [_act("2026-10-26 05:11", "Re: Proposal", direction="out"),
                                _act("2026-10-26 05:11", "Re: Proposal", direction="in")]})
    assert len(items) == 1


def test_email_already_on_the_account_timeline_is_not_repeated():
    # The account item keeps its Gmail link; the contact's copy of the same message is dropped.
    items = _feed({"feed": [_ev("2026-10-26T05:11:00+00:00", "Re: Proposal")],
                   "activity": [_act("2026-10-26 05:11", "Re: Proposal")]})
    assert len(items) == 1 and items[0]["link"]


def test_reply_prefixes_and_case_do_not_split_a_message():
    items = _feed({"feed": [_ev("2026-10-26T05:11:00+00:00", "Proposal")],
                   "activity": [_act("2026-10-26 05:11", "RE: proposal")]})
    assert len(items) == 1


def test_different_messages_merge_newest_first_with_discord_and_notes_kept():
    items = _feed({"feed": [_ev("2026-12-01T10:00:00+00:00", "Update", source="discord"),
                            _ev("2026-09-22T08:00:00+00:00", "Proposal")],
                   "activity": [_act("2026-10-11 13:23", "Re: Proposal")]})
    assert [i["source"] for i in items] == ["discord", "email", "email"]
    assert [i["ts"][:10] for i in items] == ["2026-12-01", "2026-10-11", "2026-09-22"]


def test_snippet_entities_are_decoded_so_the_card_escapes_once():
    items = _feed({"activity": [_act("2026-10-26 05:11", "Re: Proposal", snippet="you&#39;re &amp; us")]})
    assert items[0]["content"] == "Re: Proposal — you're & us"


def test_capped_at_the_card_length():
    acts = [_act(f"2026-10-{d:02d} 09:00", f"Note {d}") for d in range(1, 21)]
    assert len(_feed({"activity": acts})) == 15
    assert len(_feed({"activity": acts}, 5)) == 5


def test_empty_payload():
    assert _feed({}) == []


def test_contact_page_draws_the_merged_feed():
    assert "_feedCard(_contactFeed(P))" in PAGE
