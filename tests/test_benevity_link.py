"""Benevity gifts link to the bank payment Benevity names on each gift, a gift is counted once
whichever statements list it, and the uploaded file is kept. Statement 1VZEU0Q6H2 (Nov 2026):
paid in three bank payments but hung on the first ($560 of gifts on a $39.49 credit), and five of
its gifts were also imported from the next two statements ($520 counted twice)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import benevity_csv_import as B  # noqa: E402
import benevity_link  # noqa: E402
import gcs_sync  # noqa: E402
import webdb  # noqa: E402
from donations_ingest import reconcile_bank_deposits  # noqa: E402

HDR = ('"Nonprofit Name","Nonprofit ID","Disbursement ID","Disbursement Date","Bank Date","Bank Reference ID",'
       '"Payment Method","Disbursement From (Grantor)","Company Name","Corporate / Peer Campaign","Project Name",'
       '"Project ID","Project External ID","Community Investment Grant Requirements","Transaction ID",'
       '"Donation Date","Donation Amount","Match Amount","Donation Currency","Foreign Exchange Rate",'
       '"Cause Support Fee","Merchant Fee","Check Fee","Fee Comment","Donation Frequency","Donation Method",'
       '"Donation Type","Donor First Name","Donor Last Name","Donor Email","Donor Address","Donor City",'
       '"Donor State / Province","Donor Zip / Postal Code","Donor Country","Donor Comment"')


def _line(disb, period, ref, txn, amt, match, fee="0.00"):
    return (f'"AVANTI FELLOWS USA",840-273567586,{disb},{period}T00:00:00Z,"Not available","{ref}",EFT,'
            f'"American Online Giving Foundation, Inc",Google,,"AVANTI FELLOWS USA",E28PRZR9HU,,,{txn},'
            f'2026-07-20T10:00:00Z,{amt},{match},USD,,{fee},0.00,0.00,,Recurring,Payroll,"User Donation",'
            f'Ravi,Test,ravi.test@example.com,x,x,x,95121,x,')


AUG14, AUG25 = "09961341800000266-2026.08.14", "05015643600003619-2026.08.25"
# The odd statement: one gift paid 14 Aug, one paid 25 Aug (and reported again in its own statement).
ODD = "\n".join([HDR, _line("1VZEU0Q6H2", "2026-08-10", AUG14, "7JHX", "20.00", "20.00", "0.51"),
                 _line("1VZEU0Q6H2", "2026-08-10", AUG25, "7H9R", "100.00", "100.00")]) + "\n"
OWN = "\n".join([HDR, _line("1W5A1A2HMS", "2026-08-17", AUG25, "7H9R", "100.00", "100.00"),
                 _line("1W5A1A2HMS", "2026-08-17", AUG25, "7J5E", "150.00", "150.00")]) + "\n"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    for did, date, amt in (("DEP-0814", "2026-08-14", 39.49), ("DEP-0826", "2026-08-26", 500.0)):
        webdb.insert("donations", {"donation_id": did, "platform": "Chase", "entity": "AF USA",
                                   "date": date, "amount": amt, "tag_type": "Bank-Deposit",
                                   "bank_ref": "ORIG CO NAME:AMER ONLINE GIV1", "source": "stripe_fc"})
    return p


def test_bank_key_reads_benevitys_reference():
    assert benevity_link.bank_key(AUG14)[0] == "09961341800000266"
    assert str(benevity_link.bank_key(AUG14)[1]) == "2026-08-14"
    assert benevity_link.bank_key("ORIG CO NAME:STRIPE") is None


def test_a_second_statement_listing_the_same_gift_does_not_add_it_again(db):
    B.import_csv(OWN, "own.csv", skip_reconcile=True)
    res = B.import_csv(ODD, "odd.csv", skip_reconcile=True)
    assert res["already_imported"] == ["DON-CSV-1W5A1A2HMS-0002", "DON-CSV-1W5A1A2HMS-0002-M"]
    assert res["rows_inserted"] == 2                         # only 7JHX's gift + match
    txns = [d["notes"] for d in webdb.rows("donations") if (d.get("platform") or "").startswith("Benevity")]
    assert sum("txn=7H9R" in n for n in txns) == 2           # one gift leg + one match leg, once


def test_gifts_link_to_the_payment_benevity_names_not_the_first_after_the_period(db):
    B.import_csv(OWN, "own.csv", skip_reconcile=True)
    B.import_csv(ODD, "odd.csv", skip_reconcile=True)
    rows = webdb.rows("donations")
    reconcile_bank_deposits(rows)
    dep = {r["donation_id"]: r.get("bank_deposit_id") for r in rows}
    assert dep["DON-CSV-1VZEU0Q6H2-0002"] == dep["DON-CSV-1VZEU0Q6H2-0002-M"] == "DEP-0814"   # 19.49 + 20
    assert {dep[f"DON-CSV-1W5A1A2HMS-{n}"] for n in ("0002", "0002-M", "0003", "0003-M")} == {"DEP-0826"}


def test_cleanup_keeps_the_copy_from_the_statement_paid_in_one_payment(db):
    # Rows as they were before the importer check: the same gift under both statements.
    B.import_csv(ODD, "odd.csv", skip_reconcile=True)
    with webdb._conn() as c:
        c.execute("UPDATE donations SET notes=REPLACE(notes,'txn=7H9R','txn=ZZZZ')")   # hide from the check
    B.import_csv(OWN, "own.csv", skip_reconcile=True)
    with webdb._conn() as c:
        c.execute("UPDATE donations SET notes=REPLACE(notes,'txn=ZZZZ','txn=7H9R')")
    out = benevity_link.remove_duplicate_gifts()
    assert sorted(out["removed"]) == ["DON-CSV-1VZEU0Q6H2-0003", "DON-CSV-1VZEU0Q6H2-0003-M"]
    assert out["amount"] == 200.0 and out["held_back"] == []
    assert os.path.exists(webdb.DB_PATH + ".pre-benevity-dedupe")
    assert benevity_link.remove_duplicate_gifts()["removed"] == []                  # idempotent


def test_cleanup_never_removes_a_receipted_copy(db):
    B.import_csv(ODD, "odd.csv", skip_reconcile=True)
    with webdb._conn() as c:
        c.execute("UPDATE donations SET notes=REPLACE(notes,'txn=7H9R','txn=ZZZZ')")
    B.import_csv(OWN, "own.csv", skip_reconcile=True)
    with webdb._conn() as c:
        c.execute("UPDATE donations SET notes=REPLACE(notes,'txn=ZZZZ','txn=7H9R')")
        c.execute("UPDATE donations SET receipt_sent_at='2026-09-01' WHERE donation_id='DON-CSV-1VZEU0Q6H2-0003'")
    out = benevity_link.remove_duplicate_gifts()
    assert "DON-CSV-1VZEU0Q6H2-0003" not in out["removed"]
    assert out["held_back"][0]["why"] == "has a receipt"


def test_the_uploaded_file_is_kept(db, monkeypatch):
    saved = {}
    monkeypatch.setattr(gcs_sync, "push_text", lambda path, text, **kw: saved.update({path: text}) or True)
    res = B.import_csv(OWN, "Disbursement Aug.csv", skip_reconcile=True)
    assert res["raw_file"].startswith("imports/benevity/1W5A1A2HMS__")
    assert res["raw_file"].endswith("Disbursement_Aug.csv")
    assert saved[res["raw_file"]] == OWN
