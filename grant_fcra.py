"""FC / NFC (FCRA or not) is a GRANT fact, not an account one (Dec 2026).

It used to live only on the account (`accounts.fc_nfc`), and every grant borrowed it. That
cannot describe a donor whose grants come from different pockets: a company that funds one
grant from its Indian CSR budget (NFC) and another from its overseas parent (FC). So each
grant now carries its own `grants.fc_nfc`, edited on the grant page.

The account field stays, as the default a NEW grant inherits and the fallback for a grant
nobody has classified yet. Three readers, one rule each, so the Giving list, its CSV and the
Budget-app feed cannot disagree:

  * `for_grant(grant, account)`  — the grant's own value, else its account's.
  * `for_account(grants, value)` — what the account page shows: its live grants' values rolled
    up ("FC", "NFC" or "FC + NFC"), else the account's own field.
  * `backfill()`                 — the one-time copy of each account's value onto its grants.

Grants join accounts by NAME (`grants.account`); there is no account_id column on grants.
"""
from __future__ import annotations

VALUES = ("FC", "NFC")
MIXED = "FC + NFC"


def _s(v) -> str:
    return str(v or "").strip()


def for_grant(grant: dict, account: dict | None = None) -> str:
    """The grant's FC/NFC: its own, else the account's (a grant nobody has classified yet)."""
    return _s((grant or {}).get("fc_nfc")) or _s((account or {}).get("fc_nfc"))


def for_account(grants, account_value: str = "") -> str:
    """Roll the live grants' FC/NFC up for the account page; the account's own field if none
    of its grants says. Archived grants don't count: a closed-out grant is not how the
    relationship is funded now."""
    seen = {_s(g.get("fc_nfc")) for g in grants or ()
            if not _s(g.get("archived")) and _s(g.get("fc_nfc"))}
    if len(seen) > 1:
        return MIXED
    return next(iter(seen), "") or _s(account_value)


def on_create(fields: dict, accounts) -> str:
    """The FC/NFC a NEW grant is saved with: the editor's pick, else the account's."""
    if _s(fields.get("fc_nfc")):
        return _s(fields["fc_nfc"])
    name = _s(fields.get("account"))
    return next((_s(a.get("fc_nfc")) for a in accounts or () if _s(a.get("account_name")) == name), "")


def backfill() -> None:
    """Copy each account's FC/NFC onto its grants that have none. Run ONCE per database
    (webdb._once): run every boot, it would re-fill a value someone blanked on purpose.
    Blanks only, so it never overwrites a grant someone has already classified."""
    import webdb
    with webdb._conn() as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"grants", "accounts"} <= tables:
            return
        for t in ("grants", "accounts"):   # an old-shaped database may lack either column
            if "fc_nfc" not in {r[1] for r in c.execute(f'PRAGMA table_info("{t}")')}:
                return
        name2v = {_s(r["account_name"]): _s(r["fc_nfc"])
                  for r in c.execute("SELECT account_name, fc_nfc FROM accounts")}
        n_fill = n_none = 0
        for g in c.execute("SELECT grant_id, account FROM grants "
                           "WHERE TRIM(IFNULL(fc_nfc,''))=''").fetchall():
            v = name2v.get(_s(g["account"]), "")
            if not v:
                n_none += 1
                continue
            c.execute("UPDATE grants SET fc_nfc=? WHERE grant_id=?", (v, g["grant_id"]))
            n_fill += 1
    print(f"[webdb] grant fc_nfc: copied {n_fill} from the account, "
          f"left {n_none} blank (account has none)")
