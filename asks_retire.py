"""One-shot: move what people recorded on individual asks (target_gifts) to where it now lives
(Dec 2026, donor_renewal.py). Nearly every ask is a machine copy of the donor's last gift and is
simply dropped: the CRM works the same figure out from the gifts. This finds the rest.

Each ask goes to one of:
  grant       asked, or meant to be asked, someone who has never given and has no live grant: a grant
              on their account, stage Sent (asked) or Qualified lead (open), so it shows in Pipeline
              or Prospecting like any other ask
  expected    a person set an amount for a renewal still to come, different from what the donor gave
              the year before: it becomes the donor's expected renewal
  no_renewal  a person marked an individual's ask Skipped, and they have not given since: Not renewing
  drop        everything else, with the reason

    python asks_retire.py --user you@example.org             # dry run: prints the list, writes nothing
    python asks_retire.py --user you@example.org --apply     # writes, through the app's own RPCs

Safe to run twice: once a grant, amount or mark is there, the ask reads as a drop. No row of
target_gifts is changed or deleted. Delete this file, the table and its migrations once it has run.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import sys

import donor_renewal
import grant_funnel
import grant_renewals
import webdb

COPY = "copy of the last gift: the CRM works it out now"


def _decide(t: dict, a: dict, grants: list, gave: dict, f: dict, today: _dt.date) -> tuple[str, str]:
    ent, status = t.get("entity") or "", t.get("status") or "open"
    amount, by_hand = float(t.get("amount") or 0), str(t.get("manual") or "") == "1"
    if donor_renewal._live_grant(grants, f, today):
        return "drop", "a live grant is the ask"
    s = gave.get(ent) or {}
    if not gave:
        if any(grant_renewals.won(g.get("status"), f) for g in grants):
            return "drop", "gave through a grant that has ended: on Lapsed or Renewals by that grant"
        if status in ("open", "asked"):
            return "grant", "never gave: a first ask"
        return "drop", f"never gave, and the ask is closed ({status})"
    if status == "skipped" and (a.get("type") or "") == "Individual":
        last = max((x["last"] for x in gave.values() if x["last"]), default=None)
        if a.get("no_renewal") == "1":
            return "drop", "already marked Not renewing"
        if last and last.isoformat() > str(t.get("updated_at") or "")[:10]:
            return "drop", "gave again after it was skipped"
        return "no_renewal", "someone skipped this ask"
    if donor_renewal.primary(gave) not in ("", ent):
        return "drop", "they gave to the other entity more recently: it renews them"
    if by_hand and status in ("open", "asked") and amount > 0 and s:
        if donor_renewal.standing(gave, a.get("no_renewal") or "", today) == "Lapsed":
            return "drop", "they have lapsed: no renewal is expected"
        yy = donor_renewal.target_year(s["by"], ent, today)
        when = donor_renewal._date(t.get("expected_date"))
        if when and grant_renewals.year_of(when, ent) < yy:
            return "drop", "set by hand for a year that has passed"
        if amount == donor_renewal.expected(a, s["by"], ent, yy):
            return "drop", "set by hand, same as the amount already expected"
        return "expected", "amount set by hand"
    return "drop", "set by hand, nothing left to carry over" if by_hand else COPY


def plan(today: _dt.date | None = None) -> list[dict]:
    today = today or _dt.date.today()
    accts = {a["account_id"]: a for a in webdb.rows("accounts")}
    name2id = {a.get("account_name"): aid for aid, a in accts.items()}
    grants: dict = {}
    for g in webdb.rows("grants"):
        if not str(g.get("archived") or "").strip():
            ref = g.get("account") or ""
            grants.setdefault(ref if ref in accts else name2id.get(ref), []).append(g)
    gave, f, out = donor_renewal.index(webdb.rows("donations")), grant_funnel.funnel(), []
    for t in webdb.rows("target_gifts"):
        aid = t.get("account_id") or ""
        a = accts.get(aid)
        if not a or str(a.get("archived") or "").strip():
            move, why = "drop", "no account, or an archived one"
        else:
            move, why = _decide(t, a, grants.get(aid, []), gave.get(aid, {}), f, today)
        out.append({"ask": t, "account": a or {}, "move": move, "why": why})
    return out


def _grant(user, t: dict, a: dict, today: _dt.date) -> dict:
    import grant_guards
    import server
    ent, amount = t.get("entity") or "AF India", float(t.get("amount") or 0)
    when = donor_renewal._date(t.get("expected_date"))
    vals = {"account": a["account_name"], "grant_name": "Individual gift", "entity": ent,
            "currency": donor_renewal.currency(ent), "grant_type": "Individual" if a.get("type") == "Individual" else "",
            "status": "Sent" if t.get("status") == "asked" else "Qualified lead",
            "decision_date": when.isoformat() if when else "",
            "grant_code": grant_guards.suggest_code(webdb.rows("grants"), a["account_name"], "Individual gift", ent,
                                                    webdb.rows("budget_lines"))}
    yy = grant_renewals.year_of(when or today, ent)
    if amount and 21 <= yy <= 32:
        vals[f"fy{yy}_amount"] = str(int(amount) if amount == int(amount) else amount)
    return server.saveRecord(user, {"table": "Grants", "values": vals})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--user", required=True, help="the editor the changes are logged as")
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    a = ap.parse_args(argv)
    rows, today = plan(), _dt.date.today()
    for move in ("grant", "expected", "no_renewal"):
        print(f"\n{move}: {sum(r['move'] == move for r in rows)}")
        for r in (r for r in rows if r["move"] == move):
            t = r["ask"]
            print(f"  {t.get('account_id')} {r['account'].get('account_name')} · {t.get('entity')} · {t.get('status')} · "
                  f"{donor_renewal.money(float(t.get('amount') or 0), t.get('currency') or '')} · {t.get('expected_date') or 'no date'}")
    drops: dict = {}
    for r in rows:
        if r["move"] == "drop":
            drops[r["why"]] = drops.get(r["why"], 0) + 1
    print(f"\ndrop: {sum(drops.values())}")
    for why, n in sorted(drops.items(), key=lambda x: -x[1]):
        print(f"  {n:4d}  {why}")
    if not a.apply:
        print("\nDry run: nothing written. Re-run with --apply.")
        return 0
    import giving_stages
    for r in rows:
        t, aid = r["ask"], r["ask"].get("account_id")
        if r["move"] == "grant":
            res = _grant(a.user, t, r["account"], today)
        elif r["move"] == "expected":
            res = donor_renewal.setDonorRenewal(a.user, aid, t["entity"], t["amount"])
        elif r["move"] == "no_renewal":
            res = giving_stages.setDonorNoRenewal(a.user, aid, True)
        else:
            continue
        if not res.get("ok"):
            print(f"FAILED on {aid}: {res}", file=sys.stderr)
            return 1
        print(f"done: {r['move']} {aid} {res.get('id') or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
