"""Stored registry of donor-advised-fund sponsors + giving platforms/aggregators — the
ONE place to maintain who's a DAF vs a platform. `receipts.variant_for` classifies a
gift against this:
  - a match in DAF_SPONSORS  → 'daf' acknowledgement (the donor deducted their gift to
    the fund sponsor, not this grant; AF must NOT issue a tax receipt).
  - a match in AGGREGATORS   → the platform issues its own receipt; AF issues none.

Matching is a case-insensitive substring test against the bank transaction (bank_ref) +
the check OCR (receipt_method / receipt_donor). Keep keywords SPECIFIC to the charitable
arm — a bare bank/brokerage name would false-positive on an unrelated wire. Over-generic
single words (e.g. "point", "deed", "percent", bare "chariot"/"ncf") are deliberately
omitted; add a longer phrase instead.

To add one: drop a canonical name + its lowercase match keyword(s) in the right dict.
Sources (pulled 2026-07-15): NPTrust top-DAF rankings, philanthropy.org, LegalClarity
DAF-sponsor list, DoubleTheDonation platform-vendor list.
"""

# canonical display name (used in the DAF letter) -> lowercase match keywords
DAF_SPONSORS = {
    "Fidelity Charitable": ["fidelity charitable", "fidelity investments charitable",
                            "national financial services", "fidelity"],
    "Schwab Charitable (DAFgiving360)": ["schwab charitable", "dafgiving360"],
    "Vanguard Charitable": ["vanguard charitable"],
    "National Philanthropic Trust": ["national philanthropic trust"],
    "Silicon Valley Community Foundation": ["silicon valley community foundation", "svcf"],
    "BNY Mellon Charitable Gift Fund": ["bny mellon", "bny charitable"],
    "American Endowment Foundation": ["american endowment"],
    "Renaissance Charitable Foundation": ["renaissance charitable"],
    "Raymond James Charitable": ["raymond james charitable"],
    "Daffy": ["daffy"],
    "DonorsTrust": ["donorstrust", "donors trust"],
    "Charityvest": ["charityvest"],
    "Goldman Sachs Philanthropy Fund": ["goldman sachs gives", "goldman sachs philanthropy"],
    "Morgan Stanley GIFT": ["morgan stanley gift", "morgan stanley global impact"],
    "T. Rowe Price Charitable": ["t. rowe price", "t rowe price"],
    "Bank of America Charitable Gift Fund": ["bank of america charitable"],
    "National Christian Foundation": ["national christian foundation"],
    "Jewish Communal Fund": ["jewish communal fund"],
    "Greater Kansas City Community Foundation": ["greater kansas city community foundation"],
    "Chicago Community Trust": ["chicago community trust"],
    "The Cleveland Foundation": ["cleveland foundation"],
    "The New York Community Trust": ["new york community trust"],
    "iGiftFund": ["igiftfund"],
    "Chariot": ["givechariot"],
    "CAF America": ["caf america", "charities aid foundation", "charities aid"],
}

# canonical name -> lowercase keywords. A gift via one of these is receipted BY the
# platform (or is an aggregator payout) — AF issues nothing.
AGGREGATORS = {
    "Benevity": ["benevity"],
    "Blackbaud YourCause": ["yourcause", "blackbaud"],
    "Bright Funds": ["bright funds", "brightfunds"],
    "CyberGrants": ["cybergrants"],
    "America's Charities": ["america's charities", "americas charities"],
    "Network for Good": ["network for good"],
    "PayPal Giving Fund": ["paypal"],
    "GlobalGiving": ["globalgiving"],
    "GiveLively": ["givelively", "give lively"],
    "Every.org": ["every.org", "everydotorg"],
    "Givebutter": ["givebutter"],
    "Classy": ["classy.org"],
    "Groundswell": ["groundswell"],
    "Millie": ["milliegiving"],
    "Percent Pledge": ["percent pledge"],
    "Selflessly": ["selflessly"],
    "Uncommon Giving": ["uncommon giving"],
    "Givinga": ["givinga"],
    "Pledgeling": ["pledgeling"],
    "GiveFreely": ["givefreely"],
    "Our Change Foundation": ["ourchangefoundat", "our change"],
    "Crowdrise": ["crowdrise"],
    "Bonterra": ["bonterra"],
    "FrontStream": ["frontstream"],
}

_DAF_KEYS = [(kw, name) for name, kws in DAF_SPONSORS.items() for kw in kws]
_AGG_KEYS = [kw for kws in AGGREGATORS.values() for kw in kws]


def match_daf(text: str) -> str | None:
    """Canonical DAF sponsor name if `text` names one, else None."""
    t = (text or "").lower()
    for kw, name in _DAF_KEYS:
        if kw in t:
            return name
    return None


def is_aggregator(text: str) -> bool:
    t = (text or "").lower()
    return any(kw in t for kw in _AGG_KEYS)
