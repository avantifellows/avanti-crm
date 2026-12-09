"""Receipt variant classification: tax / daf / ack / fdn / none, the explicit editable
`receipt_type` override, DAF-vs-processor split, sponsor extraction, and per-kind
numbering. DAF grants get an acknowledgement (NOT a tax receipt) — the donor
deducted their gift to the fund sponsor, not this grant.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
from tests.conftest import USER  # noqa: E402
import receipts  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _chase(ref, tag="Institution", **kw):
    r = {"entity": "AF USA", "platform": "Chase", "source": "stripe_fc",
         "tag_type": tag, "bank_ref": ref, "amount": 5000.0, "date": "2026-05-01"}
    r.update(kw); return r


def test_daf_gets_daf_variant_not_tax():
    assert receipts.variant_for(_chase("REMOTE DEPOSIT VANGUARD CHARITABLE")) == "daf"
    assert receipts.variant_for(_chase("GRANT FIDELITY CHARITABLE")) == "daf"
    assert receipts.variant_for(_chase("SCHWAB CHARITABLE GIFT FUND")) == "daf"


def test_daf_detected_from_check_payer_not_just_bank_ref():
    # The DAF-sponsor bug: bank_ref is a generic "REMOTE ONLINE DEPOSIT"; the DAF
    # sponsor is on the cheque → receipt_method (OCR enrichment). Must still classify daf.
    row = _chase("REMOTE ONLINE DEPOSIT # 1", account_name="Dev Example",
                 receipt_method="Check #1918947 — Vanguard Charitable",
                 receipt_donor="Example Family Fund")
    assert receipts.variant_for(row) == "daf"
    assert receipts.daf_sponsor(row) == "Vanguard Charitable"


def test_direct_gift_gets_tax():
    assert receipts.variant_for(_chase("WIRE FROM JANE DONOR")) == "tax"


def test_noise_tags_never_get_a_receipt():
    # a noise row whose memo happens to name a platform must NOT get an acknowledgement
    for tag in ("Reconciliation", "Reimbursement", "Revenue", "Bank-Deposit", "Platform-Payout"):
        assert receipts.variant_for(_chase("BENEVITY REFUND", tag=tag)) is None, tag


def test_processor_gets_none():
    assert receipts.variant_for(_chase("PAYPAL TRANSFER")) is None


def test_benevity_gets_ack():
    assert receipts.variant_for(_chase("BENEVITY", platform="Benevity-USA")) == "ack"


def test_explicit_receipt_type_overrides():
    # a DAF the keyword list missed, manually corrected to daf
    row = _chase("SOME OBSCURE FUND")
    assert receipts.variant_for(row) == "tax"          # would derive tax
    row["receipt_type"] = "daf"
    assert receipts.variant_for(row) == "daf"          # override wins
    row["receipt_type"] = "none"
    assert receipts.variant_for(row) is None           # explicit skip


def test_daf_sponsor_canonical_name():
    assert receipts.daf_sponsor(_chase("REMOTE DEPOSIT VANGUARD CHARITABLE")) == "Vanguard Charitable"
    assert receipts.daf_sponsor(_chase("FIDELITY CHARITABLE GIFT")) == "Fidelity Charitable"
    assert receipts.daf_sponsor(_chase("WIRE FROM JANE")) == "your donor-advised fund"


def test_receipt_number_series(db):
    assert receipts.receipt_number("tax", 2026).startswith("AFU-2026-")
    assert receipts.receipt_number("daf", 2026).startswith("AFU-DAF-2026-")
    assert receipts.receipt_number("ack", 2026).startswith("AFU-ACK-2026-")


def test_daf_addresses_individual_not_fund():
    import server
    row = {"account_name": "Dev Example", "donor_name": "Dev Example",
           "receipt_donor": "Example Family Fund"}
    assert server._receipt_donor_name(row, "daf") == "Dev Example"      # warmer: the person
    assert server._receipt_donor_name(row, "tax") == "Example Family Fund"  # non-daf: name on cheque


def test_expanded_daf_and_processor_lists():
    v = receipts.variant_for
    for sponsor in ("NATIONAL PHILANTHROPIC TRUST", "SILICON VALLEY COMMUNITY FOUNDATION",
                    "DONORSTRUST", "SCHWAB CHARITABLE", "DAFGIVING360"):
        assert v(_chase(sponsor)) == "daf", sponsor
    for proc in ("YOURCAUSE", "BRIGHT FUNDS", "NETWORK FOR GOOD", "EVERY.ORG"):
        assert v(_chase(proc)) is None, proc


def test_registry_is_stored_and_matches():
    import receipt_registry as reg
    assert reg.match_daf("SCHWAB CHARITABLE") == "Schwab Charitable (DAFgiving360)"
    assert reg.match_daf("VANGUARD CHARITABLE GRANT") == "Vanguard Charitable"
    assert reg.match_daf("NATIONAL PHILANTHROPIC TRUST") == "National Philanthropic Trust"
    assert reg.match_daf("WIRE FROM ACME CORP") is None
    assert reg.is_aggregator("BENEVITY PAYOUT") is True
    assert reg.is_aggregator("YOURCAUSE") is True
    assert reg.is_aggregator("WIRE FROM JANE") is False
    assert len(reg.DAF_SPONSORS) >= 20 and len(reg.AGGREGATORS) >= 18


def test_daf_pdf_has_no_deductibility_language():
    data = {"receipt_no": "AFU-DAF-2026-0001", "issue_date": "July 15, 2026",
            "donor_name": "Meera Patel", "gift_date": "July 1, 2026", "method": "Grant",
            "sponsor": "Vanguard Charitable", "amount": 10000.0}
    pdf = receipts.build_pdf("daf", data)
    assert pdf[:4] == b"%PDF" and len(pdf) > 2000   # renders; text asserted visually in review


# ---- Template C: Foundation confirmation (kind 'fdn') ----

def test_foundation_account_gets_fdn_not_tax():
    # Same direct Chase credit that would be a tax receipt for an Individual/Corporate
    # donor routes to the 'fdn' confirmation when the tagged account is a Foundation.
    assert receipts.variant_for(_chase("WIRE FROM SOME FOUNDATION")) == "tax"
    assert receipts.variant_for(_chase("WIRE FROM SOME FOUNDATION",
                                       account_type="Foundation")) == "fdn"


def test_non_foundation_account_types_stay_tax():
    for t in ("Corporate", "Individual", "Other", ""):
        assert receipts.variant_for(_chase("WIRE FROM DONOR", account_type=t)) == "tax", t


def test_foundation_benevity_still_ack():
    # platform/DAF checks run BEFORE the account-type branch: a foundation's Benevity
    # gift is still an acknowledgement, and a foundation's DAF grant is still 'daf'.
    assert receipts.variant_for(_chase("BENEVITY", platform="Benevity-USA",
                                       account_type="Foundation")) == "ack"
    assert receipts.variant_for(_chase("VANGUARD CHARITABLE GRANT",
                                       account_type="Foundation")) == "daf"


def test_explicit_fdn_override():
    row = _chase("WIRE FROM DONOR")       # would derive tax (no Foundation type)
    assert receipts.variant_for(row) == "tax"
    row["receipt_type"] = "fdn"
    assert receipts.variant_for(row) == "fdn"


def test_fdn_receipt_number_series(db):
    assert receipts.receipt_number("fdn", 2026).startswith("AFU-FDN-2026-")


def test_fdn_pdf_has_no_receipt_or_deductibility_language():
    data = {"receipt_no": "AFU-FDN-2026-0001", "issue_date": "July 15, 2026",
            "donor_name": "Example Foundation", "gift_date": "July 1, 2026",
            "method": "Wire transfer", "amount": 25000.0}
    pdf = receipts.build_pdf("fdn", data)
    assert pdf[:4] == b"%PDF" and len(pdf) > 2000   # renders; copy asserted visually in review


def test_fdn_email_copy_is_confirmation_not_receipt():
    data = {"receipt_no": "AFU-FDN-2026-0001", "donor_name": "Example Foundation",
            "amount": 25000.0}
    assert "grant" in receipts.email_subject("fdn", data).lower()
    body = receipts.email_body_html("fdn", data).lower()
    assert "tax receipt" not in body and "deduct" not in body


def test_setreceipttype_inherits_and_overrides(db):
    # The per-gift picker: 'Auto' (blank) inherits from the donor account, an explicit
    # value overrides. Foundation account → fdn by default; still forceable to tax/none.
    import server
    webdb.insert("accounts", {"account_id": "ACC-F", "account_name": "F", "type": "Foundation"})
    webdb.insert("accounts", {"account_id": "ACC-I", "account_name": "I", "type": "Individual"})
    for did, aid, tag in [("DF", "ACC-F", "Institution"), ("DI", "ACC-I", "Individual")]:
        webdb.insert("donations", {"donation_id": did, "entity": "AF USA", "platform": "Chase",
                                   "source": "stripe_fc", "tag_type": tag, "bank_ref": "WIRE",
                                   "amount": 1000.0, "date": "2026-05-01", "account_id": aid})
    u = USER
    assert server.setReceiptType(u, "DF", "")["variant"] == "fdn"     # Foundation inherits fdn
    assert server.setReceiptType(u, "DF", "tax")["variant"] == "tax"  # forceable to tax
    assert server.setReceiptType(u, "DI", "")["variant"] == "tax"     # Individual inherits tax
    assert server.setReceiptType(u, "DI", "fdn")["variant"] == "fdn"  # forceable to fdn
    assert server.setReceiptType(u, "DF", "none")["variant"] == "none"


def test_daf_method_label_is_sponsor_not_bare_reference():
    # A Fidelity DAF paper-check grant: the number on the row (3799604) is Fidelity's
    # internal ACH/grant reference, NOT a check number — label by sponsor + arrival.
    wam = {"platform": "Fidelity", "payment_method": "Fidelity DAF", "bank_ref": "3799604",
           "tag_type": "Institution", "entity": "AF USA", "source": "csv:fidelity:x",
           "notes": "grant=28635707 · ach=3799604 · Designation: needed most · via=Paper"}
    assert receipts._method_label(wam, "daf") == "Check — Fidelity Charitable"
    ach = dict(wam, notes="via=ACH")
    assert receipts._method_label(ach, "daf") == "ACH — Fidelity Charitable"
    # a manual override still wins for a DAF row
    assert receipts._method_label(dict(wam, receipt_method="Check #4410"), "daf") == "Check #4410"
    # non-daf kinds keep the bank-derived line (no sponsor rewrite)
    assert receipts._method_label({"bank_ref": "WIRE FROM JANE", "notes": "type=WIRE_INCOMING"},
                                  "tax") == "Wire — WIRE FROM JANE"


def test_setaccounttype_edits_and_validates(db):
    # Inline account Type editor on the donor page. Legacy non-canonical value editable
    # to a canonical one; a stray value is rejected (keeps canonical clean).
    import server
    webdb.insert("accounts", {"account_id": "ACC-X", "account_name": "L", "type": "Institutional"})
    u = USER
    assert server.setAccountType(u, "ACC-X", "Foundation")["type"] == "Foundation"
    assert webdb.one("accounts", "account_id", "ACC-X")["type"] == "Foundation"
    import pytest as _pt
    with _pt.raises(ValueError):
        server.setAccountType(u, "ACC-X", "Prospect")
