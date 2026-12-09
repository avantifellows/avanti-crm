"""Donor Files view: listDonorFiles match-label, inline reclassify+tag, parquet seed."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import pandas as pd  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return p


def _add(fid, **kw):
    row = {"file_id": fid, "donor": "Sample Group", "acc_id": "ACC-G", "name": fid + ".pdf",
           "mime": "application/pdf", "file_type": "PDF", "grant_id": "", "grant_source": "",
           "type_section": "", "fy": "FY 2024-25", "fy_source": "manifest", "description": "d",
           "drive_url": "https://drive.google.com/file/d/" + fid + "/view", "orig_path": "/" + fid,
           "review_status": "", "tag": "", "notes": "", "updated_by": "seed", "updated_at": webdb.now_iso()}
    row.update(kw)
    webdb.insert("donor_files", row)


def test_list_derives_match_label(db):
    _add("A", grant_id="EXF-ORG")
    _add("B", grant_id="?NEEDS-GRANT?")
    _add("C", grant_id="?NO-GRANT-IN-CRM?")
    _add("D", grant_id="")
    items = {r["file_id"]: r["match"] for r in server.listDonorFiles("u")["items"]}
    assert items == {"A": "Matched", "B": "Needs-review", "C": "No-CRM-grant", "D": "Needs-review"}


def test_inline_reclassify_and_note(db):
    _add("A", grant_id="?NEEDS-GRANT?")
    # free-vocab fields — no enum validation, pick-or-type
    server.setInlineField("u", "donorfile", "A", "grant_id", "EXF-ORG")
    server.setInlineField("u", "donorfile", "A", "review_status", "Reviewed")
    # Free text goes to notes. `tag` used to accept it, which is how two files came to hold the
    # literal placeholder "— tag" in a column the dedupe and revision tools parse.
    server.setInlineField("u", "donorfile", "A", "notes", "check the UC")
    with pytest.raises(ValueError):
        server.setInlineField("u", "donorfile", "A", "tag", "check the UC")
    r = webdb.one("donor_files", "file_id", "A")
    assert r["grant_id"] == "EXF-ORG" and r["review_status"] == "Reviewed" and r["notes"] == "check the UC"
    # a re-list now reports it Matched
    assert [x for x in server.listDonorFiles("u")["items"] if x["file_id"] == "A"][0]["match"] == "Matched"


def test_inline_rejects_unlisted_field(db):
    _add("A")
    with pytest.raises(ValueError):
        server.setInlineField("u", "donorfile", "A", "description", "hacked")  # not inline-editable
    with pytest.raises(ValueError):
        server.setInlineField("u", "donorfile", "A", "name", "renamed")


def test_seed_from_parquet_empty_only(db):
    # snapshot restores only when the table is empty (like team)
    df = pd.DataFrame([{"file_id": "Z", "donor": "X", "acc_id": "ACC-X", "name": "z.pdf",
                        "mime": "application/pdf", "file_type": "PDF", "grant_id": "G",
                        "grant_source": "manifest", "type_section": "", "fy": "", "fy_source": "",
                        "description": "", "drive_url": "", "orig_path": "", "review_status": "",
                        "tag": "", "notes": "", "updated_by": "seed", "updated_at": webdb.now_iso()}])
    datastore.write(df, "donor_files")
    webdb._seed_donor_files()
    assert len(webdb.rows("donor_files")) == 1
    # second call is a no-op (table not empty) — no duplicate
    webdb._seed_donor_files()
    assert len(webdb.rows("donor_files")) == 1


def test_match_grant_and_alias():
    import importlib.util, os
    here = os.path.join(os.path.dirname(__file__), "..", "reorg", "file-dumps")
    spec = importlib.util.spec_from_file_location("all_donors_dump", os.path.join(here, "all_donors_dump.py"))
    import org_config
    with org_config.override(drive_dump_account_alias={"ACC-EXAMPLEPROPS": "ACC-EXAMPLE"}):
        A = importlib.util.module_from_spec(spec); spec.loader.exec_module(A)
    # a stray second Drive folder consolidates to the single CRM account
    assert A.ACCOUNT_ALIAS["ACC-EXAMPLEPROPS"] == "ACC-EXAMPLE"
    active = {"FY 2024-25": ["G1"]}
    # donor-level file, donor has exactly ONE grant -> folds into it
    assert A.match_grant("(donor-level)", "FY 2024-25", active, ["G1"])[0] == "G1"
    # donor-level file, MULTI-grant donor, ambiguous FY -> stays donor-level (not forced)
    assert A.match_grant("(donor-level)", "FY 2099-00", {}, ["G1", "G2"])[0] == "(donor-level)"
    # explicit manifest grant is kept
    assert A.match_grant("EXF-ORG", "", {}, ["EXF-ORG"])[0] == "EXF-ORG"
    # unassigned, sole grant -> assigned
    assert A.match_grant("?NEEDS-GRANT?", "", {}, ["G1"])[0] == "G1"
    # unassigned, no CRM grant -> flagged
    assert A.match_grant("?NEEDS-GRANT?", "", {}, [])[0] == "?NO-GRANT-IN-CRM?"


def test_live_fy_guard():
    import importlib.util, os
    here = os.path.join(os.path.dirname(__file__), "..", "reorg", "file-dumps")
    spec = importlib.util.spec_from_file_location("refresh_live", os.path.join(here, "refresh_live.py"))
    RL = importlib.util.module_from_spec(spec); spec.loader.exec_module(RL)
    assert RL._valid_fy("FY 2024-25")
    assert not RL._valid_fy("FY 2025-20")     # malformed range year_label can emit
    assert not RL._valid_fy("")
    # a malformed year_label value falls back to the filename pattern
    assert RL._clean_fy("FY 2025-20", "Report FY 2023-24 final.pdf", "") == "FY 2023-24"
    # nothing usable -> blank
    assert RL._clean_fy("garbage", "no year here.pdf", "") == ""


def test_managed_lists_seeded():
    import list_admin
    assert "donor_file_type" in list_admin.LIST_META
    assert "Report / Update" in list_admin._SEED_EXTRA["donor_file_type"]
    assert "Unreviewed" in list_admin._SEED_EXTRA["donor_file_status"]


def test_snapshot_survives_the_canonical_sqlite_guard(db, monkeypatch, tmp_path):
    """donor_files is a protected table, so datastore.write refuses to snapshot it when
    AVANTI_SQLITE_PATH IS the live canonical DB — which is exactly prod. The export must
    write the parquet file itself, or the durable snapshot silently falls behind whatever
    was just written (it did, on 2026-07-31, for the Acme GIC reclassify + dup marking)."""
    _add("A", grant_id="EXF-ORG", review_status="Reviewed")
    monkeypatch.setenv("AVANTI_CANONICAL_PATH", webdb.DB_PATH)   # dest == canonical, as on prod
    assert webdb.export_donor_files_to_parquet() == 1
    t = pd.read_parquet(datastore.path("donor_files"))
    assert t.iloc[0]["review_status"] == "Reviewed"


def test_snapshot_reflects_edits_made_after_it(db, monkeypatch):
    _add("A", grant_id="?NEEDS-GRANT?")
    monkeypatch.setenv("AVANTI_CANONICAL_PATH", webdb.DB_PATH)
    webdb.export_donor_files_to_parquet()
    server.setInlineField("u", "donorfile", "A", "type_section", "Invoice / Bill")
    webdb.export_donor_files_to_parquet()
    t = pd.read_parquet(datastore.path("donor_files"))
    assert t.iloc[0]["type_section"] == "Invoice / Bill"


def test_the_hourly_sync_reads_and_classifies_new_files():
    """The sync types a new file from its FOLDER — the classifier that filed laptop invoices as
    agreements. Adjudication put the model at 76% right vs 16% for that rule, so new files must
    be read and promoted, not just synced. This guards the chain: dropping a line here would
    silently go back to folder-typing everything new, with nothing failing."""
    import pathlib
    sh = pathlib.Path(__file__).parent.parent / "vm/cron/tasks/donor_files_sync.sh"
    body = sh.read_text()
    assert "refresh_live.py" in body
    assert "donor_file_llm_type.py --limit" in body          # pass 1
    assert "--pass2" in body                                  # independent second read
    # READ-ONLY on purpose: promotion is a reviewed step, not an hourly side effect. The job
    # once ended with --apply and promoted 2,829 rows across four ticks with nobody reviewing.
    # Checked against EXECUTED lines only — the comment block documents the manual --apply.
    executed = [ln for ln in body.splitlines()
                if ln.strip() and not ln.strip().startswith("#")]
    # (The print-only `donor_file_promote.py --report` step was removed in Nov 2026.)
    assert not any("donor_file_promote.py" in ln for ln in executed)
    assert not any("--apply" in ln for ln in executed), "the hourly job must not write"
    # a cost fuse on both reads, so a bulk upload can't turn one tick into a large bill
    assert body.count("--limit 300") == 2


def test_the_sync_task_keeps_its_exec_bit():
    """A cron task without +x dies silently — it killed the nightly pipeline for four days in
    June 2026, and `deploy.sh` preserves the git mode, so the mode is what matters."""
    import subprocess
    import pathlib
    repo = pathlib.Path(__file__).parent.parent
    out = subprocess.run(["git", "ls-files", "-s", "vm/cron/tasks/donor_files_sync.sh"],
                         cwd=repo, capture_output=True, text=True).stdout
    assert out.startswith("100755"), f"expected mode 100755, got: {out.strip()!r}"


def test_a_two_digit_fy_in_the_filename_beats_the_upload_date():
    """"ACME GIC_FY 25-26_..." was read as FY 2026-27 (or FY 2023-24, depending purely on when
    the file happened to be uploaded) because FY_RE demands "FY 20xx-xx". The name was right all
    along. Note \\bFY does NOT work here — "_" is a word character and these names are
    underscore-delimited."""
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "reorg"))
    import reorg
    n = "ACME GIC_FY 25-26_Grant request letter.pdf"
    assert reorg.year_label(n, "/D/" + n, "AF India", "2023-07-01") == "FY 2025-26"
    assert reorg.year_label(n, "/D/" + n, "AF India", "2026-01-01") == "FY 2025-26"
    assert reorg.year_label("Report FY25-26 final.pdf", "/D/x", "AF India", "2020-01-01") == "FY 2025-26"
    # a name with no year still falls back to the upload date
    assert reorg.year_label("notes.pdf", "/D/notes.pdf", "AF India", "2023-07-01") == "FY 2023-24"


def test_the_list_ships_the_readable_grant_name(db):
    """The tree grouped by the grant CODE ("ACM-SCH"), which nobody reads as "Acme Girls
    Scholarship Project". The code stays available for editing; the NAME is what gets shown."""
    webdb.insert("grants", {"grant_id": "ACM-SCH", "grant_name": "Acme Girls Scholarship Project",
                            "account": "ACME GIC", "status": "Approved", "entity": "AF India"})
    _add("A", grant_id="ACM-SCH")
    item = [x for x in server.listDonorFiles("u")["items"] if x["file_id"] == "A"][0]
    assert item["grant_name"] == "Acme Girls Scholarship Project"
    assert item["grant_id"] == "ACM-SCH"


def test_a_file_with_no_grant_still_gets_a_blank_name(db):
    _add("B", grant_id="?NEEDS-GRANT?")
    item = [x for x in server.listDonorFiles("u")["items"] if x["file_id"] == "B"][0]
    assert item["grant_name"] == "" and item["match"] == "Needs-review"


def test_the_tree_redraws_after_an_inline_edit():
    """The tree groups by donor → grant → type, so an edit changes which branch a file belongs
    in. Without a redraw the file stays in its old folder and the edit looks like it did
    nothing — which is exactly what the owner hit after reviewing three files by hand."""
    import pathlib
    html = (pathlib.Path(__file__).parent.parent / "apps_script/Preview.html").read_text()
    i = html.find("function _inlineSave(")
    body = html[i:i + 1200]
    assert "_dfDrawTree()" in body, "an inline edit must redraw the tree"
    assert "window._dfRows" in body, "the tree's own cache must be patched too"


def test_the_fy_parser_survives_the_forms_the_team_actually_uses():
    """Three separate bugs, all found by making the parser argue with its own stored values."""
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "reorg"))
    import reorg
    yl = lambda n, p="", e="AF India", c="": reorg.year_label(n, p or ("/D/" + n), e, c)
    # 1. a 4-digit end year was truncated: "FY 2025-2026" became "FY 2025-20"
    assert yl("Budget FY 2025-2026 final.xlsx") == "FY 2025-26"
    # 2. a multi-year GRANT TERM is not an FY — it must not invent "FY 2026-31"
    assert yl("ACME GIC_FY 2026-31_Budget.xlsx") == "FY 2026-27"
    # 3. the FILENAME beats the folder; a folder called FY 2021-22 was relabelling the file
    assert reorg.year_label("Copy of FCRA FINANCIALS FY 22-23-signed.pdf",
                            "/Agami/FY 2021-22/Copy of FCRA FINANCIALS FY 22-23-signed.pdf",
                            "AF India", "") == "FY 2022-23"
    # the folder still decides when the filename says nothing
    assert reorg.year_label("scan001.pdf", "/Agami/FY 2021-22/scan001.pdf", "AF India", "") == "FY 2021-22"
    # AF USA books on the calendar year
    assert reorg.year_label("2024-10-15 Avanti Fellows.pdf", "/M/x.pdf", "AF USA", "") == "CY 2024"


def test_entity_resolves_through_acc_id_not_the_folder_name(db):
    """Two earlier attempts failed silently: joining grants on `account_id` resolved ZERO rows
    (grants link by NAME, their account_id is blank), and keying on the donor FOLDER name missed
    exactly the donors that matter — "AFUSAEXAMPLE" is nothing like "Jane Q. Example Jr.
    Family Foundation", so its AF USA files were labelled FY instead of CY."""
    import donor_file_classify as C
    webdb.insert("accounts", {"account_id": "ACC-M", "account_name": "Jane Q. Example Jr. Family Foundation"})
    webdb.insert("grants", {"grant_id": "M1", "grant_name": "M",
                            "account": "Jane Q. Example Jr. Family Foundation",
                            "entity": "AF USA", "status": "Approved"})
    assert C.account_entities().get("ACC-M") == "AF USA"


def test_an_account_with_grants_in_both_entities_is_not_guessed(db):
    """AF USA money mirrors to AF India as AFU-* grants, so an account really can hold both.
    A guess there mislabels the period on every one of its files."""
    import donor_file_classify as C
    webdb.insert("accounts", {"account_id": "ACC-B", "account_name": "Both Co"})
    webdb.insert("grants", {"grant_id": "B1", "grant_name": "a", "account": "Both Co",
                            "entity": "AF India", "status": "Approved"})
    webdb.insert("grants", {"grant_id": "B2", "grant_name": "b", "account": "Both Co",
                            "entity": "AF USA", "status": "Approved"})
    assert C.account_entities().get("ACC-B", "") == ""


def test_donor_files_gets_a_primary_key_on_an_old_table(tmp_path, monkeypatch):
    """Prod's table came from pandas to_sql — quoted columns, NO primary key — so nothing at the
    DB level stopped the same Drive file being inserted twice. That is uncomfortable for a table
    whose whole job is one row per immutable file_id, and whose duplicate detection assumes it."""
    import sqlite3
    p = str(tmp_path / "old.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    c = sqlite3.connect(p)
    c.execute('CREATE TABLE "donor_files" ("file_id" TEXT, "donor" TEXT, "name" TEXT)')
    c.execute('INSERT INTO donor_files VALUES ("A","Sample Group","a.pdf")')
    c.execute('INSERT INTO donor_files VALUES ("A","Sample Group","a.pdf")')   # only possible with no PK
    c.commit(); c.close()

    webdb.ensure_schema()
    sql = webdb.rows("sqlite_master") and None      # touch nothing; read the DDL directly
    with webdb._conn() as cn:
        ddl = cn.execute("SELECT sql FROM sqlite_master WHERE name='donor_files'").fetchone()[0]
        n = cn.execute("SELECT COUNT(*) FROM donor_files").fetchone()[0]
        left = cn.execute("SELECT name FROM sqlite_master WHERE name='_donor_files_old'").fetchone()
    assert "PRIMARY KEY" in ddl.upper()
    assert n == 1, "the duplicate should collapse to one row"
    assert left is None, "the temp table must not be left behind"
    assert webdb.one("donor_files", "file_id", "A")["name"] == "a.pdf"


def test_a_grant_is_assigned_only_when_the_period_leaves_one_candidate(db):
    """104 of Acme GIC's 123 ungranted files were resolvable from the period alone, because only
    one grant was funded that year. Two candidates means the folder or the content has to decide,
    and this pass does not make that judgement."""
    import donor_file_grant_fix as G
    webdb.insert("accounts", {"account_id": "ACC-X", "account_name": "Donor X"})
    webdb.insert("grants", {"grant_id": "G-OLD", "grant_name": "old", "account": "Donor X",
                            "entity": "AF India", "status": "Approved", "fy22_amount": "500000"})
    webdb.insert("grants", {"grant_id": "G-NEW", "grant_name": "new", "account": "Donor X",
                            "entity": "AF India", "status": "Approved", "fy26_amount": "700000"})
    _add("A", donor="Donor X", acc_id="ACC-X", grant_id="?NEEDS-GRANT?", fy="FY 2021-22")
    _add("B", donor="Donor X", acc_id="ACC-X", grant_id="?NEEDS-GRANT?", fy="FY 2030-31")
    got = {c["file_id"]: c["grant"] for c in G.plan()[0]}
    assert got.get("A") == "G-OLD"          # only G-OLD is funded in FY 2021-22
    assert "B" not in got                    # no grant funded that period -> left alone

    # a second grant funded the same year makes it ambiguous, so neither is chosen
    webdb.insert("grants", {"grant_id": "G-TWO", "grant_name": "two", "account": "Donor X",
                            "entity": "AF India", "status": "Approved", "fy22_amount": "100"})
    assert "A" not in {c["file_id"] for c in G.plan()[0]}


def test_an_archived_grant_is_not_a_candidate(db):
    """Archived grants are dead duplicates; counting them would make real periods look ambiguous."""
    import donor_file_grant_fix as G
    webdb.insert("accounts", {"account_id": "ACC-Y", "account_name": "Donor Y"})
    webdb.insert("grants", {"grant_id": "G-LIVE", "grant_name": "live", "account": "Donor Y",
                            "entity": "AF India", "status": "Approved", "fy26_amount": "1"})
    webdb.insert("grants", {"grant_id": "G-DEAD", "grant_name": "dead", "account": "Donor Y",
                            "entity": "AF India", "status": "Approved", "fy26_amount": "1",
                            "archived": "1"})
    _add("C", donor="Donor Y", acc_id="ACC-Y", grant_id="", fy="FY 2025-26")
    assert {c["file_id"]: c["grant"] for c in G.plan()[0]}.get("C") == "G-LIVE"


def test_the_pk_rebuild_carries_columns_that_are_not_in_human_ddl(tmp_path, monkeypatch):
    """HUMAN_DDL is NOT the whole schema — later columns live in _COLUMN_MIGRATIONS and are
    ALTERed in AFTER this migration runs. Rebuilding from HUMAN_DDL alone and copying by the NEW
    table's column list silently drops their data: on 2026-08-04 that destroyed 6,580 pass-1 and
    6,580 pass-2 model verdicts, restored from the pre-deploy backup."""
    import sqlite3
    p = str(tmp_path / "old.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    c = sqlite3.connect(p)
    # a no-PK table WITH the later-added columns populated, exactly like prod's was
    c.execute('CREATE TABLE "donor_files" ("file_id" TEXT, "donor" TEXT, "name" TEXT, '
              '"llm_type" TEXT, "llm_reason" TEXT, "llm2_type" TEXT)')
    c.execute('INSERT INTO donor_files VALUES ("A","Sample Group","a.pdf","Financials","spend report","Financials")')
    c.commit(); c.close()

    webdb.ensure_schema()
    r = webdb.one("donor_files", "file_id", "A")
    assert r["llm_type"] == "Financials", "a verdict must survive the rebuild"
    assert r["llm_reason"] == "spend report"
    assert r["llm2_type"] == "Financials"
    with webdb._conn() as cn:
        assert "PRIMARY KEY" in cn.execute(
            "SELECT sql FROM sqlite_master WHERE name='donor_files'").fetchone()[0].upper()


def test_a_newly_synced_file_arrives_with_no_guessed_type():
    """The model is the single classifier now. A keyword guess at insert time would be a
    confident-looking placeholder the review queue cannot tell from a real verdict — and those
    guesses are what filed laptop invoices as agreements. Blank + Unreviewed is honest."""
    import pathlib
    src = (pathlib.Path(__file__).parent.parent / "reorg/file-dumps/refresh_live.py").read_text()
    assert 'crm_type, conf, class_note = "", "", "awaiting the model read"' in src
    # the section call survives ONLY as a sub-type hint
    assert "ONLY for the sub-type hint" in src


def test_the_reader_takes_files_with_no_description():
    """The 162 files with no extractable text were skipped entirely, which is exactly why they
    were the last rows still typed by keyword fallbacks. Name + full path is usually enough."""
    import donor_file_llm_type as L
    p = L.SYSTEM.lower()
    assert "with no description" in p
    assert "is \"photos\", not a receipt" in p
    # and the candidate filter no longer requires one
    import inspect
    assert "A description is no longer required" in inspect.getdoc(L._candidates)


def test_the_pdf_extractor_falls_back_when_pdftotext_is_missing(monkeypatch, tmp_path):
    """`pdftotext` is a SYSTEM binary and it is not installed on the prod VM, so every PDF failed
    there — 115 of 119 unreadable files. The error said "FileNotFoundError: No such file or
    directory", naming the missing BINARY rather than the missing PDF, which is why it read like a
    Drive problem. pdfminer is already in the venv."""
    import sys
    import pathlib
    import subprocess
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "reorg/file-dumps"))
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "reorg"))
    import single_donor_dump as G

    monkeypatch.setattr(G, "_download", lambda fid: b"%PDF-1.4 fake")
    def no_binary(*a, **k):
        raise FileNotFoundError(2, "No such file or directory", "pdftotext")
    monkeypatch.setattr(subprocess, "run", no_binary)
    called = {}
    def fake_pdfminer(path, maxpages=None):
        called["path"] = path
        return "the real text of the document, long enough to be treated as extracted content"
    import pdfminer.high_level
    monkeypatch.setattr(pdfminer.high_level, "extract_text", fake_pdfminer)

    text, needs_gemini = G.extract_text("F1", "application/pdf", "x.pdf")
    assert called, "the fallback must be used when the binary is absent"
    assert "the real text" in text and needs_gemini is None


def test_docx_extraction_reads_tables_not_only_paragraphs(monkeypatch):
    """Reading only doc.paragraphs returned an EMPTY string for table-based documents — and a
    Utilization Certificate IS a table. 19 UCs (Examplegem's whole set) stored "(no extractable
    text)" and were typed from filename alone. An empty extract raises nothing, so it went unseen."""
    import io
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "reorg/file-dumps"))
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "reorg"))
    import docx
    import single_donor_dump as G

    d = docx.Document()
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "Utilisation Certificate"
    t.cell(0, 1).text = "FY 2025-26"
    t.cell(1, 0).text = "Amount utilised"
    t.cell(1, 1).text = "INR 50,00,000"
    buf = io.BytesIO()
    d.save(buf)
    monkeypatch.setattr(G, "_download", lambda fid: buf.getvalue())

    text, _ = G.extract_text("F1", "application/vnd.openxmlformats-officedocument."
                                   "wordprocessingml.document", "uc.docx")
    assert "Utilisation Certificate" in text
    assert "INR 50,00,000" in text, "table cells must be extracted, not just paragraphs"


# ---- staged save + the multi-year span --------------------------------------------------
def test_a_staged_row_is_written_in_one_call(db):
    _add("A", grant_id="?NEEDS-GRANT?")
    server.setInlineFields("u", "donorfile", "A", {
        "type_section": "Agreement / Grant Letter", "sub_type": "MoU",
        "fy": "FY 2025-26", "fy_to": "FY 2027-28", "notes": "3-year MoU"})
    r = webdb.one("donor_files", "file_id", "A")
    assert r["type_section"] == "Agreement / Grant Letter" and r["sub_type"] == "MoU"
    assert r["fy"] == "FY 2025-26" and r["fy_to"] == "FY 2027-28"
    assert r["notes"] == "3-year MoU"


def test_the_batch_write_honours_the_same_whitelist(db):
    """It loops setInlineField precisely so the whitelist, the enum checks and the change-log row
    can't be reimplemented slightly differently here."""
    _add("A")
    with pytest.raises(ValueError):
        server.setInlineFields("u", "donorfile", "A", {"tag": "nope"})      # machine-only
    with pytest.raises(ValueError):
        server.setInlineFields("u", "donorfile", "A", {"name": "renamed"})  # never editable


def test_every_staged_field_is_change_logged(db):
    """One Save is still one row per field in the log — that is what the Edit log is for."""
    _add("A")
    server.setInlineFields("u", "donorfile", "A", {"fy": "FY 2025-26", "fy_to": "FY 2026-27"})
    # inline edits record the detail as `new` ("fy=FY 2025-26"), not in a `field` column
    logged = [(r.get("new") or "") for r in webdb.rows("changelog")
              if r.get("table_name") == "donor_files" and r.get("row_id") == "A"]
    assert any(x.startswith("fy=") for x in logged)
    assert any(x.startswith("fy_to=") for x in logged)


def test_a_bad_field_stops_the_write_before_it(db):
    """Applied in order, so a rejected field can't leave half a row written after it."""
    _add("A")
    with pytest.raises(ValueError):
        server.setInlineFields("u", "donorfile", "A", {"fy": "FY 2025-26", "tag": "nope",
                                                       "notes": "should not land"})
    r = webdb.one("donor_files", "file_id", "A")
    assert r["fy"] == "FY 2025-26"          # applied before the bad one
    assert not (r["notes"] or "")           # never reached


def test_a_single_year_file_leaves_fy_to_blank(db):
    _add("A")
    server.setInlineFields("u", "donorfile", "A", {"fy": "FY 2025-26"})
    assert not (webdb.one("donor_files", "file_id", "A")["fy_to"] or "")


def test_each_file_row_carries_its_entity(db):
    """The period picker needs it: CY for AF USA, FY for AF India."""
    webdb.insert("grants", {"grant_id": "USA-1", "account": "Example Fund", "entity": "AF USA",
                            "status": "Signed", "archived": ""})
    webdb.insert("grants", {"grant_id": "IND-1", "account": "Acmefin", "entity": "AF India",
                            "status": "Signed", "archived": ""})
    _add("F1", donor="Example Fund", grant_id="USA-1")
    _add("F2", donor="Acmefin", grant_id="IND-1")
    _add("F3", donor="Example Fund", grant_id="")          # no grant → from the donor's grants
    rows = {r["file_id"]: r for r in server.listDonorFiles("u")["items"]}
    assert rows["F1"]["entity"] == "AF USA"
    assert rows["F2"]["entity"] == "AF India"
    assert rows["F3"]["entity"] == "AF USA", "the donor's grants agree, so the file inherits it"


def test_a_split_account_does_not_guess_an_entity(db):
    """An account can hold an AF India grant AND its AF USA mirror. Guessing there would relabel
    the wrong files, so an ungranted file on a split account gets no entity (and stays FY)."""
    webdb.insert("grants", {"grant_id": "A", "account": "Both", "entity": "AF USA",
                            "status": "Signed", "archived": ""})
    webdb.insert("grants", {"grant_id": "B", "account": "Both", "entity": "AF India",
                            "status": "Signed", "archived": ""})
    _add("F1", donor="Both", grant_id="")
    _add("F2", donor="Both", grant_id="A")            # but a file WITH a grant is unambiguous
    rows = {r["file_id"]: r for r in server.listDonorFiles("u")["items"]}
    assert rows["F1"]["entity"] == ""
    assert rows["F2"]["entity"] == "AF USA"


def test_the_file_list_ships_each_donors_grants_for_the_picker(db):
    """The tree had no grant control at all, so an untagged file could not be given one."""
    webdb.insert("grants", {"grant_id": "ADB-1", "account": "Sample Corp", "grant_name": "CoE",
                            "status": "Signed", "archived": ""})
    webdb.insert("grants", {"grant_id": "OLD-1", "account": "Sample Corp", "grant_name": "Old",
                            "status": "Signed", "archived": "1"})     # archived: not offered
    webdb.insert("grants", {"grant_id": "OTH-1", "account": "Other", "grant_name": "Other",
                            "status": "Signed", "archived": ""})
    _add("F1", donor="Sample Corp", grant_id="")
    res = server.listDonorFiles("u")
    picks = res["grants"]
    assert [g["id"] for g in picks.get("Sample Corp", [])] == ["ADB-1"], "live grants only"
    assert "OTH-1" not in [g["id"] for g in picks.get("Sample Corp", [])]
    assert picks["Sample Corp"][0]["label"], "the label is what a person reads, not the code"
