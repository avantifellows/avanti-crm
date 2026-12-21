#!/usr/bin/env python3
"""One-time backfill: fill `grants.mou_link` from the MoU already sitting in Donor Files.

Nine active (Approved/Signed, unarchived) grants had an MoU or grant agreement filed
and classified in Donor Files, but a blank `mou_link` on the grant record — so the
grant page, the KB gate and the assistant all read as "no MoU". Nothing was missing
from Drive; only the pointer was.

Selection is deliberately conservative — a wrong link is worse than a blank field:
  * only files the classifier typed MoU / Agreement-Grant-Letter / Govt-MoU / Service-Agreement
  * drafts, templates, unsigned copies, addenda, annexures and comparison docs are excluded
    outright — never "best of a bad set"
  * vendor and evaluation contracts that live in the same folder (CSRBOX, POs, study
    agreements, permission letters) are excluded — they are not the donor's MoU
  * a .docx is treated as a working copy unless its own name says signed; the executed
    document is the PDF (or a Drive-native doc)
  * among what survives: latest FY first, then signed > MoU-named > PDF

Grants left blank are reported, not guessed at.

Writes through the `writeGrantFields` RPC — the same allow-listed partial write the
doc-dig proposer commits with. (`saveRecord` is the wrong path here: SCHEMA["Grants"]
is the add/edit *form*, 14 fields, and `mou_link` isn't one of them — a full-record
saveRecord silently drops it.) writeGrantFields also re-runs the KB completeness check,
so a grant whose last missing piece was the MoU flips to review_status='ready'.

  ./venv/bin/python mou_link_backfill.py             # dry run — prints the plan
  ./venv/bin/python mou_link_backfill.py --apply
"""
from __future__ import annotations

import argparse
import re
import sys

import server
import webdb

MOU_TYPES = ("mou", "agreement / grant letter", "govt mou / permission",
             "service agreement / contract")

# A draft is not the MoU. Linking one is worse than leaving the field blank.
EXCLUDE = re.compile(r"draft|template|unsigned|with ?comments|_rev_|comparison|"
                     r"addendum|annexure|amendment|proposal|_page-\d|"
                     r"\.jpg$|\.png$|\.pptx$|\.zip$", re.I)
# Contracts that ride along in the donor's folder but aren't the donor's agreement. Phrases that
# name a specific partner (a partner's own MoU filed beside a donor's) are org config
# `mou_not_ours_phrases`, matched as plain case-insensitive substrings.
NOT_OURS = re.compile(r"csrbox|evaluation agreement|\bPO\b|instalment|permission letter|"
                      r"governance structure|\bstudy for\b", re.I)


def _not_ours(name: str) -> bool:
    import org_config
    low = name.lower()
    return bool(NOT_OURS.search(name)) or any(
        p.lower() in low for p in org_config.get("mou_not_ours_phrases", []) or [] if p)
SIGNED = re.compile(r"(?<!un)signed|executed|stamp ?paper|\bfinal\b", re.I)
IS_MOU = re.compile(r"mou|memorandum|agreement|grant letter", re.I)
WORKING_COPY = re.compile(r"\.(docx?|xlsx?|pptx?)$", re.I)


def _fy_start(f: dict) -> int:
    """'FY 2025-26' -> 2025. Falls back to the newest year in the filename."""
    m = re.search(r"(20\d{2})", str(f.get("fy") or ""))
    if m:
        return int(m.group(1))
    yrs = [int(y) for y in re.findall(r"(20\d{2})", f.get("name") or "")]
    return max(yrs) if yrs else 0


def _rank(f: dict) -> int:
    n = f.get("name") or ""
    s = 0
    if SIGNED.search(n):
        s += 40
    if IS_MOU.search(n):
        s += 25
    if (f.get("llm_type") or "") == "MoU":
        s += 15
    if (f.get("llm_type") or "") == "Agreement / Grant Letter":
        s += 12
    if n.lower().endswith(".pdf"):
        s += 10
    if (f.get("confidence") or "") == "high":
        s += 5
    return s


def _eligible(f: dict) -> bool:
    n = f.get("name") or ""
    if (f.get("llm_type") or "").lower() not in MOU_TYPES:
        return False
    if not (f.get("drive_url") or "").strip():
        return False
    if EXCLUDE.search(n) or _not_ours(n):
        return False
    if not (IS_MOU.search(n) or SIGNED.search(n)):
        return False
    if WORKING_COPY.search(n) and not SIGNED.search(n):
        return False
    return True


def build_plan() -> tuple[list[dict], list[dict]]:
    import grant_funnel
    fz = grant_funnel.funnel()
    grants = [g for g in webdb.rows("grants")
              if not str(g.get("archived") or "").strip()
              and grant_funnel.is_committed(g.get("status"), fz)
              and not (g.get("mou_link") or "").strip()]
    files_by_grant: dict[str, list[dict]] = {}
    for f in webdb.rows("donor_files"):
        gid = (f.get("grant_id") or "").strip()
        if gid:
            files_by_grant.setdefault(gid, []).append(f)

    plan, skipped = [], []
    for g in grants:
        cands = files_by_grant.get(g["grant_id"], [])
        mou_ish = [f for f in cands if (f.get("llm_type") or "").lower() in MOU_TYPES]
        if not mou_ish:
            continue                      # no MoU on file at all — not this script's problem
        keep = [f for f in mou_ish if _eligible(f)]
        if not keep:
            skipped.append({"grant": g, "n": len(mou_ish),
                            "sample": [f.get("name") for f in mou_ish[:3]]})
            continue
        keep.sort(key=lambda f: (_fy_start(f), _rank(f)), reverse=True)
        plan.append({"grant": g, "file": keep[0], "n_considered": len(mou_ish)})
    return plan, skipped


def apply_one(user: str, g: dict, url: str) -> dict:
    """Allow-listed partial write — no full-record blanking of the other columns."""
    return server.writeGrantFields(user, g["grant_id"], {"mou_link": url})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the links (default: dry run)")
    import org_config   # acting user for the changelog: org config `cli_user`
    ap.add_argument("--user", default=org_config.get("cli_user", "cli") or "cli", help="acting user for the changelog")
    args = ap.parse_args()

    plan, skipped = build_plan()

    print(f"{len(plan)} grant(s) to link, {len(skipped)} left blank\n")
    for p in plan:
        g, f = p["grant"], p["file"]
        print(f"  {g['grant_id']:<10} {g['account'][:34]:<34} {g['grant_name'][:38]}")
        print(f"     {f.get('fy') or '?':<11} {f.get('name')}")
        print(f"     -> {f.get('drive_url')}   (of {p['n_considered']} MoU-type file(s))")
    if skipped:
        print("\n  left blank — only drafts/templates/addenda on file:")
        for s in skipped:
            print(f"    {s['grant']['grant_id']:<10} {s['grant']['account'][:32]:<32} ({s['n']} file(s))")
            for n in s["sample"]:
                print(f"        - {n}")

    if not args.apply:
        print("\ndry run — re-run with --apply to write")
        return 0

    ok = 0
    for p in plan:
        g, f = p["grant"], p["file"]
        res = apply_one(args.user, g, f["drive_url"]) or {}
        if res.get("error"):
            print(f"  !! {g['grant_id']}: {res['error']}")
        else:
            ok += 1
    print(f"\nwrote mou_link on {ok}/{len(plan)} grant(s)")
    return 0 if ok == len(plan) else 1


if __name__ == "__main__":
    sys.exit(main())
