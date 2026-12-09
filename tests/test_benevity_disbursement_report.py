"""Benevity ships TWO report layouts, and the importer only understood one.

A staff member uploaded a Benevity USA report on 2026-08-04 and nothing appeared. It was not the report title,
and it was not a duplicate: the parser hunts for the legacy Donations Report header
(`Company,Project,…` under a metadata block) and her file was Benevity's current **Disbursement
Report** — one flat header starting `"Nonprofit Name","Nonprofit ID","Disbursement ID"`. It raised
`Header row not found`, so nothing imported at all. Prod had 0 rows for disbursement `1UWWLZP3Z6`
against 269 other Benevity-USA rows.

The fixture below is her actual file, trimmed to its three real transactions. The arithmetic is the
proof the columns are mapped right: (100+100) + (100+100) + (20+20) less 0.51 in fees is 439.49, which
is exactly the Chase credit that settled it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import benevity_csv_import as B  # noqa: E402

# The uploaded file, verbatim header + its three rows.
DISBURSEMENT = '''"Nonprofit Name","Nonprofit ID","Disbursement ID","Disbursement Date","Bank Date","Bank Reference ID","Payment Method","Disbursement From (Grantor)","Company Name","Corporate / Peer Campaign","Project Name","Project ID","Project External ID","Community Investment Grant Requirements","Transaction ID","Donation Date","Donation Amount","Match Amount","Donation Currency","Foreign Exchange Rate","Cause Support Fee","Merchant Fee","Check Fee","Fee Comment","Donation Frequency","Donation Method","Donation Type","Donor First Name","Donor Last Name","Donor Email","Donor Address","Donor City","Donor State / Province","Donor Zip / Postal Code","Donor Country","Donor Comment"
"AVANTI FELLOWS USA",840-273567586,1UWWLZP3Z6,2026-06-15T00:00:00Z,"Not available","09683705100003840-2026.06.25",EFT,"American Online Giving Foundation, Inc",Google,,"AVANTI FELLOWS USA",E28PRZR9HU,,,7D4J1L46K7,2026-05-11T16:31:03Z,100.00,100.00,USD,,0.00,0.00,0.00,,Recurring,Payroll,"User Donation",Test,Ravi,ravi.test@example.com,"Not shared by donor","Not shared","Not shared",95121,"Not shared by donor",
"AVANTI FELLOWS USA",840-273567586,1UWWLZP3Z6,2026-06-15T00:00:00Z,"Not available","09683705100003840-2026.06.25",EFT,"American Online Giving Foundation, Inc",Google,,"AVANTI FELLOWS USA",E28PRZR9HU,,,7E0B7ZL7VT,2026-05-25T16:55:48Z,100.00,100.00,USD,,0.00,0.00,0.00,,Recurring,Payroll,"User Donation",Test,Ravi,ravi.test@example.com,"Not shared by donor","Not shared","Not shared",95121,"Not shared by donor",
"AVANTI FELLOWS USA",840-273567586,1UWWLZP3Z6,2026-06-15T00:00:00Z,"Not available","09683705100003840-2026.06.25",EFT,"American Online Giving Foundation, Inc",Cisco,,"AVANTI FELLOWS USA",E28PRZR9HU,,,7E7MDBZ5ZX,2026-05-26T11:40:40Z,20.00,20.00,USD,,0.51,0.00,0.00,,Recurring,Donation,Match,Asha,Example,asha.example@cisco.test,"Not shared by donor","Not shared","Not shared",95014,"Not shared by donor",
'''

# The legacy shape, which must keep working untouched.
LEGACY = '''Donations Report
Charity Name,AVANTI FELLOWS USA
Charity ID,840-273567586
Disbursement ID,1LEGACY123
Period Ending,Sat 1 Nov 2025 0:00:00
Currency,USD
Company,Project,Donor First Name,Donor Last Name,Email,Transaction ID,Donation Date,Total Donation to be Acknowledged,Match Amount,Cause Support Fee,Merchant Fee,Currency,Comment,Source,Donation Frequency
Google,AVANTI FELLOWS USA,Ravi,Test,ravi.test@example.com,7OLD00001,10/15/2025,50.00,50.00,1.25,0.00,USD,,Payroll,Recurring
Totals,,,,,,,50.00,50.00,1.25,0.00,,,,
'''


def test_the_disbursement_report_parses_at_all():
    """This raised `Header row not found` and imported nothing."""
    p = B.parse_csv(DISBURSEMENT)
    assert p["disbursement_id"] == "1UWWLZP3Z6"
    assert len(p["rows"]) == 3
    assert p["charity"] == "AVANTI FELLOWS USA"
    assert p["charity_id"] == "840-273567586"
    assert p["currency"] == "USD"


def test_the_amounts_reconcile_to_the_chase_credit():
    """The arithmetic IS the column mapping test: gift and match are separate columns in both layouts,
    and their sum less fees must equal the payout that landed in the bank."""
    p = B.parse_csv(DISBURSEMENT)
    gross = sum(r["amount"] + r["match"] for r in p["rows"])
    fees = sum(r["fees"] for r in p["rows"])
    assert gross == 440.00
    assert round(fees, 2) == 0.51
    assert round(gross - fees, 2) == 439.49          # the 2026-06-25 Chase deposit


def test_the_period_end_is_read_from_the_disbursement_date():
    """It came out BLANK at first: the disbursement date is an ISO instant
    ('2026-06-15T00:00:00Z') and none of _parse_period_end's formats matched, so the reconciler had
    nothing to date the payout by and would have left the donations unlinked to their deposit."""
    assert B.parse_csv(DISBURSEMENT)["period_end"] == "2026-06-15"


def test_the_bank_reference_is_captured():
    """Only this layout carries it, and it is exactly what the Chase reconciler wants. The legacy path
    has no such column and must stay blank rather than inventing one."""
    p = B.parse_csv(DISBURSEMENT)
    assert p["bank_ref"] == "09683705100003840-2026.06.25"
    assert all(r["bank_ref"] == "09683705100003840-2026.06.25" for r in p["rows"])
    assert B.parse_csv(LEGACY)["rows"][0].get("bank_ref", "") == ""


def test_three_fee_columns_are_summed():
    """The Disbursement Report adds a Check Fee on top of Cause Support and Merchant."""
    rows = B.parse_csv(DISBURSEMENT)["rows"]
    cisco = [r for r in rows if r["company"] == "Cisco"][0]
    assert cisco["fees"] == 0.51


def test_not_shared_by_donor_is_not_treated_as_a_name():
    """Benevity writes the literal string when a donor opts out; it must not become an address or a
    surname."""
    rows = B.parse_csv(DISBURSEMENT)["rows"]
    assert all("not shared" not in (r["donor_name"] or "").lower() for r in rows)
    assert all("not shared" not in (r["donor_email"] or "").lower() for r in rows)


def test_the_donor_fields_land_on_the_right_rows():
    rows = B.parse_csv(DISBURSEMENT)["rows"]
    by_txn = {r["txn_id"]: r for r in rows}
    a = by_txn["7D4J1L46K7"]
    assert a["donor_email"] == "ravi.test@example.com" and a["company"] == "Google"
    assert a["date"] == "2026-05-11" and a["year"] == "2026"
    assert a["frequency"] == "Recurring"
    c = by_txn["7E7MDBZ5ZX"]
    assert c["donor_email"] == "asha.example@cisco.test" and c["company"] == "Cisco"


def test_benevity_may_report_the_name_surname_first():
    """Not corrected here, deliberately. Benevity's export puts "Test" in Donor First Name and
    "Ravi" in Donor Last Name, and prod already carries BOTH spellings for him — 64 rows as
    "Ravi Test", 18 as "Test Ravi" — with all 82 tagged to the same account, because the
    match keys on the email. Swapping on a guess would break genuinely surname-first names, so the
    name is passed through and the email does the work."""
    rows = B.parse_csv(DISBURSEMENT)["rows"]
    assert rows[0]["donor_name"] == "Test Ravi"
    assert rows[0]["donor_email"] == "ravi.test@example.com"


def test_the_legacy_report_still_parses():
    p = B.parse_csv(LEGACY)
    assert p["disbursement_id"] == "1LEGACY123"
    assert p["period_end"] == "2025-11-01"
    assert len(p["rows"]) == 1                        # the Totals line is not a donation
    r = p["rows"][0]
    assert r["donor_name"] == "Ravi Test" and r["amount"] == 50.0 and r["match"] == 50.0
    assert r["fees"] == 1.25


def test_an_unrecognised_csv_names_both_layouts():
    """The old message said only 'expected line starting with Company,Project,…', which is what sent
    the uploader looking for a report-title problem instead of the wrong report type."""
    with pytest.raises(ValueError) as e:
        B.parse_csv("Some,Other,File\n1,2,3\n")
    msg = str(e.value)
    assert "Donations Report" in msg and "Disbursement Report" in msg


def test_a_disbursement_report_with_no_data_rows_is_now_refused():
    """This test originally asserted the PERMISSIVE behaviour — empty rows, empty id, no complaint —
    which is precisely the silent-bad-import the guard now prevents. A header with no donations is
    never a real disbursement, so it must fail loudly rather than report success on nothing."""
    header = DISBURSEMENT.split("\n")[0]
    with pytest.raises(ValueError) as e:
        B.parse_csv(header + "\n")
    assert "Disbursement ID" in str(e.value)


def test_the_match_leg_keeps_the_employer_as_the_legal_entity(tmp_path, monkeypatch):
    """The employer must survive onto the Workplace-Match row.

    `match_donation` stashes the employer out of `account_name` FIRST — that is the convention its
    docstring states and the sheet parser follows — then points account_name back at the donor. This
    importer was passing the DONOR in account_name, so the stash captured the donor and wrote
    `company = legal_entity = "Test Ravi"`: Google's match recorded its matching company as the
    employee. The Bank Recon row for the 2026-07-29 payout showed "Test Ravi" in the Legal Entity
    column for all four of his rows.

    Crediting the match to the EMPLOYEE's account is correct and deliberate (the donor-primary model —
    the employer is text only, never the account), so only the employer label was wrong.
    """
    import webdb
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(tmp_path / "t.sqlite"))
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "t.sqlite"), raising=False)
    webdb.ensure_schema()

    B.import_csv(DISBURSEMENT, "d.csv", skip_reconcile=True)
    rows = {d["donation_id"]: d for d in webdb.rows("donations")}
    matches = [d for d in rows.values() if d.get("tag_type") == "Workplace-Match"]
    assert len(matches) == 3
    for m in matches:
        employer = m["company"]
        assert employer in ("Google", "Cisco"), f"employer lost: {employer!r}"
        assert m["legal_entity"] == employer
        # the donor still holds the credit — the whole point of the donor-primary model
        assert m["donor_name"] in ("Test Ravi", "Asha Example")
        assert m["donor_name"] != employer


# ---- a near-miss must FAIL, not import badly -------------------------------------------------
#
# Recognising a header is not the same as understanding the file. Each case below used to parse
# "successfully" and import nothing useful, which is worse than an error: after "it worked" nobody
# looks again, and a $0 donation is harder to spot than a missing one.

_HDR = ('"Disbursement ID","Donation Date","Donation Amount","Match Amount",'
        '"Donor First Name","Donor Last Name"')


def test_a_renamed_amount_column_is_reported_not_zero_filled():
    """A missing column reads as "" and "" is 0.00, so this imported a $0 row."""
    with pytest.raises(ValueError) as e:
        B.parse_csv('"Disbursement ID","Donation Amount","Gift Value","Donor First Name"\n'
                    "1ABC,,50.00,Ravi\n")
    assert "missing" in str(e.value) and "Match Amount" in str(e.value)


def test_a_missing_disbursement_id_value_is_refused():
    """It would have imported under source='csv:' — and the DELETE-then-reinsert is keyed on exactly
    that string, so a second such upload would clear the first one's rows."""
    with pytest.raises(ValueError) as e:
        B.parse_csv(_HDR + "\n,2026-05-11,100.00,0,Ravi,C\n")
    assert "no Disbursement ID value" in str(e.value)


def test_a_header_with_no_rows_is_refused():
    with pytest.raises(ValueError) as e:
        B.parse_csv(_HDR + "\n1ZZZ,,,,,\n")
    assert "no donation rows" in str(e.value) or "worth 0.00" in str(e.value)


def test_a_file_where_everything_is_zero_is_refused():
    with pytest.raises(ValueError) as e:
        B.parse_csv(_HDR + "\n1ZZZ,2026-05-11,0,0,Ravi,C\n")
    assert "worth 0.00" in str(e.value)
    assert "1ZZZ" in str(e.value)                  # names the disbursement it read


def test_a_file_holding_two_disbursements_is_refused():
    """A staff member merged two reports into one CSV (2026-10-02). The id and period came from row one only,
    so both disbursements' gifts filed under the first and linked to one Chase deposit; the second
    credit was left with no donors. One file = one disbursement."""
    with pytest.raises(ValueError) as e:
        B.parse_csv(_HDR + "\n1AAA,2026-08-01,100.00,0,Ravi,C\n1BBB,2026-08-20,20.00,0,Asha,K\n")
    assert "2 disbursements" in str(e.value)
    assert "1AAA" in str(e.value) and "1BBB" in str(e.value)


def test_the_error_says_which_layout_it_read():
    """So the next person knows whether to check the export type or the column names."""
    with pytest.raises(ValueError) as e:
        B.parse_csv(_HDR + "\n1ZZZ,2026-05-11,0,0,Ravi,C\n")
    assert "Disbursement Report" in str(e.value)


def test_the_legacy_layout_gets_the_same_guard():
    """The guard is on the shared exit, not bolted onto the new parser."""
    empty_legacy = ("Donations Report\nDisbursement ID,1LEGACYZ\nCurrency,USD\n"
                    "Company,Project,Donor First Name,Donor Last Name,Email,Transaction ID,"
                    "Donation Date,Total Donation to be Acknowledged,Match Amount,Cause Support Fee,"
                    "Merchant Fee,Currency,Comment,Source,Donation Frequency\n"
                    "Google,AVANTI,Ravi,Test,r@g.test,7X,10/15/2025,0.00,0.00,0,0,USD,,Payroll,One-time\n")
    with pytest.raises(ValueError) as e:
        B.parse_csv(empty_legacy)
    assert "Donations Report" in str(e.value) and "worth 0.00" in str(e.value)


def test_the_two_real_files_still_import():
    """The guard must not reject the reports it exists to accept."""
    p = B.parse_csv(DISBURSEMENT)
    assert p["disbursement_id"] == "1UWWLZP3Z6" and len(p["rows"]) == 3
    assert B.parse_csv(LEGACY)["disbursement_id"] == "1LEGACY123"


def test_a_refusal_reaches_the_uploader_not_an_opaque_ref():
    """/api/rpc shows only apierrors.UserError messages; any other exception becomes "Something
    went wrong (ref …)". Every refusal above was a plain ValueError, so on prod the uploader saw the ref,
    never the reason."""
    import apierrors
    with pytest.raises(apierrors.UserError):
        B.parse_csv(_HDR + "\n1AAA,2026-08-01,100.00,0,Ravi,C\n1BBB,2026-08-20,20.00,0,Asha,K\n")
    with pytest.raises(apierrors.UserError):
        B.parse_csv("not,a,benevity,file\n1,2,3,4\n")
