"""Canonical Google Drive reference for the CRM — the ONE place drive + folder ids
live. Ships to the VM via deploy (root ``*.py``); mirrors ``constants.py``'s
"single source of truth" pattern. Import ids from here instead of hardcoding a
literal — a folder move then changes one line, not five files.

Verified live via the runner service account, which has write access to all three
shared drives below.
"""
from __future__ import annotations

# --- Shared drives (drive-level ids) ---
SHARED_DRIVES = {
    "fundraising": "0AE_WjboA9I0RUk9PVA",   # AF Fundraising & Comms
    "af_usa":      "0AJkB5YB2dmpIUk9PVA",   # Avanti Fellows USA (donation receipts, board minutes)
    "finance":     "0ABcUSXSYNG9EUk9PVA",   # Finance (80G receipts)
}
# Back-compat alias — the FR drive was referenced under 4 names across the code.
FUNDRAISING = SHARED_DRIVES["fundraising"]

# --- Per-entity donor-receipt archives: root folder + the drive it lives in ---
# Year subfolders (<YYYY>) are created/reused under each root.
RECEIPTS = {
    "AF USA":   {"drive": "af_usa",  "root": "1b7uMr9R5wDt-ubbJba64uNCvbRKxRsWR"},  # "Donation Receipts"
    "AF India": {"drive": "finance", "root": "1akwdWGGc16aUGdj8O2VYBg9xvtK7utT9"},  # "05. 80G Receipts"
}

# --- Single-purpose folders ---
BACKUP_FOLDER = "1JY8x6Hu0FOe_E641-iyEtDuvSGeC75lz"   # nightly DB backup target (backup_db_to_drive)
DONORS_PARENT = "1ngzLH_CVlXS_VVbYjiGm6UeN3tW-l1V0"   # "02 · Donors" parent (reorg tooling)
# Virtual Office archive (mystartupcfo / tax-filer): scanned checks + a
# virtual_office_attachments.csv mapping. Used to enrich remote-deposit receipts with
# the real payer/drawer + a link to the check scan (virtual_office.py).
VIRTUAL_OFFICE = "1fhGCA9EzwGpBn2E9GsaSvGzwO9eQeY1D"
# "11 - Virtual Office" (AF USA shared drive) — auto-archive of My Tax Filer / MyStartupCFO
# check + document attachments; virtual_office_archive.py files into Checks/ + Documents/ here.
VIRTUAL_OFFICE = "1fhGCA9EzwGpBn2E9GsaSvGzwO9eQeY1D"

# --- Spreadsheets (each consumer keeps its own env-var override; this is the default) ---
SHEETS = {
    "cashflow":  "1W85KK9PS2uWpzHnGEoJEy7B9nAQlJeBXxelu5N_hyqA",
    "donations": "1yj-e1Pl1mvM5vhRNXfIgAuoSve5d9IrSI55ehWHzovU",
    "crm":       "1Kd5stKSvvSjQzjG9wZ1udc7ytUE2GnWpH-c5Zku8cDA",
    # "Donor Comms Requirements" — the comms team's plan per donor/grant: core-donor flag,
    # engagement level, official SM handles, quarterly deliverables, the donor's own ask.
    # Read by comms_plan.py.
    "comms":     "1E_f4l6Xw2Y6S0PZK_u9LBF56Mbq4i3qY9Ic9-_rewl0",
}


def shared_drive(key: str) -> str:
    return SHARED_DRIVES[key]


def receipts_target(entity: str):
    """(drive_id, root_folder_id) for an entity's receipt archive, or None."""
    r = RECEIPTS.get(entity)
    return (SHARED_DRIVES[r["drive"]], r["root"]) if r else None


# --- Canonical per-donor root folders ---
# One Drive folder per donor account, and a second (or third) for an account formed by a
# merge whose Drive folders were not merged. Both name real donors, so they are Avanti's
# private config (org_config.py):
#   donor_drive_roots        {account_id: folder_id}  — the PRIMARY folder, also what
#                            webdb._migrate_repoint_donor_folder_links writes to folder_link
#   donor_drive_extra_roots  {folder_id: account_id}  — further roots of a merged account
# e.g. {"ACC-EXAMPLE": "1AbC..."} and {"1XyZ...": "ACC-EXAMPLE"}. A folder in NEITHER map
# produces Drive rows tagged to an account that no longer exists — invisible to the
# Agreements gap map and to doc_sweep. Base URL: https://drive.google.com/drive/folders/<id>
def donor_roots() -> dict:
    import org_config
    return dict(org_config.get("donor_drive_roots", {}))


def extra_donor_roots() -> dict:
    import org_config
    return dict(org_config.get("donor_drive_extra_roots", {}))


def root_to_account() -> dict:
    """{root folder id: account id} across both maps — what a Drive walk needs."""
    return {**{v: k for k, v in donor_roots().items()}, **extra_donor_roots()}
