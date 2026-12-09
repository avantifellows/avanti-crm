#!/usr/bin/env python3
"""Build QuickBooks Online import files for AF USA from the CRM `donations` table.

Single source of truth = the CRM `donations` table (entity='AF USA'). Every gift is
already platform-ingested and bank-reconciled by the nightly pipeline (Benevity CSVs,
Stripe API, Fidelity/Bonterra/Crowdrise, Chase attribution). This script does NOT
re-derive any of that — it selects the canonical donor-attributed rows and maps each
to a QBO income account + restriction class, mirroring what a future CRM->QBO API sync
(SalesReceipt push) will do.

Outputs (qb/exports/):
  customers.csv          one row per donor (QBO Customer/Donor list)
  sales_receipts.csv     the giving ledger — one row per attributed gift
  unmapped_review.csv    the handful of rows needing a human decision before import
  ../chart_of_accounts.csv

Run:  python3 qb/build_import.py [path/to/crm.sqlite]
Default DB = data/local/crm.sqlite (a prod snapshot; refresh with ./pull_snapshot.sh).
"""
import sqlite3, csv, sys, os, collections

DB = sys.argv[1] if len(sys.argv) > 1 else "data/local/crm.sqlite"
OUT = os.path.join(os.path.dirname(__file__), "exports")
os.makedirs(OUT, exist_ok=True)

GIVING_TAGS = ("Individual", "Institution", "Workplace-Match")
COMPANY_ACCT_TYPES = {"Foundation", "Corporate", "Institutional", "Platform",
                      "Revenue", "AF USA Donor", "LegalEntity"}
ONLINE_PLATFORMS = {"Benevity", "Benevity-USA", "Crowdrise", "Stripe", "Give-Freely",
                    "Network For Good", "Indiegogo", "PayPal", "Bonterra"}

# ---- Chart of Accounts (nonprofit, AF USA). Income section drives the import. ----
CHART = [
    # num,  type,                       name,                                        crm-mapping note
    ("1005", "Bank", "Chase Business Checking (last 4)", ""),
    ("1010", "Bank", "Chase CD", ""),
    ("1100", "Accounts Receivable", "Accounts Receivable", ""),
    ("1200", "Other Current Asset", "Undeposited Funds", ""),
    ("1300", "Other Current Asset", "Officer Advance (officer name)", "audit-sensitive, see FINANCIAL_HISTORY"),
    ("2000", "Accounts Payable", "Accounts Payable", ""),
    ("3050", "Equity", "Retained Earnings", ""),
    ("3100", "Equity", "Unrestricted Net Assets", "class: Unrestricted"),
    ("3200", "Equity", "Net Assets w/ Donor Restrictions", "class: Restricted"),
    ("4010", "Income", "Foundation & Institutional Grants", "tag=Institution, acct.type!=Corporate"),
    ("4020", "Income", "Individual Contributions", "tag=Individual, direct"),
    ("4030", "Income", "Corporate Contributions", "acct.type=Corporate"),
    ("4040", "Income", "Online Giving (Benevity/Stripe/Crowdrise)", "tag=Individual + online platform"),
    ("4050", "Income", "Matching Gifts (Workplace)", "tag=Workplace-Match"),
    ("4060", "Income", "In-Kind Contributions", "legacy 12000"),
    ("4900", "Income", "Other Income", "tag=Revenue (YouTube/interest) - not in giving ledger"),
    ("4910", "Income", "Interest Income", "Chase CD"),
    ("5005", "Expense", "Personnel: Salaries & Wages", ""),
    ("6005", "Expense", "Program: Grants Disbursed", "to AF India / Dasra / Udhyam"),
    ("7005", "Expense", "Professional Fees: Accounting", ""),
    ("7010", "Expense", "Professional Fees: Legal", ""),
    ("8000", "Expense", "Travel", ""),
    ("9000", "Expense", "Operations (Rent/Office/Subscriptions)", ""),
    ("9065", "Expense", "Bank & Merchant Fees", "Benevity/Stripe fee adjustments (Reconciliation rows)"),
]


def income_account(tag, acct_type, platform):
    if tag == "Workplace-Match":
        return "4050 Matching Gifts"
    if tag == "Institution":
        return "4030 Corporate Contributions" if acct_type == "Corporate" else "4010 Foundation & Institutional Grants"
    if tag == "Individual":
        if acct_type == "Corporate":
            return "4030 Corporate Contributions"
        if platform in ONLINE_PLATFORMS or acct_type in ("Platform", "Anonymous"):
            return "4040 Online Giving"
        return "4020 Individual Contributions"
    return "4020 Individual Contributions"


# Real programme-earmark vocabulary => donor-restricted. A grant named for a specific
# programme/centre is restricted; vaguely-named grants ("Acme Grant", "Example Foundation
# (historical)") are NOT earmarks and default to unrestricted.
EARMARK_KEYWORDS = ("coe", "centre of excellence", "center of excellence", "girls in stem",
                    "wise intervention", "big bet", "breakthrough", "nodal", "pramiti",
                    "national talent", "scholarship")


def build_restriction_map(cur):
    """account_name -> Restricted / Unrestricted, from that donor's AF USA grants.
    Restricted only if a grant_name matches a real programme earmark; an explicit
    'unrestricted' grant wins; everything else defaults Unrestricted. (Net-asset class
    only — refinable in QBO without re-import; confirm with accountant.)
    """
    m = {}
    rows = cur.execute("""select account, grant_name from grants
        where entity='AF USA' and (archived is null or archived='')""").fetchall()
    byacct = collections.defaultdict(list)
    for acct, gname in rows:
        byacct[acct].append((gname or "").strip().lower())
    for acct, names in byacct.items():
        has_earmark = any(any(k in n for k in EARMARK_KEYWORDS) for n in names)
        has_unrestricted = any("unrestricted" in n for n in names)
        if has_earmark and not has_unrestricted:
            m[acct] = "Restricted"
        else:
            m[acct] = "Unrestricted"
    return m


def main():
    c = sqlite3.connect(DB)
    cur = c.cursor()
    restr = build_restriction_map(cur)

    rows = cur.execute(f"""
        select d.donation_id, d.account_id, a.type, d.account_name, d.donor_name,
               d.tag_type, d.platform, d.date, d.amount_usd, d.donor_email, d.notes
        from donations d left join accounts a on a.account_id = d.account_id
        where d.entity='AF USA' and d.tag_type in {GIVING_TAGS}
          and d.amount_usd > 0 and d.account_id is not null and d.account_id != ''
        order by d.date, d.donation_id""").fetchall()

    sr, donors = [], {}
    acctsum = collections.defaultdict(float); acctn = collections.Counter()
    for did, acc, at, accname, dn, tag, plat, date, amt, em, notes in rows:
        cust = (accname or dn or "Unknown Donor").strip()
        inc = income_account(tag, at, plat)
        cls = restr.get(cust, "Unrestricted")
        sr.append(dict(Date=date, Customer=cust, Account=inc, Amount="%.2f" % amt,
                       Class=cls, Memo=f"{plat or ''} | {tag} | {did}", Email=em or ""))
        acctsum[inc] += amt; acctn[inc] += 1
        if cust not in donors:
            donors[cust] = dict(Name=cust,
                                Type="Company" if (at in COMPANY_ACCT_TYPES or tag == "Institution") else "Individual",
                                CRM_Type=at or "", Restriction=cls, Email=em or "", CRM_Account=acc or "")

    # rows needing a human call before import
    review = cur.execute(f"""
        select d.date, d.tag_type, d.amount_usd, d.donor_name, d.bank_ref, d.donation_id
        from donations d where d.entity='AF USA' and (
            (d.tag_type in {GIVING_TAGS} and d.amount_usd>0 and (d.account_id is null or d.account_id=''))
            or d.tag_type is null or d.tag_type='')
        order by d.amount_usd desc""").fetchall()

    def dump(fn, data, flds):
        with open(os.path.join(OUT, fn), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=flds); w.writeheader()
            for r in data: w.writerow({k: r.get(k, "") for k in flds})

    dump("sales_receipts.csv", sr, ["Date", "Customer", "Account", "Amount", "Class", "Memo", "Email"])
    dump("customers.csv", sorted(donors.values(), key=lambda x: x["Name"]),
         ["Name", "Type", "CRM_Type", "Restriction", "Email", "CRM_Account"])
    dump("unmapped_review.csv",
         [dict(Date=r[0], Tag=r[1] or "(blank)", Amount="%.2f" % (r[2] or 0), Donor=r[3] or "", BankRef=r[4] or "", Id=r[5]) for r in review],
         ["Date", "Tag", "Amount", "Donor", "BankRef", "Id"])
    with open(os.path.join(os.path.dirname(__file__), "chart_of_accounts.csv"), "w", newline="") as f:
        w = csv.writer(f); w.writerow(["Number", "Type", "Name", "CRM_Mapping"]); w.writerows(CHART)

    print("=== AF USA giving ledger ===")
    print("sales_receipts: %d rows  $%0.0f" % (len(sr), sum(float(r["Amount"]) for r in sr)))
    print("customers     : %d" % len(donors))
    print("review queue  : %d rows" % len(review))
    print("\nIncome by account:")
    for a in sorted(acctsum, key=lambda k: -acctsum[k]):
        print("  {:<42} {:>4}  {:>12,.0f}".format(a, acctn[a], acctsum[a]))
    rc = collections.Counter(d["Restriction"] for d in donors.values())
    print("\nDonors by restriction:", dict(rc))


if __name__ == "__main__":
    main()
