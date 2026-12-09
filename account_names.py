"""The two rules for account names: no comma, and no two accounts with the same name.

Contacts link to accounts BY NAME through `contacts.account`, a comma-separated list
(`server._acct_names` splits on ","), so one contact can sit on several accounts. An account
named "A, B" can therefore never have a contact: every link to it reads as two accounts,
"A" and "B", neither of which exists. That happened to a group donor on 10 Nov 2026 — "Acme
(Acme Foundation, Acme Family Trust, ACL, Acme Properties)" showed zero contacts while five
were linked to it.

Two entry points for the comma rule:
  check(name) — for a person typing a name (saveRecord, assignContact): refuse with a message
                they can act on.
  clean(name) — for automated creators that have no one to ask (donor names off a gift,
                institution labels): swap each comma for " · ".

The same name-based link makes two accounts with one name share every contact, grant and task,
and a lookup by name finds only one of them. On 12 Nov 2026 renaming an email-derived account
name to the donor's real name, which another account already had, split one donor's gifts across
two accounts; a second hand-made account with a donor's name hid that donor's 2026 gift from a
gave-this-year check.
  check_unique(name, account_id) — for a person creating or renaming an account (saveRecord,
                the connector): refuse a name another account already has, archived ones
                included. Matching ignores case.
"""
import re

from apierrors import UserError

SEP = " · "
MESSAGE = ("Account names can't contain a comma: contacts link to accounts through a "
           "comma-separated list, so {name!r} would read as two accounts and never show its "
           "contacts. Use \"·\" or \"/\" instead, e.g. {suggestion!r}.")


def clean(name) -> str:
    """The name with every comma (and the spaces around it) swapped for " · "."""
    s = str(name or "").strip()
    return re.sub(r"\s*,\s*", SEP, s).strip(" ·") if "," in s else s


UNIQUE_MESSAGE = ("{other} is already called {name!r}. Two accounts with one name share every "
                  "contact, grant and task linked by name; pick another name, or merge the two "
                  "on the Duplicates page.")


def check_unique(name, account_id="") -> str:
    """check(), plus: no OTHER account (archived ones included) already has this name."""
    import webdb   # webdb imports this module at load time
    s = check(name)
    clash = [r for r in webdb.rows("accounts", 'LOWER("account_name") = LOWER(?)', (s,))
             if r.get("account_id") != (account_id or "")]
    if clash:
        raise UserError(UNIQUE_MESSAGE.format(other=clash[0]["account_id"], name=clash[0]["account_name"]))
    return s


def check(name) -> str:
    """The stripped name, or UserError when it carries a comma."""
    s = str(name or "").strip()
    if "," in s:
        raise UserError(MESSAGE.format(name=s, suggestion=clean(s)))
    return s
