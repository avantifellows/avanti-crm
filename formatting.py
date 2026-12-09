"""Money formatting for Discord output.

Two presentations:
  - money(v, currency)  compact — ₹Cr/L for INR, $M/K for USD (digests, summaries)
  - rupees(v)           full rupee value with separators (donor embeds)

Both return "—" for blank, zero, or non-numeric input.
"""

from __future__ import annotations


def money(v, currency: str = "INR") -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "—"
    if not n:
        return "—"
    if currency == "USD":
        if abs(n) >= 1e6:
            return f"${n / 1e6:.2f}M"
        if abs(n) >= 1e3:
            return f"${n / 1e3:.0f}K"
        return f"${n:,.0f}"
    if abs(n) >= 1e7:
        return f"₹{n / 1e7:.2f}Cr"
    if abs(n) >= 1e5:
        return f"₹{n / 1e5:.1f}L"
    return f"₹{n:,.0f}"


def rupees(v) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "—"
    return f"₹{n:,.0f}" if n else "—"
