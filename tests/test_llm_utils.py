"""Unit tests for the small shared helpers in llm_utils."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from llm_utils import strip_fences, parse_json_list


def test_parse_json_list_reads_a_fenced_array_with_prose_around_it():
    assert parse_json_list('here you go:\n```json\n[{"a": 1}]\n```\nhope that helps') == [{"a": 1}]


def test_parse_json_list_returns_empty_but_says_so(capsys):
    """The contract stays [] — the caller regenerates each run and must not fall over on one bad
    reply. What changed is that the failure is now visible: silently returning [] made a broken
    reply indistinguishable from a genuinely empty result, so the comms classifier could degrade
    for weeks with nothing in the logs."""
    assert parse_json_list("I'm sorry, I can't do that", tag="comms ACC-1") == []
    assert "[comms ACC-1] no JSON array" in capsys.readouterr().err

    assert parse_json_list('[{"a": 1}, {"b": "un"escaped"}]') == []
    err = capsys.readouterr().err
    assert "unparseable model reply" in err and "JSONDecodeError" in err   # incl. the traceback

    assert parse_json_list('{"not": "a list"}') == []                      # object, not array
    assert parse_json_list("") == []
    assert parse_json_list(None) == []


def test_strip_fences_no_fence():
    assert strip_fences("hello world") == "hello world"


def test_strip_fences_plain_fence():
    assert strip_fences("```\nfoo\n```") == "foo"


def test_strip_fences_json_fence():
    assert strip_fences('```json\n{"a": 1}\n```') == '{"a": 1}'


def test_strip_fences_leading_whitespace():
    assert strip_fences("   \n```json\n[1,2]\n```\n") == "[1,2]"


def test_strip_fences_only_handles_first_fenced_block():
    # If the model returns ```json X``` ```Y```, we keep the first block's content.
    result = strip_fences('```json\nfirst\n```')
    assert result == "first"


def test_fake_llm_replay(monkeypatch, tmp_path):
    """AVANTI_FAKE_LLM=1 replays from the cache (no API/creds); a miss returns a
    clearly-marked stub, a hit returns the recorded value, and gemini_available is
    True so callers take the LLM path."""
    import llm_utils as L
    cache = tmp_path / "llm_cache.json"
    monkeypatch.setenv("AVANTI_FAKE_LLM", "1")
    monkeypatch.setenv("AVANTI_LLM_CACHE", str(cache))
    assert L.gemini_available() is True
    # miss → stub, no exception (would have raised without creds on a real call)
    assert "fake-llm" in L.gemini_complete("sys", "hello")
    # seed a hit
    key = L._llm_key("complete", "sys", "hello")
    cache.write_text('{"%s": "RECORDED"}' % key)
    assert L.gemini_complete("sys", "hello") == "RECORDED"
    # search returns the (text, sources) tuple shape from a cached dict
    skey = L._llm_key("search", "q")
    import json as _j
    cache.write_text(_j.dumps({skey: {"text": "T", "sources": [{"title": "x", "uri": "u"}]}}))
    text, sources = L.gemini_search("q")
    assert text == "T" and sources[0]["uri"] == "u"


def test_genai_client_is_built_once_under_concurrency(monkeypatch):
    """Racing threads must share one client: a second, discarded Client closes the
    connection the first thread's call is using when it is garbage-collected."""
    import threading
    import time
    import llm_utils
    made = []

    def slow_client():
        time.sleep(0.05)
        made.append(object())
        return made[-1]

    monkeypatch.setattr(llm_utils, "_GENAI_CLIENT", None)
    monkeypatch.setattr(llm_utils, "_new_genai_client", slow_client)
    got = []
    ts = [threading.Thread(target=lambda: got.append(llm_utils._genai_client())) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(made) == 1 and all(g is made[0] for g in got)
