"""drive_config — the canonical Google Drive reference. Locks the receipts targets,
the FR-drive alias, and the donor-root map that webdb's folder_link migration reads.
"""
import drive_config as dc


def test_receipts_targets():
    assert dc.receipts_target("AF USA") == ("0AJkB5YB2dmpIUk9PVA", "1b7uMr9R5wDt-ubbJba64uNCvbRKxRsWR")
    assert dc.receipts_target("AF India") == ("0ABcUSXSYNG9EUk9PVA", "1akwdWGGc16aUGdj8O2VYBg9xvtK7utT9")
    assert dc.receipts_target("Nonexistent") is None


def test_fundraising_alias():
    assert dc.FUNDRAISING == dc.SHARED_DRIVES["fundraising"] == "0AE_WjboA9I0RUk9PVA"
    assert set(dc.SHARED_DRIVES) == {"fundraising", "af_usa", "finance"}


def test_donor_roots_come_from_org_config():
    import org_config
    with org_config.override(donor_drive_roots={"ACC-EXAMPLE": "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"},
                             donor_drive_extra_roots={"1ZzZzZzZzZzZzZzZzZzZzZzZzZz012345": "ACC-EXAMPLE"}):
        assert dc.donor_roots() == {"ACC-EXAMPLE": "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"}
        assert dc.root_to_account() == {"1AbCdEfGhIjKlMnOpQrStUvWxYz012345": "ACC-EXAMPLE",
                                        "1ZzZzZzZzZzZzZzZzZzZzZzZzZz012345": "ACC-EXAMPLE"}


def test_unconfigured_means_no_donor_roots():
    assert dc.donor_roots() == {} and dc.root_to_account() == {}


def test_webdb_migration_uses_drive_config():
    # the folder_link migration must source its map from drive_config (no inline dup).
    import webdb
    src = open(webdb.__file__).read()
    assert "drive_config.donor_roots()" in src
