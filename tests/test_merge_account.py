"""Merging one account into another.

A merge is irreversible and it is the one operation that knows a rename happened — several tables
store an account by NAME, so a rename IS a data migration. What is tested here is the part that was
missing rather than the part that worked: donor_files was never moved, so a merge stranded a donor's
whole document history on a deleted account (104 files on one deleted account, found months later from
the outside), and nothing said so.
"""
import pytest

import webdb


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db)
    # The snapshot is a GCS/parquet round trip; that it is CALLED is the thing worth asserting.
    calls = []
    monkeypatch.setattr(webdb, "export_donor_files_to_parquet",
                        lambda *a, **k: calls.append(1) or 0)
    webdb.ensure_schema()
    yield calls


def _account(aid, name):
    webdb.insert("accounts", {"account_id": aid, "account_name": name})


def _dfile(fid, acc_id, donor):
    webdb.insert("donor_files", {"file_id": fid, "acc_id": acc_id, "donor": donor,
                                 "name": fid + ".pdf"})


def test_a_merge_moves_the_donors_files(isolated_db):
    """The gap this closes. Both columns move: doc_sweep joins on the id, the Donor Files page
    groups by the name."""
    _account("ACC-DUP", "Old Donor")
    _account("ACC-KEEP", "Real Donor")
    _dfile("F1", "ACC-DUP", "Old Donor")
    _dfile("F2", "ACC-DUP", "Old Donor")
    res = webdb.merge_account("ACC-DUP", "ACC-KEEP", "tester")
    assert res["moved"]["donor_files"] == 2
    rows = {r["file_id"]: r for r in webdb.rows("donor_files")}
    assert all(r["acc_id"] == "ACC-KEEP" and r["donor"] == "Real Donor" for r in rows.values())
    assert isolated_db == [1]                      # snapshot refreshed, or they die on a reseed


def test_a_file_carrying_only_the_old_name_moves_too():
    """Rows predating acc_id, and rows whose id was fixed by hand but whose name was not."""
    _account("ACC-DUP", "Old Donor")
    _account("ACC-KEEP", "Real Donor")
    _dfile("F1", "", "Old Donor")
    res = webdb.merge_account("ACC-DUP", "ACC-KEEP", "tester")
    assert res["moved"]["donor_files"] == 1
    assert webdb.one("donor_files", "file_id", "F1")["donor"] == "Real Donor"


def test_nothing_to_move_does_not_touch_the_snapshot(isolated_db):
    _account("ACC-DUP", "Old Donor")
    _account("ACC-KEEP", "Real Donor")
    res = webdb.merge_account("ACC-DUP", "ACC-KEEP", "tester")
    assert res["moved"]["donor_files"] == 0 and isolated_db == []


def test_a_clean_merge_warns_about_nothing():
    _account("ACC-DUP", "Old Donor")
    _account("ACC-KEEP", "Real Donor")
    assert webdb.merge_account("ACC-DUP", "ACC-KEEP", "tester")["warnings"] == []


def test_it_says_so_when_the_dup_owns_a_drive_root(monkeypatch):
    """A donor root lives in org config, so the merge cannot repoint it — it can only refuse to
    be silent. Left unsaid, every new file under that folder is tagged to a deleted account."""
    import org_config
    monkeypatch.setattr(org_config, "_overrides", {"donor_drive_roots": {"ACC-DUP": "SOMEFOLDERID"}},
                        raising=False)
    _account("ACC-DUP", "Old Donor")
    _account("ACC-KEEP", "Real Donor")
    warn = webdb.merge_account("ACC-DUP", "ACC-KEEP", "tester")["warnings"]
    assert len(warn) == 1
    assert "donor_drive_roots" in warn[0] and "ACC-KEEP" in warn[0]


def test_the_merge_reports_rows_it_left_behind():
    """The backstop for the NEXT table someone forgets: it has to notice a reference the merge
    did not move. Simulated by writing one back after the merge has run."""
    _account("ACC-DUP", "Old Donor")
    _account("ACC-KEEP", "Real Donor")
    _dfile("F1", "ACC-DUP", "Old Donor")
    assert webdb.merge_account("ACC-DUP", "ACC-KEEP", "tester")["warnings"] == []
    _dfile("F2", "ACC-DUP", "Old Donor")
    left = webdb._merge_leftovers("ACC-DUP", "Old Donor", "ACC-KEEP")
    assert any("1 donor_files row(s) still reference" in w for w in left)


# ---- GCS table listing: top level only ------------------------------------------------
class _Blob:
    def __init__(self, name):
        self.name = name


class _Cli:
    def __init__(self, names):
        self._names = names

    def list_blobs(self, bucket, prefix=""):
        return [_Blob(n) for n in self._names if n.startswith(prefix)]


def test_only_top_level_parquet_counts_as_a_table():
    """`data/tables/` also holds per-entity subfolders — 52 of 82 blobs are
    data/tables/discord_channels/<id>.parquet. basename() flattened those to <id>, which was
    then re-requested at data/tables/<id>.parquet: an object that cannot exist, so every one
    was a guaranteed 404 on every refresh."""
    cli = _Cli([
        "data/tables/accounts.parquet",
        "data/tables/grants.parquet",
        "data/tables/discord_channels/1002533750636294144.parquet",
        "data/tables/discord_channels/1003621062094901379.parquet",
        "data/tables/notes.txt",
    ])
    assert sorted(webdb._table_blob_names(cli, "b")) == ["accounts", "grants"]


# ---- donor_files.tag is a MACHINE column ----------------------------------------------
def test_tag_cannot_be_written_through_the_inline_editor():
    """The dedupe tool writes `dup-of:<file_id>` and the revision pass writes
    `superseded-by:<file_id>`, and tooling PARSES those. It was also offered as a free-text box, so
    people typed into it — two rows ended up holding the literal placeholder "— tag". Free text is
    `notes` now; closing the write path server-side is what makes that true."""
    import server
    table, idcol, fields = server._INLINE_EDIT["donorfile"]
    assert "tag" not in fields, "tag is machine-written; humans get notes"
    assert "notes" in fields


def test_the_placeholder_is_cleared_but_real_tags_are_not(isolated_db):
    """`pii-delete-from-drive` is a live worklist — 11 files awaiting deletion in Drive — so the
    cleanup has to be surgical."""
    for fid, tag in (("P1", "— tag"), ("P2", "  — tag  "), ("K1", "pii-delete-from-drive"),
                     ("K2", "dup-of:abc123"), ("K3", "superseded-by:xyz"), ("K4", "")):
        webdb.insert("donor_files", {"file_id": fid, "donor": "D", "acc_id": "ACC-D",
                                     "name": fid + ".pdf", "tag": tag})
    webdb._migrate_clear_placeholder_tags()
    got = {r["file_id"]: (r["tag"] or "") for r in webdb.rows("donor_files")}
    assert got["P1"] == "" and got["P2"] == ""
    assert got["K1"] == "pii-delete-from-drive"
    assert got["K2"] == "dup-of:abc123" and got["K3"] == "superseded-by:xyz"
    assert isolated_db == [1]                      # snapshot refreshed


def test_clearing_placeholder_tags_twice_writes_once(isolated_db):
    webdb.insert("donor_files", {"file_id": "P1", "donor": "D", "acc_id": "ACC-D",
                                 "name": "p.pdf", "tag": "— tag"})
    webdb._migrate_clear_placeholder_tags()
    webdb._migrate_clear_placeholder_tags()
    assert isolated_db == [1]


def test_the_ui_shows_the_tag_but_offers_no_editor():
    """Both renderers — the list column and the tree row — must print it, not invite a click."""
    import pathlib
    html = (pathlib.Path(__file__).resolve().parent.parent / "apps_script" / "Preview.html").read_text()
    assert "_inlineText('donorfile',r.file_id,'tag'" not in html, "tag must not be inline-editable"
    assert "_inlineText('donorfile',r.file_id,'notes'" in html, "notes is where free text goes"
    assert html.count("r.tag||''") >= 2, "still shown in both the list and the tree"
