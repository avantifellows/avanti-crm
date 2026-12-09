#!/usr/bin/env python3
"""Promote a model verdict into `type_section` — only where two independent reads agree.

The gate exists because the accuracy was measured, not assumed. Adjudicating 100 real
disagreements (a judge forming its own view from the description, then recording which side it
matched) gave:

    model right  76/100      stored right 16/100      neither 8/100

and the model's own confidence proved calibrated:

    it said high    n=75   right 84%
    it said medium  n=9    right 56%
    it said low     n=16   right 50%

So high confidence is worth promoting and medium/low is a coin flip that belongs in the review
queue. But 84% still means about one in six would be wrong, and this classification has already
been wrong at scale twice, so promotion additionally requires a SECOND independent read
(`--pass2`) to reach the same answer. A second pass costs a fraction of a cent per row.

Writes `type_section` under the changelog action **llm-promote**, which
`donor_file_classify._human_edited_ids` treats as settled — otherwise the next rule-based pass
would revert it, exactly as happened to an earlier backfill.

  ./venv/bin/python donor_file_promote.py                    # dry run
  ./venv/bin/python donor_file_promote.py --apply
  ./venv/bin/python donor_file_promote.py --report           # what is eligible, and why not
"""
from __future__ import annotations

import argparse
import collections
import sys

import webdb

ACTION = "llm-promote"


FLAG_TAG = "model-disagreement"
SOFT_TAG = "low-confidence-promote"


def add_tag(row: dict, tag: str) -> dict | None:
    """`tag` is shared — it carries `dup-of:<keeper>` from the duplicate pass, `pii-delete-from-drive`,
    and hand-written notes like `wrong-donor-folder`. Writing it flat destroys whatever was there:
    flagging a disagreement would have silently cut a duplicate's link to its keeper, and the only
    reason it never did is that `disagreements()` skips rows with a review status and every
    duplicate has one. Append instead of depending on that."""
    cur = (row.get("tag") or "").strip()
    if tag in cur:
        return None
    return {"tag": f"{cur}; {tag}" if cur else tag}


def disagreements(donor: str | None = None) -> list[dict]:
    """Rows where the two independent reads gave DIFFERENT answers — 6.3% of the corpus, which is
    the model's own instability floor: same prompt, same file, different verdict. These are the
    rows worth a human's attention, so they get tagged rather than written.

    Tagged, not marked with a review status: a review status FREEZES a row against every future
    pass, and a disagreement is a request to look, not a decision. The tag is filterable in the
    Donor Files view and leaves the row eligible to settle on a later read."""
    out = []
    for r in webdb.rows("donor_files"):
        if donor and (r.get("donor") or "") != donor:
            continue
        t1, t2 = (r.get("llm_type") or "").strip(), (r.get("llm2_type") or "").strip()
        if not t1 or not t2 or t1 == t2:
            continue
        if (r.get("review_status") or "").strip() not in ("", "Unreviewed"):
            continue                                   # a human already owns this row
        if FLAG_TAG in (r.get("tag") or ""):
            continue                                   # already flagged
        out.append({"file_id": r["file_id"], "name": r.get("name") or "",
                    "donor": r.get("donor") or "", "stored": (r.get("type_section") or "").strip(),
                    "read1": t1, "read2": t2,
                    "conf": f"{r.get('llm_confidence') or '?'}/{r.get('llm2_confidence') or '?'}"})
    return out


def stale_flags(donor: str | None = None) -> list[str]:
    """Rows still tagged `model-disagreement` whose two reads have since AGREED.

    A disagreement is a question, and a later read can answer it. Nothing removed the tag when that
    happened, so the queue only ever grew: 775 rows carried the flag while just 482 still disagreed,
    so 38% of what it asked a human to look at was already settled. A review queue that accumulates
    stale entries stops being read at all."""
    out = []
    for r in webdb.rows("donor_files"):
        if donor and (r.get("donor") or "") != donor:
            continue
        if FLAG_TAG not in [t.strip() for t in (r.get("tag") or "").split(";")]:
            continue
        t1, t2 = (r.get("llm_type") or "").strip(), (r.get("llm2_type") or "").strip()
        if t1 and t2 and t1 == t2:
            out.append(r["file_id"])
    return out


def drop_tag(row: dict, tag: str) -> dict:
    """Remove one tag, preserving the rest — `tag` also carries dup-of:<keeper> and PII marks."""
    rest = [t.strip() for t in (row.get("tag") or "").split(";") if t.strip() and t.strip() != tag]
    return {"tag": "; ".join(rest)}


def eligible(donor: str | None = None, require_high: bool = True) -> tuple[list[dict], dict]:
    """(promotable rows, why the rest were not). Promotable = the two reads AGREE and differ from
    what is stored. With require_high (the default) both reads must also be high-confidence.

    Dropping require_high commits on agreement alone. Two independent reads landing on the same
    answer is real evidence even at medium confidence — but adjudication measured a single medium
    read at 56% and a low read at 50%, so the exposure is genuinely higher and the count of
    non-high promotions is reported so it is never invisible."""
    rows = [r for r in webdb.rows("donor_files")
            if not donor or (r.get("donor") or "") == donor]
    out, why = [], collections.Counter()
    for r in rows:
        t1, t2 = (r.get("llm_type") or "").strip(), (r.get("llm2_type") or "").strip()
        c1, c2 = (r.get("llm_confidence") or "").strip(), (r.get("llm2_confidence") or "").strip()
        stored = (r.get("type_section") or "").strip()
        if not t1:
            why["no verdict yet"] += 1
            continue
        if not t2:
            why["second read not done"] += 1
            continue
        if t1 != t2:
            why["the two reads disagree"] += 1
            continue
        if require_high and (c1 != "high" or c2 != "high"):
            why["not high confidence in both"] += 1
            continue
        if t1 == stored:
            why["already correct"] += 1
            continue
        out.append({"file_id": r["file_id"], "name": r.get("name") or "",
                    "donor": r.get("donor") or "", "old": stored, "new": t1,
                    "conf": f"{c1}/{c2}",
                    "reason": (r.get("llm_reason") or "")[:120]})
    return out, dict(why)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--donor")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--on-agreement", action="store_true",
                    help="commit wherever the two reads AGREE, not only when both are high")
    ap.add_argument("--flag-disagreements", action="store_true",
                    help="tag rows where the two reads differ, for a human to settle")
    import org_config   # acting user for the changelog: org config `cli_user`
    ap.add_argument("--user", default=org_config.get("cli_user", "cli") or "cli")
    a = ap.parse_args()

    webdb.ensure_schema()
    rows, why = eligible(a.donor, require_high=not a.on_agreement)
    if a.limit:
        rows = rows[:a.limit]

    # Name the gate that actually ran. The header used to claim "both reads high" whatever the
    # flags said, so a dry run without --on-agreement (475 rows) and an apply with it (682) looked
    # like the same operation reported twice.
    gate = "the two reads AGREE (any confidence)" if a.on_agreement else "both reads high + agreeing"
    soft = [r for r in rows if r.get("conf") != "high/high"]
    print(f"promotable ({gate} + differs from stored): {len(rows)}")
    if a.on_agreement:
        # Adjudication put a medium read at 56% and a low read at 50%. Printed BEFORE the write, so
        # the exposure is visible in the dry run rather than announced once it is already committed.
        print(f"   of which NOT high-confidence in both reads: {len(soft)}"
              f"  (tagged '{SOFT_TAG}')")
    print("held back:")
    for k, v in sorted(why.items(), key=lambda kv: -kv[1]):
        print(f"   {v:>6}  {k}")
    if a.report:
        return 0

    moves = collections.Counter((r["old"] or "(blank)", r["new"]) for r in rows)
    print("\nmoves:")
    for (o, n), c in moves.most_common(20):
        print(f"   {c:>5}  {o} -> {n}")

    if not a.apply:
        print("\nDRY RUN — nothing written. Re-run with --apply.")
        return 0

    by_id = {r["file_id"]: r for r in webdb.rows("donor_files")}
    for r in rows:
        fields = {"type_section": r["new"]}
        # A promotion is protected as a human decision, so a sub-high one would freeze a near
        # coin-flip against every future pass. Tag it in the same write, or it only surfaces if
        # someone remembers to look — 207 rows needed tagging by hand after the run of 2026-08-05.
        if r.get("conf") != "high/high":
            fields.update(add_tag(by_id.get(r["file_id"], {}), SOFT_TAG) or {})
        webdb.update_fields("donor_files", "file_id", r["file_id"], fields)
        webdb.log("donor_files", r["file_id"], ACTION,
                  f"type_section: {r['old'] or '(blank)'} -> {r['new']} [2 reads agreed] {r['reason']}",
                  a.user)
    print(f"\npromoted {len(rows)} rows (protected as {ACTION}), "
          f"{len(soft)} of them tagged '{SOFT_TAG}'")
    if a.flag_disagreements:
        # Clear first, then flag: a later read can answer the question an earlier one raised, and
        # nothing used to remove the tag when it did, so the queue only grew.
        stale = stale_flags(a.donor)
        for fid in stale:
            webdb.update_fields("donor_files", "file_id", fid,
                                drop_tag(by_id.get(fid, {}), FLAG_TAG))
            webdb.log("donor_files", fid, "llm-disagree-cleared",
                      "the two reads now agree; stale disagreement flag removed", a.user)
        if stale:
            print(f"cleared {len(stale)} stale '{FLAG_TAG}' flags (the reads have since agreed)")
        flags = disagreements(a.donor)
        for f in flags:
            fields = add_tag(by_id.get(f["file_id"], {}), FLAG_TAG)
            if fields:
                webdb.update_fields("donor_files", "file_id", f["file_id"], fields)
            webdb.log("donor_files", f["file_id"], "llm-disagree",
                      f"two reads differ: {f['read1']} vs {f['read2']} [{f['conf']}]", a.user)
        print(f"flagged {len(flags)} rows as '{FLAG_TAG}' for a human to settle")
    print(f"parquet snapshot refreshed ({webdb.export_donor_files_to_parquet(push=True)} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
