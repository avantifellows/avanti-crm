"""donor_hints: suggest a donor for an untagged AF USA bank credit, with evidence.

All names here are invented. The weekly report is a small HTML fixture shaped
like Numera's (header row, blank donor cells, Gross/Fee/Amount columns, quoted older weeks).
"""
import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import donor_hints as H  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


ACCOUNTS = [
    {"account_id": "A-ASHA", "account_name": "Asha Rao", "type": "Individual"},
    {"account_id": "A-KIRAN", "account_name": "Kiran Velu", "type": "Individual"},
    {"account_id": "A-SUNIL", "account_name": "Sunil Example", "type": "Individual"},
    {"account_id": "A-NOOR", "account_name": "Noor Agarwal & Tara Bose", "type": "Individual"},
    {"account_id": "A-BIGBANK", "account_name": "Lakeview Partners", "type": "Corporate"},
    {"account_id": "A-HOLD", "account_name": "Harbor capital", "type": "Corporate"},
    {"account_id": "A-OLD", "account_name": "Merged Away", "type": "Individual", "archived": "1"},
]
CONTACTS = [
    # works at Lakeview Partners; his own DAF gift is not Lakeview's
    {"contact_id": "C1", "account": "Lakeview Partners", "full_name": "Dev Sample",
     "primary_email": "dev@lakeview.example"},
    {"contact_id": "C2", "account": "Asha Rao", "full_name": "Asha Rao",
     "primary_email": "asha@example.com", "other_emails": "asha.rao@work.example"},
]
ALIASES = [{"alias": "Rao Family Giving", "account_id": "A-ASHA"},
           {"alias": "PayPal", "account_id": "A-KIRAN"}]     # a platform alias names nobody


def _idx():
    return H.build_index(ACCOUNTS, ALIASES, CONTACTS)


@pytest.mark.parametrize("name,want,how", [
    ("Asha Rao", "A-ASHA", "name"),
    ("ASHA  RAO", "A-ASHA", "name"),
    ("Rao Family Giving", "A-ASHA", "alias"),
    ("Kiran Sundar Velu", "A-KIRAN", "name inside"),                  # middle name
    ("Meera Shah and Kiran Velu Family", "A-KIRAN", "name inside"),   # a DAF named for two
    ("Tara Bose & Noor Agarwal", "A-NOOR", "same words"),            # order swapped
    ("Noor Agrawal & Tara Bose", "A-NOOR", "same words, spelling differs"),
    ("Lakeview Partners - Sunel Example", "A-SUNIL", "name inside, spelling differs"),
    ("Harbor Capital Asset Management LLC", "A-HOLD", "name inside"),
])
def test_resolve_name(name, want, how):
    assert H.resolve_name(name, _idx()) == (want, how)


@pytest.mark.parametrize("name", [
    "Vanguard Charitable", "DAFgiving360", "Fidelity Investment", "PayPal", "Stripe",
    "Remote Online Deposit", "",
    "Dev Sample",          # contact at a company: not that company's gift
    "Merged Away",           # archived account
    "Lakeview Partners Kiran",  # a company plus another word is not the company
])
def test_resolve_name_refuses(name):
    aid, _ = H.resolve_name(name, _idx())
    assert aid != "A-BIGBANK" and aid != "A-OLD"
    if name != "Lakeview Partners Kiran":
        assert aid == ""


REPORT = """
<div>Hi, please find the donation details below.</div>
<table><tbody>
<tr><td>Date of<br>Transfer</td><td>Bank Ref Name</td><td>Donor name</td><td>Gross</td><td>Fee</td><td>Amount</td></tr>
<tr><td>11/23/2026</td><td>DAFgiving360</td><td>Kiran Velu</td><td></td><td></td><td>500</td></tr>
<tr><td>11/25/2026</td><td>Harbor Capital Asset Management LLC</td><td></td><td></td><td></td><td>16,887.70</td></tr>
<tr><td>11/26/2026</td><td>Stripe</td><td>Asha Rao</td><td>1,000.00</td><td>49.3</td><td>950.7</td></tr>
</tbody></table>
<blockquote><table>
<tr><td>Date of Transfer</td><td>Year</td><td>Bank Ref Name</td><td>Amount</td></tr>
<tr><td>11/2/2026</td><td>2026</td><td>Lakeview Partners</td><td>7,500.00</td></tr>
<tr><td>not a date</td><td></td><td>Total</td><td>9,999.00</td></tr>
</table></blockquote>
"""


def test_parse_report_reads_every_table_by_header():
    rows = H.parse_report(REPORT)
    assert rows == [
        {"date": "2026-11-23", "amount": 500.0, "bank_name": "DAFgiving360", "donor_name": "Kiran Velu"},
        {"date": "2026-11-25", "amount": 16887.7,
         "bank_name": "Harbor Capital Asset Management LLC", "donor_name": ""},
        {"date": "2026-11-26", "amount": 950.7, "bank_name": "Stripe", "donor_name": "Asha Rao"},  # net
        {"date": "2026-11-02", "amount": 7500.0, "bank_name": "Lakeview Partners", "donor_name": ""},
    ]


def test_parse_report_ignores_tables_without_dates_and_amounts():
    assert H.parse_report("<table><tr><td>Regards</td></tr></table>") == []
    assert H.parse_report("") == []


def _rep(d, amt, donor, bank="DAFgiving360"):
    return {"source": "weekly_report", "date": d, "amount": amt, "names": [donor, bank],
            "label": "Weekly donation report", "link": "https://mail.google.com/mail/#all/x"}


def test_report_row_nearest_date_wins():
    """Three $500 Zelle gifts in one week: each credit takes the row nearest its own date."""
    clues = [_rep("2026-10-17", 500.0, "Asha Rao"), _rep("2026-10-21", 500.0, "Kiran Velu"),
             _rep("2026-10-22", 500.0, "Kiran Velu")]
    got = H.clues_for({"donation_id": "D", "date": "2026-10-17", "amount": 500}, clues)
    assert [c["names"][0] for c in got] == ["Asha Rao"]
    got = H.clues_for({"donation_id": "D", "date": "2026-10-23", "amount": 500}, clues)
    assert [c["names"][0] for c in got] == ["Kiran Velu"]


def test_report_two_names_same_day_is_no_answer():
    clues = [_rep("2026-10-21", 500.0, "Asha Rao"), _rep("2026-10-21", 500.0, "Kiran Velu")]
    assert H.clues_for({"donation_id": "D", "date": "2026-10-21", "amount": 500}, clues) == []


def test_amount_and_window_must_fit():
    clues = [_rep("2026-10-01", 500.0, "Asha Rao")]
    assert H.clues_for({"donation_id": "D", "date": "2026-10-01", "amount": 500.01}, clues) == []
    assert H.clues_for({"donation_id": "D", "date": "2026-10-09", "amount": 500}, clues) == []


def _chk(d, amt, rec, payer="Vanguard Charitable", matched=""):
    return {"source": "check_scan", "date": d, "amount": amt, "names": [rec, payer],
            "label": "Cheque scan", "link": "https://drive.google.com/file/d/F/view",
            "matched_donation_id": matched}


def test_cheque_matched_elsewhere_is_not_this_credits():
    c = _chk("2026-05-01", 10000.0, "Asha Rao", matched="OTHER")
    assert H.clues_for({"donation_id": "D", "date": "2026-05-20", "amount": 10000}, [c]) == []
    assert H.clues_for({"donation_id": "OTHER", "date": "2026-05-14", "amount": 10000}, [c]) == [c]


def test_hint_prefers_report_and_reports_disagreement():
    idx = _idx()
    h = H.hint_for([_chk("2026-11-01", 500.0, "Asha Rao"), _rep("2026-11-23", 500.0, "Kiran Velu")], idx)
    assert h["account_id"] == "A-KIRAN" and h["source"] == "weekly_report"
    assert h["others"] == ["Asha Rao"]


def test_hint_bare_name_when_no_account():
    h = H.hint_for([_rep("2026-11-23", 500.0, "Zubin Unknown", "Vanguard Charitable")], _idx())
    assert h["account_id"] == "" and h["name"] == "Zubin Unknown" and h["how"] == "no account yet"
    # a sponsor alone names nobody
    assert H.hint_for([_rep("2026-11-23", 500.0, "", "Fidelity Investment")], _idx()) is None


# ---------------------------------------------------------------- run()
def test_run_writes_hint_only_on_untagged_credits(db, monkeypatch):
    for a in ACCOUNTS:
        webdb.insert("accounts", {k: v for k, v in a.items()})
    for al in ALIASES:
        webdb.insert("donation_aliases", dict(al, contact_id="", added_by="t", added_at=""))
    from datetime import date, timedelta
    d = (date.today() - timedelta(days=10)).isoformat()
    cd = (date.today() - timedelta(days=25)).isoformat()
    base = {"entity": "AF USA", "platform": "Chase", "date": d, "bank_ref": "ONLINE DEPOSIT"}
    webdb.insert("donations", dict(base, donation_id="U1", amount=5000.0, tag_type="Individual"))
    webdb.insert("donations", dict(base, donation_id="T1", amount=5000.0, account_id="A-KIRAN",
                                   tag_type="Individual"))
    webdb.insert("donations", dict(base, donation_id="N1", amount=5000.0, tag_type="Reimbursement"))
    webdb.insert("vo_checks", {"file_id": "F1", "payer": "Vanguard Charitable",
                               "recommender": "The Rao Family Giving", "amount": 5000.0,
                               "check_no": "0001234", "check_date": cd,
                               "scan_link": "https://drive.google.com/file/d/F1/view",
                               "matched_donation_id": ""})
    res = H.run(apply=True, use_gmail=False)
    assert res["stats"]["untagged"] == 1 and res["stats"]["with_account"] == 1
    u = webdb.one("donations", "donation_id", "U1")
    h = json.loads(u["tag_hint"])
    assert h["account_id"] == "A-ASHA" and h["source"] == "check_scan"
    assert h["link"] == "https://drive.google.com/file/d/F1/view" and "cheque #1234" in h["label"]
    assert (u.get("account_id") or "") == ""                   # a suggestion, not a tag
    assert not (webdb.one("donations", "donation_id", "T1").get("tag_hint") or "")
    assert not (webdb.one("donations", "donation_id", "N1").get("tag_hint") or "")


def test_duplicate_scan_of_a_matched_cheque_belongs_to_that_gift(db):
    for i, m in (("F1", "G-OTHER"), ("F2", "")):          # cheque page + cover letter
        webdb.insert("vo_checks", {"file_id": i, "payer": "JPM Giving Fund", "recommender": "Asha Rao",
                                   "amount": 10000.0, "check_no": "0219127", "check_date": "2026-05-01",
                                   "scan_link": "", "matched_donation_id": m})
    clues = H.check_clues()
    assert {c["matched_donation_id"] for c in clues} == {"G-OTHER"}


# ---------------------------------------------------------------- never-a-donor names
def test_never_list_blocks_a_name_that_is_also_an_account():
    """A community foundation the report gives as the bank name, which is also an account,
    resolves to that account until the team lists it."""
    accts = ACCOUNTS + [{"account_id": "A-HCF", "account_name": "Hill County Community Fund",
                         "type": "Foundation"}]
    idx = H.build_index(accts, ALIASES, CONTACTS)
    assert H.resolve_name("Hill County Community Fund", idx)[0] == "A-HCF"
    idx = H.build_index(accts, ALIASES, CONTACTS, ["hill county community fund"])
    assert H.resolve_name("Hill County Community Fund", idx) == ("", "")
    assert H.resolve_name("The Hill County Community Fund, Inc.", idx) == ("", "")
    # a listed name is not offered as a bare "no account yet" name either
    h = H.hint_for([_rep("2026-11-23", 500.0, "", "Hill County Community Fund")], idx)
    assert h is None
    # whole words only: "Hill" alone does not block "Hillary Stone"
    idx = H.build_index(accts, ALIASES, CONTACTS, ["Hill"])
    assert not H.is_intermediary("Hillary Stone", idx["never"])


def test_never_list_seed_save_and_rpc_drop_stale_hints(db, monkeypatch):
    import server
    monkeypatch.setattr(server, "_is_editor", lambda u: u == "ed@x")
    assert H.never_names() == H.NEVER_DEFAULT                     # seeded until first edit
    webdb.insert("donations", {"donation_id": "U1", "entity": "AF USA", "platform": "Chase",
                               "amount": 500.0, "date": "2026-11-23",
                               "tag_hint": json.dumps({"account_id": "A-HCF", "account_name": "Hill County Community Fund",
                                                       "name": "Hill County Community Fund"})})
    webdb.insert("donations", {"donation_id": "U2", "entity": "AF USA", "platform": "Chase",
                               "amount": 900.0, "date": "2026-11-23",
                               "tag_hint": json.dumps({"account_id": "A-ASHA", "account_name": "Asha Rao",
                                                       "name": "Asha Rao"})})
    with pytest.raises(PermissionError):
        H.setDonorHintNever("viewer@x", ["Anything"])
    res = H.setDonorHintNever("ed@x", ["  hill county  community fund ", "Hill County Community Fund", "x"])
    assert res == {"names": ["hill county community fund"], "cleared": 1}   # trimmed, de-duped, too-short dropped
    assert H.getDonorHintNever("ed@x")["names"] == ["hill county community fund"]
    assert not webdb.one("donations", "donation_id", "U1")["tag_hint"]
    assert webdb.one("donations", "donation_id", "U2")["tag_hint"]
    assert H.setDonorHintNever("ed@x", [])["names"] == []                     # emptied stays empty
    assert H.never_names() == []


def test_run_drops_a_hint_whose_evidence_is_gone(db):
    from datetime import date, timedelta
    d = (date.today() - timedelta(days=5)).isoformat()
    webdb.insert("donations", {"donation_id": "U1", "entity": "AF USA", "platform": "Chase",
                               "amount": 500.0, "date": d, "tag_hint": json.dumps({"name": "Old Clue"})})
    res = H.run(apply=True, use_gmail=False)
    assert res["stats"]["cleared"] == 1
    assert not webdb.one("donations", "donation_id", "U1")["tag_hint"]
