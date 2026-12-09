#!/usr/bin/env python3
"""Reconstruct journal entries from the accountants' QuickBooks general-ledger exports.

The closed-financials GLs (old QBO export ≤2020-09 + quarterly GLs 2021→2026) are
transaction-level and categorized, but list each transaction once PER account it touches
(its own leg + a `Split` column naming the contra). This:
  1. parses the flat legs (account, split, type, date, name, memo, debit, credit),
  2. reconstructs each transaction from its mirror legs into a balanced JE,
  3. drops giving (income / AR-payment legs — income comes from the CRM as donor-level
     SalesReceipts; see the internal QBO-MIGRATION-PLAN doc, not in this repo),
  4. reconciles to the GL's own per-account net movement before anything is posted.

Phase A (this file): parse + reconstruct + RECONCILE only. Posting JEs to QBO is a
separate, confirmed step once the reconciliation ties.

Usage: python3 qb/gl_to_je.py <gl.xlsx>
"""
import sys, collections, datetime, re
import openpyxl


def parse(path):
    """Handle both QBO GL layouts:
      Format A — an explicit `Account` column on every transaction row.
      Format B — classic GL: the account is an indented SECTION-HEADER row; transaction
                 rows carry no account, so we track the current account as we walk."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    ALIAS = {"Transaction Type": "Type", "Memo/Description": "Memo"}
    def norm(v): return ALIAS.get(str(v).strip(), str(v).strip()) if v is not None else v
    hdr = next(i for i, r in enumerate(rows) if r and any(norm(x) == "Type" for x in r))
    H = {norm(name): idx for idx, name in enumerate(rows[hdr]) if name}
    ti = H["Type"]
    def num(x):
        try: return round(float(x), 2)
        except (TypeError, ValueError): return 0.0
    has_acct_col = "Account" in H
    legs, cur = [], ""
    for r in rows[hdr + 1:]:
        typ = r[ti]
        if not typ:
            # Format B: an account section-header row → rightmost non-empty cell before Type
            if not has_acct_col:
                cells = [str(r[i]).strip() for i in range(ti) if r[i] not in (None, "")]
                if cells and "·" in cells[-1]:
                    cur = cells[-1]
            continue
        acct = str(r[H["Account"]] or "").strip() if has_acct_col else cur
        if not acct:
            continue
        d = r[H["Date"]]
        if isinstance(d, datetime.datetime):
            date = d.date().isoformat()
        else:
            s = str(d or "").strip()
            m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)   # MM/DD/YYYY (old QBO export)
            date = f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else s[:10]
        legs.append(dict(type=str(typ).strip(), date=date,
                         num=str(r[H["Num"]] or "").strip() if "Num" in H else "",
                         name=str(r[H["Name"]] or "").strip() if "Name" in H else "",
                         memo=str(r[H["Memo"]] or "").strip() if "Memo" in H else "",
                         account=acct, split=str(r[H["Split"]] or "").strip() if "Split" in H else "",
                         debit=num(r[H["Debit"]]), credit=num(r[H["Credit"]])))
    return legs


def acct_class(a):
    n = a.split("·")[0].strip() if "·" in a else a.strip()
    n = n.split()[0] if n else ""
    return n[:1]   # leading digit: 1 asset, 2 liab, 3 equity, 4 income, 5-9 expense


GIVING_ACCTS = ("4",)         # income — giving (comes from CRM SalesReceipts, not here)
GIVING_CODES = ("1100", "2700")   # Accounts Receivable, Deferred Revenue — the giving carriers
GIVING_NAMES = ("undeposited funds",)   # the deposit-clearing account: a gift's receipt-side
# (Debit Undeposited Funds / Credit Income) is the CRM SalesReceipt, and the matching deposit
# (Debit Bank / Credit Undeposited Funds) is plumbing for the SAME gift. Our SalesReceipts deposit
# straight to the era bank, so BOTH legs of any UF transaction must be dropped from the GL replay —
# else the deposit's UF leg is left as an orphan balance (a stray −$50k surfaced in the sandbox).


def is_giving(acct):
    if acct_class(acct) in GIVING_ACCTS:
        return True
    if any(code in acct for code in GIVING_CODES):
        return True
    return any(nm in acct.lower() for nm in GIVING_NAMES)


def _group(legs, keyfn):
    g = collections.defaultdict(list)
    for l in legs:
        g[keyfn(l)].append(l)
    bal, leftover = [], []
    for k, ls in g.items():
        d = sum(x["debit"] for x in ls); c = sum(x["credit"] for x in ls)
        if abs(d - c) < 0.01:
            bal.append((k, ls, d, c))
        else:
            leftover += ls
    return bal, leftover


def reconstruct(legs):
    """Drop giving legs (income / AR / deferred-rev on either side), then group the
    remaining non-giving legs into balanced transactions. Multi-pass: a tight key
    first (keeps real transactions individual), then progressively looser keys so the
    accrual General-Journal legs (whose names differ across legs) still land in a
    balanced JE. Anything still unbalanced after the date pass is a genuine anomaly."""
    ng = [l for l in legs if not is_giving(l["account"]) and not is_giving(l["split"])]
    bal = []
    # General-Journal accrual entries carry inconsistent names across their legs, so
    # group them by (date, num)/(date) FIRST — before the tight keys could fragment them.
    gj = [l for l in ng if l["type"] == "General Journal"]
    other = [l for l in ng if l["type"] != "General Journal"]
    rest = []
    for legset, keys in (
        (other, [lambda l: (l["date"], l["type"], l["name"], l["num"]),
                 lambda l: (l["date"], l["type"], l["num"]),
                 lambda l: (l["date"], l["type"])]),
        (gj,    [lambda l: (l["date"], l["num"]), lambda l: (l["date"],)]),
    ):
        r = legset
        for keyfn in keys:
            b, r = _group(r, keyfn)
            bal += b
            if not r:
                break
        rest += r
    # Split-mirror pass: pair leftover 2-leg entries via the Split column — a leg
    # (account=X, split=Y) matches its mirror (account=Y, split=X) of the same date &
    # amount, opposite posting. Recovers clean expense accruals (depreciation,
    # accrued consultants, prepaid) that names couldn't group.
    by = collections.defaultdict(list)
    for l in rest:
        by[(l["date"], round(l["debit"] + l["credit"], 2), frozenset({l["account"], l["split"]}))].append(l)
    rest2 = []
    for k, ls in by.items():
        if len(ls) == 2 and abs(sum(x["debit"] - x["credit"] for x in ls)) < 0.01 and len(k[2]) == 2:
            bal.append((("mirror",) + k[:1], ls, ls[0]["debit"], ls[0]["credit"]))
        else:
            rest2 += ls
    rest = rest2
    # final sweep: anything left, by date (mixes types but nets per account)
    b, rest = _group(rest, lambda l: (l["date"],))
    bal += b
    # `rest` = legs that never balanced (anomalies); surface them
    unbal = []
    if rest:
        g = collections.defaultdict(list)
        for l in rest: g[(l["date"], l["type"], l["name"])].append(l)
        for k, ls in g.items():
            d = sum(x["debit"] for x in ls); c = sum(x["credit"] for x in ls)
            unbal.append((k, ls, d, c))
    return ng, bal, unbal


def main():
    legs = parse(sys.argv[1])
    if "--reconstruct" in sys.argv:
        ng, bal, unbal = reconstruct(legs)
        print(f"non-giving legs: {len(ng)} of {len(legs)}")
        print(f"transaction groups: {len(bal)+len(unbal)} | balanced {len(bal)} | UNbalanced {len(unbal)}")
        print(f"unbalanced net total: ${sum(abs(d-c) for _,_,d,c in unbal):,.2f}")
        for k, ls, d, c in sorted(unbal, key=lambda x: -abs(x[2]-x[3]))[:12]:
            print(f"  UNBAL {k[0]} {k[1][:14]:14} {(k[2] or '(noname)')[:18]:18} D{d:,.0f} C{c:,.0f} accts={[x['account'].split('·')[0].strip() for x in ls]}")
        # reconcile: my JE per-account net (balanced groups only) vs GL per-account net (non-giving)
        je_net = collections.defaultdict(float)
        for _, ls, _, _ in bal:
            for x in ls: je_net[x["account"]] += x["debit"] - x["credit"]
        gl_net = collections.defaultdict(float)
        for l in ng: gl_net[l["account"]] += l["debit"] - l["credit"]
        print("\n-- reconcile JE-rebuild vs GL (non-giving accounts; diff should be ~0) --")
        allacc = sorted(set(je_net) | set(gl_net), key=lambda a: -abs(gl_net[a]))
        tot_diff = 0.0
        for a in allacc:
            diff = je_net[a] - gl_net[a]; tot_diff += abs(diff)
            flag = "" if abs(diff) < 0.01 else "  <-- DIFF"
            if abs(gl_net[a]) >= 0.01 or abs(diff) >= 0.01:
                print(f"  {a[:34]:34} JE {je_net[a]:>13,.2f} | GL {gl_net[a]:>13,.2f}{flag}")
        print(f"\n  total abs diff: ${tot_diff:,.2f}  (0 = every non-giving account ties)")
        return
    td = sum(l["debit"] for l in legs); tc = sum(l["credit"] for l in legs)
    print(f"legs: {len(legs)} | total debit ${td:,.2f} | total credit ${tc:,.2f} | balanced: {abs(td-tc)<1}")

    # per-account net movement (debit - credit) — the GL's own truth to reconcile against
    net = collections.defaultdict(float)
    for l in legs:
        net[l["account"]] += l["debit"] - l["credit"]
    print("\nper-account net movement (debit−credit):")
    for a in sorted(net, key=lambda k: -abs(net[k])):
        if abs(net[a]) >= 0.01:
            print(f"  {a[:34]:34} {net[a]:>14,.2f}   [{acct_class(a)}]")

    # transaction types + how many legs touch income / AR (the giving we must exclude)
    print("\nleg types:", dict(collections.Counter(l["type"] for l in legs)))
    inc = [l for l in legs if acct_class(l["account"]) == "4" or acct_class(l["split"]) == "4"]
    ar  = [l for l in legs if "1100" in l["account"] or "1100" in l["split"]]
    splits = collections.Counter(l["split"] for l in legs)
    print(f"income-touching legs: {len(inc)} | AR(1100)-touching legs: {len(ar)}")
    print("'-SPLIT-' (multi-leg) rows:", sum(1 for l in legs if l["split"].upper() == "-SPLIT-"))


if __name__ == "__main__":
    main()
