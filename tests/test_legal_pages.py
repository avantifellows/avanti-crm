"""Public Privacy Policy + Terms of Use, per entity (usa | india).
Four pages + an index; all must render and bypass the login gate."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import legal_pages  # noqa: E402
import server  # noqa: E402


def test_usa_pages_render():
    p, t = legal_pages.privacy_html("usa"), legal_pages.terms_html("usa")
    assert "<title>Privacy Policy · Avanti Fellows USA" in p
    assert "Stripe Financial Connections" in p          # US entity connects its own bank
    assert "501(c)(3)" in t and "Authorized use only" in t
    assert "/terms/usa" in p and "/privacy/usa" in t


def test_india_pages_render_and_differ():
    p = legal_pages.privacy_html("india")
    assert "charitable trust registered in India" in p
    assert "Digital Personal Data Protection Act" in p
    assert "Stripe Financial Connections" not in p       # India doesn't use FC
    t = legal_pages.terms_html("india")
    assert "India" in t


def test_index_lists_both_entities():
    idx = legal_pages.index_html()
    assert "/privacy/usa" in idx and "/privacy/india" in idx
    assert "/terms/usa" in idx and "/terms/india" in idx


def test_unknown_entity_invalid():
    assert legal_pages._valid("usa") and legal_pages._valid("india")
    assert not legal_pages._valid("uk")


def test_routes_are_public():
    # entity sub-paths + the index must bypass the login gate
    for pth in ("/privacy/usa", "/terms/india", "/privacy", "/terms", "/legal"):
        assert server._is_public(pth), pth
