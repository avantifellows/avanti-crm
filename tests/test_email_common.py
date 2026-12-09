"""Unit tests for the shared email-puller helpers (email_common)."""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import email_common as ec


# ── privacy filter ───────────────────────────────────────────────────────
def test_count_distinct_addresses():
    assert ec.count_distinct_addresses("a@xcom.test", "b@ycom.test") == 2          # 1:1
    assert ec.count_distinct_addresses("a@xcom.test, b@ycom.test", "c@zcom.test") == 3  # group
    assert ec.count_distinct_addresses("", None) == 0
    # case-insensitive dedup
    assert ec.count_distinct_addresses("A@xcom.test", "a@xcom.test") == 1


# ── GCS token sync (web sign-in writes tokens only to GCS) ────────────────
def test_sync_tokens_from_gcs_noop_without_bucket(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AVANTI_GCS_BUCKET", raising=False)
    assert ec.sync_tokens_from_gcs("token") == 0          # no bucket → no-op, never raises


def test_discover_pulls_from_gcs_then_globs_local(tmp_path, monkeypatch):
    # discover calls sync first; with no bucket the GCS step is a transparent no-op
    # and it must still find the local tokens (local-only dev unaffected).
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AVANTI_GCS_BUCKET", raising=False)
    (tmp_path / "tokens").mkdir()
    (tmp_path / "tokens" / "token_dana.json").write_text("{}")
    assert [l for _, l in ec.discover_user_tokens("token")] == ["dana"]


# ── token discovery ──────────────────────────────────────────────────────
def test_discover_user_tokens_is_prefix_scoped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("AVANTI_GCS_BUCKET", raising=False)
    (tmp_path / "tokens").mkdir()
    (tmp_path / "token_alice.json").write_text("{}")
    (tmp_path / "tokens" / "token_bob.json").write_text("{}")
    (tmp_path / "other_token_carol.json").write_text("{}")

    gmail = dict((label, path) for path, label in ec.discover_user_tokens("token"))
    assert set(gmail) == {"alice", "bob"}          # other_token not matched
    other = dict((label, path) for path, label in ec.discover_user_tokens("other_token"))
    assert set(other) == {"carol"}


def test_discover_user_tokens_dedups_label(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tokens").mkdir()
    (tmp_path / "token_alice.json").write_text("{}")
    (tmp_path / "tokens" / "token_alice.json").write_text("{}")  # same label, two dirs
    labels = [label for _, label in ec.discover_user_tokens("token")]
    assert labels == ["alice"]


# ── incremental watermark ────────────────────────────────────────────────
def test_latest_pull_date_for(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    dump = {"threads": [{"messages": [
        {"date": "2026-01-10T09:00:00Z"},
        {"date": "2026-01-15T12:30:00Z"},   # latest
        {"date": "2026-01-12T00:00:00Z"},
        {"date": ""},                         # ignored
    ]}]}
    (data / "gmail_alice_202601_p01.json").write_text(json.dumps(dump))
    latest = ec.latest_pull_date_for("alice", "gmail")
    assert latest is not None
    assert latest.isoformat().startswith("2026-01-15T12:30:00")
    # different prefix / user → nothing
    assert ec.latest_pull_date_for("alice", "calendar") is None
    assert ec.latest_pull_date_for("bob", "gmail") is None


def test_non_person_email_classes():
    """Addresses that are infrastructure, not people. Every one of these was found
    sitting in the CRM contacts table, so mailable_email must reject them."""
    import email_common as E
    cases = {
        "automated@payroll.test": "role",
        "community@examplephilanthropies.test": "role",
        "team-duediligence@acme-advisory.example.in": "role",
        "abcxyz@12345678.brevosend.com": "esp",
        "example-group-1234@pages.plusgoogle.com": "bulk-subdomain",
        "avantifellows.org@em1234.updates.example.bike": "bulk-subdomain",
        "avantifellows.org@ibt.example.com": "bulk-subdomain",
        "bounce-abcdefghijklmnop.123456@bounce.tx.example.com": "bulk-subdomain",
        "alerts@mcmap.demobank.example": "bulk-subdomain",
        # caught by the role local part, not the subdomain: 'mail' is a legitimate mail
        # host label for real organisations, so it is not in BULK_SUBDOMAIN_LABELS
        "mail@mail.example.com": "role",
        # 'engage' IS a bulk label, and the domain check runs before the local-part one
        "marketing@engage.example.com": "bulk-subdomain",
    }
    for addr, want in cases.items():
        assert E.non_person_email(addr) == want, addr
        assert not E.mailable_email(addr), addr


def test_non_person_email_leaves_real_people_alone():
    """The classifier must not eat donors. '.co' is a real TLD, a 3-label domain can be
    a real employer (contractor.acme.org), and 'mail.com' is a consumer provider."""
    import email_common as E
    for addr in ("owner@avantifellows.org", "arao@gmail.com", "ravi@accel.test",
                 "bela.k@samplehr.co", "asha.example@contractor.acme.org",
                 "jane.roe@acme-advisory.example.in", "asha.rao37@advisory-co.test",
                 "someone@mail.com", "student.p25243@iimtrichy.ac.in",
                 "jane.doe@bigbank.com"):
        assert E.non_person_email(addr) == "", addr
        assert E.mailable_email(addr), addr


def test_non_person_email_does_not_eat_real_mail_hosts():
    """Regression: an over-broad subdomain list flagged 'student2020@email.iimcal.ac.in'
    (a student) as bulk, and a loose local-part rule flagged
    'asha.rao.co@gmail.com' as list plumbing. Both are people."""
    import email_common as E
    for addr in ("student2020@email.iimcal.ac.in", "asha.rao.co@gmail.com",
                 "ravi.test.in@gmail.com", "someone@mail.google.com"):
        assert E.non_person_email(addr) == "", addr


# ── To/Cc display names (the source of the 'H Example' class of junk name) ───
def test_recipient_names_keeps_only_real_names():
    import email_common as E
    pairs = [("Ravi Test", "a.example@sampletrust.test"),   # kept, lowercased key
             ("", "bare@x.test"),                                 # no name → absent
             ("b.example@sampletrust.test", "b.example@sampletrust.test"),   # address-as-name → absent
             ("Hema Example", "b.example@sampletrust.test"),           # first name for an addr wins
             ("V. Kapur", "b.example@sampletrust.test")]
    assert E.recipient_names(pairs) == {
        "a.example@sampletrust.test": "Ravi Test",
        "b.example@sampletrust.test": "Hema Example",
    }


def test_with_display_names_round_trips_through_getaddresses():
    """The stored field must survive re-parsing, including a display name that itself
    contains a comma — the 'Roe, Jane' case that a plain split on ',' shreds."""
    from email.utils import getaddresses
    import email_common as E
    addrs = ["e@acmecapital.test", "bare@x.test"]
    names = {"e@acmecapital.test": "Roe, Jane"}
    field = E.with_display_names(addrs, names)
    assert getaddresses([field]) == [("Roe, Jane", "e@acmecapital.test"), ("", "bare@x.test")]


def test_with_display_names_without_names_is_the_old_bare_list():
    """Messages pulled before the names were captured carry no recipientNames, and must
    keep serialising exactly as before."""
    import email_common as E
    assert E.with_display_names(["a@x.test", "b@y.test"], None) == "a@x.test, b@y.test"
