"""The Tasks form's cascade maps: which account(s) each grant and each contact belongs to.

getFormConfig sends them so the form narrows its Grant and Contact pickers to the account
chosen above them (apps_script/modules/form_cascade.js). The keys are the names the pickers
show, and a name can belong to several accounts:

  * grant names repeat across accounts (a renewal keeps its predecessor's name);
  * contacts.account is a comma-separated list, so one contact can sit on several accounts.

So each value is every account the name belongs to, comma-separated. A plain
{name: account} map kept only the last account for a shared name, and the picker would have
hidden that grant on every other account that has one.
"""
from __future__ import annotations


def account_map(rows, name_field: str, account_field: str = "account") -> dict[str, str]:
    """{name: "Account A, Account B"} over `rows`. Keys are str(name) exactly as the form's
    picker options are built (server.getFormConfig), so a lookup by option value matches."""
    out: dict[str, list[str]] = {}
    for r in rows:
        name = r.get(name_field)
        if not name:
            continue
        accts = out.setdefault(str(name), [])
        for a in str(r.get(account_field) or "").split(","):
            a = a.strip()
            if a and a not in accts:
                accts.append(a)
    return {k: ", ".join(v) for k, v in out.items()}
