"""Corpus (endowment) gifts: the principal is kept, and only the interest is spent (Dec 2026).

A corpus donor gives once. The principal sits in a deposit on the balance sheet, and each year the
interest it earns is money the programmes can use. The CRM had no way to say that. The principal had
no place at all, and the interest was entered as an ordinary Approved grant, so every year it counted
as a fresh commitment from the donor, asked to be renewed, and hid the real gifts the donor made in
the same years (Giving shows a person by their grant when they hold one).

Two marks say it now, and this module owns both:

  a gift tagged `Corpus`                 the principal. constants.NON_DONATION_TAGS holds the tag, so
                                         it is in no giving total, no lifetime figure and no receipt
                                         queue. Unlike the other tags there it does have a donor.
  a grant of type `Corpus interest`      the interest: fyNN_amount is what came in that year (the
                                         interest, and any corpus money paid back) and
                                         fyNN_carry the unspent interest brought into it. The money is
                                         available to spend, so cost centres, the budget feed, reports
                                         and compliance still read it like any other grant. It is not a
                                         commitment from the donor, so Giving's totals and stages, the
                                         account's committed figure, renewals and next moves leave it out.

An account with either one is a corpus donor. With no gift this year and no open ask its stage is
`Corpus donor`: never due to renew and never lapsed (donor_renewal.stage, server._account_stage).

What the pages show: `for_account` (the Corpus card on the account page) and `giving_rows` (the
Corpus interest panel under Giving's Committed sheet). Neither is added to a total.
"""
from __future__ import annotations

import datetime as _dt

import webdb
from constants import CORPUS_TAG

INTEREST = "Corpus interest"      # grants.grant_type
STAGE = "Corpus donor"            # the derived account stage
_YEARS = range(21, 33)            # the grants table's fy21_amount … fy32_amount
_IDS: dict = {}                   # {db stamp: the corpus donors' account ids}: one read per change


def is_interest(g: dict) -> bool:
    """A grant row that records a corpus's yearly interest."""
    return (g.get("grant_type") or "").strip().lower() == INTEREST.lower()


def is_gift(d: dict) -> bool:
    """A donations row that is the principal of a corpus, from a known donor."""
    return bool(d.get("account_id")) and (d.get("tag_type") or "") == CORPUS_TAG


def _live(g: dict) -> bool:
    return not str(g.get("archived") or "").strip()


def _num(v) -> float:
    try:
        return float(str(v or 0).replace(",", ""))
    except ValueError:
        return 0.0


def _date(s):
    try:
        return _dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _read_ids() -> frozenset:
    """One narrow query, not the tables: listContacts and listAccounts ask this for every account. A
    grant names its account by id or by name."""
    if not all(webdb.has_table(t) for t in ("donations", "grants", "accounts")):
        return frozenset()
    with webdb._conn() as c:
        return frozenset(r[0] for r in c.execute(
            "SELECT account_id FROM donations WHERE tag_type=? AND IFNULL(account_id,'')<>'' "
            "UNION SELECT a.account_id FROM grants g JOIN accounts a ON g.account IN (a.account_id, a.account_name) "
            "WHERE LOWER(TRIM(IFNULL(g.grant_type,'')))=? AND TRIM(IFNULL(g.archived,''))=''",
            (CORPUS_TAG, INTEREST.lower())))


def donor_ids() -> frozenset:
    """Every account that gave a corpus or holds a live corpus-interest grant."""
    stamp = webdb._db_stamp()
    if stamp is None:
        return _read_ids()
    if stamp not in _IDS:
        ids = _read_ids()
        _IDS.clear()
        _IDS[stamp] = ids
        return ids
    return _IDS[stamp]


def is_donor(account_id: str) -> bool:
    return bool(account_id) and account_id in donor_ids()


# ── What the pages show ──
def for_account(account_id: str, grants: list, donations: list) -> dict | None:
    """The account page's Corpus card, or None for an account with no corpus. `grants` are the
    account's own rows.

      gifts     the principal, newest first
      interest  per interest grant: its years with money, newest first. interest = fyNN_amount,
                carry = the unspent interest brought in, available = the two together
    """
    gifts = [{"donation_id": d.get("donation_id") or "", "date": str(d.get("date") or "")[:10],
              "amount": _num(d.get("amount")), "currency": d.get("currency") or "", "entity": d.get("entity") or ""}
             for d in donations if is_gift(d) and d["account_id"] == account_id]
    gifts.sort(key=lambda g: g["date"], reverse=True)
    interest = []
    for g in grants:
        if not (_live(g) and is_interest(g)):
            continue
        years = []
        for y in reversed(_YEARS):
            i, c = _num(g.get(f"fy{y}_amount")), _num(g.get(f"fy{y}_carry"))
            if i or c:
                years.append({"year": y, "interest": i, "carry": c, "available": i + c})
        interest.append({"grant_id": g.get("grant_id") or "", "grant_name": g.get("grant_name") or "",
                         "entity": g.get("entity") or "AF India", "currency": g.get("currency") or "", "years": years})
    return {"gifts": gifts, "interest": interest} if gifts or interest else None


def giving_rows(out: dict, grants: list, accts: list, donations: list, back: int) -> None:
    """Adds `corpus` to each entity of a getPipeline payload: one row per interest grant, plus one per
    donor whose principal has no interest grant. A past year shows only what it had. The principal is
    on a donor's first row only, so nothing is there twice."""
    import fx
    import giving_export
    import grant_renewals
    by_ref = {a.get("account_name"): a for a in accts}
    by_ref.update({a.get("account_id"): a for a in accts})
    for ent, E in out.items():
        y, cur = giving_export.year_of(ent, back), E.get("currency") or ("USD" if ent == "AF USA" else "INR")
        principal: dict = {}
        for d in donations:
            if not is_gift(d) or (d.get("entity") or "") != ent:
                continue
            dt = _date(d.get("date"))
            if dt and grant_renewals.year_of(dt, ent) <= y:
                aid = d["account_id"]
                principal[aid] = principal.get(aid, 0.0) + fx.convert(d.get("amount"), d.get("currency"), cur)
        rows = []

        def add(acct, g):
            aid = acct.get("account_id") or ""
            interest, carry = _num(g.get(f"fy{y}_amount")), _num(g.get(f"fy{y}_carry"))
            rows.append({"account_id": aid, "account": acct.get("account_name") or g.get("account") or "",
                         "fr_poc": acct.get("fr_poc") or "", "grant_id": g.get("grant_id") or "",
                         "grant_name": g.get("grant_name") or "", "interest": interest, "carry": carry,
                         "available": interest + carry, "principal": round(principal.pop(aid, 0.0), 2)})
        for g in grants:
            if _live(g) and is_interest(g) and (g.get("entity") or "AF India") == ent:
                if back <= 0 or _num(g.get(f"fy{y}_amount")) or _num(g.get(f"fy{y}_carry")):
                    add(by_ref.get(g.get("account_id") or g.get("account")) or {}, g)
        for aid in list(principal):
            add(by_ref.get(aid) or {"account_id": aid}, {})
        E["corpus"] = sorted(rows, key=lambda r: (-r["available"], -r["principal"], r["account"]))


# ── Write ──
def addCorpusGift(user, account_id, date, amount, note=""):
    """Record the principal of a corpus gift to AF India, in rupees. It has no other way in: AF India has
    no bank feed. A gift to AF USA arrives through the feed, so it is tagged Corpus on Bank Recon
    instead. `note` says what it was (cash, shares) and where the figure comes from."""
    import grant_renewals
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can record a corpus gift")
    a = webdb.one("accounts", "account_id", account_id)
    if not a or not _live(a):
        raise ValueError(f"account {account_id!r} not found")
    d = _date(date)
    if not d or d > _dt.date.today():
        raise ValueError("the date must be a past day, as YYYY-MM-DD")
    try:
        n = float(str(amount).replace(",", ""))
    except ValueError:
        raise ValueError(f"{amount!r} is not an amount") from None
    if not 0 < n < 1e12:
        raise ValueError("the amount must be more than zero")
    for x in webdb.rows("donations", "account_id=? AND tag_type=?", (account_id, CORPUS_TAG)):
        if str(x.get("date") or "")[:10] == d.isoformat() and _num(x.get("amount")) == n:
            raise ValueError(f"this corpus gift is already recorded ({x['donation_id']})")
    did, name, now = webdb.new_id("CORPUS"), a.get("account_name") or "", webdb.now_iso()
    webdb.insert("donations", {
        "donation_id": did, "platform": "Corpus", "date": d.isoformat(),
        "year": f"FY{grant_renewals.year_of(d, 'AF India'):02d}", "currency": "INR", "amount": n,
        "donor_name": name, "account_name": name, "account_id": account_id,
        "entity": "AF India", "legal_entity": "AF India", "tag_type": CORPUS_TAG,
        "source": "manual_corpus", "notes": (note or "").strip(), "ingested_at": now,
        "tag_source": "manual_ui", "tagged_by": user, "tagged_at": now})
    webdb.log("donations", did, "add", f"corpus gift acct={account_id} amount={n} date={d.isoformat()}", user)
    return {"ok": True, "donation_id": did}
