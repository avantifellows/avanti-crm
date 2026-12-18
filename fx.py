"""Coarse currency conversion, for totals that mix currencies.

Some gifts arrive in a currency other than their entity's books. AF India receives USD and GBP
through its own Benevity listing (US and UK employees giving to the India charity), and a
foundation can wire dollars to AF India. The Giving page used to add those amounts to AF India's
rupee totals as if they were rupees: a $7,000 gift showed as Rs 7,000.

The CRM does not hold the rupees the bank actually credited, so this converts at one fixed rate
per currency. It is for display and totals, never for receipts or the books; the page marks a
converted figure as approximate.
"""

# Rupees per unit. USD matches the rate the CRM already used for ranking (webdb._USD_TO_INR).
RATES_TO_INR = {"INR": 1.0, "USD": 83.0, "GBP": 105.0}


def convert(amount, frm: str, to: str) -> float:
    """`amount` in currency `frm`, expressed in currency `to`.

    A blank currency is taken as `to` (the entity's own). An unknown currency raises: a figure
    silently left unconverted is the bug this module exists to fix.
    """
    amt = float(amount or 0)
    frm = (frm or to or "").upper()
    to = (to or frm).upper()
    if frm == to:
        return amt
    if frm not in RATES_TO_INR or to not in RATES_TO_INR:
        raise ValueError(f"fx: no rate for {frm} -> {to}")
    return amt * RATES_TO_INR[frm] / RATES_TO_INR[to]


def note(currency: str, to: str) -> str:
    """The foreign currency to mention in a hover, or '' when nothing was converted."""
    c = (currency or "").upper()
    return c if c and c != (to or "").upper() else ""
