"""Giving vehicles — a family foundation or a named donor-advised fund that is really one
person (or one couple) giving.

THE PROBLEM. An account's `type` decides two different things. For money it is right to call
the Asha Example Family Foundation a Foundation: the cheque is the foundation's, so it gets the
'fdn' confirmation (receipts.variant_for), sits in the institutional half of the Giving page and
carries its own grants. For comms it is wrong: when the team asks for "our individual donors"
for an event invite, a newsletter or a thank-you, Asha Example belongs on that list, and
the app's test for a person was `type == 'Individual'`, so she never appeared.

THE RULE. `type` stays what the money is. Two account columns say who is behind it:

  * `giving_vehicle` — '' (not a vehicle), 'Family foundation' (a private foundation, trust or
    LLC a family controls) or 'DAF' (a named donor-advised fund booked as its own account, e.g.
    the Example Family Charitable Fund). A DAF *sponsor* (Fidelity Charitable, a community foundation) is never
    flagged: it serves thousands of donors, and its gifts belong on the recommender's own
    Individual account, which is where the platform imports already put them.
  * `vehicle_people` — the contact_id(s) of the person or people behind it, comma-separated.
    Not every contact on the account: a vehicle's linked contacts are mostly its staff (SASA's
    programme lead, Sar-La's accounts and coordinators), who must not get donor mail.

Giving is untouched — totals stay on the vehicle account, `server._is_giving` still decides what
counts, and nothing is credited twice. Only the "who is an individual donor" question changes:
the people in `vehicle_people` of an account that has given are donors, alongside the contacts
of Individual accounts (server.listContacts, which the Contacts donor filter and the event
guest book both read).
"""
from __future__ import annotations

import hashlib

import webdb

VEHICLES = ("Family foundation", "DAF")

# The accounts confirmed as giving vehicles, with the person behind each. Names donors, so
# it is Avanti's private config (org_config.py, key `giving_vehicle_backfill`):
#     {"ACC-EXAMPLE": ["Family foundation", ["C-0001"]]}
# Applied once by `migrate` (keyed on a digest of this map): it fills blanks only and never
# re-applies, so a later edit in the app is not undone by the hourly startup re-run.
def backfill() -> dict:
    import org_config
    raw = org_config.get("giving_vehicle_backfill", {}) or {}
    # tuples, so the digest of an unchanged map matches the one recorded before it moved
    return {aid: (v[0], tuple(v[1])) for aid, v in raw.items()}


def people(acct: dict) -> list[str]:
    """The contact_ids behind a vehicle account ([] when it is not one)."""
    if not (acct.get("giving_vehicle") or "").strip():
        return []
    return [p.strip() for p in str(acct.get("vehicle_people") or "").split(",") if p.strip()]


def people_map(accounts: list[dict]) -> dict:
    """{contact_id: [vehicle account_name, ...]} — the vehicles each person gives through."""
    out: dict = {}
    for a in accounts:
        if str(a.get("archived") or "").strip():
            continue
        for cid in people(a):
            out.setdefault(cid, []).append(a.get("account_name") or "")
    return out


def _editor(user):
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can edit an account")


def _account(account_id):
    row = webdb.one("accounts", "account_id", account_id)
    if not row:
        raise ValueError("account not found")
    return row


def setGivingVehicle(user, account_id, vehicle=""):
    """Mark an account as a giving vehicle ('Family foundation' / 'DAF') or clear it ('').
    A targeted update, never a partial saveRecord (which would blank the other fields).
    An Individual account is already a person, so it cannot also be a vehicle."""
    _editor(user)
    v = (vehicle or "").strip()
    if v and v not in VEHICLES:
        raise ValueError(f"invalid giving vehicle {vehicle!r} (use one of: {', '.join(VEHICLES)}, or blank)")
    row = _account(account_id)
    if v and (row.get("type") or "") == "Individual":
        raise ValueError("an Individual account is already a person; only an organisation can be a giving vehicle")
    old = row.get("giving_vehicle") or ""
    if old != v:
        webdb.update_fields("accounts", "account_id", account_id, {"giving_vehicle": v})
        webdb.log_change("accounts", account_id, "edit", user,
                         [{"field": "giving_vehicle", "old": old, "new": v}])
    return {"giving_vehicle": v, "vehicle_people": row.get("vehicle_people") or ""}


def setVehiclePerson(user, account_id, contact_id, on=True):
    """Add (on) or remove a contact as a person behind a vehicle account."""
    _editor(user)
    row = _account(account_id)
    if not webdb.one("contacts", "contact_id", contact_id):
        raise ValueError("contact not found")
    old = row.get("vehicle_people") or ""
    ids = [p.strip() for p in old.split(",") if p.strip()]
    if on and contact_id not in ids:
        ids.append(contact_id)
    elif not on:
        ids = [p for p in ids if p != contact_id]
    new = ",".join(ids)
    if new != old:
        webdb.update_fields("accounts", "account_id", account_id, {"vehicle_people": new})
        webdb.log_change("accounts", account_id, "edit", user,
                         [{"field": "vehicle_people", "old": old, "new": new}])
    return {"giving_vehicle": row.get("giving_vehicle") or "", "vehicle_people": new}


def migrate(user: str = "giving-vehicle-backfill") -> dict:
    """Apply backfill() once per version of the map. Upgrade-only: sets `giving_vehicle` and
    `vehicle_people` only where blank, and links each person to the vehicle account by name
    (contacts.account is a comma-separated name list) only where they are not linked yet."""
    key = "giving_vehicle_backfill:" + hashlib.sha1(repr(sorted(backfill().items())).encode()).hexdigest()[:12]
    done = {"vehicles": 0, "people": 0, "links": 0}
    with webdb._conn() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info("accounts")')}
        if not {"giving_vehicle", "vehicle_people"} <= cols:
            return {"skipped": True}
        if c.execute("SELECT 1 FROM app_config WHERE key=?", (key,)).fetchone():
            return {"skipped": True}
        for aid, (vehicle, cids) in backfill().items():
            a = c.execute("SELECT account_name, giving_vehicle, vehicle_people FROM accounts "
                          "WHERE account_id=?", (aid,)).fetchone()
            if not a:
                continue
            name = a[0] or ""
            if not (a[1] or "").strip():
                c.execute("UPDATE accounts SET giving_vehicle=? WHERE account_id=?", (vehicle, aid))
                done["vehicles"] += 1
            live = [cid for cid in cids
                    if c.execute("SELECT 1 FROM contacts WHERE contact_id=?", (cid,)).fetchone()]
            if live and not (a[2] or "").strip():
                c.execute("UPDATE accounts SET vehicle_people=? WHERE account_id=?", (",".join(live), aid))
                done["people"] += 1
            for cid in live:
                cur = c.execute("SELECT account FROM contacts WHERE contact_id=?", (cid,)).fetchone()[0] or ""
                names = [n.strip() for n in cur.split(",") if n.strip()]
                if name and name.lower() not in {n.lower() for n in names}:
                    c.execute("UPDATE contacts SET account=? WHERE contact_id=?",
                              (", ".join(names + [name]), cid))
                    done["links"] += 1
        # Written here, not via webdb.config_set: that calls ensure_schema, which is what is
        # running this migration.
        c.execute("INSERT OR REPLACE INTO app_config(key,value,updated_by,updated_at) VALUES (?,?,?,?)",
                  (key, repr(done), user, webdb.now_iso()))
    return done
