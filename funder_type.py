"""Funder type — is this money an individual gift, a foundation grant, CSR, or an award?

`grants.grant_type` holds it (`CSR / Corporate / Individual / Foundation / Award`), and until now it
was only visible on the grant detail page and as a Giving-page filter. Two things made it
unusable as a column:

1. **It was blank on 170 of 269 live grants** (63%) — Foundation 56, CSR 26, Individual 16,
   plus one grant carrying the non-enum value `Corporate`. A column reading the raw field
   would have been mostly dashes.
2. **The vocabularies don't line up.** `accounts.type` is `Corporate / Foundation /
   Individual / Other` — there is no CSR at the account level, because a company's CSR
   spend and the company itself are the same account.

The type is an ACCOUNT-level fact: once the backfill below ran, only three accounts held
grants that disagreed, and every one turned out to be data to fix rather than a real split
(`account_fixes()`). So the account's type is a sound default for a grant that carries none —
which is what this module owns, in one place, for three callers that must not drift:

  * `webdb._migrate_grant_type_from_account()` — the one-shot backfill of those 170 blanks.
  * `server.saveRecord` — a new grant inherits its account's type when the form leaves it
    blank, so the backfill doesn't have to be re-run for every grant created after it.
  * `server.listAccounts` / `getPipeline` — the account-level roll-up behind the Giving
    and Accounts columns.

`Award` is deliberately never inherited: an award is a competition we entered, not a
property of the funder, so only a human sets it.
"""

# The canonical vocabulary (mirrors server.ENUMS["grant_type"], which stays the form's
# source of truth — this tuple is here so the mapping below can be checked against it).
# `Platform` and `Revenue` are their own funder types, not variants of Individual: a
# platform (Give Freely / GiveIndia / UK Online Giving / retail) is a conduit whose gifts
# AF disaggregates, and Revenue is earned income, not a gift. Keeping them distinct is what
# stops them being silently folded into individual giving on the Giving page.
# `Corpus interest` (corpus.py) is the yearly interest on an endowment. It says what the money
# is and nothing about who gave it, so for_account leaves it out of an account's roll-up.
GRANT_TYPES = ("CSR", "Corporate", "Individual", "Foundation", "Award", "Platform", "Revenue",
               "Corpus interest")

# Shown when one account's grants genuinely disagree. Not a storable grant_type — it only
# ever describes an ACCOUNT, and the Giving page splits such an account into one row per
# type rather than showing it (the group key in _grpByAcct, Preview.html).
MIXED = "Mixed"

# accounts.type → grant_type. `Corporate` is the interesting one. CSR vs non-CSR is a FINANCE
# classification (Section 135 money from an Indian company's statutory pool, which drives the
# budget tool's donor CSR flag), and a company's account type cannot tell it: a foreign
# company (foreign money into AF India) and every AF USA corporate gift are company money that is not
# CSR. Until 2026-11-19 this mapped Corporate → CSR and so stamped CSR on all of them.
# Now a corporate account's grant is `Corporate` (company money, CSR not confirmed), and only a
# human sets `CSR` once finance confirms it.
# `Other` and blank are absent on purpose: there is nothing to infer from them, and a
# wrong guess written into canonical is worse than a dash.
FROM_ACCOUNT_TYPE = {
    "Corporate": "Corporate",
    "Foundation": "Foundation",
    "Individual": "Individual",
    # `Platform` and `Revenue` map to themselves: they ARE the funder type, so a grant on a
    # platform/revenue account rolls up as that rather than blank (item 7).
    "Platform": "Platform",
    "Revenue": "Revenue",
}

# Accounts whose funder type a human has ASSERTED, because the account type cannot infer it:
# an individual whose account is typed Foundation because it holds a corpus, a company
# foundation whose money is really the company's statutory CSR spend, a United Way chapter
# routing corporate CSR money. Applied per ACCOUNT, not per grant, so every grant on one of
# them — live, archived, or added before the fix runs — carries the same answer. A one-shot
# per list version (see fixes_version): from then on the grants themselves carry the truth.
#
# The list names real funders, so it is Avanti's private config (org_config.py), keyed
# `funder_type_account_fixes`: {"<account name>": "<grant type>"}, e.g.
#     {"Example Corp Foundation": "CSR", "Asha Example": "Individual"}
def account_fixes() -> dict:
    import org_config
    return dict(org_config.get("funder_type_account_fixes", {}))


def fixes_version() -> str:
    """A short digest of account_fixes(), used as the migration's run-once key.

    Keyed on the CONTENT, not on a hand-bumped number, because the obvious failure mode of a
    plain flag is silent: add an account to the list, deploy, and the fix never runs because
    the flag was already set on the last release. A changed list is a new key, so it re-applies
    — re-asserting every entry, which is the point of a list a human wrote down.
    """
    import hashlib
    payload = ";".join(f"{k}={v}" for k, v in sorted(account_fixes().items()))
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


# Values seen in the field that aren't in GRANT_TYPES, folded on read so the Giving filter
# never offers a dead option, and rewritten by the backfill so the data itself is clean.
# `corporate` used to fold to CSR here; since 2026-11-19 `Corporate` is its own grant type
# (company money not confirmed as CSR), so the fold would undo it on every boot.
_ALIASES: dict = {}


def normalize(value) -> str:
    """A stored grant_type, folded to the canonical vocabulary. Unknown values are kept
    (an admin-managed list can add its own — see server._allowed_values), only case and
    the known aliases are fixed."""
    v = str(value or "").strip()
    if not v:
        return ""
    for t in GRANT_TYPES:
        if v.lower() == t.lower():
            return t
    return _ALIASES.get(v.lower(), v)


def from_account_type(account_type) -> str:
    """The grant_type an account's type implies, or "" when it implies nothing."""
    return FROM_ACCOUNT_TYPE.get(str(account_type or "").strip(), "")


def for_grant(grant, account_type="") -> str:
    """One grant's effective type: its own, else inherited from its account.

    The inheritance is a display/creation fallback, not a rewrite — after the backfill it
    only fires for a grant created without a type against an account that has one."""
    return normalize(grant.get("grant_type")) or from_account_type(account_type)


def for_account(grant_types, account_type="") -> str:
    """An account's funder type, rolled up from its live grants.

    Their shared type when they agree, MIXED when they don't, and the account type's
    implication when the account holds no typed grant at all (a donor who gave without a
    grant record still classifies)."""
    seen = []
    for t in grant_types or []:
        n = normalize(t)
        if n and n != "Corpus interest" and n not in seen:
            seen.append(n)
    if len(seen) == 1:
        return seen[0]
    if len(seen) > 1:
        return MIXED
    return from_account_type(account_type)
