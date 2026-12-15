"""The rows `webdb.merge_contact` has to carry from a duplicate to its keeper beyond the core
four (donations, event attendance, notes, list memberships), run inside the merge's own
transaction so the merge moves all of it or none of it.

Every table with a `contact_id` column, and what a merge does with it:

  contact_phones        UNION — the dup's numbers join the keeper's (one row per contact,
                        deduped on the last ten digits by contact_phones.normalize), then the
                        dup's row goes. Before this, a merge orphaned the dup's phone.
  target_gifts          REPOINT — a gift target set on the dup now belongs to the keeper.
  donation_aliases      REPOINT — so the next import of that alias attributes to the keeper.
  google_contact_links  REPOINT per owner where the keeper has no link of its own, with the
                        push hash cleared so the next push rewrites that Google person as the
                        keeper. Where the keeper already has a link in that book, the dup's
                        row is DELETED and its Google person QUEUED in google_contact_deletes:
                        the next live push deletes the card if the push created it
                        (clientData crm_created=1, still keyed to the dup), backing it up
                        first, and only takes a card the user made out of the "Avanti CRM"
                        group. Leaving the row (as before Dec 2026) took the card out of the
                        group but left the CRM-made card in the book, a visible duplicate.
                        A dup linked to the very person the keeper holds is just dropped.
  google_contact_backup LEFT — the saved versions of each Google person; history, and
                        `restore` still finds the person through the repointed link.
  sheet_contacts        LEFT — a mirror of the old sheet, rebuilt from the sheet.
  contacts.ea_to_contact_id  REPOINT — an EA of the dup now assists the keeper; the keeper takes
                        the dup's own link when it has none (ea_links.merge_into).

`tasks.contact`, `account_tasks.contact` and `account_updates.contact` hold names, not ids.

Phones are admin-only: nothing here returns, prints or logs a number, only counts.
"""
from __future__ import annotations

import contact_phones


def _has(c, table: str) -> bool:
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())


def _union_phones(c, dup_id: str, keeper_id: str, user: str, now: str) -> int:
    """Fold the dup's numbers into the keeper's row; returns how many numbers the keeper gained."""
    if not _has(c, "contact_phones"):
        return 0
    row = c.execute("SELECT phone FROM contact_phones WHERE contact_id=?", (dup_id,)).fetchone()
    if not row:
        return 0
    have = c.execute("SELECT phone FROM contact_phones WHERE contact_id=?", (keeper_id,)).fetchone()
    have = contact_phones.normalize(have[0] if have else "")
    merged = contact_phones.normalize(", ".join(x for x in (have, row[0]) if x))   # keeper's spellings first
    gained = len([x for x in merged.split(", ") if x]) - len([x for x in have.split(", ") if x])
    if gained:
        c.execute("INSERT INTO contact_phones (contact_id, phone, updated_by, updated_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(contact_id) DO UPDATE SET phone=excluded.phone, "
                  "updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                  (keeper_id, merged, user, now))
    c.execute("DELETE FROM contact_phones WHERE contact_id=?", (dup_id,))
    return gained


def _repoint_google_links(c, dup_id: str, keeper_id: str, now: str) -> tuple[int, int]:
    """Returns (links repointed to the keeper, Google people queued for the next push)."""
    if not _has(c, "google_contact_links"):
        return 0, 0
    import google_contacts   # late: it imports webdb; owns the queue's DDL
    c.execute(google_contacts.DELETES_DDL)
    both = "owner IN (SELECT owner FROM google_contact_links WHERE contact_id=?)"
    queued = c.execute(
        "INSERT OR IGNORE INTO google_contact_deletes(owner, resource_name, contact_id, keeper_id, queued_at) "
        f"SELECT d.owner, d.resource_name, d.contact_id, ?, ? FROM google_contact_links d WHERE d.contact_id=? AND d.{both} "
        "AND IFNULL(d.resource_name,'') <> '' AND d.resource_name NOT IN "
        "(SELECT resource_name FROM google_contact_links k WHERE k.owner=d.owner AND k.contact_id=?)",
        (keeper_id, now, dup_id, keeper_id, keeper_id)).rowcount
    c.execute(f"DELETE FROM google_contact_links WHERE contact_id=? AND {both}", (dup_id, keeper_id))
    moved = c.execute("UPDATE google_contact_links SET contact_id=?, pushed_hash='' WHERE contact_id=?",
                      (keeper_id, dup_id)).rowcount
    return moved, queued


def move_rows(c, dup_id: str, keeper_id: str, user: str, now: str) -> dict:
    """Carry the dup's phones, target gifts, aliases and Google links to the keeper, on the
    merge's open connection `c`. Returns counts per table (phones = numbers the keeper gained;
    google_contact_deletes = the dup's Google people queued for the next push)."""
    counts = {"contact_phones": _union_phones(c, dup_id, keeper_id, user, now)}
    for t in ("target_gifts", "donation_aliases"):
        counts[t] = (c.execute(f'UPDATE "{t}" SET contact_id=? WHERE contact_id=?', (keeper_id, dup_id)).rowcount
                     if _has(c, t) else 0)
    counts["google_contact_links"], counts["google_contact_deletes"] = _repoint_google_links(c, dup_id, keeper_id, now)
    import ea_links   # late: ea_links imports webdb
    counts["ea_links"] = ea_links.merge_into(c, dup_id, keeper_id)   # EAs of the dup now assist the keeper
    return counts
