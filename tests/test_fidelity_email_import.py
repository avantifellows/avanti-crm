"""Fidelity Charitable grant reports import themselves from the AF USA mailbox. Fidelity emails a
Grant Details Report per batch of DAF grants, but inside a Microsoft-encrypted envelope, so until
someone opened it and uploaded the CSV the Chase credit sat under "Gifts missing" (the $300 credit
of 28 Oct 2026). fidelity_email_import opens each new report through Microsoft's passcode page
and adds its grants as DAF gifts, insert-only, which the reconcile links to the credit."""
import os
import subprocess
import tempfile
import time

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import fidelity_email_import as FE  # noqa: E402
import gcs_sync  # noqa: E402
import reconcile_only  # noqa: E402
import receipts  # noqa: E402
import webdb  # noqa: E402

HDR = ("Recommended By,Grant Id,ACH Group Id,Effective Date,Grant Amount,Special Purpose,"
       "Giving Account Name,Addressee Name,Acknowledgement Address Line 1,"
       "Acknowledgement Address Line 2,Acknowledgement Address Line 3,Acknowledgement City,"
       "Acknowledgement State,Acknowledgement ZipCode,Acknowledgement Country,Payable To,"
       "Primary Name,Secondary Name,Full Address,Fund Provider Name")


def _csv(*grants):
    lines = [HDR] + [f"Donor,{gid},{ach},{date},{amt},,Test Family Fund,Pat Example,1 Main St,,,"
                     f"Springfield,IL,62701,US,AVANTI FELLOWS USA,Pat Example,,x,Fidelity Charitable"
                     for gid, ach, date, amt in grants]
    return "﻿" + "\r\n".join(lines) + "\r\n"     # Fidelity's files open with a BOM


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    webdb.insert("donations", {"donation_id": "DEP-1028", "platform": "Chase", "entity": "AF USA",
                               "date": "2026-10-28", "amount": 300.0, "tag_type": "Bank-Deposit",
                               "bank_ref": "ORIG CO NAME:FIDELITY INVESTM ORIG ID:1234",
                               "source": "stripe_fc"})
    pushed = {}
    monkeypatch.setattr(gcs_sync, "push_text", lambda k, t, **kw: pushed.setdefault(k, t) and True)
    return pushed


def _row(did):
    return (webdb.rows("donations", "donation_id = ?", (did,)) or [None])[0]


def test_a_report_becomes_a_daf_gift_linked_under_its_chase_credit(db):
    res = FE.import_report(_csv(("G100", "ACH9", "10/28/2026", "300.00")), "4247736",
                           "20261027_273567586_4247736.csv")
    assert res["inserted"] == ["DON-FID-G100"] and res["amount"] == 300.0
    assert res["raw_file"] == "imports/fidelity/4247736__20261027_273567586_4247736.csv"
    assert db[res["raw_file"]].lstrip("﻿").startswith("Recommended By")    # kept as decrypted
    gift = _row("DON-FID-G100")
    assert (gift["platform"], gift["entity"], gift["source"]) == ("Fidelity", "AF USA",
                                                                  "fidelity_email:4247736")
    assert gift["donor_name"] == "Pat Example" and gift["legal_entity"] == "Test Family Fund"
    assert gift["period_end"] == "2026-10-28"
    reconcile_only.run()
    gift = _row("DON-FID-G100")
    assert gift["bank_deposit_id"] == "DEP-1028"
    assert gift["account_id"]                       # its own Individual account, so it can be receipted
    assert receipts.variant_for(gift) == "daf"      # a DAF acknowledgement, not a tax receipt


def test_the_gift_reaches_the_receipts_queue(db):
    import receipt_queue
    FE.import_report(_csv(("G100", "ACH9", "10/28/2026", "300.00")), "4247736", "r.csv")
    reconcile_only.run()
    q = receipt_queue._queue("2026-01-01")["items"]
    hit = [it for s in q.values() for it in s if it["donation_id"] == "DON-FID-G100"]
    assert hit and hit[0]["receipt_variant"] == "daf"


def test_insert_only_a_grant_already_held_is_never_duplicated(db):
    # Uploaded by hand earlier (same DON-FID id), and a legacy sheet row naming its grant.
    webdb.insert("donations", {"donation_id": "DON-FID-G1", "platform": "Fidelity", "amount": 50.0,
                               "notes": "grant=G1 · ach=A", "source": "csv:fidelity:x.csv"})
    webdb.insert("donations", {"donation_id": "DON-SHEET-7", "platform": "Fidelity", "amount": 75.0,
                               "notes": "Fidelity grant_id=G2", "source": "sheet"})
    text = _csv(("G1", "A", "10/01/2026", "50"), ("G2", "A", "10/01/2026", "75"),
                ("G3", "A", "10/01/2026", "25"))
    res = FE.import_report(text, "111", "r.csv")
    assert res["inserted"] == ["DON-FID-G3"]
    assert sorted(res["already_held"]) == ["DON-FID-G1", "DON-FID-G2"]
    assert _row("DON-FID-G1")["source"] == "csv:fidelity:x.csv"      # the upload is left alone
    again = FE.import_report(text, "111", "r.csv")
    assert again["inserted"] == []
    assert FE.done_reports() == {"111"}


def _tagged_credit(did, date, amount, acct, name, **kw):
    webdb.insert("accounts", {"account_id": acct, "account_name": name, "type": "Individual"})
    webdb.insert("donations", dict({"donation_id": did, "platform": "Chase", "entity": "AF USA",
                                    "date": date, "amount": amount, "tag_type": "Individual",
                                    "account_id": acct, "bank_ref": "ORIG CO NAME:FIDELITY INVESTM",
                                    "source": "stripe_fc"}, **kw))


def test_a_credit_tagged_to_the_same_donor_is_adopted_with_its_receipt(db):
    # How Fidelity credits were handled before: the team tagged the credit itself to the donor and
    # receipted it there (the $10,000 of 23 Oct 2026, AFU-DAF-2026-0008). The reconcile never moves
    # a donor-tagged credit under a platform, so a gift added beside it would count twice.
    _tagged_credit("DEP-1023", "2026-10-23", 10000.0, "ACC-IND-PAT", "Pat Example",
                   receipt_no="AFU-DAF-2026-0008", receipt_link="https://drive/x", receipt_type="daf")
    res = FE.import_report(_csv(("G7", "ACH7", "10/22/2026", "10000")), "4238255", "r.csv")
    assert res["inserted"] == ["DON-FID-G7"] and res["adopted"][0]["credit"] == "DEP-1023"
    gift, credit = _row("DON-FID-G7"), _row("DEP-1023")
    assert gift["account_id"] == "ACC-IND-PAT"                       # the team's tag kept
    assert (gift["receipt_no"], gift["receipt_link"]) == ("AFU-DAF-2026-0008", "https://drive/x")
    assert (credit["account_id"], credit["tag_type"], credit["receipt_no"]) == ("", "Bank-Deposit", "")
    reconcile_only.run()
    assert _row("DON-FID-G7")["bank_deposit_id"] == "DEP-1023"
    giving = webdb.rows("donations", "account_id = 'ACC-IND-PAT'")
    assert [g["donation_id"] for g in giving] == ["DON-FID-G7"]     # counted once


def test_a_credit_tagged_to_someone_else_is_left_alone_and_reported(db):
    _tagged_credit("DEP-1023", "2026-10-23", 10000.0, "ACC-IND-Q", "Quinn Other")
    res = FE.import_report(_csv(("G7", "ACH7", "10/22/2026", "6000"), ("G8", "ACH7", "10/22/2026", "4000"),
                                ("G100", "ACH9", "10/28/2026", "300.00")), "4238255", "r.csv")
    assert res["on_tagged_credit"] == [{"credit": "DEP-1023", "account_id": "ACC-IND-Q",
                                        "grants": ["DON-FID-G7", "DON-FID-G8"]}]
    assert res["inserted"] == ["DON-FID-G100"]      # its credit (DEP-1028) is untagged: a normal gift
    assert _row("DON-FID-G7") is None and _row("DEP-1023")["account_id"] == "ACC-IND-Q"
    assert FE.done_reports() == {"4238255"}


def test_a_file_that_is_not_a_grant_csv_fails_loudly(db):
    with pytest.raises(ValueError):
        FE.import_report("<html>Sign in</html>", "9", "x.csv")


# ------------------------------------------------------------------ the mailbox + portal path
class _Exec:
    def __init__(self, v):
        self.v = v

    def execute(self, **kw):
        return self.v() if callable(self.v) else self.v


def _b64(s):
    import base64
    return base64.urlsafe_b64encode(s.encode()).decode()


class _Gmail:
    """Two Grant Details Report stubs (one already read) and Microsoft's passcode emails."""
    def __init__(self):
        self.reports = {"m1": "4238255", "m2": "4247736"}
        self.passcodes = []

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, userId, q, **kw):
        if "fcgf@fmr.com" in q:
            return _Exec({"messages": [{"id": k} for k in self.reports]})
        return _Exec(lambda: {"messages": [{"id": m} for m in reversed(self.passcodes)]})

    def get(self, userId, id, format, **kw):
        if id in self.reports:
            stub = (f'<a href="https://outlook.office365.com/Encryption/retrieve.ashx?'
                    f'messageid=x&amp;r={self.reports[id]}">Read the message</a>')
            return _Exec({"payload": {
                "headers": [{"name": "Subject", "value": f"FIDELITYSECURE: 273567586"
                             f"({self.reports[id]}) Fidelity Charitable Grant Details Report"},
                            {"name": "Date", "value": "Tue, 27 Oct 2026"}],
                "mimeType": "multipart/related",
                "parts": [{"mimeType": "text/html", "body": {"data": _b64(stub)}}]}})
        return _Exec({"internalDate": str(int(time.time() * 1000)), "payload": {
            "mimeType": "text/plain",
            "body": {"data": _b64(f"Here is your one-time passcode {id[-8:]} to view the message.")}}})


class _Resp:
    def __init__(self, url="", json=None, content=b"", status=200):
        self.url, self._json, self.content, self.status_code = url, json, content, status

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _portal(gmail, csv_text, calls, verify_status=200):
    class Session:
        def __init__(self):
            self.headers = {}

        def get(self, url, **kw):
            calls.append(("GET", url.split("?")[0].rsplit("/", 2)[-2:]))
            if "retrieve.ashx" in url:
                return _Resp("https://outlook.office365.com/encryption/Login?itemID=E4E_M_1"
                             "&anchorMailbox=x%40fmr.com&senderemailaddress=fcgf%40fmr.com")
            if "/mail/" in url:
                return _Resp(json={"attachments": [{"id": "ATT1", "name": "20261027_r.csv"},
                                                   {"id": "IMG", "name": "logo.png"}]})
            return _Resp(content=csv_text.encode())

        def post(self, url, headers=None, **kw):
            calls.append(("POST", url.rsplit("/", 3)[-3:], dict(headers or {})))
            if "/otp/Send/" in url:
                gmail.passcodes.append(f"pc{len(gmail.passcodes)}-12345678")
                return _Resp()
            return _Resp(status=verify_status)
    return Session


@pytest.fixture
def mailbox(db, monkeypatch):
    import requests
    g, calls = _Gmail(), []
    monkeypatch.setattr(FE, "_gmail", lambda: g)
    monkeypatch.setattr(FE.time, "sleep", lambda s: None)
    monkeypatch.setattr(requests, "Session",
                        _portal(g, _csv(("G100", "ACH9", "10/28/2026", "300.00")), calls))
    webdb.log("donations", "fidelity-report:4238255", FE.DONE_ACTION, "earlier", "system")
    return g, calls, monkeypatch


def test_run_reads_only_new_reports_through_the_passcode_page(mailbox):
    g, calls, _ = mailbox
    res = FE.run(reconcile=True)
    assert res["reports"] == 2 and res["already_read"] == 1 and res["inserted"] == 1
    assert not res["errors"] and "error" not in res
    assert _row("DON-FID-G100")["bank_deposit_id"] == "DEP-1028"
    sends = [c for c in calls if c[0] == "POST" and "Send" in c[1]]
    verify = [c for c in calls if c[0] == "POST" and "verify" in c[1]]
    assert len(sends) == 1                                    # one passcode email, for the new report
    assert verify[0][2]["x-ms-e4e-otp-enteredpasscode"] == "12345678"   # read from the mailbox
    assert FE.done_reports() == {"4238255", "4247736"}
    assert FE.run()["inserted"] == 0 and len([c for c in calls if "Send" in str(c)]) == 1


def test_one_report_per_run_the_rest_wait_without_failing(mailbox):
    # 6 Nov 2026: in a run that opened two reports, the second passcode never arrived and the
    # report failed though nothing was wrong. One per run; the next run takes the next one.
    g, calls, _ = mailbox
    g.reports["m3"] = "4250000"
    res = FE.run()
    assert [x["report_no"] for x in res["imported"]] == ["4247736"]        # oldest first
    assert res["waiting"] == 1 and not res["errors"] and "error" not in res
    assert len([c for c in calls if "Send" in str(c)]) == 1
    res = FE.run()
    assert [x["report_no"] for x in res["imported"]] == ["4250000"] and res["waiting"] == 0
    assert FE.done_reports() == {"4238255", "4247736", "4250000"}


def test_a_report_that_cannot_be_opened_is_reported_not_hidden(mailbox):
    g, calls, mp = mailbox
    import requests
    mp.setattr(requests, "Session", _portal(g, "", calls, verify_status=403))
    res = FE.run()
    assert res["inserted"] == 0 and res["errors"][0]["report_no"] == "4247736"
    assert "could not be read" in res["error"] and "HTTP 403" in res["error"]
    assert "4247736" not in FE.done_reports()                 # tried again next run


def test_staging_never_sends_passcode_emails(mailbox, monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "staging")
    assert "skipped" in FE.run()
    assert mailbox[1] == []


def test_runs_last_in_the_money_chain_and_is_executable():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    steps = [ln.split()[1] for ln in open(os.path.join(root, "vm/cron/chains/money.sh"))
             if ln.startswith(("run_step ", "fenced "))]
    assert steps[-1] == "fidelity" and steps.index("reconcile") < steps.index("fidelity")
    mode = subprocess.run(["git", "ls-files", "-s", "vm/cron/tasks/fidelity_pull.sh"], cwd=root,
                          capture_output=True, text=True).stdout.split()[:1]
    assert mode == ["100755"]                       # deploy keeps git's mode; 644 = cron dies silently


def test_a_tagged_employer_match_survives_the_reconcile(db):
    # Fidelity's Giving Marketplace pays an employer's match as its own credit and names nobody, so
    # the team tags the credit to the employee. Every reconcile turned it back into a Bank-Deposit
    # and the match left the donor's giving (found Dec 2026).
    _tagged_credit("DEP-WM", "2026-01-14", 2000.0, "ACC-IND-PAT", "Pat Example",
                   tag_type="Workplace-Match", company="Example Corp", bank_ref="Fidelity Grant")
    # A grant dated just before it must not claim it either.
    webdb.insert("donations", {"donation_id": "DON-FID-OTHER", "platform": "Fidelity", "entity": "AF USA",
                               "date": "2026-01-12", "period_end": "2026-01-12", "amount": 75.0,
                               "tag_type": "Individual", "account_id": "ACC-IND-Q", "source": "x"})
    reconcile_only.run()
    row = _row("DEP-WM")
    assert (row["tag_type"], row["account_id"]) == ("Workplace-Match", "ACC-IND-PAT")
    assert _row("DON-FID-OTHER")["bank_deposit_id"] != "DEP-WM"


def test_an_untagged_fidelity_credit_is_still_a_deposit(db):
    webdb.insert("donations", {"donation_id": "DEP-X", "platform": "Chase", "entity": "AF USA",
                               "date": "2026-01-14", "amount": 2000.0, "tag_type": "Individual",
                               "bank_ref": "Fidelity Grant", "source": "stripe_fc"})
    reconcile_only.run()
    assert _row("DEP-X")["tag_type"] == "Bank-Deposit"


def test_a_report_for_a_credit_tagged_as_a_match_stays_a_match(db):
    _tagged_credit("DEP-WM", "2026-10-23", 10000.0, "ACC-IND-PAT", "Pat Example",
                   tag_type="Workplace-Match", company="Example Corp")
    res = FE.import_report(_csv(("G7", "ACH7", "10/22/2026", "10000")), "4238255", "r.csv")
    assert res["adopted"][0]["credit"] == "DEP-WM"
    reconcile_only.run()
    giving = webdb.rows("donations", "account_id = 'ACC-IND-PAT'")
    assert [(g["donation_id"], g["tag_type"], g["company"]) for g in giving] == [
        ("DON-FID-G7", "Workplace-Match", "Example Corp")]      # counted once, still a match


def test_a_withheld_donor_keeps_the_funds_name_in_the_notes(db):
    text = _csv(("G9", "ACH9", "12/16/2026", "100")).replace(",Test Family Fund,Pat Example,", ",Test Family Fund, ,")
    FE.import_report(text, "999", "r.csv")
    gift = _row("DON-FID-G9")
    assert gift["account_name"] == "Anonymous (AF USA)" and gift["donor_name"] == ""
    assert "Donor name withheld; fund: Test Family Fund" in gift["notes"]
