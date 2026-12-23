"""The PII gate's matching rules (scripts/pii_scan.py), on invented names only."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "pii_scan", Path(__file__).resolve().parent.parent / "scripts" / "pii_scan.py")
pii_scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pii_scan)


def _hits(text, matcher, path="app.py"):
    return [(rule, hit) for _, rule, hit in
            pii_scan.scan_text(text, {}, matcher, pii_scan._fixture(path))]


def test_a_known_full_name_is_flagged_and_a_lone_first_name_is_not():
    m = pii_scan.NameMatcher({"asha example"})
    assert [r for r, _ in _hits("# asked by Asha Example", m)] == ["name"]
    assert _hits("# asked by Asha", m) == []


def test_a_staff_first_name_is_flagged_on_its_own():
    m = pii_scan.NameMatcher({"acme trust"}, staff_first={"ravi"})
    assert [r for r, _ in _hits("# Ravi wanted this column", m)] == ["name"]
    assert _hits("# the finance lead wanted this column", m) == []


def test_an_allowlisted_public_phrase_hides_the_funder_name_inside_it():
    m = pii_scan.NameMatcher({"acme trust"}, allowed={"acme trust philanthropy fund"})
    assert _hits('"Acme Trust Philanthropy Fund": ["acme"]', m) == []
    assert [r for r, _ in _hits("# a grant from Acme Trust", m)] == ["name"]


def test_fixture_files_may_use_any_email_domain_but_code_may_not():
    line = 'TO = "someone@realcorp.test.in"'
    assert [r for r, _ in _hits(line, None, path="server.py")] == ["email"]
    assert _hits(line, None, path="tests/test_x.py") == []


def test_refresh_keeps_names_already_on_the_list(tmp_path, monkeypatch):
    """A record merged away since the last refresh still names a real person."""
    import sqlite3
    db = tmp_path / "crm.sqlite"
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE contacts(contact_id, full_name, primary_email, other_emails);"
                      "CREATE TABLE accounts(account_id, account_name, legal_name);"
                      "CREATE TABLE grants(grant_id);"
                      "INSERT INTO contacts VALUES('C-1','Ravi Test','','');")
    con.commit(); con.close()
    names = tmp_path / "names.txt"
    names.write_text("Asha Example\n")
    monkeypatch.setattr(pii_scan, "NAMES_FILE", names)
    pii_scan.refresh_names(db)
    assert {"Asha Example", "Ravi Test"} <= set(names.read_text().splitlines())


# Built at runtime so this file's own source never holds a flaggable number.
_ACCT = "4" + "0081726354"            # an invented 11-digit account number


def test_bank_account_in_a_wire_memo_is_flagged():
    memo = f'MEMO = "WIRE A/C: EXAMPLE BANK ORG: 0000{_ACCT} AVANTI BEN:/{_ACCT} ACME TRUST"'
    assert [r for r, _ in _hits(memo, None)] == ["bank-acct", "bank-acct"]


def test_bank_account_assigned_to_an_acct_constant_is_flagged():
    assert [r for r, _ in _hits(f'INDIA_BEN_ACCT = "{_ACCT}"', None)] == ["bank-acct"]
    assert [r for r, _ in _hits(f"# account no: {_ACCT}", None)] == ["bank-acct"]


def test_placeholder_account_numbers_pass():
    for fake in ("12345678901", "98765432109", "00000000000000001"):
        assert _hits(f'X = "BEN:/{fake} ORG: {fake}"', None) == []
        assert _hits(f'BEN_ACCT = "{fake}"', None) == []


def test_ids_that_merely_mention_account_are_not_bank_numbers():
    assert _hits(f'account_id = "{_ACCT}"', None) == []
    assert _hits(f"channel {_ACCT}", None) == []
