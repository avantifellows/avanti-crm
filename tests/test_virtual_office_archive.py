"""Unit tests for virtual_office_archive — the pure classification/naming/filter
helpers (no Gmail or Drive network)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import virtual_office_archive as voa


# ── Check vs Document from the filename ────────────────────────────────────
def test_classify_by_filename():
    cat, how = voa._classify("Avanti SVCF Check #199372 amount $18,000.pdf",
                             "application/pdf", "Check Received", None, "sha1")
    assert (cat, how) == ("Check", "filename")

    cat, how = voa._classify("Avanti Fellows USA - Summary of payouts.pdf",
                             "application/pdf", "Check/ Documents Received", None, "sha2")
    assert (cat, how) == ("Document", "filename")   # "payout"/"summary" are doc keywords

    cat, how = voa._classify("Acme W-9.pdf", "application/pdf", "", None, "sha3")
    assert cat == "Document"


def test_classify_override_wins():
    sha = next(iter(voa.OVERRIDE_DOCS))
    cat, how = voa._classify("this-name-says-check.pdf", "application/pdf", "Check", None, sha)
    assert (cat, how) == ("Document", "override")


def test_classify_subject_fallback_for_bare_image():
    # a bare image with no filename hint falls back to Check (image scans)
    cat, how = voa._classify("photo.jpg", "image/jpeg", "anything", None, "shaX")
    assert (cat, how) == ("Check", "image")


# ── attachment filter drops inline signature logos / tiny images ───────────
def _part(filename="", mime="application/pdf", attid="A1", size=200000, disposition=None, cid=False):
    headers = []
    if disposition:
        headers.append({"name": "Content-Disposition", "value": disposition})
    if cid:
        headers.append({"name": "Content-ID", "value": "<logo>"})
    body = {"size": size}
    if attid:
        body["attachmentId"] = attid
    return {"filename": filename, "mimeType": mime, "body": body, "headers": headers}


def test_is_attachment_keeps_real_pdf():
    assert voa._is_attachment(_part("check.pdf", "application/pdf")) is True


def test_is_attachment_drops_inline_logo():
    assert voa._is_attachment(
        _part("logo.png", "image/png", disposition="inline", cid=True)) is False


def test_is_attachment_drops_tiny_image():
    assert voa._is_attachment(_part("icon.png", "image/png", size=5000)) is False


def test_is_attachment_needs_attachment_id():
    assert voa._is_attachment(_part("body.txt", "text/plain", attid=None)) is False


# ── filename sanitiser ─────────────────────────────────────────────────────
def test_sanitize_strips_pathsep_and_trims():
    out = voa._sanitize("2026-04-17 - Re: A/B \"check\"  #199372\n\n")
    assert "/" not in out and ":" not in out and '"' not in out
    assert "\n" not in out
    assert len(out) <= 80


# ── query targets both senders, both directions ────────────────────────────
def test_query_covers_senders_both_ways():
    for s in voa.SENDERS:
        assert f"from:{s}" in voa.QUERY
        assert f"to:{s}" in voa.QUERY
    # MyStartupCFO became Numera (Oct 2026): the virtual-office team writes from that domain
    assert "from:numerafinance.com" in voa.QUERY and "to:numerafinance.com" in voa.QUERY
    assert "from:mytaxfiler.com" in voa.QUERY        # any My Tax Filer address, not only taxpro@


# ── a run that died mid-upload leaves filed-but-unindexed scans; the next run indexes them ──
def test_files_filed_but_missing_from_the_index_are_reindexed():
    filed = [
        {"sha": "a", "id": "IDX1", "name": "indexed.pdf", "link": "https://drive/d/IDX1/view",
         "category": "Check", "ours": True},
        {"sha": "b", "id": "ORPH", "name": "orphan.pdf", "link": "https://drive/d/ORPH/view",
         "category": "Check", "ours": True},
        {"sha": "c", "id": "MANUAL", "name": "uploaded-by-hand.pdf", "link": "https://drive/d/MANUAL/view",
         "category": "Check", "ours": False},       # not ours: never touched
    ]
    csv_rows = [{"File name": "indexed.pdf", "GDrive link": "https://drive/d/IDX1/view"}]
    rows = voa._missing_from_index(filed, csv_rows)
    assert [r["File name"] for r in rows] == ["orphan.pdf"]
    assert rows[0]["Category"] == "Check" and rows[0]["GDrive link"].endswith("ORPH/view")


def test_google_calls_retry_transient_errors():
    """The 31 Oct crash was one dropped connection; every API call now asks for retries."""
    import inspect
    src = inspect.getsource(voa)
    assert ".execute()" not in src and "num_retries=RETRIES" in src


def test_routine_runs_read_recent_mail_and_a_full_sweep_reads_all():
    """Every run read every thread ever and re-downloaded every attachment (17 min, 0 new)."""
    seen = []

    class Svc:
        def users(self):
            return self

        def threads(self):
            return self

        def list(self, userId, q, maxResults, pageToken):
            seen.append(q)
            return self

        def execute(self, num_retries=0):
            return {"threads": []}

    voa._sweep_mailbox(Svc(), "a@x.example.org", set(), {}, [], {}, "/tmp", since_days=14)
    voa._sweep_mailbox(Svc(), "a@x.example.org", set(), {}, [], {}, "/tmp")
    assert seen[0] == voa.QUERY + " newer_than:14d" and seen[1] == voa.QUERY
    import pathlib
    task = pathlib.Path("vm/cron/tasks/checks_archive.sh").read_text()
    assert "since_days=None if full else v.ROUTINE_DAYS" in task
