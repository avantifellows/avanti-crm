"""The one-time backfill of legacy free-text location -> structured geoname_id, and its review."""
import gazetteer
import location_resolve as lr
import webdb


def _set(table, key, kid, **f):
    webdb.update_fields(table, key, kid, f)


def test_backfill_high_medium_none(crm_full):
    # high (city+state), none (junk) — set on two real accounts, clear any structured state first.
    _set("accounts", "account_id", "ACC-EXAMPLE", location="Palo Alto, CA", geoname_id="", loc_review="", location_note="")
    _set("accounts", "account_id", "ACC-IND-VIVEK", location="not shared by donor", geoname_id="", loc_review="", location_note="")

    dry = lr.backfill(dry_run=True)["accounts"]
    assert dry["resolved"] >= 1 and dry["none"] >= 1
    # dry run wrote nothing
    assert (webdb.one("accounts", "account_id", "ACC-EXAMPLE").get("geoname_id") or "") == ""

    lr.backfill(dry_run=False)
    hi = webdb.one("accounts", "account_id", "ACC-EXAMPLE")
    assert gazetteer.display(hi["geoname_id"]) == "Palo Alto, CA" and not (hi.get("loc_review") or "")
    junk = webdb.one("accounts", "account_id", "ACC-IND-VIVEK")
    assert junk["geoname_id"] == "" and junk["loc_review"] == "1" and junk["location_note"] == "not shared by donor"


def test_backfill_is_idempotent(crm_full):
    _set("accounts", "account_id", "ACC-EXAMPLE", location="Mumbai, Maharashtra", geoname_id="", loc_review="", location_note="")
    lr.backfill(dry_run=False)
    gid = webdb.one("accounts", "account_id", "ACC-EXAMPLE")["geoname_id"]
    assert gid
    # a second run must not re-touch a decided row (geoname_id already set)
    second = lr.backfill(dry_run=False)
    assert second["accounts"]["scanned"] == 0 or webdb.one("accounts", "account_id", "ACC-EXAMPLE")["geoname_id"] == gid


def test_unresolved_lists_flagged_rows(crm_full):
    _set("accounts", "account_id", "ACC-EXAMPLE", location="Springfield", geoname_id="", loc_review="", location_note="")
    lr.backfill(dry_run=False)                       # ambiguous -> medium -> flagged
    work = lr.unresolved()["accounts"]
    assert any(w["id"] == "ACC-EXAMPLE" and w["candidates"] for w in work)
