"""llm_complete is Gemini-only, and a provider blip is retried rather than fatal.

History: a Claude fallback lived here because the web app had ANTHROPIC_API_KEY but no
Vertex creds, so donor-KB refresh/chat failed with "Gemini not configured on this host".
PR #156 gave the web host Gemini via the GCE metadata service account, which made the
fallback redundant — and prod holds no Anthropic key at all (vm/vm_secrets.py lists it
OPTIONAL). The dead branch then became actively harmful: when Gemini returned 503
UNAVAILABLE on 2026-09-22 it re-raised and the operator-facing error read "No LLM
configured (set ANTHROPIC_API_KEY...)", pointing at the wrong thing while reconcile
discarded 48 accounts' work.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import llm_utils  # noqa: E402


@pytest.fixture
def real_calls(monkeypatch):
    """Bypass the AVANTI_FAKE_LLM cache so the retry policy itself runs."""
    monkeypatch.setattr(llm_utils, "_llm_cached",
                        lambda kind, parts, real_fn, stub: real_fn())
    monkeypatch.setattr(llm_utils, "GEMINI_BACKOFF_SECS", 0)


def _boom(msg):
    def _f(*a, **k):
        raise RuntimeError(msg)
    return _f


def test_uses_gemini(monkeypatch):
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    monkeypatch.setattr(llm_utils, "gemini_complete", lambda s, u, m=400: "GEMINI")
    assert llm_utils.llm_complete("s", "u") == "GEMINI"


def test_no_claude_path_remains():
    assert not hasattr(llm_utils, "_anthropic_complete")
    src = Path(llm_utils.__file__).read_text()
    assert "from anthropic import" not in src


def test_error_names_the_real_problem(monkeypatch):
    """The old message told an operator to set ANTHROPIC_API_KEY, which prod neither
    has nor wants. It must point at Vertex/ADC instead."""
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: False)
    with pytest.raises(RuntimeError) as ei:
        llm_utils.llm_complete("s", "u")
    msg = str(ei.value)
    assert "ANTHROPIC" not in msg.upper()
    assert "Vertex" in msg or "GOOGLE_CLOUD_PROJECT" in msg


def test_transient_503_is_retried_then_succeeds(real_calls, monkeypatch):
    calls = []

    def flaky(system, user, max_tokens, model):
        calls.append(model)
        if len(calls) == 1:
            raise RuntimeError("503 UNAVAILABLE. The service is currently unavailable.")
        return "OK"

    monkeypatch.setattr(llm_utils, "_gemini_once", flaky)
    assert llm_utils.gemini_complete("s", "u") == "OK"
    assert len(calls) == 2


def test_falls_back_to_a_sibling_gemini_model(real_calls, monkeypatch):
    """Capacity problems are usually per-model, and this host has no second provider."""
    seen = []

    def always_503_on_primary(system, user, max_tokens, model):
        seen.append(model)
        if model == llm_utils.GEMINI_FALLBACK_MODEL:
            return "FROM-FALLBACK"
        raise RuntimeError("503 UNAVAILABLE")

    monkeypatch.setattr(llm_utils, "_gemini_once", always_503_on_primary)
    assert llm_utils.gemini_complete("s", "u") == "FROM-FALLBACK"
    assert seen[-1] == llm_utils.GEMINI_FALLBACK_MODEL
    assert seen.count(llm_utils.GEMINI_MODEL) == llm_utils.GEMINI_ATTEMPTS


def test_non_transient_error_is_not_retried(real_calls, monkeypatch):
    """Retrying a malformed request burns budget and delays the real error."""
    calls = []

    def bad_request(system, user, max_tokens, model):
        calls.append(model)
        raise ValueError("400 INVALID_ARGUMENT: prompt too long")

    monkeypatch.setattr(llm_utils, "_gemini_once", bad_request)
    with pytest.raises(ValueError):
        llm_utils.gemini_complete("s", "u")
    assert len(calls) == 1


def test_transient_classifier():
    assert llm_utils._is_transient(RuntimeError("503 UNAVAILABLE"))
    assert llm_utils._is_transient(RuntimeError("429 RESOURCE_EXHAUSTED"))
    assert not llm_utils._is_transient(ValueError("400 INVALID_ARGUMENT"))


def test_thinking_is_off_by_default_and_passed_through_when_asked(monkeypatch):
    """Every existing caller keeps thinking OFF. Pro cannot run with thinking off (400
    'does not support setting thinking_budget to 0'), so a caller that asks for thinking
    must get it; a Flash fallback turns 'model decides' (-1) into a fixed budget."""
    calls = []
    monkeypatch.delenv("AVANTI_FAKE_LLM", raising=False)

    def fake(system, user, max_tokens, model, thinking=0):
        calls.append((model, thinking))
        if model == "gemini-2.5-pro":
            raise RuntimeError("503 UNAVAILABLE")
        return "ok"
    monkeypatch.setattr(llm_utils, "_gemini_once", fake)
    monkeypatch.setattr(llm_utils, "GEMINI_ATTEMPTS", 1)
    assert llm_utils.gemini_complete("s", "u") == "ok" and calls[-1][1] == 0
    calls.clear()
    assert llm_utils.gemini_complete("s", "u", model="gemini-2.5-pro", thinking=-1,
                                     fallback="gemini-2.5-flash") == "ok"
    assert calls == [("gemini-2.5-pro", -1), ("gemini-2.5-flash", 8192)]
