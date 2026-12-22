"""Giving stages (Dec 2026): what the Giving page needs beyond getPipeline's grant rows to show
six lanes, Prospecting → Cultivation → Pipeline → Renewals → Committed → Lapsed.

WHY. Until now the page had three lanes and renewals were spread across two of them: a grant
up for renewal sat in Pipeline beside new money, an ending grant nobody had renewed showed
as a faint row in the NEXT year's Pipeline, and a lapsed donor was a toggle on the Pipeline
list. The FR team asked (21 Dec 2026) for one place for everything up for renewal, and one for
everything that did not renew, so both can be worked.

THE RULES (the code decides; the page only draws):

  Renewals, viewed year Y
    * every grant we won (committed, or ended) whose term ENDS in Y, until its renewal is settled:
        - Renewal required: from 180 days before the end date (RENEW_WINDOW_DAYS). That day its FR
          POC gets a task too (renewal_tasks.py). A person's ended grant is left out once they have
          given again (_gave_again): their gift is the renewal.
        - Renewal grant created: while that grant is not won yet, with a link to it and its stage
          (Akshay, 22 Dec 2026: a renewal under way must not vanish from the list). Once it is
          Approved or Signed the renewal is done and shows on Committed.
      No renewal needed takes it off.
    * the renewal grant itself is an ask like any other: it sits in the lane of its own status,
      in the year its money is in (giving_sheet.js _shLane).
    * a gift-only donor (an individual, or an organisation that gave with no grant) who gave
      in Y-1 and not yet in Y, unless the account is marked Not renewing. One who has given to both
      entities renews, or lapses, only with the one they gave to last (donor_renewal.primary). An anonymous pool (`pool`)
      is nobody to ask: it shows on Committed only.
  Lapsed, viewed year Y
    * a grant we won that ended in one of the three years before Y with no renewal, when its
      account has nothing live in Y in either entity (no grant in any lane of the year, no live
      ask). The
      account test matters: renewals made before Dec 2026 are not linked, so a grant can look
      unrenewed while the donor gave again under a new grant.
    * a gift-only donor whose last gift was two or three years before Y (one cycle or more
      missed). After three years with no gift they drop off.

The AF USA mirror (Akshay, 21 Dec 2026: "leave out the mirror"). US-raised money is booked on AF
India's side as grants on the AF USA account (grant_renewals.is_mirror). The donors behind them renew,
or lapse, on the AF USA view, so the mirror grants stay out of Renewals and Lapsed: counted on
both sides they doubled the renewal figure. They stay on Committed, where they are AF India's
money. Grant rows carry `mirror` = "1" so the browser keeps a mirror's renewal ask out of the
Renewals lane too.

A person we are asking with no grant (person_stage.py) carries `ask` on their individuals row: the page puts
them in the stage of that ask. One who is also due to renew stays on Renewals until they give.

A corpus (endowment) is kept apart as well (corpus.py): getPipeline leaves its yearly interest out of
the grant rows, a corpus donor is never on Renewals or Lapsed, and `corpus` carries the interest to its
own panel, outside every total.

Each grant row also gets `w`, its weighted ask (Budgeted × grant_funnel.ask_weight), for open
asks only, so each lane's tile adds up its own rows. The old single `weighted` figure counted
every grant that was not Approved/Signed, which took in ended grants with money in the year
at 100%. And `rcv`, what has come in on it by year (gifts linked to the grant), which the
Committed sheet shows under each year's committed amount.
"""
from __future__ import annotations

import datetime as _dt

import account_gifts
import corpus
import donor_renewal
import funder_type
import fx
import giving_export
import grant_fcra
import grant_funnel
import grant_renewals
import person_stage
import webdb

LAPSE_YEARS = 3          # a donor stays on Lapsed this many years after the cycle they missed


def _live(g) -> bool:
    return not str(g.get("archived") or "").strip()


def _date(s):
    try:
        return _dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def weight(row: dict, back: int, f: dict) -> float:
    """An open ask's weighted value: Budgeted × its probability (grant_funnel.ask_weight); 0 for anything won or
    off the funnel, and for a past year (a past year has no live pipeline)."""
    if back > 0 or grant_funnel.bucket(row.get("status"), f) not in ("pipeline", "cultivation"):
        return 0.0
    return float(row.get("budgeted") or 0) * grant_funnel.ask_weight(row, f)


def _state(g: dict, renewals: dict) -> str:
    """A won grant's renewal: not_renewing (marked), started (a live grant renews it), else
    not_started. Covers ended grants too, which grant_renewals.renewal_state leaves out."""
    if (g.get("no_renewal") or "") == "1":
        return grant_renewals.NOT_RENEWING
    return grant_renewals.STARTED if (g.get("grant_id") or "") in renewals else grant_renewals.NOT_STARTED


def _brief(g, ent, acct, renewals, y, today) -> dict:
    end = _date(g.get("end_date"))
    r = renewals.get(g.get("grant_id") or "") or {}       # the grant that renews it
    return {"grant_id": g.get("grant_id") or "", "grant_name": g.get("grant_name") or "",
            "grant_code": g.get("grant_code") or "", "status": g.get("status") or "",
            "account": g.get("account") or acct.get("account_name", ""),
            "account_id": acct.get("account_id", ""), "entity": ent,
            "fr_poc": acct.get("fr_poc", ""), "type": acct.get("type", ""),
            "grant_type": funder_type.for_grant(g, acct.get("type", "")),
            "fc_nfc": grant_fcra.for_grant(g, acct),
            "end_date": end.isoformat(), "end_year": grant_renewals.year_of(end, ent),
            "days_left": (end - today).days,
            "soon": grant_renewals.in_window(end, today),
            "state": _state(g, renewals), "renewal_id": r.get("grant_id") or "",
            "renewal_name": r.get("grant_name") or r.get("grant_code") or "", "renewal_status": r.get("status") or "",
            # the grant's own money in the year before, the viewed year and the one after
            "yr": [giving_export.funds_total(g, n) for n in (y - 1, y, y + 1)],
            "last_amount": giving_export.funds_total(g, grant_renewals.year_of(end, ent))}


def _gave_again(donations: list, id2acct: dict):
    """-> f(account_id, grant_id, end): did this INDIVIDUAL give after the grant ended? Then their gift
    says when they renew (donor_renewal), and the old grant is not waiting for a renewal. A gift
    linked to that same grant is a late payment on it, not a new one."""
    by: dict = {}
    for d in donations:
        aid, dt = d.get("account_id") or "", _date(d.get("date"))
        if dt and (id2acct.get(aid) or {}).get("type") == "Individual" and account_gifts.counts(d) \
                and account_gifts.kind(d) == account_gifts.GIFT:
            by.setdefault(aid, []).append((dt, d.get("grant_id") or ""))
    return lambda aid, gid, end: any(dt > end and g != gid for dt, g in by.get(aid, ()))


def grant_stages(out: dict, grants: list, accts: list, back: int, today=None, donations=()) -> None:
    """Adds `renewals` and `lapsed` (grant briefs) to each entity of a getPipeline payload."""
    today = today or _dt.date.today()
    f = grant_funnel.funnel()
    live = [g for g in grants if _live(g) and not corpus.is_interest(g)]   # interest is not renewed
    renewals = grant_renewals.renewals_by_id(live)
    name2id = {a.get("account_name"): a.get("account_id") for a in accts}
    id2acct = {a.get("account_id"): a for a in accts}
    gave_again = _gave_again(donations, id2acct)
    # Accounts with something live in the year, in EITHER entity: a grant in any lane of the view,
    # or an open or won grant that runs into the year. A donor who moved from giving to AF India to
    # giving through AF USA (or back) has not lapsed.
    def _start(ent, y):
        return _dt.date(2000 + y, 1, 1) if ent == "AF USA" else _dt.date(1999 + y, 4, 1)
    active: set = set()
    for ent, E in out.items():
        y = giving_export.year_of(ent, back)
        active |= {r.get("account_id") for r in E.get("grants", [])
                   if grant_funnel.bucket(r.get("status"), f) or grant_renewals.won(r.get("status"), f)}
        for g in live:
            if (g.get("entity") or "AF India") != ent or not grant_funnel.bucket(g.get("status"), f):
                continue
            end = _date(g.get("end_date"))
            if not end or end >= _start(ent, y):
                active.add(g.get("account_id") or name2id.get(g.get("account") or ""))
    for ent, E in out.items():
        y = giving_export.year_of(ent, back)
        E["renewals"], E["lapsed"] = [], []
        for g in live:
            if (g.get("entity") or "AF India") != ent or not grant_renewals.won(g.get("status"), f):
                continue
            end = _date(g.get("end_date"))
            if not end:
                continue
            aid = g.get("account_id") or name2id.get(g.get("account") or "", "")
            if grant_renewals.is_mirror(g, aid):
                continue
            acct = id2acct.get(aid) or {}
            st, ey = _state(g, renewals), grant_renewals.year_of(end, ent)
            if st == grant_renewals.NOT_STARTED and gave_again(aid, g.get("grant_id") or "", end):
                continue
            on_list = (grant_renewals.in_window(end, today) if st == grant_renewals.NOT_STARTED else
                       st == grant_renewals.STARTED and not grant_renewals.won(renewals[g["grant_id"]].get("status"), f))
            if ey == y and on_list:
                E["renewals"].append(_brief(g, ent, acct, renewals, y, today))
            elif y - LAPSE_YEARS <= ey < y and st != grant_renewals.STARTED and aid not in active \
                    and not corpus.is_donor(aid):
                E["lapsed"].append(_brief(g, ent, acct, renewals, y, today))
        E["renewals"].sort(key=lambda r: r["end_date"])
        E["lapsed"].sort(key=lambda r: r["end_date"], reverse=True)
        for r in E.get("grants", []):
            r["w"] = weight(r, back, f)
            if grant_renewals.is_mirror(r, r.get("account_id") or name2id.get(r.get("account") or "", "")):
                r["mirror"] = "1"


def people_years(out: dict, donations: list, accts: list, back: int = 0) -> None:
    """Adds `by_year` ({two-digit year: amount given}), `no_renewal`, `expected` (what we expect them to
    renew for in the viewed year: donor_renewal.expected; `expected_set` = "1" when someone typed it) and `recurring` to every
    individual and gift-only institution row, so the page can place a donor in Committed (gave in Y), Renewals
    (gave in Y-1, not yet in Y) or Lapsed (last gave in Y-2 or Y-3). `elsewhere` = "1" when the
    donor gave to the OTHER entity more recently (donor_renewal.primary, up to the viewed year): that
    one renews them, or counts them lapsed, and this one does not."""
    id2acct = {a.get("account_id"): a for a in accts}
    gave = donor_renewal.index(donations, id2acct)
    by = {(ent, aid): {str(yy): v for yy, v in s["by"].items()} for aid, ents in gave.items() for ent, s in ents.items()}
    today = _dt.date.today()
    upto = {e: giving_export.year_of(e, back) for e in out}
    owner = {aid: donor_renewal.primary(ents, upto) for aid, ents in gave.items()}
    for ent, E in out.items():
        for r in E.get("individuals", []) + E.get("institutions", []):
            aid = r.get("account_id")
            r["by_year"] = by.get((ent, aid), {})
            a, s = id2acct.get(aid) or {}, gave.get(aid, {}).get(ent, {})
            r["no_renewal"] = a.get("no_renewal") or ""
            # nobody to ask again: an anonymous pool, or a corpus donor (never due to renew, never lapsed)
            r["pool"] = "1" if donor_renewal.is_pool(a) or corpus.is_donor(aid) else ""
            y = giving_export.year_of(ent, back)
            r["expected"] = donor_renewal.expected(a, s, ent, y, today)
            r["expected_set"] = "1" if donor_renewal.override(a, ent, y) else ""
            r["recurring"] = "1" if donor_renewal.is_recurring(s.get("dates", []), today) else ""
            r["elsewhere"] = "1" if owner.get(aid, "") not in ("", ent) else ""


def received_by_grant(out: dict, donations: list) -> None:
    """Adds `rcv` ({two-digit year: amount}) to every grant row: the gifts linked to the grant
    (donations.grant_id) that are in the bank (account_gifts.counts, as grant_money's
    `received`), by the year of the gift, in the entity's currency. `{}` when no gift is linked,
    which the sheet shows as nothing rather than as 0% received."""
    by: dict = {}
    for d in donations:
        gid = d.get("grant_id") or ""
        if gid and account_gifts.counts(d):
            by.setdefault(gid, []).append(d)
    for ent, E in out.items():
        cur = E.get("currency") or ("USD" if ent == "AF USA" else "INR")
        for r in E.get("grants", []):
            rc: dict = {}
            for d in by.get(r.get("grant_id") or "", []):
                dt = _date(d.get("date"))
                if not dt:
                    continue
                yy = str(grant_renewals.year_of(dt, ent))
                rc[yy] = round(rc.get(yy, 0.0) + fx.convert(d.get("amount"), d.get("currency"), cur), 2)
            r["rcv"] = rc


def attach(out: dict, grants: list, accts: list, donations: list, back: int) -> dict:
    """getPipeline's one call: everything above, in place. Returns `out`."""
    grant_stages(out, grants, accts, back, donations=donations)
    people_years(out, donations, accts, back)
    person_stage.giving_rows(out, accts, grants, donations, back)
    received_by_grant(out, donations)
    corpus.giving_rows(out, grants, accts, donations, back)
    return out


# ── Writes ──
def setDonorNoRenewal(user, account_id, on=True):
    """Mark a gift-only donor (an individual, or an organisation that gives without a grant) as
    not being asked to renew, or undo it. It moves them from Renewals to Lapsed."""
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can change a donor")
    a = webdb.one("accounts", "account_id", account_id)
    if not a:
        raise ValueError(f"account {account_id!r} not found")
    new = "1" if on else ""
    if (a.get("no_renewal") or "") != new:
        webdb.update_fields("accounts", "account_id", account_id, {"no_renewal": new})
        webdb.log_change("accounts", account_id, "edit", user, [{"field": "no_renewal", "old": a.get("no_renewal") or "", "new": new}])
    return {"ok": True, "no_renewal": new}
