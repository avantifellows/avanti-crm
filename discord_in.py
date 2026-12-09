"""Discord → account helpers.

  match_account     channel-name → account_id (used by account_events, L3).
  _create_account   create a canonical CRM account (used by server.resolveTagging
                    when a teammate flags a new donor in the web app).

History: the raw-Discord action-extract LLM (→ donor_log) was retired —
reconcile (L4) extracts structured tasks/updates from the unified timeline.
The #fundraising-crm-bot reply parser (run_process_inbox) was retired too —
unresolved items are now triaged as tasks in the web app (server.resolveTagging),
not posted to Discord and answered by reply.
"""

from __future__ import annotations

import os
import re

import pandas as pd
from dotenv import load_dotenv

# override=False: the environment wins. On the VM it holds Secret Manager's current values
# (vm/vm_secrets.py); a stale .env must never replace them: in the web app an override put a
# pre-rotation WEB_OAUTH_CLIENT_JSON back, and every Gmail token refresh failed (Nov 2026). Locally .env still
# fills in whatever the shell doesn't set.
load_dotenv(override=False)

import channel_match
import donor_links

# The donor-channel naming convention: `<donor>-fr-<poc initials>` (also a bare
# `-fr` tail). Only these are fuzzy-matched; a topic channel is left unresolved.
# The separator class covers the unicode dashes people actually typed when naming
# channels — `#acme-bank–fr-rk` uses an EN DASH, and a hyphen-only gate silently
# stopped resolving it (a live donor channel with a ₹3.29 Cr grant behind it).
_IS_DONOR_CHANNEL = re.compile(r"[-‐-―]fr([-‐-―]|$)")


def match_account(accounts: pd.DataFrame, channel_name: str) -> str | None:
    """Match the CHANNEL NAME to an account: shared prefix (≥6 chars) first,
    then a distinctive shared token (≥5 chars, not a stopword).

    Matches on the channel name ONLY, never on message text. It used to also
    return the first account whose name appeared as a ≥4-char substring of the
    channel's message text, which is how `#fundraising-core` — a team channel
    that mentions many donors — was resolved wholesale to one donor: 364 of the
    2,054 Discord rows in account_events (18%) landed on one account, and then
    fed reconcile, which generated that donor's tasks out of other donors'
    conversations. The test was unanchored, ≥4 chars, and returned on the FIRST
    hit in accounts row order, so the winner depended on parquet ordering rather
    than on match quality. The email pipeline learned the same lesson earlier and
    restricted name matching to subject lines (link_profiles._match_by_name).

    Only a channel following the donor convention (`…-fr-…`, e.g. `acme-fr-pc`)
    is fuzzy-matched at all. A shared/team channel is never guessed at: verified
    against the 592 live accounts, `#impact-numbers` matched "Impact Foundation
    (India)" on the ≥6-char prefix rule and `#student-selection` matched "EMD /
    student scholarship donors" on the shared token "student". Both rules are
    fine for a channel named after one donor and unsafe for a channel named after
    a topic, so the convention — not the rule strength — is the gate.

    A channel that does not resolve returns None and the caller drops it. A donor
    channel whose name does not resemble its account (`exf-fr-rk` →
    "Example Family Foundation", `jnv-sc-fr-sp` → "Sample Corp Limited")
    needs an explicit `channel_links` tag, which is checked before this function.
    Attributing a shared channel's messages individually needs an explicit key
    (a channel_links tag, or a grant code), not a name."""
    if not _IS_DONOR_CHANNEL.search(channel_name or ""):
        return None
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
    ch_stem = re.sub(r"-fr-[a-z\-]+$|-[a-z]{2}$", "", channel_name)
    ch_norm = norm(ch_stem)
    ch_toks = channel_match.channel_tokens(channel_name)

    best = None
    best_score = 0
    tok_best = None
    tok_best_score = 0
    tok_tie = False
    for a in accounts.to_dict("records"):   # not iterrows: a Series per row cost ~25ms a call
        acct_toks: set[str] = set()
        for col in ("account_name", "legal_name"):
            v = a.get(col)
            if pd.isna(v) or not v:
                continue
            an = norm(str(v))
            if len(an) < 5:
                continue
            cp = len(os.path.commonprefix([an, ch_norm]))
            if cp >= 6 and cp > best_score:
                best, best_score = a["account_id"], cp
            acct_toks |= channel_match.tokens(v)
        shared = acct_toks & ch_toks
        if shared:
            sc = sum(len(t) for t in shared)
            if sc > tok_best_score:
                tok_best_score, tok_best, tok_tie = sc, a["account_id"], False
            elif sc == tok_best_score:
                tok_tie = True
    if best is not None:
        return best
    if tok_best is not None and not tok_tie:
        return tok_best
    return None


def _create_account(name: str, *, owner: str, summary: str, sender: str | None) -> str:
    """Direct create in canonical SQLite accounts table (the prospect-hybrid
    is retired — new donors flagged in the web app become regular accounts)."""
    import webdb, account_names
    name = account_names.clean(name)   # a comma would orphan the account's contacts
    base = "ACC-" + re.sub(r"[^A-Za-z0-9]", "", name)[:20].upper()
    have = {a["account_id"] for a in webdb.rows("accounts")}
    aid, suffix = base, 1
    while aid in have:
        suffix += 1
        aid = f"{base}-{suffix}"
    # type must be a valid enum (Corporate/Foundation/Individual/Other) — "Prospect"
    # is not one and left new tagging-created accounts mis-typed and hard to find.
    # Default to "Other"; the team sets the real type on the account page.
    webdb.insert("accounts", {
        "account_id": aid, "account_name": name, "type": "Other",
        "fr_poc": owner or "", "summary": summary or "",
        "created_by": owner or "discord", "created_at": webdb.now_iso(),
    })
    if sender:
        donor_links.link_email(sender, aid)
    return aid
