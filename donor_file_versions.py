#!/usr/bin/env python3
"""Find files that are REVISIONS of one document, and mark the superseded ones.

Different from `donor_file_dupes`, which finds the same bytes filed twice (same name, "Copy of",
" (2)", a .docx beside its .pdf). This finds a document that was revised: one donor's
"MoU - Avanti Fellows V.050521 / V.070521 / V.120521", another's "V1./V2./V3. Free Engineering",
"[V3] / [Final] Concept note", "TEMPLATE / Final draft / Draft with comments".
The final one belongs in the folder; the rest belong in an archive.

WHY THE MODEL DECIDES, AND WHAT IT IS NOT ALLOWED TO DECIDE

Picking the final revision needs judgement a rule cannot fake: "[Final]" beats "[V3]", "with accepted
changes" beats the plain name, and a bare date in an MoU name is a version while the same date in an
audit filename is the period it covers. So each candidate cluster is read.

But the expensive mistake is not picking the wrong final — it is calling two DIFFERENT documents
versions of each other. On prod, 411 of 534 loose clusters carry no version word at all, and they are
mostly annual filings: "Avanthi 2021 Financials / 2022 / 2023", "Audited Financials FY 2020-21 /
2021-22 / 2022-23", "AF 80G Approval 2021". Marking last year's audited financials as a superseded
version — and then moving it to an archive — would bury a document the org is required to hold.

So a structural guard runs BEFORE the model and cannot be overridden by it: files whose `fy` differs
are never in the same cluster. A different financial year is a different document, full stop. The
model only ever sees files that already agree on the period.

The gate is the one that was measured on classification: TWO independent reads must agree, at high
confidence, before anything is written. Everything else lands in the review queue.

Marking is CRM-only and reversible — `review_status` + a `superseded-by:<file_id>` tag + a changelog
entry. Nothing in Drive is touched here; moving the superseded files into an archive folder is a
separate, reviewed step (see the internal DONOR-FOLDER-STANDARD doc and reorg/mapgen.py, archived to
gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/reorg/).

  ./venv/bin/python donor_file_versions.py                      # what clusters exist, no model calls
  ./venv/bin/python donor_file_versions.py --read               # pass 1: read the clusters
  ./venv/bin/python donor_file_versions.py --read --pass2       # pass 2: independent second read
  ./venv/bin/python donor_file_versions.py --report             # what would be marked, and why not
  ./venv/bin/python donor_file_versions.py --apply              # mark where both reads agree (high)
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys

import webdb
import llm_utils
import donor_file_dupes as DD
import donor_file_classify as DFC

ACTION = "version-mark"
DEPRECATED = "Deprecated version"
FINAL = "Keep (canonical)"          # same value donor_file_dupes uses for a survivor
SUPERSEDED_TAG = "superseded-by:"
FLAG_TAG = "version-disagreement"

# Bumped when the prompt changes meaning, so stored verdicts are re-formed rather than trusted.
PROMPT_VERSION = "1"
BATCH = 6                            # clusters per call; each carries several filenames

# Words and numbers that mark WHICH revision a file is, rather than what document it is.
# Dates are included, which is only safe because the cluster key also pins the financial year: within
# one period a date in a filename is a revision date ("MoU - AF V.120521"), not the period covered.
_MARKER = re.compile(r"""(?ix)
    \b(v|ver|version)\s?\.?\s?\d+(\.\d+)?\b
  | \bfinal\b | \bfnl\b | \bdraft\b | \bwip\b | \btemplate\b
  | \brev(ised|ision)?\b | \bupdated?\b | \blatest\b | \bnew\b | \bold\b
  | \bclean\b | \bmarked[-\s]?up\b | \bredline[d]?\b | \bsigned\b | \bexecuted\b
  | \bwith\s+(accepted\s+)?(changes|comments?)\b | \btrack(ed)?[-\s]?changes\b
  | \b\d{1,2}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{2,4}\b        # 12-05-2021
  | \b\d{6,8}\b                                             # 120521 / 09082024
  | \bcopy\b
""")
_NOISE = re.compile(r"[^a-z0-9]+")


def family_name(name: str) -> str:
    """The document a filename refers to, with the revision markers taken out.

    "MoU - Avanti Fellows V.120521 - From AF.docx" and "MoU - Avanti Fellows V.050521 - From AF.docx"
    both reduce to "mou avanti fellows from af", so they cluster. An earlier version keyed on the
    longest name tokens instead and missed this entirely: after stopwords, "MoU - Avanti Fellows
    V.120521" has one usable token left.
    """
    s = _MARKER.sub(" ", re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name or "").lower())
    return re.sub(r"\s+", " ", _NOISE.sub(" ", s)).strip()


def bare_name(name: str) -> str:
    """The filename with punctuation and ANY extension flattened, but revision markers KEPT.

    Two files with the same bare name are the same document filed twice — a copy, or one format
    beside another — and belong to donor_file_dupes, not here. Its own `group_key` is not enough for
    this: it deliberately leaves punctuation alone, so "UBSOF Application Form-Avanti Fellows 2023"
    and "UBSOF_Application_Form-Avanti_Fellows_2023" read as different documents, and its extension
    list does not know `.ai`/`.eps`, so a logo exported three ways looked like three revisions.
    """
    s = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name or "").lower()
    return re.sub(r"\s+", " ", _NOISE.sub(" ", s)).strip()


def cluster_key(row: dict) -> tuple | None:
    """Donor + grant + period + the document name with revision markers removed."""
    fam = family_name(row.get("name") or "")
    if len(fam) < 6:
        return None                                   # too generic to trust
    return ((row.get("donor") or ""), (row.get("grant_id") or "").strip(), fam)


def clusters(donor: str | None = None, rows: list[dict] | None = None) -> list[list[dict]]:
    """Candidate revision families. Images, junk and already-marked duplicates are excluded, and a
    cluster is split by `fy` so two financial years never compare."""
    rows = rows if rows is not None else list(webdb.rows("donor_files"))
    live = []
    for r in rows:
        if donor and (r.get("donor") or "") != donor:
            continue
        if "Duplicate" in (r.get("review_status") or ""):
            continue                                  # donor_file_dupes owns these
        if DD.is_image(r) or DD.is_junk(r):
            continue                                  # a photo burst is not a revision history
        live.append(r)

    grouped: dict = collections.defaultdict(list)
    for r in live:
        key = cluster_key(r)
        if key is None:
            continue
        # THE GUARD: period is part of the key, so "Audited Financials FY 2020-21" and "FY 2021-22"
        # can never be offered to the model as revisions of each other.
        grouped[key + ((r.get("fy") or "").strip(),)].append(r)

    out = []
    for members in grouped.values():
        if len(members) < 2:
            continue
        # At least two members must be DIFFERENT documents-with-markers. If every bare name is the
        # same, this is one document filed repeatedly (copies, or several export formats) and the
        # duplicates pass owns it — six identical UBS application forms and a logo exported as
        # .ai/.eps/.pdf both got this far before the check was tightened.
        if len({bare_name(m.get("name") or "") for m in members}) < 2:
            continue
        out.append(sorted(members, key=lambda m: (m.get("name") or "")))
    return out


SYSTEM = """You are told about a CLUSTER of files from ONE donor folder in a nonprofit's CRM. They
share a similar filename. Decide whether they are REVISIONS OF A SINGLE DOCUMENT, and if so which one
is the FINAL revision.

Return ONLY a JSON array, one object per cluster:
[{"cluster": "<the id given>", "family": true|false, "final": "<file id>",
  "superseded": ["<file id>", ...], "confidence": "high"|"medium"|"low", "reason": "<12 words>"}]

"family": true ONLY when every file is a draft/revision of the SAME document. Set it false when the
files are DIFFERENT documents that merely have similar names. This is the mistake that matters, so
prefer false when unsure:
  - different reporting PERIODS are different documents ("2021 Financials" vs "2022 Financials",
    "Q1 report" vs "Q2 report", "80G Approval 2021" vs "80G Approval 2023") -> family: false
  - different SUBJECTS are different documents ("Concept note - Maharashtra" vs "- J&K",
    "Budget - Mumbai" vs "- Pune") -> family: false
  - a form and its filled-in response, or a proposal and the budget for it -> family: false

When "family" is true, "final" is the revision that supersedes the others. Signals, strongest first:
  - an explicit final marker: "[Final]", "Final", "signed", "executed", "approved",
    "with accepted changes", "clean" -> that one is final
  - the highest version number: V3 beats V2 beats V1
  - the LATEST date embedded in the name (V.120521 is 12 May 2021 -> later than V.070521)
  - "revised"/"updated" beats the plain name; "draft"/"WIP"/"TEMPLATE"/"with comments"/"marked up"
    is NEVER the final one if any alternative exists
A signed or executed agreement always beats an unsigned draft, whatever the version numbers say.

"superseded" lists every OTHER file id in the cluster. Every id must appear exactly once across
"final" and "superseded". If "family" is false, set "final" to "" and "superseded" to [].

Use "high" only when the reading is obvious from the names. Say "low" when the cluster might be
distinct documents — a wrong "family": true gets a real document filed away as obsolete.
"""


def _fingerprint(cluster: list[dict]) -> str:
    seed = "|".join(sorted((m.get("file_id") or "") + ":" + (m.get("name") or "") for m in cluster))
    return hashlib.sha1((seed + "|v" + PROMPT_VERSION).encode("utf-8")).hexdigest()[:16]


def cluster_id(cluster: list[dict]) -> str:
    """Stable id for a cluster, so a verdict can be stored against its members."""
    return hashlib.sha1("|".join(sorted(m["file_id"] for m in cluster)).encode()).hexdigest()[:12]


def _payload(cluster: list[dict]) -> dict:
    return {
        "cluster": cluster_id(cluster),
        "donor": (cluster[0].get("donor") or "")[:60],
        "type": (cluster[0].get("type_section") or "")[:40],
        "fy": (cluster[0].get("fy") or "")[:12],
        "files": [{"id": m["file_id"][:12], "name": (m.get("name") or "")[:110],
                   "path": (m.get("orig_path") or "")[-120:],
                   "description": (m.get("description") or "")[:180]}
                  for m in cluster],
    }


def _read_batch(batch: list[list[dict]]) -> list[dict]:
    raw = llm_utils.llm_complete(SYSTEM, json.dumps([_payload(c) for c in batch], ensure_ascii=False),
                                 max_tokens=200 * len(batch) + 200)
    txt = llm_utils.strip_fences(raw).strip()
    start, end = txt.find("["), txt.rfind("]")
    if start < 0 or end < 0:
        raise ValueError(f"no JSON array in model reply: {raw[:160]!r}")
    # Same salvage rule as the classifier: one malformed record must not cost the whole batch.
    try:
        return json.loads(txt[start:end + 1])
    except json.JSONDecodeError:
        out = []
        for m in re.finditer(r"\{(?:[^{}]|\{[^{}]*\})*\}", txt):
            try:
                rec = json.loads(m.group(0))
            except json.JSONDecodeError:
                continue
            if "cluster" in rec:
                out.append(rec)
        if not out:
            raise
        print(f"[versions] salvaged {len(out)} records from a malformed reply")
        return out


def _cols(pass2: bool) -> dict:
    """The verdict columns for a pass. Stored PER FILE rather than per cluster: donor_files already
    carries the classifier's verdicts this way, so there is no new table to seed, snapshot or
    migrate — and the parquet durability snapshot picks them up for free."""
    p = "ver2_" if pass2 else "ver_"
    return {"family": p + "family", "final": p + "final", "conf": p + "confidence",
            "seen": p + "seen", "reason": ("ver_reason" if not pass2 else None)}


def _stored(row: dict, pass2: bool) -> dict:
    c = _cols(pass2)
    return {"family": (row.get(c["family"]) or "") == "1",
            "final": (row.get(c["final"]) or "").strip(),
            "confidence": (row.get(c["conf"]) or "").strip().lower(),
            "seen": (row.get(c["seen"]) or "").strip(),
            "reason": (row.get("ver_reason") or "").strip()}


def read(user: str, donor: str | None = None, pass2: bool = False, limit: int = 0,
         shard: int = 0, shards: int = 1, redo: bool = False) -> dict:
    """Read the clusters and store a verdict on every member. Sharded so N run in parallel."""
    webdb.ensure_schema()
    cl = clusters(donor)
    if shards > 1:
        # Hash of the cluster id, not position: the candidate list is recomputed per shard, so a
        # position-based split drops clusters between the cracks.
        cl = [c for c in cl
              if int(hashlib.sha1(cluster_id(c).encode()).hexdigest(), 16) % shards == shard]
    c = _cols(pass2)
    todo = [x for x in cl
            if redo or any((m.get(c["seen"]) or "") != _fingerprint(x) for m in x)]
    if limit:
        todo = todo[:limit]

    done = failed = 0
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        by_id = {cluster_id(x): x for x in batch}
        try:
            got = _read_batch(batch)
        except Exception as e:  # noqa: BLE001
            print(f"[versions] batch {i // BATCH} failed: {type(e).__name__}: {e}")
            failed += len(batch)
            continue
        for rec in got:
            cluster = by_id.get(str(rec.get("cluster") or ""))
            if not cluster:
                continue
            short = {m["file_id"][:12]: m["file_id"] for m in cluster}
            final = short.get(str(rec.get("final") or ""), "")
            family = bool(rec.get("family")) and bool(final)
            fp = _fingerprint(cluster)
            for m in cluster:
                fields = {c["family"]: "1" if family else "",
                          c["final"]: final, c["conf"]: str(rec.get("confidence") or "").lower(),
                          c["seen"]: fp}
                if not pass2:
                    fields["ver_reason"] = str(rec.get("reason") or "")[:120]
                webdb.update_fields("donor_files", "file_id", m["file_id"], fields)
            done += 1
    return {"clusters": len(cl), "read": done, "failed": failed, "pass": 2 if pass2 else 1}


def eligible(donor: str | None = None) -> tuple[list[dict], dict]:
    """Clusters both reads agree on, at high confidence, that are real revision families.

    Agreement means: both say family, both name the SAME final file. A different final is a
    disagreement, not a detail — it decides which file stays in the folder.
    """
    protected = DFC._decided_ids("review_status")
    out, why = [], collections.Counter()
    for cluster in clusters(donor):
        fp = _fingerprint(cluster)
        a = _stored(cluster[0], False)
        b = _stored(cluster[0], True)
        if a["seen"] != fp:
            why["not read yet"] += 1
            continue
        if b["seen"] != fp:
            why["second read not done"] += 1
            continue
        if not a["family"] or not b["family"]:
            why["not a revision family (or the reads differ on that)"] += 1
            continue
        if a["final"] != b["final"]:
            # Not a detail: the final is the file that stays in the folder.
            why["the two reads pick a different final version"] += 1
            continue
        if a["confidence"] != "high" or b["confidence"] != "high":
            why["not high confidence in both reads"] += 1
            continue
        members = {m["file_id"]: m for m in cluster}
        if a["final"] not in members:
            why["the named final is not in the cluster"] += 1
            continue
        # A file with the SAME bare name as the final is the same revision in another format, not an
        # earlier one. On one donor's MoU family the model kept "V.190521 - From AF.pdf" and asked to
        # deprecate "V.190521 - From AF.docx" alongside the genuinely older V.170521 — which would
        # file away the editable source of the final agreement. Format pairs are donor_file_dupes'
        # job; here they ride along with the keeper.
        final_bare = bare_name(members[a["final"]].get("name") or "")
        sup, siblings = [], []
        for f in members:
            if f == a["final"]:
                continue
            (siblings if bare_name(members[f].get("name") or "") == final_bare else sup).append(f)
        if not sup:
            why["only format copies of the final, nothing superseded"] += 1
            continue
        if any(f in protected or (members[f].get("review_status") or "").strip()
               not in ("", "Unreviewed") for f in sup + [a["final"]]):
            why["a human already set the review status here"] += 1
            continue
        out.append({"cluster": cluster_id(cluster), "donor": cluster[0].get("donor") or "",
                    "final": a["final"], "final_name": members[a["final"]].get("name") or "",
                    "superseded": sup,
                    "superseded_names": [members[f].get("name") or "" for f in sup],
                    "kept_siblings": [members[f].get("name") or "" for f in siblings],
                    "reason": a["reason"]})
    return out, dict(why)


def apply(user: str, donor: str | None = None) -> dict:
    """Mark the superseded files. CRM only — nothing in Drive moves here."""
    rows, _ = eligible(donor)
    members = {r["file_id"]: r for r in webdb.rows("donor_files")}
    n = 0
    for grp in rows:
        for fid in grp["superseded"]:
            cur = (members.get(fid, {}).get("tag") or "").strip()
            tag = SUPERSEDED_TAG + grp["final"][:12]
            webdb.update_fields("donor_files", "file_id", fid, {
                "review_status": DEPRECATED,
                "tag": f"{cur}; {tag}" if cur and tag not in cur else (cur or tag)})
            webdb.log("donor_files", fid, ACTION,
                      f"superseded by {grp['final_name'][:60]} ({grp['reason']})", user)
            n += 1
        fin = members.get(grp["final"], {})
        if (fin.get("review_status") or "").strip() in ("", "Unreviewed"):
            webdb.update_fields("donor_files", "file_id", grp["final"], {"review_status": FINAL})
            webdb.log("donor_files", grp["final"], ACTION,
                      f"final revision — supersedes {len(grp['superseded'])} earlier version(s)", user)
    print(f"parquet snapshot refreshed ({webdb.export_donor_files_to_parquet(push=True)} rows)")
    return {"families": len(rows), "marked": n}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--donor")
    ap.add_argument("--read", action="store_true", help="call the model and store verdicts")
    ap.add_argument("--pass2", action="store_true", help="the independent second read")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--redo", action="store_true")
    import org_config   # acting user for the changelog: org config `cli_user`
    ap.add_argument("--user", default=org_config.get("cli_user", "cli") or "cli")
    a = ap.parse_args()

    webdb.ensure_schema()
    if a.read:
        print(json.dumps(read(a.user, a.donor, pass2=a.pass2, limit=a.limit,
                              shard=a.shard, shards=a.shards, redo=a.redo), indent=2))
        return 0

    cl = clusters(a.donor)
    if not (a.report or a.apply):
        print(f"candidate revision clusters: {len(cl)} "
              f"({sum(len(c) for c in cl)} files)")
        for c in sorted(cl, key=lambda x: -len(x))[:12]:
            print(f"\n  [{(c[0].get('donor') or '?')[:24]} | {(c[0].get('grant_id') or '-')[:12]}"
                  f" | {(c[0].get('fy') or '-')}]")
            for m in c[:6]:
                print(f"      {(m.get('name') or '')[:74]}")
        print("\nNo model calls made. Re-run with --read (then --read --pass2), then --report.")
        return 0

    rows, why = eligible(a.donor)
    print(f"revision families both reads agree on (high confidence): {len(rows)}")
    print("held back:")
    for k, v in sorted(why.items(), key=lambda kv: -kv[1]):
        print(f"   {v:>5}  {k}")
    print(f"\nfiles that would be marked '{DEPRECATED}': {sum(len(r['superseded']) for r in rows)}")
    for r in rows[:14]:
        print(f"\n  {(r['donor'] or '?')[:26]} — keep: {r['final_name'][:60]}")
        for nm in r["superseded_names"]:
            print(f"      deprecate: {nm[:66]}")
        for nm in r.get("kept_siblings") or []:
            print(f"      keep too (same revision, other format): {nm[:48]}")
        print(f"      why: {r['reason']}")
    if not a.apply:
        print("\nDRY RUN — nothing written. Re-run with --apply.")
        return 0
    print(json.dumps(apply(a.user, a.donor), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
