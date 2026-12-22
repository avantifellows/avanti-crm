"""Donors who give without a grant: when they are due to renew, and for how much (Dec 2026).

WHY. Until now every individual donor carried an "ask" (the target_gifts table): a machine copy of
their last gift, dated a year later, with its own statuses (open, asked, given, skipped) and its
own task lane. 332 of the 350 were untouched copies. Akshay, 21 Dec 2026: retire them. The amount
becomes the expected renewal, a first ask is a Pipeline item (a grant) like anyone else's, and
people stay on Renewals, marked for renewal or not, until three years pass with no gift.

So nothing is stored per donor any more except what a person decided:
  accounts.no_renewal                        "1": do not ask them to renew (giving_stages.setDonorNoRenewal)
  accounts.renewal_amount / _entity / _year  the amount someone expects instead of the default, for
                                             one entity and one of its years (two digits)
Everything else is worked out from the gifts (account_gifts.counts):

  standing      Committed gave this year, Renewals gave last year and not yet this year, Lapsed gave
                before that or marked Not renewing
  primary       a donor who has given to both entities belongs to the one they gave to last: it alone
                renews them, or counts them lapsed. Money in this year still counts where it came in
  expected      the amount a person set for that entity and year, else their last gift again (for
                someone who gives regularly, the year's total)
  recurring     gifts in RECURRING_MONTHS different months of the last RECURRING_DAYS: they give on
                their own schedule, so no renewal is chased
  moves         the donor's next move for next_move.py (the rules are in its docstring)

A year is the entity's own: AF India Apr to Mar, AF USA the calendar year (grant_renewals.year_of).
"""
from __future__ import annotations

import datetime as _dt
import os

import account_gifts
import corpus
import fx
import grant_funnel
import grant_renewals
import webdb

LAPSE_YEARS = 3             # after this many years with no gift a donor drops off Giving
RECURRING_DAYS, RECURRING_MONTHS = 120, 3
ASK_LEAD_DAYS = 35          # an anniversary this close is time to ask
RENEW_RED_DAYS = 90         # the year ends inside this: ask now
# A gift below this raises no red and no lapsed move: too small to chase person by person.
MIN_ASK = {"INR": float(os.environ.get("AVANTI_MIN_ASK_INR", "25000")),
           "USD": float(os.environ.get("AVANTI_MIN_ASK_USD", "2500"))}
ENTITIES = ("AF India", "AF USA")


def currency(entity: str) -> str:
    return "USD" if entity == "AF USA" else "INR"


def money(amount: float, cur: str) -> str:
    """₹11L, ₹1.5Cr, ₹40,000, $20,000: short enough for a one-line move."""
    if cur == "INR" and amount >= 1e5:
        n, unit = (amount / 1e7, "Cr") if amount >= 1e7 else (amount / 1e5, "L")
        return "₹" + f"{n:.2f}".rstrip("0").rstrip(".") + unit
    return ("₹" if cur == "INR" else "$") + f"{amount:,.0f}"


def _date(s):
    try:
        return _dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _fmt(d: _dt.date) -> str:
    return f"{d.day} {d.strftime('%b')} {d.year}"


def year_end(entity: str, today: _dt.date) -> _dt.date:
    """The last day of the entity's current year: 31 Dec (AF USA), else 31 Mar (AF India)."""
    if entity == "AF USA":
        return _dt.date(today.year, 12, 31)
    return _dt.date(today.year if today.month <= 3 else today.year + 1, 3, 31)


# ── What they gave ──
def index(donations: list, aids=None) -> dict:
    """{account_id: {entity: {"by": {two-digit year: amount}, "last": date, "last_amount": amount,
    "dates": [date, …], "last_in": {year: (date, amount)}}}} in the entity's currency. All but `by` are the
    donor's own gifts (`last_in`: the last one of each year); `by` also counts an employer's match, as every giving total does."""
    out: dict = {}
    for d in donations:
        aid, ent, dt = d.get("account_id") or "", d.get("entity") or "", _date(d.get("date"))
        if ent not in ENTITIES or not dt or (aids is not None and aid not in aids) or not account_gifts.counts(d):
            continue
        amt = fx.convert(d.get("amount"), d.get("currency"), currency(ent))
        s = out.setdefault(aid, {}).setdefault(ent, {"by": {}, "last": None, "last_amount": 0.0, "dates": [], "last_in": {}})
        yy = grant_renewals.year_of(dt, ent)
        s["by"][yy] = s["by"].get(yy, 0.0) + amt
        if account_gifts.kind(d) == account_gifts.GIFT:
            s["dates"].append(dt)
            was = s["last_in"].get(yy)
            if not was or dt >= was[0]:          # two gifts on one day add up
                s["last_in"][yy] = (dt, amt + (was[1] if was and was[0] == dt else 0.0))
            if s["last"] is None or dt > s["last"]:
                s["last"], s["last_amount"] = dt, amt
            elif dt == s["last"]:
                s["last_amount"] += amt
    return out


def primary(gave: dict, upto: dict | None = None) -> str:
    """The entity a donor belongs to: the one they gave to most recently ('' when they never gave; AF
    India on a tie). upto {entity: year} ignores later gifts, for a past year's view."""
    best, last = "", None
    for ent in ENTITIES:
        ds = [d for d in (gave or {}).get(ent, {}).get("dates", [])
              if not upto or grant_renewals.year_of(d, ent) <= upto.get(ent, 99)]
        if ds and (last is None or max(ds) > last):
            best, last = ent, max(ds)
    return best


def standing(gave: dict, no_renewal="", today: _dt.date | None = None) -> str:
    """'Committed' (gave this year, to either entity) | 'Renewals' | 'Lapsed' | '' (never gave), the
    last two by the primary entity. `gave` is one account's entry from index()."""
    today = today or _dt.date.today()
    if any(s["by"].get(grant_renewals.year_of(today, ent), 0) > 0 for ent, s in (gave or {}).items()):
        return "Committed"
    ent = primary(gave)
    if not ent:
        return "Lapsed" if any(v > 0 for s in (gave or {}).values() for v in s["by"].values()) else ""
    last_year = gave[ent]["by"].get(grant_renewals.year_of(today, ent) - 1, 0) > 0
    return "Renewals" if last_year and no_renewal != "1" else "Lapsed"


def is_pool(acct: dict) -> bool:
    """An anonymous-gifts account (ACC-ANON…): many unknown people, so nobody to ask again."""
    return (acct.get("account_id") or "").startswith("ACC-ANON")


def stage(acct: dict, gave: dict, today: _dt.date | None = None) -> str:
    """standing() for one account. An anonymous pool is Committed in a year it brought money in, and
    never due to renew or lapsed. Nor is a corpus donor: their stage is corpus.STAGE unless they gave this year."""
    st = standing(gave, acct.get("no_renewal") or "", today)
    if st == "Committed":
        return st
    return "" if is_pool(acct) else corpus.STAGE if corpus.is_donor(acct.get("account_id")) else st


def is_recurring(dates: list, today: _dt.date) -> bool:
    cut = today - _dt.timedelta(days=RECURRING_DAYS)
    return len({(d.year, d.month) for d in dates if cut <= d <= today}) >= RECURRING_MONTHS


# ── What we expect ──
def target_year(by: dict, entity: str, today: _dt.date) -> int:
    """The year their next renewal is for: this one, or the next if they have given this year."""
    y = grant_renewals.year_of(today, entity)
    return y + 1 if by.get(y, 0) > 0 else y


def override(acct: dict, entity: str, yy: int) -> float:
    """The amount someone set for this entity and year; 0 when none was."""
    if (acct.get("renewal_entity") or "") != entity or str(acct.get("renewal_year") or "") != str(yy):
        return 0.0
    try:
        return float(acct.get("renewal_amount") or 0)
    except ValueError:
        return 0.0


def expected(acct: dict, s: dict, entity: str, yy: int, today: _dt.date | None = None) -> float:
    """What we expect the renewal for year yy to be: the amount someone set, else the last gift of the
    year before again. A regular giver's last gift is one instalment, so theirs is the year's total.
    s: the entity's entry from index()."""
    if n := override(acct, entity, yy):
        return n
    s = s or {}
    total, last = s.get("by", {}).get(yy - 1, 0.0), s.get("last_in", {}).get(yy - 1)
    return total if not last or is_recurring(s["dates"], today or _dt.date.today()) else last[1]


def _anniversary(d: _dt.date) -> _dt.date:
    return _dt.date(d.year + 1, d.month, min(d.day, 28))


def _renewing(gave: dict, today: _dt.date) -> tuple | None:
    """(entity, its index entry) for the primary entity, or None when they last gave more than
    LAPSE_YEARS ago."""
    ent = primary(gave)
    if not ent:
        return None
    s = gave[ent]
    years = [y for y, v in s["by"].items() if v > 0]
    if not years or grant_renewals.year_of(today, ent) - max(years) > LAPSE_YEARS:
        return None
    return ent, s


def next_gift(acct: dict, gave: dict, today: _dt.date | None = None) -> dict | None:
    """{amount, currency, month} of the renewal we expect next, or None: nobody to renew (lapsed,
    Not renewing, never gave)."""
    today = today or _dt.date.today()
    row = _renewing(gave, today)
    if not row or acct.get("no_renewal") == "1":
        return None
    ent, s = row
    amt = expected(acct, s, ent, target_year(s["by"], ent, today), today)
    return {"amount": amt, "currency": currency(ent), "month": _anniversary(s["last"]).isoformat()[:7]} if amt > 0 else None


# ── The donor's next move (next_move.py) ──
def moves(acct: dict, gave: dict, today: _dt.date) -> list[dict]:
    """The moves a gift-only donor raises: at most one, from their primary entity. The caller has
    already checked that no live grant covers them. Lines name dates, never day counts."""
    row = _renewing(gave, today)
    if not row or acct.get("no_renewal") == "1":
        return []
    ent, s = row
    if is_recurring(s["dates"], today):
        return [{"code": "donor_recurring", "level": "green", "stage": "committed",
                 "line": "Gives regularly on their own schedule: thank them, no renewal to chase."}]
    cur, y, last = currency(ent), grant_renewals.year_of(today, ent), s["last"]
    gift = f"{money(s['last_amount'], cur)} on {_fmt(last)}"
    yy = target_year(s["by"], ent, today)
    exp, ann = expected(acct, s, ent, yy, today), _anniversary(last)
    ask = f"ask for {money(exp, cur)}" if override(acct, ent, yy) else "ask them to renew"
    when = ann.strftime("%b %Y")
    if yy == y + 1:
        return [{"code": "donor_gave", "level": "green", "stage": "committed",
                 "line": f"Gave {gift}: {ask} around {when}.", "due": ann.isoformat()}]
    if s["by"].get(y - 1, 0) > 0:
        end = year_end(ent, today)
        if (end - today).days <= RENEW_RED_DAYS and exp >= MIN_ASK[cur]:
            return [{"code": "donor_renew_now", "level": "red", "stage": "renewals", "due": end.isoformat(),
                     "line": f"Gave {gift}, nothing yet this year: {ask} before {_fmt(end)}."}]
        if ann <= today + _dt.timedelta(days=ASK_LEAD_DAYS):
            return [{"code": "donor_renew_due", "level": "amber", "stage": "renewals", "due": ann.isoformat(),
                     "line": f"Gave {gift}: {ask}, the year is up in {when}." if ann > today
                     else f"Gave {gift}, nothing since: {ask}."}]
        return [{"code": "donor_renew_later", "level": "green", "stage": "renewals", "due": ann.isoformat(),
                 "line": f"Gave {gift}: {ask} around {when}."}]
    if s["last_amount"] >= MIN_ASK[cur]:
        return [{"code": "donor_lapsed", "level": "amber", "stage": "lapsed",
                 "line": f"Last gave {gift}: reconnect, or mark them Not renewing."}]
    return []


# ── The account page's Renewal box, and the derived stage ──
def _live_grant(grants: list, f: dict, today: _dt.date) -> bool:
    for g in grants:
        if (g.get("archived") or "").strip():
            continue
        b = grant_funnel.bucket(g.get("status"), f)
        end = _date(g.get("end_date"))
        if b in ("pipeline", "cultivation") or (b == "committed" and (not end or end >= today)):
            return True
    return False


def covers(acct: dict, grants: list, f: dict, today: _dt.date) -> bool:
    """Does the donor's giving, rather than a grant, say when they renew? True for an individual with
    no live grant, and for an organisation that never held a won one; never for an anonymous pool."""
    if is_pool(acct) or corpus.is_donor(acct.get("account_id")) or _live_grant(grants, f, today):
        return False
    return (acct.get("type") or "") == "Individual" or not any(
        grant_renewals.won(g.get("status"), f) for g in grants if not (g.get("archived") or "").strip())


def for_page(acct: dict, grants: list, donations: list, today: _dt.date | None = None) -> dict:
    """{stage, box, ask, position}: the account's giving stage for the stage chip, the ask on a person's
    account and what it makes of the stage (person_stage.py), and its Renewal box: a row for
    their primary entity if they gave in the last three years. No row when a grant covers their renewal,
    and never one for an organisation, whose renewals are on its grants (Akshay, 22 Dec 2026)."""
    today = today or _dt.date.today()
    gave = index(donations, {acct.get("account_id")}).get(acct.get("account_id"), {})
    no = acct.get("no_renewal") or ""
    import person_stage                       # late: it reads this module
    out = {"stage": stage(acct, gave, today), "box": {"no_renewal": no, "rows": []},
           "ask": person_stage.for_page(acct, gave, grants), "position": person_stage.position(acct, gave, grants)}
    if (acct.get("type") or "") != "Individual" or not covers(acct, grants, grant_funnel.funnel(), today):
        return out
    if row := _renewing(gave, today):
        ent, s = row
        yy = target_year(s["by"], ent, today)
        out["box"]["rows"].append({
            "entity": ent, "currency": currency(ent), "state": out["stage"],
            "last_date": s["last"].isoformat(), "last_amount": s["last_amount"],
            "year": yy, "expected": expected(acct, s, ent, yy, today), "set": bool(override(acct, ent, yy)),
            "around": _anniversary(s["last"]).isoformat(), "recurring": is_recurring(s["dates"], today)})
    return out


# ── Write ──
def setDonorRenewal(user, account_id, entity, amount=""):
    """Set the amount we expect a donor's next renewal to be, for one entity; '' goes back to the
    default (their last gift). One amount per account: setting one entity's replaces
    the other's."""
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can change a donor")
    a = webdb.one("accounts", "account_id", account_id)
    if not a:
        raise ValueError(f"account {account_id!r} not found")
    if entity not in ENTITIES:
        raise ValueError(f"entity must be one of {', '.join(ENTITIES)}")
    raw = str(amount if amount is not None else "").replace(",", "").strip()
    if raw:
        try:
            n = float(raw)
        except ValueError:
            raise ValueError(f"{amount!r} is not an amount") from None
        if not 0 < n < 1e12:
            raise ValueError("the amount must be more than zero")
        gave = index(webdb.rows("donations", "account_id=?", (account_id,))).get(account_id, {})
        if primary(gave) not in ("", entity):
            raise ValueError(f"they gave to {primary(gave)} most recently, so that is where they renew")
        by = gave.get(entity, {}).get("by", {})
        new = {"renewal_amount": str(int(n) if n == int(n) else n), "renewal_entity": entity,
               "renewal_year": str(target_year(by, entity, _dt.date.today()))}
    else:
        new = {"renewal_amount": "", "renewal_entity": "", "renewal_year": ""}
    changed = [{"field": k, "old": a.get(k) or "", "new": v} for k, v in new.items() if (a.get(k) or "") != v]
    if changed:
        webdb.update_fields("accounts", "account_id", account_id, new)
        webdb.log_change("accounts", account_id, "edit", user, changed)
    return {"ok": True, **new}
