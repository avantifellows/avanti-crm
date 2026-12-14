#!/usr/bin/env python3
"""Is any money genuinely unreconciled? Run this BEFORE reporting a money anomaly.

WHY THIS EXISTS
---------------
Three times on 2026-08-31 a session read `the internal FINANCE-DATA-MAP doc, not in this repo`, wrote its own SQL, and
reported a finding the system had already handled:

  "deposits under-split by thousands"   → platform fees. All 67 deposits reconcile to 0.00,
                                          because Stripe/Razorpay children are counted on
                                          `net_amount`, not gross `amount`.
  "$1,466 unattributed in Stripe lumps" → a Stripe Capital advance moved that cash earlier;
                                          the charges are attributed to the advance's deposit,
                                          leaving the automatic payout correctly childless.
  "$539 unattributed in Benevity lumps" → the donor CSV has not been imported yet. Benevity
                                          always sends one; the rows split when it lands.

Reading the docs did not prevent any of them — the docs were read, then not applied. So this
script applies them instead. It computes the SAME numbers the app computes, using the app's own
functions, and prints only what is genuinely unexplained.

    ./finance_check.py            # human summary, exit 0 when clean
    ./finance_check.py --json     # machine-readable

An anomaly is a question, not a finding, until this script agrees (global rule 17).
"""
from __future__ import annotations

import json
import sys

import webdb
from constants import FEE_PLATFORMS

# Platforms that ALWAYS send a per-donor CSV — a childless lump from one of these is waiting
# for that import, not lost. (the internal FINANCE-DATA-MAP doc's change log, 2026-07-16: "Confirmed
# Benevity/GiveFreely-Merlin/Fidelity DAF already split (no action)".)
PENDING_CSV_PLATFORMS = ("giv", "benevity", "merlin", "givefreely", "fidelity", "bonterra",
                         "chariot")
# Platforms that never provide per-donor detail — these belong on the Anonymous (AF USA) account
# donations rather than sitting as childless lumps.
NO_DETAIL_PLATFORMS = ("crowdrise", "network for good", "nfg", "indiegogo", "mobile")


def _child_total(c, parent_id: str) -> float:
    """Children summed the way auto_fee_adjustments does: net for fee platforms, gross otherwise.
    Getting this wrong is what produced the phantom "under-split deposits"."""
    total = 0.0
    for amt, net, plat in c.execute(
            "SELECT amount, net_amount, platform FROM donations WHERE bank_deposit_id=?",
            (parent_id,)):
        if (plat or "") in FEE_PLATFORMS:
            total += float(net or amt or 0)
        else:
            total += float(amt or 0)
    return total


def check() -> dict:
    out: dict = {"unreconciled": [], "explained": [], "clean": True}
    with webdb._conn() as c:
        lumps = c.execute(
            "SELECT donation_id, date, amount, IFNULL(bank_ref,'') ref, IFNULL(account_id,'') aid "
            "FROM donations WHERE tag_type='Bank-Deposit' ORDER BY date").fetchall()
        for L in lumps:
            did, date, amount, ref, aid = L[0], L[1], float(L[2] or 0), L[3], L[4]
            kids = c.execute("SELECT COUNT(*) FROM donations WHERE bank_deposit_id=?",
                             (did,)).fetchone()[0]
            low = ref.lower()
            if kids:
                residual = round(amount - _child_total(c, did), 2)
                if abs(residual) > 1.00:
                    out["unreconciled"].append({
                        "kind": "residual", "date": date, "amount": amount, "ref": ref[:44],
                        "residual": residual,
                        "why": "children do not sum to the lump even on net_amount — "
                               "run webdb.auto_fee_adjustments() first; if it persists, real gap"})
                continue
            # childless: benign or not, depending on the platform
            if any(p in low for p in PENDING_CSV_PLATFORMS):
                out["explained"].append({
                    "date": date, "amount": amount, "ref": ref[:44],
                    "why": "awaiting the platform's donor CSV — it always sends one; "
                           "the row splits on the next import. NOT unattributed money"})
            elif aid:
                out["unreconciled"].append({
                    "kind": "misfiled", "date": date, "amount": amount, "ref": ref[:44],
                    "why": "childless lump tagged to an account — a real lump has children, so "
                           "this is probably a single gift mis-tagged as Bank-Deposit"})
            elif any(p in low for p in NO_DETAIL_PLATFORMS):
                out["unreconciled"].append({
                    "kind": "should_be_anonymous", "date": date, "amount": amount, "ref": ref[:44],
                    "why": "platform never sends per-donor detail — belongs on the Anonymous "
                           "(AF USA) account as an Anonymous donation"})
            else:
                out["explained"].append({
                    "date": date, "amount": amount, "ref": ref[:44],
                    "why": "childless Stripe payout — usually a Capital advance that moved the "
                           "cash earlier; confirm with stripe_api_import.link_payouts() "
                           "(unresolved==[] means the ledger accounts for it)"})
    out["clean"] = not out["unreconciled"]
    return out


def _staleness_warning() -> str:
    """A stale snapshot produces confident nonsense. Running this against a local copy taken
    before the last `auto_fee_adjustments()` reported 22 "unreconciled" deposits that were all
    fine on prod — the fee-adjustment children simply had not been written yet. So say how old
    the data is, every run, unencouraged."""
    import os, time
    path = webdb.DB_PATH
    try:
        age_h = (time.time() - os.path.getmtime(path)) / 3600.0
    except OSError:
        return ""
    # startswith, not "in": the LOCAL snapshot lives at <repo>/data/local/crm.sqlite, which
    # contains "/data/" and would silently classify itself as the live database.
    if str(path).startswith("/data/"):
        return ""                                   # the live DB, always current
    if age_h < 2:
        return f"(local snapshot, {age_h:.1f}h old)"
    return (f"⚠  READING A LOCAL SNAPSHOT {age_h:.0f}h OLD ({path}).\n"
            "   Fee-adjustment children written since are absent, which shows up here as fake\n"
            "   'residual' findings. Run ./pull_snapshot.sh (and READ its output) before\n"
            "   trusting anything below.")


def main() -> int:
    warn = _staleness_warning()
    if warn:
        print(warn + "\n")
    res = check()
    if "--json" in sys.argv:
        print(json.dumps(res, indent=2))
        return 0 if res["clean"] else 1
    if res["explained"]:
        print(f"Explained — look-wrong-but-correct ({len(res['explained'])}):")
        for e in res["explained"]:
            print(f"  · {e['date']}  ${e['amount']:>10,.2f}  {e['ref']}")
            print(f"      {e['why']}")
        print()
    if res["clean"]:
        print("✓ CLEAN — no unreconciled money. Do NOT report a deposit anomaly without a "
              "finding here.")
        return 0
    print(f"✗ {len(res['unreconciled'])} genuinely unreconciled:")
    for u in res["unreconciled"]:
        print(f"  · [{u['kind']}] {u['date']}  ${u['amount']:>10,.2f}  {u['ref']}")
        print(f"      {u['why']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
