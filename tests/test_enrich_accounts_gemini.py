"""Account enrichment (pipeline step 6) runs on Gemini, not a direct Anthropic client.

It used to construct Anthropic() and gate on have_api_key(), so on prod it printed
"no ANTHROPIC_API_KEY — skipping enrichment" and did nothing — the same silent-skip
shape that left reconcile (step 7f) dead for 70 days. It was masked only because
SKIP_REBUILD=1 skips step 6 on prod for an unrelated reason.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ["AVANTI_FAKE_LLM"] = "1"

import pandas as pd  # noqa: E402

import build_model  # noqa: E402
import datastore  # noqa: E402
import llm_utils  # noqa: E402


def _seed(tmp_path, monkeypatch):
    pd.DataFrame([{"account_id": "ACC-1", "account_name": "Acme",
                   "account_type": "Corporate", "domain": "", "legal_name": ""}]
                 ).to_parquet(tmp_path / "accounts.parquet", index=False)
    pd.DataFrame([{"account_id": "ACC-1", "primary_email": ""}]
                 ).to_parquet(tmp_path / "contacts.parquet", index=False)
    monkeypatch.setattr(datastore, "path", lambda n: str(tmp_path / f"{n}.parquet"))
    monkeypatch.setattr(build_model, "datastore", datastore)


def test_no_direct_anthropic_client():
    """Ignore comments — the explanatory note deliberately names the old symbols."""
    code = "\n".join(l for l in open(build_model.__file__).read().splitlines()
                     if not l.lstrip().startswith("#"))
    assert "from anthropic import" not in code
    assert "Anthropic()" not in code
    assert "have_api_key(" not in code


def test_skips_on_gemini_not_configured(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: False)
    build_model.run_enrich_accounts()
    out = capsys.readouterr().out
    assert "Gemini not configured" in out
    assert "ANTHROPIC" not in out.upper()
    assert (tmp_path / "accounts.parquet").exists()   # written unchanged, not lost


def test_uses_llm_utils_and_fills_blanks(tmp_path, monkeypatch, capsys):
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    monkeypatch.setattr(
        llm_utils, "llm_complete",
        lambda system, user, max_tokens=400:
            '[{"account_id":"ACC-1","legal_name":"Acme Industries Ltd","domain":"acme.com"}]')
    build_model.run_enrich_accounts()
    got = pd.read_parquet(tmp_path / "accounts.parquet").iloc[0]
    assert got["domain"] == "acme.com"
    assert got["legal_name"] == "Acme Industries Ltd"


def test_unreadable_reply_does_not_kill_the_step(tmp_path, monkeypatch, capsys):
    """A bare json.loads used to raise here and take the whole step with it."""
    _seed(tmp_path, monkeypatch)
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    monkeypatch.setattr(llm_utils, "llm_complete",
                        lambda system, user, max_tokens=400: "not json at all")
    build_model.run_enrich_accounts()          # must not raise
    assert "no usable enrichment" in capsys.readouterr().out
    assert (tmp_path / "accounts.parquet").exists()
