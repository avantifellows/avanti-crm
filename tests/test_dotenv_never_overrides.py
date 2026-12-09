"""A .env file must never override the environment. On the VM the environment holds Secret
Manager's current values; bot.py's load_dotenv(override=True) ran inside the web app and put a
stale WEB_OAUTH_CLIENT_JSON back, so every Gmail token refresh there failed (Nov 2026)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_no_module_lets_dotenv_override_the_environment():
    offenders = [str(p.relative_to(ROOT)) for p in ROOT.glob("*.py")
                 if re.search(r"load_dotenv\([^)]*override\s*=\s*True", p.read_text(errors="ignore"))]
    assert offenders == []
