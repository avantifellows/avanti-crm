"""signature_enrich: cut the signature out of a reply, parse it, fill only blank contact fields."""
import base64
import json

import pytest

import signature_enrich as se

BODY = """Hi Alex,

Great to meet you yesterday! See you on the 15th.

Thank you,
Jane

Jane Roe
Corporate Philanthropy Manager
O: +1 646-555-0128
1 Example Plaza, New York, NY 10001
www.linkedin.com/in/janeroe-example

On Mon, Sep 21, 2026 at 9:00 PM Asha Example <asha@example.org> wrote:
> Dear Jane, here are the details
> Asha Example, Co-founder, Avanti Fellows
"""


def test_signature_block_drops_quoted_history():
    sig = se.signature_block(BODY)
    assert "Corporate Philanthropy Manager" in sig
    assert "Co-founder, Avanti Fellows" not in sig and "wrote:" not in sig


def test_wrapped_quote_header_is_cut():
    body = "Thanks!\nBest Regards,\nManya\nOn Mon, 28 Sept 2026 at 15:21, Asha Example <asha@example.org>\nwrote:\nquoted text\n"
    assert se.signature_block(body) == "Thanks!\nBest Regards,\nManya"


def test_plain_text_prefers_plain_then_strips_html():
    enc = lambda t: base64.urlsafe_b64encode(t.encode()).decode()
    p = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": enc("<p>Hi</p><br>Jane<br>CEO</p>")}}]}
    assert "CEO" in se._plain_text(p) and "<" not in se._plain_text(p)
    p["parts"].append({"mimeType": "text/plain", "body": {"data": enc("plain wins")}})
    assert se._plain_text(p) == "plain wins"


def test_parse_signatures_keeps_only_stated_fields(monkeypatch):
    import llm_utils
    reply = [{"email": "anna.brown@acmecapital.example.com", "job_title": "Corporate Philanthropy Manager",
              "organisation": "", "linkedin": "see www.linkedin.com/in/janeroe-example", "phone": "+1 646-555-0128",
              "location": "New York"},
             {"email": "x@y.example.com", "job_title": "", "organisation": "", "linkedin": "not a url",
              "phone": "", "location": ""}]
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: json.dumps(reply))
    out = se.parse_signatures([{"email": "anna.brown@acmecapital.example.com", "name": "C", "signature": "s"}])
    c = out["anna.brown@acmecapital.example.com"]
    assert c["job_title"] == "Corporate Philanthropy Manager" and "organisation" not in c
    assert c["linkedin"] == "https://www.linkedin.com/in/janeroe-example"
    assert c["location_note"] == "New York"
    assert out["x@y.example.com"] == {}                       # a non-URL linkedin is dropped


def test_apply_fills_blanks_only_and_puts_phone_in_admin_table(crm_full):
    import webdb
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET job_title='Board Chair', linkedin='' WHERE contact_id='C-1'")
    wrote = se.apply("C-1", {"job_title": "Analyst", "linkedin": "https://www.linkedin.com/in/x",
                             "organisation": "Sample Corp", "phone": "+1 212 555 0100"})
    assert "job_title" not in wrote                   # never overwrites what a person typed
    assert wrote["linkedin"] and wrote["phone"] == "(set)"
    with webdb._conn() as c:
        r = c.execute("SELECT job_title, linkedin, organisation FROM contacts WHERE contact_id='C-1'").fetchone()
        ph = c.execute("SELECT phone FROM contact_phones WHERE contact_id='C-1'").fetchone()
        cols = [x[1] for x in c.execute("PRAGMA table_info(contacts)")]
    assert r[0] == "Board Chair" and r[1] == "https://www.linkedin.com/in/x"
    assert ph[0] == "+1 212 555 0100" and "phone" not in cols      # never on the shared row


def test_apply_dry_run_writes_nothing(crm_full):
    import webdb
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET job_title='' WHERE contact_id='C-1'")
    wrote = se.apply("C-1", {"job_title": "Analyst"}, dry_run=True)
    assert wrote == {"job_title": "Analyst"}
    with webdb._conn() as c:
        assert c.execute("SELECT job_title FROM contacts WHERE contact_id='C-1'").fetchone()[0] == ""


def test_name_fills_only_when_it_is_the_email_address(crm_full):
    import webdb
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET full_name='s@samplecorp.example.com' WHERE contact_id='C-1'")
    assert se.apply("C-1", {"full_name": "Leela Nair"}).get("full_name") == "Leela Nair"
    with webdb._conn() as c:
        assert c.execute("SELECT full_name FROM contacts WHERE contact_id='C-1'").fetchone()[0] == "Leela Nair"
    assert "full_name" not in se.apply("C-1", {"full_name": "Someone Else"})   # a real name stays
