#!/usr/bin/env python3
"""Reclassify AF USA's interest / other-income / depreciation accounts to the correct QBO section.

The original GL-replay (`qbo_je.py`) created every 5xxx-9xxx account as an ordinary **Expense** via
`acct_type()` — including 8200 Interest Income, 8100 Other Income and 8080 Depreciation Expense. The
accountant's IS puts those below the line in **Other Income / Other Expense** (after Net Ordinary
Income). Left as ordinary Expense, interest sits as a *negative expense* and QBO's P&L bottom line
shows Net Ordinary Income, not the accountant's Net Income.

QBO permits the AccountType change even with transactions posted (verified on 8200). This one-shot
flips the three accounts to the right type/subtype. Idempotent — skips an account already correct.
Run BEFORE re-running qbo_accountant.py (which then surfaces the Other Income/Expense section and
recomputes the expense true-ups against the corrected ordinary total).

Usage: python3 qb/qbo_reclass_other_income.py --token <path> [--dry]
"""
import argparse, sys, requests
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qbo_push import QBO, MINOR

# AcctNum -> (target AccountType, AccountSubType)
TARGET = {
    "8200": ("Other Income", "InterestEarned"),
    "8100": ("Other Income", "OtherMiscellaneousIncome"),
    "8080": ("Other Expense", "Depreciation"),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    q = QBO(a.token)

    by_num = {x.get("AcctNum"): x for x in
              q.query_all("Account", "Id,SyncToken,Name,AcctNum,AccountType,AccountSubType")
              if x.get("AcctNum")}
    for num, (atype, sub) in TARGET.items():
        acc = by_num.get(num)
        if not acc:
            print(f"  {num}: NOT FOUND — skip"); continue
        if acc["AccountType"] == atype and acc.get("AccountSubType") == sub:
            print(f"  {num} {acc['Name']}: already {atype}/{sub} — skip"); continue
        print(f"  {num} {acc['Name']}: {acc['AccountType']}/{acc.get('AccountSubType')} -> {atype}/{sub}"
              f"{'  (dry)' if a.dry else ''}")
        if a.dry:
            continue
        body = {"Id": acc["Id"], "SyncToken": acc["SyncToken"], "Name": acc["Name"],
                "AcctNum": num, "AccountType": atype, "AccountSubType": sub}
        r = requests.post(f"{q.base}/account", headers=q._hdr(),
                          params={"minorversion": MINOR}, json=body)
        j = r.json()
        if "Account" not in j:
            print(f"    FAIL HTTP {r.status_code}: {str(j)[:300]}"); sys.exit(1)
        b = j["Account"]
        print(f"    ok -> {b['AccountType']}/{b.get('AccountSubType')}")


if __name__ == "__main__":
    main()
