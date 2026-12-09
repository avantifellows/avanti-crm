"""Lightweight fuzzy search over accounts + contacts.

Used by the Discord slash-command bot for autocomplete and resolution.
Pure pandas/string matching — no LLM. Salvaged from the old chat_tools
find_donor / find_contact (which were the only worthwhile parts of the
chatbot).
"""

from __future__ import annotations

import re

import pandas as pd


def _norm(s) -> str:
    if pd.isna(s) or not s:
        return ""
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _common_prefix_len(a: str, b: str) -> int:
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i
    return n


def search_accounts(query: str, accounts: pd.DataFrame, limit: int = 25) -> list[dict]:
    """Rank donor accounts by name/legal_name match. Returns up to `limit`
    dicts with account_id + account_name + a few display fields."""
    if accounts.empty:
        return []
    q = _norm(query)
    if not q:
        # Empty query → return alphabetical head (useful for autocomplete on focus)
        head = accounts.sort_values("account_name").head(limit)
        return [_account_row(a) for _, a in head.iterrows()]

    scored = []
    for _, a in accounts.iterrows():
        best = 0
        for col in ("account_name", "legal_name"):
            v = a.get(col)
            if pd.isna(v) or not v:
                continue
            an = _norm(str(v))
            if not an:
                continue
            if an == q:
                score = 100
            elif q in an or an.startswith(q):
                score = 80 - abs(len(an) - len(q))
            elif an in q:
                score = 60
            else:
                cp = _common_prefix_len(an, q)
                score = cp * 5 if cp >= 3 else 0
            best = max(best, score)
        if best > 0:
            scored.append((best, a))

    scored.sort(key=lambda x: -x[0])
    out, seen = [], set()
    for _, a in scored:
        if a["account_id"] in seen:
            continue
        seen.add(a["account_id"])
        out.append(_account_row(a))
        if len(out) >= limit:
            break
    return out


def _account_row(a: pd.Series) -> dict:
    return {
        "account_id": a["account_id"],
        "account_name": a.get("account_name"),
        "type": a.get("account_type") if pd.notna(a.get("account_type")) else None,
        "fr_poc": a.get("fr_poc_initials") if pd.notna(a.get("fr_poc_initials")) else None,
    }


def search_contacts(query: str, contacts: pd.DataFrame, limit: int = 25) -> list[dict]:
    """Vectorized word-level search across full_name + primary_email.
    Contacts linked to a donor account rank higher."""
    if contacts.empty:
        return []
    q = (query or "").lower().strip()
    if not q:
        head = contacts.sort_values("full_name").head(limit)
        return [_contact_row(c) for _, c in head.iterrows()]

    is_email = "@" in q
    q_words = [w for w in re.split(r"[^a-z0-9]+", q) if len(w) >= 2]
    if not q_words:
        return []

    name_l = contacts["full_name"].fillna("").astype(str).str.lower()
    email_l = contacts["primary_email"].fillna("").astype(str).str.lower()
    email_local = email_l.str.split("@", n=1).str[0].fillna("")

    scores = pd.Series(0, index=contacts.index, dtype="int64")

    if is_email:
        exact = email_l == q
        scores = scores.mask(exact, 100)
        partial = email_l.str.contains(re.escape(q), regex=True, na=False) & ~exact
        scores = scores.mask(partial & (scores == 0), 90)

    words_in_name = pd.Series(0, index=contacts.index, dtype="int64")
    words_in_email = pd.Series(0, index=contacts.index, dtype="int64")
    for w in q_words:
        wre = re.escape(w)
        words_in_name += name_l.str.contains(wre, regex=True, na=False).astype("int64")
        words_in_email += email_local.str.contains(wre, regex=True, na=False).astype("int64")
    covered = pd.concat([words_in_name, words_in_email], axis=1).max(axis=1)

    no_score = scores == 0
    all_words = covered == len(q_words)
    some_words = (covered > 0) & ~all_words
    name_len_delta = (name_l.str.len().fillna(0) - len(q)).abs()
    full_score = (90 + words_in_name - name_len_delta).clip(lower=50)
    scores = scores.mask(no_score & all_words, full_score)
    scores = scores.mask(no_score & some_words, 30 + covered * 15)

    # Linked-to-account bonus
    has_account = contacts["account_id"].notna() & (contacts["account_id"].astype(str) != "")
    scores = scores + (has_account.astype("int64") * 20)

    hit_mask = scores > 0
    if not hit_mask.any():
        return []
    top = contacts[hit_mask].copy()
    top["_score"] = scores[hit_mask]
    top = top.sort_values("_score", ascending=False).head(limit)
    return [_contact_row(c) for _, c in top.iterrows()]


def _clean(v):
    return v if pd.notna(v) and v != "" else None


def _contact_row(c: pd.Series) -> dict:
    return {
        "contact_id": c["contact_id"],
        "full_name": _clean(c.get("full_name")),
        "primary_email": _clean(c.get("primary_email")),
        "account_id": _clean(c.get("account_id")),
        "organisation": _clean(c.get("organisation")),
        "job_title": _clean(c.get("job_title")),
    }


def get_account(account_id: str, accounts: pd.DataFrame) -> dict | None:
    if accounts.empty:
        return None
    hit = accounts[accounts["account_id"] == account_id]
    if hit.empty:
        return None
    return hit.iloc[0].to_dict()


def get_contact(contact_id: str, contacts: pd.DataFrame) -> dict | None:
    if contacts.empty:
        return None
    hit = contacts[contacts["contact_id"] == contact_id]
    if hit.empty:
        return None
    return hit.iloc[0].to_dict()
