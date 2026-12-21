"""Tagging work on the Tasks page: which -fr Discord channels and unmatched senders still need
an account, with a suggested one for each.

Moved out of server.py (Dec 2026, rule: server.py may only shrink) unchanged, apart from reading
server._rows / server._is_fr_channel through a lazy import. getTodos adds these rows to the
global task list only; they have no account yet, which is what resolving them sets.
"""
from __future__ import annotations

import json
import re

_GENERIC_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "ymail.com",
    "outlook.com", "hotmail.com", "hotmail.co.uk", "live.com", "icloud.com", "me.com",
    "mac.com", "rediffmail.com", "protonmail.com", "proton.me", "pm.me", "aol.com", "msn.com"}
_ACCT_STOPWORDS = {"limited", "ltd", "llp", "inc", "pvt", "private", "foundation", "trust",
                   "fund", "the", "india", "company", "co", "group", "global", "capital"}
_TLD_LABELS = {"com", "org", "net", "in", "co", "io", "edu", "gov", "us", "uk", "info", "bank", "ngo"}


def _norm_acct(s):
    s = (s or "").lower()
    s = " ".join(w for w in re.split(r"[^a-z0-9]+", s) if w and w not in _ACCT_STOPWORDS)
    return re.sub(r"[^a-z0-9]", "", s)


def _email_domain(e):
    e = str(e or "").lower().strip()
    return e.split("@", 1)[1] if "@" in e else ""


def _domain_root(d):
    labels = [x for x in (d or "").split(".") if x]
    while len(labels) > 1 and labels[-1] in _TLD_LABELS:
        labels.pop()
    return _norm_acct(labels[-1]) if labels else ""


def _domain_account_index():
    """Reusable domain → account suggestion index, built fresh from canonical data:
      - `strong`: domain → account_id where it's safe to suggest — the account's own
        `domain` field, or ≥2 tagged contacts on that domain agreeing on one account.
        (A single tagged contact is excluded, so one mis-filed contact can't seed a
        wrong suggestion, e.g. a stray kotak.bank.in contact on the HDFC account.)
      - `names`: [(id, name, norm)] for domain-root ↔ account-name matching.
    Generic free-mail domains are never indexed."""
    import server
    accts = [a for a in server._rows("accounts") if not str(a.get("archived") or "").strip()]
    id2name = {a.get("account_id"): a.get("account_name", "") for a in accts}
    strong, votes = {}, {}
    for a in accts:
        d = (a.get("domain") or "").lower().strip().lstrip("@")
        if d and d not in _GENERIC_EMAIL_DOMAINS:
            strong[d] = a.get("account_id")          # the account's declared domain wins
    name2id = {a.get("account_name"): a.get("account_id") for a in accts}
    for c in server._rows("contacts"):
        d = _email_domain(c.get("primary_email"))
        if not d or d in _GENERIC_EMAIL_DOMAINS:
            continue
        for nm in server._acct_names(c):
            aid = name2id.get(nm)
            if aid:
                votes.setdefault(d, {}).setdefault(aid, 0)
                votes[d][aid] += 1
    for d, tally in votes.items():
        if d in strong:
            continue
        top = sorted(tally.items(), key=lambda kv: -kv[1])
        if top[0][1] >= 2 and (len(top) == 1 or top[0][1] > top[1][1]):
            strong[d] = top[0][0]
    names = [(a.get("account_id"), a.get("account_name", ""), _norm_acct(a.get("account_name")))
             for a in accts if len(_norm_acct(a.get("account_name"))) >= 4]
    return {"strong": strong, "names": names, "id2name": id2name}


def _suggest_account_for_email(sender, idx):
    """(account_id, account_name) suggested for an unmatched sender, or ('','')."""
    d = _email_domain(sender)
    if not d or d in _GENERIC_EMAIL_DOMAINS:
        return "", ""
    aid = idx["strong"].get(d)
    if aid:
        return aid, idx["id2name"].get(aid, "")
    r = _domain_root(d)
    if len(r) < 5:
        return "", ""
    hits = [(i, nm) for (i, nm, n) in idx["names"] if n == r or n.startswith(r) or r.startswith(n)]
    return hits[0] if len(hits) == 1 else ("", "")


def items():
    """Attribution work surfaced as web tasks: (a) -fr Discord channels not yet
    linked to a donor, (b) open unmatched-email / ambiguous-donor questions."""
    import server
    import channel_links
    import channel_match
    import open_questions
    # Account token index for fuzzy channel→donor suggestions.
    acct_toks = []
    for a in server._rows("accounts"):
        toks = channel_match.tokens(a.get("account_name", "")) | channel_match.tokens(a.get("legal_name", ""))
        if toks:
            acct_toks.append((a.get("account_id", ""), a.get("account_name", ""), toks))

    def _suggest(channel_name):
        ct = channel_match.channel_tokens(channel_name)
        if not ct:
            return ("", "")
        best, bestn = ("", ""), 0
        for aid, nm2, toks in acct_toks:
            n = len(ct & toks)
            if n > bestn:
                bestn, best = n, (aid, nm2)
        return best if bestn >= 1 else ("", "")

    items, seen = [], set()
    for r in server._rows("channel_summaries"):
        nm = r.get("channel_name") or ""
        if not server._is_fr_channel(nm) or nm in seen:
            continue
        seen.add(nm)
        if channel_links.account_for(nm) or channel_links.is_ignored(nm):
            continue
        sid, sname = _suggest(nm)
        items.append({"store": "tagging", "kind": "channel", "key": nm,
                      "text": "Link Discord #" + nm + " to an account"
                              + (f" — suggested: {sname}" if sname else ""),
                      "suggested_id": sid, "suggested_name": sname,
                      "account_id": "", "account_name": "", "owner": "",
                      "deadline": "", "evidence": "", "source": "discord-channel",
                      "status": "open"})
    try:
        dai = _domain_account_index()
        oq = open_questions.open_items()
        for _, q in oq.iterrows():
            if q.get("kind") not in ("unmatched_email", "ambiguous_donor"):
                continue
            try:
                ctx = json.loads(q["context"]) if q.get("context") else {}
            except Exception:
                ctx = {}
            sender = ctx.get("sender") or ctx.get("query") or q.get("question_id")
            text = q.get("question_text", "")
            # Suggest a donor by the sender's email domain (account domain / name /
            # ≥2 agreeing contacts). The resolver pre-selects suggested_id, so an
            # obvious one is a single click; bulk "Link to suggested" uses it too.
            sug_id, sug_name = ("", "")
            if q.get("kind") == "unmatched_email":
                sug_id, sug_name = _suggest_account_for_email(sender, dai)
            items.append({"store": "tagging", "kind": q.get("kind"),
                          "key": sender,
                          "question_id": q.get("question_id"),
                          "text": text,
                          "candidates": q.get("candidates", ""),
                          "suggested_id": sug_id, "suggested_name": sug_name,
                          "account_id": "", "account_name": "",
                          "owner": q.get("suggested_owner", ""),
                          "deadline": "", "evidence": "", "source": "tagging",
                          "status": "open"})
    except Exception as e:  # noqa: BLE001
        print(f"[tagging] open_questions read failed: {e}")
    return items
