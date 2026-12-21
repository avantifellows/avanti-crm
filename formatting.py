"""Money formatting: the CRM's one number rule, in Python.

`fmt_money` is the twin of `fmtMoney` in apps_script/modules/fmt.js. One table of cases,
tests/fmt_money_cases.py, runs against both, so a flag sentence, a Discord digest and
the page agree to the character.

Rupees:
  ₹1 Cr and up          two decimals       ₹4.27Cr
  ₹1 L up to ₹1 Cr       one decimal        ₹42.7L  (₹99.97L rounds to ₹1.00Cr, never ₹100.0L)
  under ₹1 L            in full, Indian    ₹45,000 (K is never used for rupees)
  approximate           ≈ and one decimal  ≈₹4.3Cr
`unit="Cr"` or `"L"` forces one unit for every amount of ₹1 L and up (a page's pageUnit).
Dollars: $1.25M, $280K, $1.3K, $950. Rounding is half up, the same arithmetic as the JS.

Other presentations:
  - money(v, currency)  the same rule, INR by default (digests, summaries)
  - rupees(v)           full rupee value with separators (donor embeds)

All return "—" for blank, zero, or non-numeric input.
"""

from __future__ import annotations

import math


def _fix(x: float, d: int) -> str:
    """x rounded half up to d decimals, as text — the JS _fmtFix, step for step."""
    p = 10 ** d
    return f"{math.floor(x * p + 0.5) / p:.{d}f}"


def _indian(n: float) -> str:
    """4500000 -> '45,00,000'."""
    s = str(math.floor(abs(n) + 0.5))
    last, rest = s[-3:], s[:-3]
    if not rest:
        return last
    groups = []
    while len(rest) > 2:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.insert(0, rest)
    return ",".join(groups) + "," + last


def fmt_money(v, cur: str = "", unit: str | None = None, approx: bool = False) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "—"
    if not n or math.isnan(n) or math.isinf(n):
        return "—"
    c = str(cur or "").upper()
    ap = ("≈" if approx else "") + ("−" if n < 0 else "")
    n = abs(n)
    if c == "INR":
        if n < 1e5:
            return f"{ap}₹{_indian(n)}"
        u = unit if unit in ("Cr", "L") else ("Cr" if n >= 1e7 or float(_fix(n / 1e5, 1)) >= 100 else "L")
        return f"{ap}₹{_fix(n / 1e7, 1 if approx else 2)}Cr" if u == "Cr" else f"{ap}₹{_fix(n / 1e5, 1)}L"
    if c == "USD":
        if n >= 1e6:
            return f"{ap}${_fix(n / 1e6, 1 if approx else 2)}M"
        if n >= 1e4:
            return f"{ap}${_fix(n / 1e3, 0)}K"
        if n >= 1e3:
            return f"{ap}${_fix(n / 1e3, 1)}K"
        return f"{ap}${_fix(n, 0)}"
    return f"{ap}{cur or ''} {math.floor(n + 0.5):,}"


def page_unit(amounts) -> str:
    """'Cr' when the largest rupee amount is ₹1 Cr or more, else 'L' — the JS pageUnit."""
    m = max((abs(float(a or 0)) for a in amounts or ()), default=0.0)
    return "Cr" if m >= 1e7 else "L"


def money(v, currency: str = "INR") -> str:
    return fmt_money(v, currency or "INR")


def rupees(v) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "—"
    return f"₹{n:,.0f}" if n else "—"
