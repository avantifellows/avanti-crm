#!/usr/bin/env python3
"""Anchor QBO to the accountant's authoritative per-year financials (AF USA).

The accountant's QuickBooks IS + BS for 2021 → Q1-2026 (gs://avantifellows-avanti-crm/qb/sources/AF-USA-accountant-*.pdf;
kept out of git — pull it to qb/sources/ before a re-run)
is the source of truth. Our bottom-up build gives the DETAIL — donor-level income
(SalesReceipts) and categorized expenses (GL-replay JEs) — but its per-year TOTALS drifted from
the accountant's because the cached GL exports for 2022/2023 were incomplete (2023 income was
short by $175k) and the old cash−GL deferral heuristic (qbo_defer) invented ~$397k of Deferred
Revenue that the accountant never booked (their DR is $0 through 2023, then 100k/198k/123.75k).

This SUPERSEDES qbo_defer. For each period it posts three idempotent adjusting JEs dated at the
period-end, computed from the LIVE report balances so they self-correct in sequence:
  • INC<year>  — true-up income (4015) to the accountant figure, offset to Deferred Revenue
  • EXP<year>  — true-up total expense to the accountant figure via a single 9099 Adjusting
                 Entries account (keeps real category detail intact), offset to Deferred Revenue
  • BS<year>   — set every balance-sheet account to the accountant's per-account year-end balance,
                 plug to Net Assets (the offsets above are absorbed here)
After it, QBO's P&L (income, expense, net income) and balance sheet equal the accountant's books
at every period-end. Run AFTER qbo_je + qbo_push. Run order is chronological (each anchor builds
on the prior). Usage: python3 qb/qbo_accountant.py --token <path> [--dry]
"""
import argparse, sys, re, requests
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qbo_push import QBO, MINOR
import qbo_je as J   # reuse acct_type() to create any missing target account with the right type

# account names by AcctNum (accountant chart) — used when a BS-target account doesn't yet exist
ACCT_NAMES = {"1001": "FRB-2194 / Chase", "1002": "Brex Cash", "1003": "Stripe", "1004": "Paypal",
              "1006": "Chase CD", "1100": "Accounts Receivable", "1200": "Other Receivables",
              "1352": "CD -2 Renewal", "1353": "CD - 3", "1354": "CD-4 Renewal",
              "1355": "CD-5 (Renewal of CD-2)", "1356": "CD-6", "1357": "CD-7 (Renewal of CD-4)",
              "1400": "Prepaid Expenses", "1410": "Advances", "1611": "Computer Equipment-Orig cost",
              "1612": "Computer Equipment- Accum Depr", "2000": "Accounts Payable",
              "2101": "Brex Credit Card", "2251": "Reimbursement Payable", "2260": "Accrued Liabilities",
              "2700": "Deferred Revenue"}

# --- the accountant's books, per period (gs://avantifellows-avanti-crm/qb/sources/AF-USA-accountant-{IS,BS}-2021-to-Q1-2026.pdf).
# bs targets are DEBIT-POSITIVE by AcctNum: assets as shown (incl negative accum-deprec / negative
# credit-card), liabilities negated. Equity is NOT listed — it is the balancing plug. Accounts not
# listed for a period are driven to 0. ---
PERIODS = ["2021", "2022", "2023", "2024", "2025", "2026Q1", "2026Q2"]
END = {"2021": "2021-12-31", "2022": "2022-12-31", "2023": "2023-12-31",
       "2024": "2024-12-31", "2025": "2025-12-31", "2026Q1": "2026-03-31",
       "2026Q2": "2026-06-30"}
# NOTE: a quarterly period's start is derived as f"{p[:4]}-01-01" (see main()), so 2026Q1 and
# 2026Q2 both span year-to-date from Jan 1. The INCOME/EXPENSE targets below are therefore the
# accountant's YEAR-TO-DATE figures at that period-end, NOT the standalone-quarter figures.
# The accountant's Q2 P&L PDF is standalone-quarter (Apr-Jun); YTD = Q1 + Q2.
INCOME = {"2021": 251800.00, "2022": 117426.30, "2023": 493251.00,
          "2024": 979795.21, "2025": 1463812.54, "2026Q1": 365987.57,
          "2026Q2": 920224.42}   # YTD = 365987.57 (Q1) + 554236.85 (Q2 standalone 4015)
EXPENSE = {"2021": 94192.58, "2022": 119928.83, "2023": 276250.01,
           "2024": 706317.08, "2025": 622480.18, "2026Q1": 45634.62,
           "2026Q2": 508625.54}  # YTD = 45634.62 (Q1) + 462990.92 (Q2 standalone ordinary)
BS = {
    "2021": {"1001": 117024.08, "1100": 50000.00, "1410": 40000.00, "2000": -2750.00, "2260": -46666.66},
    "2022": {"1001": 157507.16, "1002": 1534.60, "1400": 18213.11, "1410": 40000.00,
             "2000": -44816.64, "2260": -17333.34},
    "2023": {"1001": 354123.83, "1002": 147.07, "1400": 3606.16, "1410": 40000.00,
             "2000": -15000.00, "2251": -2271.18, "2260": -8500.00},
    "2024": {"1001": 698756.46, "1002": 2202.97, "1003": 4754.70, "1004": 366.40, "1100": 30000.00,
             "1200": 0.15, "1400": 1535.12, "1410": 40000.00, "1611": 1687.32, "1612": -328.83,
             "2000": -7500.00, "2101": 1676.98, "2251": -696.18, "2260": -27199.87, "2700": -100000.04},
    "2025": {"1001": 548800.01, "1002": 4090.73, "1003": 40.00, "1004": 476.32, "1006": 1150000.00,
             "1352": 2436.58, "1353": 4516.87, "1400": 1534.80, "1611": 3173.76, "1612": -1012.39,
             "2251": -696.18, "2260": -30749.79, "2700": -198000.08},
    "2026Q1": {"1001": 799833.05, "1002": 1324.34, "1003": 9.94, "1004": 503.80, "1006": 1160107.37,
               "1352": 6911.93, "1354": 638.04, "1400": 898.89, "1611": 3173.76, "1612": -1276.87,
               "2000": -16275.00, "2251": -696.18, "2260": -16000.00, "2700": -123750.08},
    # 2026Q2 (as of 2026-06-30). CDs renewed: interest-receivable accounts 1352/1353/1354 → 1355/1356/1357
    # (the anchor auto-zeros the retired numbers). DR fell 123,750.08 → 49,500.08 = the $74,250 GDI
    # deferred-revenue recognition into Q2 income (already inside the INCOME target above).
    "2026Q2": {"1001": 457698.05, "1002": 4405.23, "1004": 9.16, "1006": 1514445.85,
               "1355": 4054.79, "1356": 2199.72, "1357": 2511.06, "1400": 3028.95,
               "1611": 3173.76, "1612": -1541.35, "2101": -45.00, "2260": -20930.00,
               "2700": -49500.08},
}
# Per-category expense detail from the accountant IS (STANDALONE-quarter leaf accounts). When a
# period lists detail here, the anchor posts one balanced JE (each category debited, total credited
# to Deferred Revenue) so QBO's P&L shows the real breakdown; the lump EXP true-up then nets to ~0.
# Depreciation (8080, other-expense) and interest income (8200) are intentionally omitted — same as
# the true-up literals, they fall to the Net-Assets plug. Only add a period once its expenses are
# NOT otherwise loaded bottom-up (no GL-replay for it). Each entry: (AcctNum, Name, standalone amount).
EXPENSE_DETAIL = {
    "2026Q2": [
        ("5005", "Salaries & Wages", 15000.00), ("5065", "Payroll Fees", 55.00),
        ("5070", "Worker's Comp Insurance", 75.00), ("6005", "Grants", 392000.00),
        ("6015", "Content/Video Creation", 4160.00), ("6017", "Program Expense", 9000.00),
        ("7005", "Accounting", 1249.67), ("7006", "Tax Filing Fees", 525.00),
        ("7020", "Consultant & Contractors", 25899.12), ("7510", "Marketing Service", 184.77),
        ("7634", "Office Tools", 154.98), ("7635", "Email Management", 7.32),
        ("7637", "Application Software", 779.89), ("7640", "Software Subscription", 3693.45),
        ("8005", "Airfare", 5426.93), ("8010", "Ground Transportation", 1030.44),
        ("8015", "Accomodations", 2152.04), ("8020", "Meals", 200.81), ("8030", "Other Travel", 67.40),
        ("9010", "Advertising", 389.23), ("9015", "Office Supplies", 18.14),
        ("9025", "Telecommunications", 21.30), ("9030", "Insurance", 348.27),
        ("9040", "Subscriptions and References", 300.00), ("9065", "Bank Charges", 230.26),
        ("9085", "Continued Education", 21.90),
    ],  # sums to 462,990.92 = accountant Q2 standalone Total Expense
}
# --- Other Income / Other Expense (accountant IS "below the line", after Net Ordinary Income) ---
# YTD per period; 0 where a period isn't listed. 8200/8100/8080 were created as ordinary Expense by
# the GL-replay's acct_type() and are reclassified to the correct section by qbo_reclass_other_income.py
# (run that first). The GL-replay already posted the 2021->Q1'26 amounts, so the true-ups below are a
# no-op there (delta 0) and only fill a period not yet loaded bottom-up (e.g. 2026Q2). Booking these in
# Other Income/Expense keeps ordinary Total Income/Expense tied AND makes QBO's Net Income = the
# accountant's (interest & depreciation were previously buried as a contra-expense + the Net-Assets plug).
INTEREST = {"2025": 13601.84, "2026Q1": 10703.89, "2026Q2": 23829.59}          # 8200, YTD
OTHER_INCOME = {"2025": 104.81}                                                # 8100, YTD
DEPREC = {"2024": 328.83, "2025": 683.56, "2026Q1": 264.48, "2026Q2": 528.96}  # 8080, YTD
# AcctNum -> (Name, AccountType, AccountSubType) — used only to (re)create a target if it's missing.
OTHER_ACCTS = {"8200": ("Interest Income", "Other Income", "InterestEarned"),
               "8100": ("Other Income", "Other Income", "OtherMiscellaneousIncome"),
               "8080": ("Depreciation Expense", "Other Expense", "Depreciation")}

INCOME_ACCT = "4015"            # General Donation
DR_ACCT = "2700"                # Deferred Revenue (the true-up offset; corrected by the BS anchor)
ADJ_EXPENSE = ("9099", "Adjusting Entries")   # dedicated expense plug (AcctNum, Name)
NET_ASSETS = ("3000", r"net assets|opening balance")   # plug account (AcctNum, name regex);
# accountant uses 3100, but our GL-replay chart created 3000 Opening Balance Net Assets
SUPERSEDES = ("DEFER2021", "DEFER2022", "DEFER2023", "DEFER2024", "DEFER2025", "AUDIT2025")
# One-shot: reclassifying 8200/8100/8080 into Other Income/Expense changed ordinary Total Expense for
# every period that carried them, so their EXP (ordinary-expense true-up) + BS (which depends on it via
# the Deferred-Revenue offset) must be deleted and reposted against the corrected totals. 2021-2023 had
# no such accounts and are left intact. Self-limiting: once reposted these DocNumbers exist again and
# are skipped; listing them here only forces the one rebuild.
RESET = ("EXP2024", "BS2024", "EXP2025", "BS2025", "EXP2026Q1", "BS2026Q1", "EXP2026Q2", "BS2026Q2")


def f(x):
    try: return float(x)
    except (TypeError, ValueError): return 0.0


def pl_totals(q, end, start):
    r = requests.get(f"{q.base}/reports/ProfitAndLoss", headers=q._hdr(),
                     params={"start_date": start, "end_date": end, "minorversion": MINOR,
                             "accounting_method": "Accrual"}).json()
    o = {}
    def w(rw):
        for row in rw.get("Row", []):
            s = row.get("Summary", {}).get("ColData")
            if s: o[s[0].get("value", "")] = s[-1].get("value", "")
            if "Rows" in row: w(row["Rows"])
    w(r.get("Rows", {}))
    # nonprofit-configured QBO labels these "Total Revenue" / "Total Expenditures"; a standard
    # company uses "Total Income" / "Total Expense(s)". Accept both, else the totals read 0.00 and
    # the true-up double-books the full accountant figure on top of the real postings.
    inc = o.get("Total Income") or o.get("Total Revenue")
    exp = o.get("Total Expenses") or o.get("Total Expense") or o.get("Total Expenditures")
    return f(inc), f(exp)


def pl_account(q, end, start, num):
    """P&L amount for the leaf account whose number is `num`, over [start,end]. QBO reports Other
    Income as a positive credit and Other Expense as a positive debit, so the returned value is
    directly comparable to the accountant's positive figure. 0.0 if the account has no activity."""
    r = requests.get(f"{q.base}/reports/ProfitAndLoss", headers=q._hdr(),
                     params={"start_date": start, "end_date": end, "minorversion": MINOR,
                             "accounting_method": "Accrual"}).json()
    hit = [0.0]
    def w(rw):
        for row in rw.get("Row", []):
            cd = row.get("ColData")
            if cd and cd[0].get("value", "").strip().startswith(num) and cd[-1].get("value") not in (None, ""):
                hit[0] = f(cd[-1]["value"])
            if "Rows" in row: w(row["Rows"])
    w(r.get("Rows", {}))
    return hit[0]


def tb_balances(q, end, start):
    """Per-account debit-positive balance for the period [start,end], keyed by account Id."""
    r = requests.get(f"{q.base}/reports/TrialBalance", headers=q._hdr(),
                     params={"start_date": start, "end_date": end, "minorversion": MINOR,
                             "accounting_method": "Accrual"}).json()
    bal = {}
    def w(rw):
        for row in rw.get("Row", []):
            cd = row.get("ColData")
            if cd and cd[0].get("id"):
                bal[cd[0]["id"]] = round(f(cd[1].get("value")) - f(cd[-1].get("value")), 2)
            if "Rows" in row: w(row["Rows"])
    w(r.get("Rows", {}))
    return bal


def ensure_account(q, num, name, atype, sub):
    # match by paging all accounts — production QBO 400s on a `WHERE AcctNum = '…'` filter.
    all_accts = q.query_all("Account", "Id,SyncToken,Name,AcctNum")
    hit = next((x for x in all_accts if x.get("AcctNum") == num), None)
    if hit: return hit["Id"]
    # adopt an existing same-name account (unique case-insensitively) instead of duplicating
    ci = {x["Name"].lower(): x for x in all_accts}
    dup = ci.get(name.lower())
    if dup:
        q.create("Account", {"Id": dup["Id"], "SyncToken": dup.get("SyncToken", "0"),
                             "Name": dup["Name"], "AcctNum": num, "sparse": True})
        return dup["Id"]
    return q.create("Account", {"Name": name, "AcctNum": num, "AccountType": atype,
                                "AccountSubType": sub})["Id"]


def je_line(acct_id, amt, desc, entity=None):
    det = {"PostingType": "Debit" if amt > 0 else "Credit", "AccountRef": {"value": acct_id}}
    if entity: det["Entity"] = entity   # AP lines need a Vendor; AR lines need a Customer
    return {"DetailType": "JournalEntryLineDetail", "Amount": round(abs(amt), 2),
            "Description": desc, "JournalEntryLineDetail": det}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    q = QBO(a.token)

    posted = {j.get("DocNumber"): j for j in q.query_all("JournalEntry", "Id,SyncToken,DocNumber")
              if j.get("DocNumber")}
    # remove the superseded heuristic/aggregate JEs, and the RESET true-ups that must be recomputed
    # after the Other-Income/Expense reclassification. Deleting from `posted` too so posted_dn (built
    # below) excludes them and the period loop reposts them fresh.
    for dn in SUPERSEDES + RESET:
        if dn in posted and not a.dry:
            j = posted[dn]
            requests.post(f"{q.base}/journalentry", headers=q._hdr(),
                          params={"operation": "delete", "minorversion": MINOR},
                          json={"Id": j["Id"], "SyncToken": j["SyncToken"]})
            del posted[dn]
            print(f"removed {'reset' if dn in RESET else 'superseded'} {dn}")

    # create any BS-target account that doesn't exist yet (e.g. 1004 Paypal absent from the loaded
    # GLs) so its target has somewhere to post — type inferred from the account number.
    # If an account with the target NAME already exists (QBO ships defaults like "Prepaid expenses"
    # with no AcctNum, and names are unique case-insensitively), adopt it by stamping the AcctNum
    # instead of creating a duplicate (which 400s with "Duplicate Name Exists").
    existing = q.query_all("Account", "Id,SyncToken,Name,AcctNum")
    have_nums  = {x.get("AcctNum") for x in existing if x.get("AcctNum")}
    byname_ci  = {x["Name"].lower(): x for x in existing}
    for num in sorted({n for p in BS.values() for n in p}):
        if num in have_nums or a.dry:
            continue
        at, sub = J.acct_type(num)
        name = ACCT_NAMES.get(num, num)
        hit = byname_ci.get(name.lower())
        if hit:
            q.create("Account", {"Id": hit["Id"], "SyncToken": hit["SyncToken"],
                                 "Name": hit["Name"], "AcctNum": num, "sparse": True})
            print(f"adopted existing '{hit['Name']}' (Id {hit['Id']}) as AcctNum {num}")
        else:
            q.create("Account", {"Name": name, "AcctNum": num,
                                 "AccountType": at, "AccountSubType": sub})
            print(f"created missing target account {num} {name} [{at}]")
    acct = {x.get("AcctNum"): x for x in q.query_all("Account", "Id,Name,AcctNum,AccountType,Active")
            if x.get("AcctNum")}
    # byid must include INACTIVE accounts too, else the stuck-guard can't see residue a JE can't touch
    byid = {x["Id"]: x for x in q.query_all("Account", "Id,Name,AcctNum,Active")}
    for x in q.query("SELECT * FROM Account WHERE Active = false").get("Account", []):
        byid[x["Id"]] = x
    # every ACTIVE balance-sheet account (not P&L, not equity) — the anchor sets each to its
    # accountant target or to 0; includes accounts without an AcctNum (QBO defaults, migration residue)
    BS_TYPES = ("Bank", "Accounts Receivable", "Other Current Asset", "Fixed Asset", "Other Asset",
                "Accounts Payable", "Credit Card", "Other Current Liability", "Long Term Liability")
    all_bs_accts = [x for x in q.query_all("Account", "Id,Name,AcctNum,AccountType,Active")
                    if x.get("Active") and x["AccountType"] in BS_TYPES]
    # 4015 General Donation — the accountant's single income line. Giving posts to the CRM income
    # accounts (4010–4050) and the GL's 4015 legs are dropped as giving, so 4015 may not exist yet;
    # the income true-up books its delta here (net income still ties; it's just a distinct income line).
    inc_id = (acct.get(INCOME_ACCT) or {}).get("Id") or (
        None if a.dry else ensure_account(q, INCOME_ACCT, "General Donation", "Income",
                                          "OtherPrimaryIncome"))
    dr_id = acct[DR_ACCT]["Id"]
    adj_id = (acct.get(ADJ_EXPENSE[0]) or {}).get("Id") or (
        None if a.dry else ensure_account(q, ADJ_EXPENSE[0], ADJ_EXPENSE[1], "Expense",
                                           "OtherMiscellaneousServiceCost"))
    # Other Income / Other Expense targets — created with the correct type if missing (NOT via
    # acct_type(), which would mis-file an 8xxx number as ordinary Expense — the bug we just fixed).
    oth_id = {}
    for num, (name, atype, sub) in OTHER_ACCTS.items():
        hit = acct.get(num)
        oth_id[num] = hit["Id"] if hit else (None if a.dry else ensure_account(q, num, name, atype, sub))
    # net-assets plug: prefer AcctNum/name match; fall back to any POSTABLE equity account
    # (Retained Earnings / Net Income are system-computed and can't take a JE line)
    eq = [x for x in q.query_all("Account", "Id,Name,AcctNum,AccountType")
          if x["AccountType"] == "Equity" and not re.search(r"retained earnings|net income", x["Name"], re.I)]
    na_id = next((x["Id"] for x in eq if x.get("AcctNum") == NET_ASSETS[0]), None) \
        or next((x["Id"] for x in eq if re.search(NET_ASSETS[1], x["Name"], re.I)), None) \
        or (eq[0]["Id"] if eq else None)
    if not na_id:
        print("no postable equity account for the net-assets plug"); sys.exit(1)
    v = q.query("SELECT * FROM Vendor WHERE DisplayName = 'AF USA Vendor'").get("Vendor", [])
    vid = v[0]["Id"] if v else (None if a.dry else q.create("Vendor", {"DisplayName": "AF USA Vendor"})["Id"])
    cu = q.query("SELECT * FROM Customer WHERE DisplayName = 'Anonymous'").get("Customer", [])
    cid = cu[0]["Id"] if cu else (None if a.dry else q.create("Customer", {"DisplayName": "Anonymous"})["Id"])
    ent = {"Accounts Payable": {"Type": "Vendor", "EntityRef": {"value": vid}},
           "Accounts Receivable": {"Type": "Customer", "EntityRef": {"value": cid}}}
    posted_dn = set(posted)

    for p in PERIODS:                       # chronological — each anchor builds on the prior
        end = END[p]; start = f"{p[:4]}-01-01"
        qi, qe = pl_totals(q, end, start)
        # 0) per-category expense detail (if this period carries it and isn't already posted) — one
        # balanced JE, each category debited, total credited to Deferred Revenue. Raises QBO expense
        # to the accountant figure WITH breakdown, so the lump EXP true-up below nets to ~0.
        detail = EXPENSE_DETAIL.get(p)
        if detail and f"EXPD{p}" not in posted_dn:
            lines, tot = [], 0.0
            for num, name, amt in detail:
                aid = (acct.get(num) or {}).get("Id") or (
                    None if a.dry else ensure_account(q, num, name, *J.acct_type(num)))
                lines.append(je_line(aid, amt, f"{p} {num} {name} (accountant IS)"))
                tot += amt
            lines.append(je_line(dr_id, -round(tot, 2), f"{p} expense detail offset"))
            body = {"DocNumber": f"EXPD{p}", "TxnDate": end,
                    "PrivateNote": f"{p} expense category detail from accountant IS", "Line": lines}
            if not a.dry: q.create("JournalEntry", body)
            qe = round(qe + tot, 2)   # reflect the just-posted detail so the true-up nets to ~0
            print(f"   EXPD{p}: {'(dry)' if a.dry else 'posted'} {len(detail)} categories, {tot:,.2f}")
        di = round(INCOME[p] - qi, 2)
        de = round(EXPENSE[p] - qe, 2)
        print(f"\n== {p} (to {end}) ==  income QBO {qi:,.2f}→{INCOME[p]:,.2f} (Δ{di:,.2f}) | "
              f"expense QBO {qe:,.2f}→{EXPENSE[p]:,.2f} (Δ{de:,.2f})")
        # 1) income true-up → 4015, offset Deferred Revenue
        if abs(di) >= 0.01 and f"INC{p}" not in posted_dn:
            body = {"DocNumber": f"INC{p}", "TxnDate": end,
                    "PrivateNote": f"{p} income true-up to accountant IS",
                    "Line": [je_line(inc_id, -di, f"{p} income to accountant"),
                             je_line(dr_id, di, f"{p} income true-up offset")]}
            if not a.dry: q.create("JournalEntry", body)
            print(f"   INC{p}: {'(dry)' if a.dry else 'posted'} {di:,.2f}")
        # 2) expense true-up → 9099 Adjusting Entries, offset Deferred Revenue
        if abs(de) >= 0.01 and f"EXP{p}" not in posted_dn:
            body = {"DocNumber": f"EXP{p}", "TxnDate": end,
                    "PrivateNote": f"{p} expense true-up to accountant IS",
                    "Line": [je_line(adj_id, de, f"{p} expense to accountant"),
                             je_line(dr_id, -de, f"{p} expense true-up offset")]}
            if not a.dry: q.create("JournalEntry", body)
            print(f"   EXP{p}: {'(dry)' if a.dry else 'posted'} {de:,.2f}")
        # 2.5) Other Income / Other Expense true-ups (interest 8200, other income 8100, deprec 8080).
        # Self-correcting: reads the live per-account YTD balance, posts the delta to the accountant YTD
        # figure, offset to Deferred Revenue (corrected by the BS anchor below). No-op where the
        # GL-replay already booked it; fills a period not yet loaded bottom-up. Must run before the BS
        # anchor so its DR offset gets reconciled. sign: income credits (-1), expense debits (+1).
        for tag, tgts, num, sign in (("INT", INTEREST, "8200", -1),
                                     ("OI", OTHER_INCOME, "8100", -1),
                                     ("DEP", DEPREC, "8080", 1)):
            tgt = tgts.get(p)
            if tgt is None or f"{tag}{p}" in posted_dn:
                continue
            delta = round(tgt - pl_account(q, end, start, num), 2)
            if abs(delta) < 0.01:
                continue
            body = {"DocNumber": f"{tag}{p}", "TxnDate": end,
                    "PrivateNote": f"{p} {num} to accountant IS (other income/expense)",
                    "Line": [je_line(oth_id.get(num), sign * delta, f"{p} {num} to accountant"),
                             je_line(dr_id, -sign * delta, f"{p} {num} true-up offset")]}
            if not a.dry: q.create("JournalEntry", body)
            print(f"   {tag}{p}: {'(dry)' if a.dry else 'posted'} {delta:,.2f}")
        # 3) balance-sheet anchor → accountant per-account, plug Net Assets
        if f"BS{p}" not in posted_dn:
            ye = tb_balances(q, end, start)
            stuck = [byid[i] for i, b in ye.items()
                     if abs(b) >= 0.01 and i in byid and not byid[i].get("Active")]
            if stuck and not a.dry:
                print(f"   REFUSING BS{p}: inactive accounts hold a balance — reload clean:")
                for x in stuck: print(f"      {x.get('AcctNum')} {x['Name']} {ye[x['Id']]:,.2f}")
                sys.exit(1)
            lines, plug = [], 0.0
            # iterate EVERY active balance-sheet account (with or without an AcctNum): set it to the
            # accountant target if its number is in the accountant chart, else drive it to 0 — so
            # accounts the accountant doesn't carry (the old 1005 operating bank folded into 1001,
            # any migration residue) don't leak a balance onto the statement
            for x in all_bs_accts:
                at = x["AccountType"]
                if x["Id"] == na_id:
                    continue
                cur = ye.get(x["Id"], 0.0)
                tgt = float(BS[p].get(x.get("AcctNum"), 0.0))
                adj = round(tgt - cur, 2)
                if abs(adj) < 0.005: continue
                plug += adj
                lines.append(je_line(x["Id"], adj, f"{p} balance to accountant BS", ent.get(at)))
            if lines:
                lines.append(je_line(na_id, -round(plug, 2), f"{p} net assets to accountant BS"))
                body = {"DocNumber": f"BS{p}", "TxnDate": end,
                        "PrivateNote": f"{p} balance sheet to accountant BS", "Line": lines}
                if not a.dry: q.create("JournalEntry", body)
                print(f"   BS{p}: {'(dry)' if a.dry else 'posted'} {len(lines)} lines, NA plug {-plug:,.2f}")


if __name__ == "__main__":
    main()
