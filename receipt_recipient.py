"""Who an AF USA receipt is emailed to and copied to, and where a person sets that.

It is set once per ACCOUNT, in the Receipts page's Recipients popup, and stored where it belongs:
  - contacts.receipt_role on each of the account's contacts: "to" (the receipt is addressed to
    them), "cc" (copied), or blank;
  - accounts.receipt_cc: the other copies. Blank = the standard Avanti list (receipts.CC_EMAIL),
    "none" = no copies, otherwise the addresses chosen.
so it holds for every receipt that account gets.

To, first match wins:
  1. the account's contacts marked "to";
  2. donations.donor_email, the address the payment platform (Stripe, Benevity, Donorbox) gave;
  3. a contact on the gift: its own contact_id, then the account's contacts, the first one
     WITH an email.
Cc: the account's contacts marked "cc", then accounts.receipt_cc (or the standard list). Until
anyone has set a role on the account, the donor's partner is copied too (thank_you.py, #655);
once roles are set, they are the whole answer.

Before Nov 2026 step 3 picked silently: an account with a couple on it sent to whichever
contact the table returned first, the page showed only a bare address, and the copies were
fixed in code.
"""
from __future__ import annotations

import re

import webdb
from apierrors import Forbidden, UserError

NO_CC = "none"
MAX_ADDRESSES = 8
ROLES = ("to", "cc", "")
_EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")


def contact_email(c: dict | None) -> str:
    """A contact's email — primary_email, else the first of other_emails."""
    if not c:
        return ""
    e = (c.get("primary_email") or "").strip()
    if e:
        return e
    return ((c.get("other_emails") or "").replace(",", " ").split() or [""])[0].strip()


def _account(row: dict) -> dict:
    if not row.get("account_id"):
        return {}
    return webdb.one("accounts", "account_id", row["account_id"]) or {}


def _candidates(row: dict, contacts: list | None = None, acct: dict | None = None) -> list[dict]:
    """The gift's own contact, then every unarchived contact linked to its account
    (contacts.account is comma-separated account NAMES, so match by name). `contacts`: rows
    preloaded by the Receipts queue so it doesn't scan the table once per gift."""
    cands: list[dict] = []
    seen: set = set()

    def _add(c):
        if c and c.get("contact_id") and c["contact_id"] not in seen:
            seen.add(c["contact_id"])
            cands.append(c)
    cid = (row.get("contact_id") or "").strip()
    if cid:
        _add(next((c for c in contacts if c.get("contact_id") == cid), None)
             if contacts is not None else webdb.one("contacts", "contact_id", cid))
    acct = _account(row) if acct is None else acct
    name = (acct.get("account_name") or "").strip().lower()
    if name:
        found = (contacts if contacts is not None
                 else webdb.rows("contacts", "LOWER(account) LIKE ?", ("%" + name + "%",)))
        for c in found:
            # The whole name: "Asha Rao" is not "Asha Rao (Pune)", a different donor.
            on = name in [n.strip() for n in (c.get("account") or "").lower().split(",")]
            if on and (c.get("archived") or "").strip() != "1":
                _add(c)
    return cands


def receipt_contact(row: dict, contacts: list | None = None) -> dict | None:
    """The contact behind a gift, preferring one that has an email."""
    cands = _candidates(row, contacts)
    return next((c for c in cands if contact_email(c)), cands[0] if cands else None)


def _with_role(cands: list[dict], role: str) -> list[dict]:
    return [c for c in cands if (c.get("receipt_role") or "") == role and contact_email(c)]


def _join(emails) -> str:
    out, seen = [], set()
    for e in emails:
        e = (e or "").strip()
        if e and e.lower() not in seen:
            seen.add(e.lower())
            out.append(e)
    return ", ".join(out)


def donor_email(row: dict, contacts: list | None = None) -> str:
    """The address(es) a receipt is emailed to (see the module docstring for the order)."""
    cands = _candidates(row, contacts)
    to = _join(contact_email(c) for c in _with_role(cands, "to"))
    if to:
        return to
    return ((row.get("donor_email") or "").strip()
            or contact_email(next((c for c in cands if contact_email(c)), None)))


def _standard_cc() -> str:
    import receipts   # lazily: it pulls in reportlab, and server imports this module at startup
    return receipts.CC_EMAIL


def account_cc(acct: dict) -> str:
    """The account's own copies: its receipt_cc, or the standard list when blank."""
    v = (acct.get("receipt_cc") or "").strip()
    return "" if v.lower() == NO_CC else (v or _standard_cc())


def cc_for(row: dict, contacts: list | None = None) -> str:
    """Everyone a gift's receipt is copied to: contacts marked cc, then the account's list."""
    acct = _account(row)
    cands = _candidates(row, contacts, acct)
    return _join([contact_email(c) for c in _with_role(cands, "cc")] + account_cc(acct).split(","))


def chosen(row: dict, contacts: list | None = None) -> bool:
    """Has anyone set a receipt role on this gift's contacts? Then the roles are the whole
    answer, and the automatic partner copy (thank_you.donor_cc) stands aside."""
    return any((c.get("receipt_role") or "") for c in _candidates(row, contacts))


def _auto_partner(row: dict, contacts: list | None, to: str) -> str:
    """The partner copy sendReceipt adds while no role is set. The addressee mirrors
    server._receipt_donor_name (the cheque name, else the gift's donor), close enough for
    thank_you.is_the_contact, which ignores word order."""
    import thank_you   # imports this module, so lazily
    c = receipt_contact(row, contacts)
    who = ((row.get("receipt_donor") or "").strip() or (row.get("donor_name") or "").strip()
           or ((c or {}).get("full_name") or "").strip())
    return thank_you.donor_cc(who, c, to)


def describe(row: dict, contacts: list | None = None) -> dict:
    """What the Receipts page shows and the Recipients popup edits, for one gift:
      to, to_name   the address(es) and whose they are ("" when none on file)
      to_source     contacts (marked To in the popup) | gift (the payment's) | contact (automatic) | ""
      cc            the full copy list; cc_contacts the names of the contacts copied
      cc_custom     "1" when the account's other copies differ from the standard list
      account_cc    the account's other copies (what the popup's box starts with)
      chosen        "1" once anyone set a role on the account's contacts
      options       the account's contacts with an email: [{contact_id, name, email, role,
                    shown}]; shown is the role in effect now (an automatic To / partner Cc
                    while nothing is chosen), which the popup starts from
    """
    acct = _account(row)
    cands = _candidates(row, contacts, acct)
    opts = [{"contact_id": c["contact_id"], "name": (c.get("full_name") or "").strip(),
             "email": contact_email(c), "role": (c.get("receipt_role") or "")}
            for c in cands if contact_email(c)]
    to = donor_email(row, contacts)
    if _with_role(cands, "to"):
        src = "contacts"
    elif (row.get("donor_email") or "").strip():
        src = "gift"
    else:
        src = "contact" if to else ""
    is_chosen = any((c.get("receipt_role") or "") for c in cands)
    partner = "" if is_chosen else _auto_partner(row, contacts, to)
    cc = _join(cc_for(row, contacts).split(",") + [partner])   # sendReceipt's order
    to_set = {e.strip().lower() for e in to.split(",") if e.strip()}
    cc_set = {e.strip().lower() for e in cc.split(",") if e.strip()}
    for o in opts:
        e = o["email"].lower()
        o["shown"] = o["role"] if is_chosen else ("to" if e in to_set else "cc" if e in cc_set else "")
    by_email = {o["email"].lower(): o["name"] for o in opts}
    name = ", ".join(n for n in (by_email.get(e.strip().lower(), "") for e in to.split(",")) if n)
    if not name and src == "gift":
        name = (row.get("donor_name") or "").strip()
    return {"to": to, "to_name": name, "to_source": src, "cc": cc, "chosen": "1" if is_chosen else "",
            "cc_contacts": [o["name"] or o["email"] for o in opts if o["shown"] == "cc"],
            "cc_custom": "1" if (acct.get("receipt_cc") or "").strip() else "",
            "account_cc": account_cc(acct), "options": opts}


def clean_addresses(text: str) -> str:
    """'a@example.org; b@example.com' → 'a@example.org, b@example.com'. Raises UserError on anything that isn't an
    email address, or more than MAX_ADDRESSES of them. Blank stays blank."""
    parts = [p.strip() for p in re.split(r"[,;\s]+", text or "") if p.strip()]
    bad = [p for p in parts if not _EMAIL.match(p)]
    if bad:
        raise UserError(f"Not an email address: {', '.join(bad)}")
    if len(parts) > MAX_ADDRESSES:
        raise UserError(f"At most {MAX_ADDRESSES} addresses")
    return _join(parts)


def setReceiptRecipients(user, accountId, roles=None, cc="", donationIds=None):
    """Save an account's receipt recipients: `roles` {contact_id: "to" | "cc" | ""} for its
    contacts, and `cc` the other copies (the popup starts it at the standard list; saving that
    list unchanged stores blank, an empty box stores "none"). Applies to every receipt the
    account gets. Editors only, like Send. Returns {donation_id: describe()} for `donationIds`
    so the page can redraw those rows. Every refusal is a UserError (Forbidden for a non-editor),
    so the popup shows its message, not a 500 "Something went wrong" ref."""
    import server
    if not server._is_editor(user):
        raise Forbidden("Only an editor can change who receipts go to")
    acct = webdb.one("accounts", "account_id", accountId)
    if not acct:
        raise UserError("Account not found")
    roles = roles or {}
    bad = sorted({str(v) for v in roles.values() if v not in ROLES})
    if bad:
        raise UserError(f"A role is to, cc or blank, not {', '.join(bad)}")
    allowed = {c["contact_id"] for c in _candidates({"account_id": accountId}, acct=acct)}
    stray = sorted(set(roles) - allowed)
    if stray:
        raise UserError(f"Not a contact on this account: {', '.join(stray)}")
    cleaned = clean_addresses(cc)
    standard = _join(_standard_cc().split(","))
    stored = "" if cleaned.lower() == standard.lower() else (cleaned or NO_CC)
    for cid, role in roles.items():
        cur = webdb.one("contacts", "contact_id", cid) or {}
        if (cur.get("receipt_role") or "") != role:
            webdb.update_fields("contacts", "contact_id", cid, {"receipt_role": role})
            webdb.log_change("contacts", cid, "receipt-role", user,
                             [{"field": "receipt_role", "old": cur.get("receipt_role") or "", "new": role}])
    if (acct.get("receipt_cc") or "") != stored:
        webdb.update_fields("accounts", "account_id", accountId, {"receipt_cc": stored})
        webdb.log_change("accounts", accountId, "receipt-cc", user,
                         [{"field": "receipt_cc", "old": acct.get("receipt_cc") or "", "new": stored}])
    out = {}
    for did in donationIds or []:
        d = webdb.one("donations", "donation_id", did)
        if d:
            out[did] = describe(d)
    return out
