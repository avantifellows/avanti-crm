"""Per-owner morning priorities — the few action items a fundraiser must act on
today, each deep-linked into the CRM. Thin renderer over priorities.person_items();
the full portfolio + history now lives in the web app, so this no longer dumps the
whole roster. Composes text only — used by the read-only morningPreview RPC; the
automated Discord delivery was removed (FIX-PLAN PR-D1). Kept as the composer for a
future on-demand/configurable message (PR-D2)."""

from __future__ import annotations

import sys

import priorities


def build_summary(owner_initials: str, owner_name: str | None = None) -> str:
    ini = (owner_initials or "").upper()
    email = priorities._owner_email().get(ini, "")
    items = priorities.person_items(email, ini)
    name = owner_name or ini
    mytasks = f"{priorities.WEB}#tasks"
    if not items:
        return (f"👋 **{name}** — nothing urgent on your plate today.\n"
                f"_Your full list → My tasks <{mytasks}>_")
    lines = [f"👋 **{name} — your priorities today**"]
    for it in items:
        sev = priorities._SEV.get(it["sev"], "⚪")
        lines.append(f"{sev} {it['text']} → <{it['link']}>")
    lines.append(f"\n_Full list → My tasks <{mytasks}>_")
    return "\n".join(lines)


if __name__ == "__main__":
    initials = sys.argv[1] if len(sys.argv) > 1 else "PC"
    name = sys.argv[2] if len(sys.argv) > 2 else initials
    print(build_summary(initials, name))
