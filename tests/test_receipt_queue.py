"""Bank Recon's Receipts queue lists every AF USA gift we issue a document for, by what is left
to do: ready (filed, not emailed), not generated, waiting (money not in the bank), sent."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import receipt_queue  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A", "type": "Individual"})
    return p


def _gift(did, **kw):
    row = {"donation_id": did, "platform": "Stripe", "entity": "AF USA", "date": "2026-10-01",
           "amount": 100.0, "tag_type": "Individual", "account_id": "ACC-A",
           "account_name": "Donor A", "source": "stripe_api", "donor_email": "a@example.com"}
    row.update(kw)
    webdb.insert("donations", row)


def test_gifts_are_grouped_by_what_is_left_to_do(db):
    _gift("G-READY", receipt_link="https://drive/d/x/view", receipt_no="AFU-2026-0001")
    _gift("G-NEW")
    _gift("G-SENT", receipt_link="https://drive/d/y/view", receipt_sent_at="2026-10-05 10:00")
    _gift("G-WAIT", source="stripe_api-pending")
    _gift("G-INDIA", entity="AF India")                       # not AF USA: never here
    _gift("G-UNTAGGED", account_id="")                        # no donor yet: tag first
    _gift("G-OLD", date="2025-06-01")                         # before `since`
    _gift("G-NOISE", tag_type="Reimbursement")                # not a gift: no document
    res = receipt_queue.listReceiptQueue("u", since="2026-01-01")
    ids = {s: [x["donation_id"] for x in res["items"][s]] for s in receipt_queue.STATES}
    assert ids == {"ready": ["G-READY"], "not_generated": ["G-NEW"],
                   "waiting": ["G-WAIT"], "sent": ["G-SENT"], "skipped": [], "void": []}
    assert res["counts"]["ready"] == 1
    row = res["items"]["ready"][0]
    assert row["receipt_variant"] == "tax" and row["to"] == "a@example.com"


def test_editors_only(db, monkeypatch):
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        receipt_queue.listReceiptQueue("viewer@x")


def test_registered():
    assert server.RPC["listReceiptQueue"] is receipt_queue.listReceiptQueue


# ── did it really go out? the email check ─────────────────────────────────
def test_email_check_marks_found_receipts_sent_and_reports_the_rest(db, monkeypatch):
    _gift("G-MANUAL", receipt_link="https://drive/d/m/view", receipt_no="AFU-2026-0010")   # sent from Gmail
    _gift("G-UNSENT", receipt_link="https://drive/d/u/view", receipt_no="AFU-2026-0011")
    _gift("G-OK", receipt_link="https://drive/d/o/view", receipt_sent_at="2026-10-02 09:00")
    _gift("G-GHOST", receipt_link="https://drive/d/g/view", receipt_sent_at="2026-10-03 09:00")
    monkeypatch.setattr(receipt_queue, "_drive_names",
                        lambda items: {it["donation_id"]: it["donation_id"] + ".pdf" for it in items})
    monkeypatch.setattr(receipt_queue, "_find_sent", lambda names: ({
        "G-MANUAL": {"date": "2026-10-04 11:00", "to": "a@example.com", "mailbox": "meera"},
        "G-OK": {"date": "2026-10-02 09:00", "to": "a@example.com", "mailbox": "crm"}}, []))
    rep = receipt_queue.check_sent("u", since="2026-01-01")
    assert [x["donation_id"] for x in rep["newly_found"]] == ["G-MANUAL"]
    assert [x["donation_id"] for x in rep["confirmed"]] == ["G-OK"]
    assert [x["donation_id"] for x in rep["marked_but_not_found"]] == ["G-GHOST"]
    assert rep["not_sent"] == 1                                            # G-UNSENT
    assert webdb.one("donations", "donation_id", "G-MANUAL")["receipt_sent_at"] == "2026-10-04 11:00"
    assert webdb.one("donations", "donation_id", "G-GHOST")["receipt_sent_at"] == "2026-10-03 09:00"   # untouched


def test_email_check_records_what_it_found_and_skips_confirmed_next_time(db, monkeypatch):
    _gift("G-OK", receipt_link="https://drive/d/o/view", receipt_sent_at="2026-10-02 09:00")
    _gift("G-GHOST", receipt_link="https://drive/d/g/view", receipt_sent_at="2026-10-03 09:00")
    searched = []
    monkeypatch.setattr(receipt_queue, "_drive_names",
                        lambda items: {it["donation_id"]: it["donation_id"] + ".pdf" for it in items})

    def find(names):
        searched.append(sorted(names))
        return {"G-OK": {"date": "2026-10-02 09:00", "to": "a@example.com", "mailbox": "crm"}}, []
    monkeypatch.setattr(receipt_queue, "_find_sent", find)
    receipt_queue.check_sent("system", since="2026-01-01")
    assert webdb.one("donations", "donation_id", "G-OK")["receipt_verified"] == "found 2026-10-02 09:00 in crm"
    assert webdb.one("donations", "donation_id", "G-GHOST")["receipt_verified"].startswith("missing (checked ")
    sent = {x["donation_id"]: x for x in receipt_queue._queue("2026-01-01")["items"]["sent"]}
    assert sent["G-OK"]["receipt_verified"].startswith("found")
    receipt_queue.check_sent("system", since="2026-01-01")
    assert searched == [["G-GHOST", "G-OK"], ["G-GHOST"]]          # a found receipt is not searched again


def test_email_check_does_not_call_a_receipt_missing_when_a_mailbox_failed(db, monkeypatch):
    _gift("G-GHOST", receipt_link="https://drive/d/g/view", receipt_sent_at="2026-10-03 09:00")
    monkeypatch.setattr(receipt_queue, "_drive_names", lambda items: {"G-GHOST": "G-GHOST.pdf"})
    monkeypatch.setattr(receipt_queue, "_find_sent",
                        lambda names: ({}, [{"mailbox": "meera", "error": "invalid_grant"}]))
    rep = receipt_queue.check_sent("system", since="2026-01-01")
    assert [x["donation_id"] for x in rep["marked_but_not_found"]] == ["G-GHOST"]   # still reported
    assert not webdb.one("donations", "donation_id", "G-GHOST")["receipt_verified"]


def test_email_check_searches_the_exact_file_name_from_an_avanti_address():
    assert receipt_queue._FROM_AVANTI == "(from:avantifellowsusa.org OR from:avantifellows.org)"
    import inspect
    assert "filename:\"{n}\"" in inspect.getsource(receipt_queue._find_sent)
    assert "filename:\"{name}\"" in inspect.getsource(receipt_queue._find_one_name)


class _FileGmail:
    """A mailbox for _find_sent: list honours OR-ed filename:"…" terms (loosely, the way Gmail
    does — a substring hit), get returns the attachment tree. Counts list calls."""
    def __init__(self, msgs):
        self.msgs, self.lists = msgs, 0

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, userId, q, maxResults, pageToken=None):
        import re
        self.lists += 1
        terms = re.findall(r'filename:"([^"]+)"', q)
        hits = [m for m in self.msgs if any(t.lower() in f.lower() for t in terms for f in m["files"])]
        self._out = {"messages": [{"id": m["id"]} for m in hits][:maxResults]}
        return self

    def get(self, userId, id, format, **kw):
        m = next(x for x in self.msgs if x["id"] == id)
        self._out = {"payload": {"headers": [{"name": "Date", "value": m["rfc_date"]},
                                             {"name": "To", "value": m["to"]}],
                                 "parts": [{"filename": ""}, {"parts": [{"filename": f} for f in m["files"]]}]}}
        return self

    def execute(self, num_retries=0):
        return self._out


def test_file_name_search_is_batched_and_credits_each_hit_by_its_attachment(monkeypatch):
    import email_common
    import gmail_pull
    names = {f"D{i}": f"Receipt {i:03d} Donor.pdf" for i in range(40)}
    box = _FileGmail([
        {"id": "m1", "to": "a@x.example.org", "rfc_date": "Fri, 23 Oct 2026 10:00:00 -0400",
         "files": ["Receipt 007 Donor.pdf"]},
        {"id": "m2", "to": "b@x.example.org", "rfc_date": "Sat, 24 Oct 2026 10:00:00 -0400",
         "files": ["Receipt 031 Donor.pdf", "Receipt 032 Donor.pdf"]},
    ])
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda p: [("t.json", "crm_avantifellowsusa")])
    monkeypatch.setattr(gmail_pull, "connect", lambda path: box)
    found, errors = receipt_queue._find_sent(names)
    assert not errors
    assert sorted(found) == ["D31", "D32", "D7"]
    assert found["D7"] == {"date": "2026-10-23 10:00", "to": "a@x.example.org", "mailbox": "crm_avantifellowsusa"}
    assert box.lists == 3, "40 names should cost three searches, not forty"


def test_a_loose_gmail_match_falls_back_to_one_search_per_name(monkeypatch):
    import email_common
    import gmail_pull
    # Gmail returns a message for "Receipt 5" whose attachment is "Receipt 5 (1).pdf": no exact
    # name in the chunk, so each still-unfound name is searched on its own, as before.
    box = _FileGmail([{"id": "m1", "to": "a@x.example.org", "rfc_date": "Fri, 23 Oct 2026 10:00:00 -0400",
                       "files": ["Receipt 5 (1).pdf"]}])
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda p: [("t.json", "crm_avantifellowsusa")])
    monkeypatch.setattr(gmail_pull, "connect", lambda path: box)
    found, _ = receipt_queue._find_sent({"D5": "Receipt 5", "D6": "Receipt 6"})
    assert list(found) == ["D5"] and box.lists == 3


def test_preloaded_contacts_find_the_same_email_as_the_database_lookup(db):
    """The queue preloads contacts once (per-gift LIKE scans took ~20s on prod); the match
    must be the one sendReceipt makes."""
    webdb.insert("contacts", {"contact_id": "C-1", "full_name": "Donor A", "account": "Other Co, Donor A",
                              "primary_email": ""})
    webdb.insert("contacts", {"contact_id": "C-2", "full_name": "A. Donor", "account": "Donor A",
                              "primary_email": "donor.a@example.com"})
    _gift("G-1", donor_email="")
    row = webdb.one("donations", "donation_id", "G-1")
    via_db = server._receipt_donor_email(row)
    via_preload = server._receipt_donor_email(row, webdb.rows("contacts"))
    assert via_db == via_preload == "donor.a@example.com"
    res = receipt_queue.listReceiptQueue("u", since="2026-01-01")
    assert res["items"]["not_generated"][0]["to"] == "donor.a@example.com"


# ── receipts are generated ahead of time ──────────────────────────────────
def test_autogenerate_files_every_missing_pdf_oldest_first(db, monkeypatch):
    _gift("G-NEW-LATE", date="2026-10-20")
    _gift("G-NEW-EARLY", date="2026-03-01")
    _gift("G-FILED", receipt_link="https://drive/d/x/view")                       # already has one
    _gift("G-WAIT", source="stripe_api-pending")                                  # not in the bank
    _gift("G-WM", tag_type="Workplace-Match", receipt_link="https://drive/d/w/view")  # employee ack missing
    _gift("G-BOOM", date="2026-05-01")
    calls = []
    def fake(user, did, which="primary"):
        calls.append((user, did, which))
        if did == "G-BOOM":
            raise RuntimeError("drive down")
        return {"receipt_no": "AFU-" + did}
    monkeypatch.setattr(server, "_generate_receipt", fake)
    res = receipt_queue.autogenerate(since="2026-01-01")
    assert [c[1:] for c in calls] == [("G-NEW-EARLY", "primary"), ("G-BOOM", "primary"),
                                      ("G-WM", "employee"), ("G-NEW-LATE", "primary")]
    assert all(c[0] == "system" for c in calls)
    assert [g["donation_id"] for g in res["generated"]] == ["G-NEW-EARLY", "G-WM", "G-NEW-LATE"]
    assert res["failed"] == [{"donation_id": "G-BOOM", "which": "primary", "error": "RuntimeError: drive down"}]


def test_generate_receipt_rpc_still_checks_editor(db, monkeypatch):
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        server.generateReceipt("viewer@x", "G-1")


def test_platform_issued_gifts_are_left_alone(db, monkeypatch):
    """'platform-issued' = the platform (Benevity, Give Freely, Donorbox) already receipted the
    donor: not in the queue, never generated (5 Nov 2026)."""
    _gift("G-PLAT", receipt_link="platform-issued")
    _gift("G-MINE")
    res = receipt_queue.listReceiptQueue("u", since="2026-01-01")
    ids = [x["donation_id"] for s in receipt_queue.STATES for x in res["items"][s]]
    assert ids == ["G-MINE"]
    calls = []
    monkeypatch.setattr(server, "_generate_receipt", lambda u, d, w="primary": calls.append(d) or {"receipt_no": "x"})
    receipt_queue.autogenerate(since="2026-01-01")
    assert calls == ["G-MINE"]


def test_autogenerate_reaches_back_to_2025_by_default(db, monkeypatch):
    _gift("G-2025", date="2025-08-01")
    _gift("G-2017", date="2017-03-01")
    calls = []
    monkeypatch.setattr(server, "_generate_receipt", lambda u, d, w="primary": calls.append(d) or {"receipt_no": "x"})
    receipt_queue.autogenerate()
    assert calls == ["G-2025"]


def test_stripe_gifts_get_our_own_receipt_not_the_platform_stamp(db):
    """Donorbox and the giving pages charge through AF USA's own Stripe: AF is the donee and
    Donorbox's email isn't a proper receipt, so a Stripe gift must reach the queue."""
    _gift("G-DBOX", receipt_link="platform-issued")              # stamped by the old migration
    _gift("G-BENEVITY", platform="Benevity-USA", receipt_link="platform-issued")
    webdb._migrate_stripe_receipts_ours()
    webdb._migrate_receipt_links()                               # must not re-stamp it
    assert not webdb.one("donations", "donation_id", "G-DBOX")["receipt_link"]
    assert webdb.one("donations", "donation_id", "G-BENEVITY")["receipt_link"] == "platform-issued"
    q = receipt_queue.listReceiptQueue("u", since="2026-01-01")
    assert [x["donation_id"] for x in q["items"]["not_generated"]] == ["G-DBOX"]
    assert q["items"]["not_generated"][0]["receipt_variant"] == "tax"


# ── receipts sent by hand: found by the email to the donor, not the CRM's file name ──────────
class _FakeGmail:
    """messages().list/get over a fixed mailbox; list honours to:/after: and the receipt-ish
    filter the way Gmail would for these fixtures (PDF or receipt-style subject)."""
    def __init__(self, msgs):
        self.msgs = msgs

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, userId, q, maxResults, pageToken=None):
        import re
        tos = set(re.findall(r"to:([^\s{}]+)", q))           # one address, or an OR-ed {to:a to:b} chunk
        after = re.search(r"after:(\S+)", q).group(1).replace("/", "-")
        hits = [m for m in self.msgs if m["to"] in tos and m["date"][:10] > after
                and (m.get("pdf") or any(w in m["subject"].lower()
                                          for w in ("receipt", "acknowledg", "thank you for your")))]
        self._out = {"messages": [{"id": m["id"]} for m in hits]}
        return self

    def get(self, userId, id, format, metadataHeaders):
        m = next(x for x in self.msgs if x["id"] == id)
        self._out = {"payload": {"headers": [{"name": "Date", "value": m["rfc_date"]},
                                             {"name": "To", "value": m["to"]},
                                             {"name": "Subject", "value": m["subject"]}]}}
        return self

    def execute(self, num_retries=0):
        return self._out


def test_a_receipt_sent_by_hand_is_found_by_the_email_to_the_donor(db, monkeypatch):
    import email_common
    import gmail_pull
    _gift("G-HAND", date="2026-10-20", receipt_link="https://drive/d/h/view", donor_email="ravi@example.com")
    _gift("G-INVITE", date="2026-09-01", receipt_link="https://drive/d/i/view", donor_email="raj@example.com")
    _gift("G-LATE", date="2026-01-05", receipt_link="https://drive/d/l/view", donor_email="late@example.com")
    box = _FakeGmail([
        {"id": "1", "to": "ravi@example.com", "date": "2026-10-23", "rfc_date": "Fri, 23 Oct 2026 10:00:00 -0400",
         "subject": "Thank you for your gift!"},
        {"id": "2", "to": "raj@example.com", "date": "2026-09-20", "rfc_date": "Sun, 20 Sep 2026 10:00:00 -0400",
         "subject": "Invitation to an Evening with Avanti"},                       # not a receipt
        {"id": "3", "to": "late@example.com", "date": "2026-09-20", "rfc_date": "Sun, 20 Sep 2026 10:00:00 -0400",
         "subject": "Your donation receipt"},                                      # 8 months on: not this gift
    ])
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda p: [("t.json", "crm_avantifellowsusa")])
    monkeypatch.setattr(gmail_pull, "connect", lambda path: box)
    monkeypatch.setattr(receipt_queue, "_drive_names", lambda items: {})          # no CRM file sent
    monkeypatch.setattr(receipt_queue, "_find_sent", lambda names: ({}, []))
    rep = receipt_queue.check_sent("system", since="2026-01-01")
    assert [x["donation_id"] for x in rep["newly_found"]] == ["G-HAND"]
    row = webdb.one("donations", "donation_id", "G-HAND")
    assert row["receipt_sent_at"].startswith("2026-10-23")
    assert "crm_avantifellowsusa" in row["receipt_verified"] and "Thank you for your gift!" in row["receipt_verified"]
    assert not webdb.one("donations", "donation_id", "G-INVITE")["receipt_sent_at"]
    assert not webdb.one("donations", "donation_id", "G-LATE")["receipt_sent_at"]


def test_a_pdf_alone_is_not_a_receipt_and_earlier_pdf_only_matches_are_undone(db, monkeypatch):
    """Donors include board members: board pre-reads and an ED-search update (PDFs) were taken for
    receipts on the first run. Only a receipt-style subject counts, and those matches are undone."""
    import email_common
    import gmail_pull
    _gift("G-BOARD", date="2026-09-01", receipt_link="https://drive/d/b/view", donor_email="board@example.com",
          receipt_sent_at="2026-10-01 09:00",
          receipt_verified='found 2026-10-01 09:00 in owner — "AF USA leadership search update" to the donor')
    _gift("G-REAL", date="2026-09-01", receipt_link="https://drive/d/r/view", donor_email="real@example.com",
          receipt_sent_at="2026-09-05 09:00",
          receipt_verified='found 2026-09-05 09:00 in crm — "Thank you for your gift to Avanti Fellows USA" to the donor')
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda p: [])
    monkeypatch.setattr(receipt_queue, "_drive_names", lambda items: {})
    monkeypatch.setattr(receipt_queue, "_find_sent", lambda names: ({}, []))
    rep = receipt_queue.check_sent("system", since="2026-01-01")
    assert rep["undone"] == ["G-BOARD"]
    board = webdb.one("donations", "donation_id", "G-BOARD")
    assert not board["receipt_sent_at"] and not board["receipt_verified"]
    assert webdb.one("donations", "donation_id", "G-REAL")["receipt_sent_at"] == "2026-09-05 09:00"
    assert "receipt" not in receipt_queue._RECEIPTISH.split("{")[0]          # subject-only search
    assert "filename:pdf" not in receipt_queue._RECEIPTISH


# ── Skip: don't email it, don't look for it in sent mail — but keep the receipt ──────────────
def test_skip_moves_a_gift_off_ready_and_unskip_puts_it_back(db):
    _gift("G-SKIP", receipt_link="https://drive/d/s/view", receipt_no="AFU-2026-0050")
    out = receipt_queue.skipReceipt("u@x", "G-SKIP", True, "thanked in person")
    assert out["receipt_skipped"].endswith("by u@x — thanked in person")
    q = receipt_queue.listReceiptQueue("u", since="2026-01-01")
    assert [x["donation_id"] for x in q["items"]["skipped"]] == ["G-SKIP"] and not q["items"]["ready"]
    row = webdb.one("donations", "donation_id", "G-SKIP")
    assert row["receipt_link"] == "https://drive/d/s/view"                 # the receipt stays on record
    receipt_queue.skipReceipt("u@x", "G-SKIP", False)
    q = receipt_queue.listReceiptQueue("u", since="2026-01-01")
    assert [x["donation_id"] for x in q["items"]["ready"]] == ["G-SKIP"]


def test_a_skipped_gift_still_gets_its_pdf(db, monkeypatch):
    _gift("G-SKIP-NEW")
    receipt_queue.skipReceipt("u@x", "G-SKIP-NEW", True)
    made = []
    monkeypatch.setattr(server, "_generate_receipt",
                        lambda user, did, which: made.append((did, which)) or {"receipt_no": "AFU-X"})
    receipt_queue.autogenerate(since="2026-01-01")
    assert made == [("G-SKIP-NEW", "primary")]


def test_skipped_gifts_are_not_searched_for_and_sent_ones_cannot_be_skipped(db, monkeypatch):
    _gift("G-SKIP", receipt_link="https://drive/d/s/view")
    _gift("G-SENT", receipt_link="https://drive/d/t/view", receipt_sent_at="2026-10-05 10:00")
    receipt_queue.skipReceipt("u@x", "G-SKIP", True)
    seen = []
    monkeypatch.setattr(receipt_queue, "_drive_names", lambda items: seen.extend(i["donation_id"] for i in items) or {})
    monkeypatch.setattr(receipt_queue, "_find_sent", lambda names: ({}, []))
    monkeypatch.setattr(receipt_queue, "_find_sent_to_donor", lambda items: (seen.extend(i["donation_id"] for i in items) or {}, []))
    receipt_queue.check_sent("system", since="2026-01-01")
    assert "G-SKIP" not in seen
    with pytest.raises(ValueError, match="already been sent"):
        receipt_queue.skipReceipt("u@x", "G-SENT", True)


def test_skip_is_editor_only_and_registered(db, monkeypatch):
    assert server.RPC["skipReceipt"] is receipt_queue.skipReceipt
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        receipt_queue.skipReceipt("viewer@x", "G-ANY", True)


def test_every_tab_lists_the_most_recent_gift_first(db):
    _gift("G-OCT", date="2026-10-01", receipt_link="https://drive/d/a/view")
    _gift("G-NOV", date="2026-11-05", receipt_link="https://drive/d/b/view")
    _gift("G-SEP", date="2026-09-01", receipt_link="https://drive/d/c/view")
    res = receipt_queue.listReceiptQueue("u", since="2026-01-01")
    assert [x["donation_id"] for x in res["items"]["ready"]] == ["G-NOV", "G-OCT", "G-SEP"]


def test_the_check_reads_only_the_mailbox_receipts_are_sent_from(monkeypatch):
    import email_common
    import gmail_pull
    opened = []
    monkeypatch.setattr(gmail_pull, "connect", lambda path: opened.append(path) or pytest.fail("not here"))
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda p: [("asha.json", "asha"), ("ravi.json", "ravi")])
    item = {"donation_id": "G1", "to": "a@example.com", "date": "2026-12-01"}
    found, errors = receipt_queue._find_sent({"G1": "r.pdf"})
    # Not connected is an error, so check_sent marks nothing missing.
    assert not found and errors == [{"mailbox": "crm_avantifellowsusa", "error": "not connected"}]
    assert receipt_queue._find_sent_to_donor([item]) == ({}, []) and not opened
    monkeypatch.setattr(gmail_pull, "connect", lambda path: opened.append(path) or 1 / 0)
    monkeypatch.setattr(email_common, "discover_user_tokens",
                        lambda p: [("asha.json", "asha"), ("crm.json", "crm_avantifellowsusa")])
    receipt_queue._find_sent({"G1": "r.pdf"})
    receipt_queue._find_sent_to_donor([item])
    assert opened == ["crm.json", "crm.json"]
