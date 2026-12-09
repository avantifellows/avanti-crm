"""AF India 80G receipts → donations (india_80g_receipts.py).

The cases that matter, each a way this could quietly get money wrong:
  * the parser reads the fields it needs and nothing else (no PAN, no address);
  * a Razorpay gift's receipt is stamped on the Razorpay row, never added as a second gift;
  * a receipt already imported is not inserted again (the key is the receipt number);
  * a donor with no grant for the year is flagged — the case that hid two donors in Nov 2026;
  * the audited backfill skips a year that receipts already cover.
"""
import webdb

import india_80g_receipts as m
import india_donor_backfill

RECEIPT = """AVANTI FELLOWS
Non Profit Organisation u/s 80G (5)(vi) of the Income Tax Act, 1961
DONATION RECEIPT
Receipt No. : AF027/26-27 Date : 07.07.2026
Received with thanks from : Asha Rao________________________________
PAN of Donor : ABCDE1234F
Address : 12 Some Road, Mumbai
Amount : Rs. 2,00,000/-_______________________________
By Cash/Cheque/Bank Transfer : No. __IMPS______________________________Date : 06-07-2026______
Purpose of Donation : General Fund_______________________________________________
"""


def test_parse_reads_the_receipt_and_nothing_private():
    r = m.parse_receipt(RECEIPT)
    assert r["receipt_no"] == "AF027/26-27"
    assert r["fy"] == 2027
    assert r["date"] == "2026-07-06"          # the payment date, not the receipt's
    assert r["issued"] == "2026-07-07"
    assert r["donor"] == "Asha Rao"
    assert r["amount"] == 200000.0
    assert r["mode"] == "IMPS"
    assert r["purpose"] == "General Fund"
    assert not r["is_rp"]
    assert "ABCDE1234F" not in repr(r) and "Some Road" not in repr(r)


def test_not_a_receipt():
    assert m.parse_receipt("Utilisation certificate for FY 2026-27") is None


def test_receipt_numbers_normalise():
    assert m.receipt_key("AF 27", "26", "27") == "AF027/26-27"
    assert m.receipt_key("AF-RP3", "26", "27") == "AF-RP003/26-27"
    assert m.canonical_filename("AF027/26-27") == "AF027 2026-27.pdf"
    assert m.canonical_filename("AF-RP003/26-27") == "AF-RP003 2026-27.pdf"


def test_numbering_gaps():
    rs = {"AF001/26-27": {"fy": 2027, "is_rp": False},
          "AF004/26-27": {"fy": 2027, "is_rp": False},
          "AF-RP009/26-27": {"fy": 2027, "is_rp": True}}
    assert m.numbering_gaps(rs) == {2027: ["AF002", "AF003"]}


def test_company_name_fallback_needs_exactly_one_candidate():
    accts = [{"account_id": "A1", "account_name": "Northwind", "archived": ""},
             {"account_id": "A2", "account_name": "Acme Insurance Limited", "archived": ""},
             {"account_id": "A3", "account_name": "Acme Motors", "archived": ""},
             {"account_id": "A4", "account_name": "Acme Trust", "archived": ""}]
    assert m._fallback_account("Northwind Analytics Limited", accts) == "A1"
    assert m._fallback_account("Acme General Insurance Company Limited", accts) == "A2"
    assert m._fallback_account("Acme Group", accts) == ""      # ambiguous → a person decides


def _seed():
    with webdb._conn() as c:
        c.execute("DELETE FROM donations")
        c.execute("DELETE FROM grants")
        c.execute("DELETE FROM accounts")
        c.executemany("INSERT INTO accounts(account_id, account_name, type, archived) VALUES (?,?,?,'')",
                      [("ACC-AR", "Asha Rao", "Individual"),
                       ("ACC-RJ", "Ravi Test", "Individual"),
                       ("ACC-VK", "Meera Iyer", "Individual")])
        c.execute("INSERT INTO grants(grant_id, account, fy27_amount, archived) "
                  "VALUES ('G1', 'Meera Iyer', '400000', '')")
        c.execute("INSERT INTO donations(donation_id, platform, entity, currency, date, amount, "
                  "account_id, receipt_no) VALUES ('DON-RAZORPAY-x', 'Razorpay', 'AF India', 'INR', "
                  "'2026-07-03', 10000, 'ACC-RJ', '')")


def _r(no, donor, amount, d, aid):
    r = m.parse_receipt(RECEIPT)
    r.update(receipt_no=no, donor=donor, amount=amount, date=d, account_id=aid,
             contact_id="", how="matcher", is_rp="-RP" in no)
    return r


def test_plan_stamps_razorpay_and_flags_missing_grant():
    _seed()
    rs = {"AF-RP004/26-27": _r("AF-RP004/26-27", "Ravi Test", 10000, "2026-07-06", "ACC-RJ"),
          "AF027/26-27": _r("AF027/26-27", "Asha Rao", 200000, "2026-07-06", "ACC-AR"),
          "AF028/26-27": _r("AF028/26-27", "Meera Iyer", 25000, "2026-07-08", "ACC-VK")}
    p = m.plan(rs)
    assert [did for did, _ in p["stamp"]] == ["DON-RAZORPAY-x"]        # not a second gift
    assert {row["receipt_no"] for row in p["insert"]} == {"AF027/26-27", "AF028/26-27"}
    assert [r["receipt_no"] for r in p["no_grant"]] == ["AF027/26-27"]  # Meera has a grant
    row = next(x for x in p["insert"] if x["receipt_no"] == "AF027/26-27")
    assert row["platform"] == "80G Receipts" and row["entity"] == "AF India"
    assert row["tag_type"] == "Individual" and row["account_id"] == "ACC-AR"


def test_rerun_inserts_nothing():
    _seed()
    rs = {"AF027/26-27": _r("AF027/26-27", "Asha Rao", 200000, "2026-07-06", "ACC-AR")}
    row = m.plan(rs)["insert"][0]
    with webdb._conn() as c:
        cols = {x[1] for x in c.execute("PRAGMA table_info(donations)")}
        row = {k: v for k, v in row.items() if k in cols}
        c.execute(f"INSERT INTO donations({','.join(row)}) VALUES({','.join('?' * len(row))})",
                  list(row.values()))
    p = m.plan(rs)
    assert p["insert"] == [] and len(p["unchanged"]) == 1


def test_unmatched_receipt_is_written_without_an_account():
    _seed()
    rs = {"AF051/26-27": _r("AF051/26-27", "Someone Else", 500000, "2026-10-16", "")}
    p = m.plan(rs)
    assert p["insert"][0]["account_id"] == "" and p["insert"][0]["tag_type"] == ""
    assert [r["receipt_no"] for r in p["no_account"]] == ["AF051/26-27"]



def test_unmatched_receipt_shows_as_no_donor_yet_on_bank_recon():
    """An AF India gift with no donor is work (untagged); one with a donor is done (india)."""
    import server
    _seed()
    rs = {"AF051/26-27": _r("AF051/26-27", "Someone Else", 500000, "2026-10-16", ""),
          "AF027/26-27": _r("AF027/26-27", "Asha Rao", 200000, "2026-07-06", "ACC-AR")}
    with webdb._conn() as c:
        cols = {x[1] for x in c.execute("PRAGMA table_info(donations)")}
        for row in m.plan(rs)["insert"]:
            row = {k: v for k, v in row.items() if k in cols}
            c.execute(f"INSERT INTO donations({','.join(row)}) VALUES({','.join('?' * len(row))})",
                      list(row.values()))
    tab = next(p for p in server.getBankRecon("u", entity="AF India")["platforms"]
               if p["platform"] == m.PLATFORM)
    by_no = {t["donor_name"]: t["status"] for t in tab["transactions"]}
    assert by_no == {"Someone Else": "untagged", "Asha Rao": "india"}
    assert tab["untagged"] == 1 and tab["india"] == 1


def test_audited_backfill_skips_a_receipted_year():
    _seed()
    with webdb._conn() as c:
        c.execute("INSERT INTO donations(donation_id, platform, entity, currency, date, amount, "
                  "account_id) VALUES ('DON-80G-AF027-26-27', '80G Receipts', 'AF India', 'INR', "
                  "'2026-07-06', 200000, 'ACC-AR')")
    row = {"mint_name": "Asha Rao", "acct_type": "Individual", "account_id": "ACC-AR",
           "fy": "FY27", "date": "2027-03-31", "amount_inr": "200000",
           "audited_name": "Asha Rao", "source_file": "x.csv", "is_corpus": ""}
    _, dons, errors = india_donor_backfill.plan([row])
    assert dons == []
    assert errors == []
    assert india_donor_backfill._fy_end("2026-07-06") == 2027
    assert india_donor_backfill._fy_end("2027-03-31") == 2027


def test_generic_words_never_match_on_their_own():
    accts = [{"account_id": "LT", "account_name": "Example Foundation", "archived": ""},
             {"account_id": "SF", "account_name": "Sample Foundation", "archived": ""},
             {"account_id": "MSE", "account_name": "Michael & Susan Lakewood Foundation", "archived": ""},
             {"account_id": "IE", "account_name": "Samplecorp", "archived": ""}]
    assert m._fallback_account("Northern State Bank Foundation", accts) == ""   # not L&T
    assert m._fallback_account("Northwind & Co Foundation", accts) == ""
    assert m._fallback_account("Michael and Susan Lakewood Foundation", accts) == "MSE"
    assert m._fallback_account("SAMPLE CORP (India) Limited", accts) == "IE"
    accts.append({"account_id": "TBF", "account_name": "The Demo Foundation", "archived": ""})
    assert m._fallback_account("The Northwind Consulting Group", accts) == ""     # a firm ≠ a foundation


def test_fy_comes_from_the_payment_date_not_the_number():
    r = m.parse_receipt(RECEIPT.replace("AF027/26-27", "AF011/25-26"))
    assert r["receipt_no"] == "AF011/25-26" and r["series_fy"] == 2026 and r["fy"] == 2027


def test_account_name_beats_the_employer_on_the_contact():
    """Asha Shah's contact sits on Acme Electronics; her own receipt belongs to her own account."""
    _seed()
    with webdb._conn() as c:
        c.execute("INSERT INTO accounts(account_id, account_name, type, archived) "
                  "VALUES ('ACC-SV', 'Asha Shah', 'Individual', ''), ('ACC-DX', 'Acme Electronics', 'Corporate', '')")
        c.execute("DELETE FROM contacts WHERE contact_id = 'C-SV'")
        c.execute("INSERT INTO contacts(contact_id, full_name, account, archived) "
                  "VALUES ('C-SV', 'Asha Shah', 'Acme Electronics', '')")
    rs = {"AF013/26-27": {"donor": "Asha Shah"}}
    m.match(rs)
    assert rs["AF013/26-27"]["account_id"] == "ACC-SV"


def test_rp_receipt_finds_its_gift_across_duplicate_accounts():
    rzp = [{"donation_id": "D1", "amount": 160000, "date": "2026-09-07", "account_id": "ACC-DUP2"}]
    r = {"amount": 160000.0, "date": "2026-09-09", "account_id": "ACC-DUP1"}
    assert m._razorpay_row(r, rzp)["donation_id"] == "D1"
    rzp.append({"donation_id": "D2", "amount": 160000, "date": "2026-09-10", "account_id": "ACC-X"})
    assert m._razorpay_row(r, rzp) is None                       # two candidates: a person decides


class _FakeDrive:
    """Just enough of Drive's files() API for file_pdf: list by parent, create, move."""
    def __init__(self):
        self.files_by_id, self.n = {}, 0

    def files(self):
        return self

    def list(self, q, **_):
        parent = q.split("'")[1]
        out = [f for f in self.files_by_id.values() if f["parent"] == parent]
        return _Exec({"files": out})

    def create(self, body, **_):
        self.n += 1
        f = {"id": f"F{self.n}", "name": body["name"], "parent": body["parents"][0],
             "webViewLink": f"https://drive/F{self.n}"}
        self.files_by_id[f["id"]] = f
        return _Exec(f)

    def update(self, fileId, addParents, removeParents, **_):
        f = self.files_by_id[fileId]
        assert f["parent"] == removeParents
        f["parent"] = addParents
        return _Exec(f)


class _Exec:
    def __init__(self, v):
        self.v = v

    def execute(self):
        return self.v


def test_unmatched_files_into_unmatched_then_moves_up_once_tagged(monkeypatch):
    import server
    monkeypatch.setattr(server, "_rw_folder",
                        lambda svc, name, parent, cache, drive_id=None: f"{parent}/{name}")
    svc = _FakeDrive()
    r = {"receipt_no": "AF051/26-27", "fy": 2027, "pdf": b"%PDF"}
    link1 = m.file_pdf(svc, r, False, {}, {})
    f = svc.files_by_id["F1"]
    assert f["parent"].endswith("/FY 2026-27/Unmatched") and f["name"] == "AF051 2026-27.pdf"
    link2 = m.file_pdf(svc, r, True, {}, {})                      # tagged since: a fresh run
    assert f["parent"].endswith("/FY 2026-27") and len(svc.files_by_id) == 1
    assert link1 == link2                                         # same file, so the link holds
    assert m.file_pdf(svc, r, True, {}, {}) == link1 and len(svc.files_by_id) == 1


def test_staging_files_nothing_on_the_shared_drive(monkeypatch):
    """Staging shares prod's Drive service account: it writes its own DB, never the Finance drive."""
    _seed()
    monkeypatch.setenv("AVANTI_ENV", "staging")
    monkeypatch.setattr(m, "file_pdf", lambda *a, **k: (_ for _ in ()).throw(AssertionError("filed")))
    rs = {"AF027/26-27": _r("AF027/26-27", "Asha Rao", 200000, "2026-07-06", "ACC-AR")}
    out = m.apply(m.plan(rs), rs, svc=None)
    assert out == {"inserted": 1, "stamped": 0, "filed": 0}


def test_bank_recon_names_a_tagged_gift_by_its_live_account():
    """A Razorpay payer who gave only an email is stored under that email; once matched to
    an account, Bank Recon shows the account's name, not the email."""
    import server
    _seed()
    with webdb._conn() as c:
        c.execute("INSERT INTO donations(donation_id, platform, entity, date, amount, donor_name, "
                  "donor_email, account_name, account_id) VALUES(?,?,?,?,?,?,?,?,?)",
                  ("DON-RAZORPAY-pay_x", "Razorpay", "AF India", "2026-11-02", 15000.0, "",
                   "payer@example.com", "payer@example.com", "ACC-AR"))
    tab = next(p for p in server.getBankRecon("u", entity="AF India")["platforms"]
               if p["platform"] == "Razorpay")
    t = tab["transactions"][0]
    assert t["donor_name"] == "Asha Rao" and t["account_name"] == "Asha Rao"


def test_each_pdf_is_parsed_once_then_read_from_the_cache(monkeypatch):
    """Every receipt PDF was downloaded and parsed every day (305 files, ~6 min). A file seen
    before — same Drive id and md5, or same email attachment — is not fetched again; a Drive
    file whose content changed (new md5) is."""
    with webdb._conn() as c:
        c.execute(m.CACHE_DDL)
        c.execute("DELETE FROM receipt_pdf_cache")
    fetched = []
    text = {"a": "RECEIPT", "b": "NOT A RECEIPT"}
    monkeypatch.setattr(m, "pdf_text", lambda data: data.decode())
    monkeypatch.setattr(m, "parse_receipt", lambda t: (
        {"receipt_no": "AF051/26-27", "fy": 2027, "donor": "X", "amount": 1.0} if t == "RECEIPT" else None))

    def f(key, body, name="AF051 2026-27.pdf"):
        def fetch():
            fetched.append(key)
            return body.encode()
        return {"source": "drive", "id": key, "name": name, "key": key, "fetch": fetch}

    files = [f("drive:1:aaa", text["a"]), f("drive:2:bbb", text["b"], name="AF052 2026-27.pdf")]
    first = m.collect(files)
    assert list(first) == ["AF051/26-27"] and first["AF051/26-27"]["pdf"] == b"RECEIPT"
    assert fetched == ["drive:1:aaa", "drive:2:bbb"]
    again = m.collect(files)
    assert list(again) == ["AF051/26-27"] and fetched == ["drive:1:aaa", "drive:2:bbb"], "nothing re-read"
    assert again["AF051/26-27"]["pdf"] is None and again["AF051/26-27"]["fetch"]() == b"RECEIPT"
    m.collect([f("drive:1:ccc", text["a"])])                      # same file, new content
    assert fetched[-2:] == ["drive:1:aaa", "drive:1:ccc"]
