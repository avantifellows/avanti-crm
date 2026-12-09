#!/usr/bin/env python3
"""Type donor files by READING them, in slow resumable batches.

Rules hit their ceiling on this data. Three rounds of keyword tuning on the agreement family
each fixed the previous round's false positives and introduced new ones: 164 donor grant
agreements wanted to become "MoU" because that is what they are titled; ten more slipped
through because their descriptions never say "grant" or "fund"; "government schools" in a
donor MoU read as a government counterparty. Meanwhile a fleet that simply READ the 488
descriptions got them right, and its own skeptic pass threw out 18 of its 92 proposals.

So the model reads, and the rules become the fallback. Every file already has a Gemini
description (that download+read was paid for months ago, 6,539 of 6,701 rows have one), so
this is a cheap text pass over existing data — roughly 300k tokens for the whole table, not a
re-crawl of Drive.

**Nothing here touches `type_section`.** Verdicts land in `llm_type` / `llm_confidence` /
`llm_reason`, so the deterministic type stays intact, the two are directly comparable, and a
bad model run damages nothing. Promoting a verdict into `type_section` is a separate,
reviewable step (`donor_file_retype.py`), which is where the write discipline lives.

Resumable and cost-capped: `llm_seen` stores a hash of the description a verdict was formed
from, so re-runs are free and only genuinely new or changed descriptions cost anything. Use
--limit to grind through the table a few hundred rows at a time.

  ./venv/bin/python donor_file_llm_type.py --limit 200            # read 200 rows
  ./venv/bin/python donor_file_llm_type.py --donor "Example Foundation"
  ./venv/bin/python donor_file_llm_type.py --report              # verdicts vs stored types
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys

import webdb

BATCH = 25
# Bumped whenever the prompt changes meaning: llm_seen hashes the description AND this, so a
# prompt fix automatically invalidates old verdicts instead of leaving them silently stale.
PROMPT_VERSION = "10"

TYPES = [
    "Proposal & Budget", "Request Letters",
    "Agreement / Grant Letter", "MoU", "Govt MoU / Permission",
    "Service Agreement / Contract", "Report / Update", "Impact Assessment",
    "Utilization Certificate",
    "Receipt / 80G / 10BE", "Invoice / Bill", "Financials", "Due Diligence",
    "Meeting Notes", "Research", "Beneficiary & School Records", "Programme Materials",
    "Photos", "Comms & Logos", "Other",
]

SYSTEM = f"""You classify documents held in the Google Drive folders of Avanti Fellows, an
Indian education nonprofit, one folder per donor.

Choose exactly one type per document from this list:
{chr(10).join('  - ' + t for t in TYPES)}

The distinctions that actually get confused, and the rule for each:

  * "Agreement / Grant Letter" is the funding instrument agreed with THE DONOR — the CSR grant
    agreement, its addenda, the grant/sanction letter, a grant request or appeal letter.
    MOST donor grant agreements are TITLED "Memorandum of Understanding". If money flows from
    the donor to Avanti, it is this type no matter what the document calls itself.
  * "MoU" is only for a memorandum where NO money moves — e.g. a partnership to provide a
    service. If funding is described, it is not this type.
  * "Govt MoU / Permission" is signed or issued by GOVERNMENT: a state, Navodaya Vidyalaya
    Samiti, a Directorate of Education, a municipal corporation, a JNV Regional Office or
    principal granting permission, a government circular. Beware: a donor agreement very often
    NAMES a JNV, a government school, a district or a state, because that is where the
    programme runs. Ask who SIGNED or ISSUED the document, never who is mentioned in it.
  * "Service Agreement / Contract" is Avanti BUYING a service — a coaching vendor, an
    evaluation firm, a consultant or programme coordinator engaged individually.
  * "Receipt / 80G / 10BE" is ONLY a tax receipt issued TO the donor (80G, 10BE, 10BD).
    A vendor or purchase invoice is "Invoice / Bill".
  * A compliance return (capital-asset declaration, org information form) is "Due Diligence",
    not an agreement.
  * "Proposal & Budget" is a programme proposal, concept note or budget spreadsheet — a plan
    for work, or costings. It is NOT any kind of agreement, and NOT a request for payment.
  * A DRAFT or unsigned agreement is still an agreement. Draft-ness never changes the type:
    "Draft MoU - Hunger Heroes & Avanti Fellows" is "Agreement / Grant Letter", not a proposal.
  * "Proposal & Budget" covers EVERYTHING we put to a donor before there is a grant: a programme
    proposal, a concept note, a budget, AND a grant application or application form. These were
    briefly separate types and the model oscillated between them on 97 files, because they are
    the same act — asking a donor to fund something. One type, one name.
  * "Request Letters" is asking for money under a grant ALREADY agreed: an appeal letter, a
    fund/payment/tranche request, a disbursement request. That is different from proposing.
  * "Agreement / Grant Letter" is the instrument once agreed — the grant or CSR agreement, its
    addenda and amendments, the grant/sanction letter.
  * A THANK-YOU or acknowledgement letter to a donor is NOT a "Request Letters" — it asks for
    nothing. With no better home in this list it is "Other".
  * A CSR DECLARATION (Avanti declaring how CSR funds will be used or that it is eligible) is
    compliance paperwork about the organisation: "Due Diligence". Not a request, not a report.
  * "Beneficiary & School Records" — the document's SUBJECT is named beneficiaries or the sites we
    run, not the donor, the grant or the programme. Two shapes: row-per-record operational lists
    (student/scholar rosters and profiles, selection or enrolment analyses of a named cohort,
    school/centre/teacher master lists), and documents about ONE named beneficiary evidencing what
    the grant did for them (a college fee challan or fee certificate paid for a scholar, a
    provisional admission or seat-allotment letter, a signed acknowledgement for a laptop or tablet
    received). Tie-breaks: if it narrates or aggregates progress for a PERIOD it is
    "Report / Update"; if the data is third-party background we did not generate it is "Research";
    a tax receipt Avanti ISSUES to a donor is "Receipt / 80G / 10BE".
  * "Programme Materials" — Avanti's OWN programme design and delivery material: student, teacher
    or mentor handbooks, scholarship SOPs and eligibility guides, onboarding and training plans,
    curriculum or session design, delivery requirements, guides to our dashboards. The test: it
    describes HOW the programme runs or how a participant takes part, and could be handed to any
    donor unchanged because it is about the programme, not about that grant. If it carries an ask or
    a budget it is "Proposal & Budget"; if it reports a period it is "Report / Update"; org-wide HR
    and policy paperwork stays "Due Diligence"; evaluation instruments stay "Impact Assessment".
  * "Other" IS A LAST RESORT, NOT A DUSTBIN. Never choose it for a document whose description
    says what it is. Committing on agreement showed the cost: 178 files with perfectly clear
    descriptions were being dumped in "Other" — a "detailed timeline and status update" (that is
    "Report / Update"), a document that "outlines a student-teacher mentorship program" (that is
    "Proposal & Budget"), "the development plan for an AI tool" (also "Proposal & Budget"). If the
    description tells you what the document IS, pick the type that fits it. Reach for "Other" only
    when the file genuinely has no place in this list.
  * A Drive shortcut or pointer with no real content, and a signature/completion certificate
    that merely evidences an agreement rather than being one, are "Other" at low confidence.
  * "Photos" vs "Comms & Logos": a PHOTOGRAPH of anything real — students, a classroom, an
    event, a school visit, an inauguration, a cheque handover — is "Photos". "Comms & Logos" is
    only for brand and communication ASSETS: logos, brand guidelines, a press release, a
    newsletter, a social post, a deck built for external communication. If it came out of a
    camera it is "Photos"; if it was designed, it is "Comms & Logos".

HOW TO WEIGH THE EVIDENCE. You get the filename, the full original Drive path, the mime type and
(usually) a description of the contents. Read them in this order of authority:

  1. THE DESCRIPTION, when there is one. It is the only thing that saw inside the file.
  2. THE FILENAME. Often decisive on its own ("Grant request letter", "Utilisation Certificate
     FY 24-25", "PO 1.pdf") — and note that names here are underscore-heavy, so read
     "ACME INS_FY 25-26_Grant request letter" as the words it contains.
  3. THE FILE'S OWN FOLDER — the last folder in the path. Good evidence: a
     "Laptop and chromebook shipments" or "Consultant Invoices" folder knows what it holds, which
     is enough to type a file called "896.pdf".
  4. FOLDERS FURTHER UP, nearest first, and each step weaker. A folder five levels up describes a
     file's NEIGHBOURS, not the file: a donor addendum sitting in "Permissions & Agreements" is
     still an addendum, and a laptop invoice under "MoUs and FY docs" is still an invoice. Where
     an ancestor folder is your only evidence, say so with confidence "low".

NEVER let the DONOR's own name decide anything — it is the folder these files live in, not
evidence about them. A file in the "Bill Example Family Foundation" folder has nothing to do
with a bill.

WITH NO DESCRIPTION (videos, scans, shortcuts, blank Google files) still answer from the name,
path and mime. An image or video with no other signal is "Photos", not a receipt. A shortcut or
pointer with no content is "Other". Use "low" confidence for these unless the name is explicit.

Reply with a JSON array only, no prose, one object per input document, same order:
[{{"id": "<id>", "type": "<one of the types>", "confidence": "high|medium|low",
   "reason": "<10 words max, quoting the deciding phrase>"}}]

Use "low" when the description genuinely does not reveal what the document is. Do not guess to
fill the field — a low verdict is useful, a confident wrong one is not."""


# Types that no longer exist, and where they went. The model still emits a retired name when the
# description says the words ("this is a grant application form"), and a rejected verdict used to
# leave the row's OLD value in place — 17 rows kept a dead "Grant Application" through a full
# re-read, and the promote gate would happily have written it. Salvage the answer instead of
# discarding it: the merge means it maps cleanly.
_RETIRED = {"Grant Application": "Proposal & Budget"}


def _fingerprint(r: dict) -> str:
    """What the verdict was formed FROM. The prompt now reads name + path + description, so a
    change to any of them should re-read — hashing the description alone would leave a renamed or
    re-filed file carrying a verdict about its old identity."""
    return "\x1f".join([(r.get("name") or ""), (r.get("orig_path") or ""),
                         (r.get("description") or "")])


def _hash(seed: str) -> str:
    return hashlib.sha1(((seed or "") + "|v" + PROMPT_VERSION).encode("utf-8")).hexdigest()[:16]


def _candidates(donor: str | None, redo: bool, pass2: bool = False) -> list[dict]:
    """Every row without a current verdict.

    A description is no longer required. The model is the only classifier now, so the 162 files
    with no extractable text — videos, scans, shortcuts — need reading too, and a name plus a
    full path is usually enough to place them. They were previously skipped entirely, which is
    why they were the last rows still typed by keyword fallbacks."""
    seen_col = "llm2_seen" if pass2 else "llm_seen"
    out = []
    for r in webdb.rows("donor_files"):
        if donor and (r.get("donor") or "") != donor:
            continue
        if not redo and (r.get(seen_col) or "") == _hash(_fingerprint(r)):
            continue
        out.append(r)
    return out


def _read_batch(batch: list[dict]) -> list[dict]:
    import llm_utils
    # Everything the old keyword layers had, in one place. The FULL original path (not just the
    # leaf folder), the mime type, and the donor — because the model is now the only classifier
    # and must be able to answer for files that have no description at all.
    payload = []
    for r in batch:
        desc = (r.get("description") or "").strip()
        payload.append({
            "id": r["file_id"][:12],
            "name": r.get("name") or "",
            "path": (r.get("orig_path") or "")[-220:],
            "mime": r.get("mime") or "",
            "donor": r.get("donor") or "",
            "description": "" if desc.startswith("(no extractable") else desc[:400],
        })
    raw = llm_utils.llm_complete(SYSTEM, json.dumps(payload, ensure_ascii=False),
                                 max_tokens=90 * len(batch) + 200)
    txt = raw.strip()
    if txt.startswith("```"):
        txt = txt.split("```")[1].lstrip("json").strip()
    start, end = txt.find("["), txt.rfind("]")
    if start < 0 or end < 0:
        raise ValueError(f"no JSON array in model reply: {raw[:160]!r}")
    return _parse_records(txt[start:end + 1])


def _parse_records(txt: str) -> list[dict]:
    """One malformed record must not cost the whole batch of 25.

    The model occasionally emits an unescaped quote inside `reason`, which ends the string early and
    makes the WHOLE array unparseable — `JSONDecodeError: Expecting ',' delimiter` around column 130.
    Eleven batches died that way in the full pass of 2026-08-05, roughly 275 files. Worse, it does
    not self-heal the way a transient failure would: the same description produces the same bad
    reply on every run, so those rows would never acquire a verdict no matter how often the fleet
    ran. So parse the array when it is well formed, and otherwise salvage object by object and lose
    only the record that is actually broken."""
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        pass
    out = []
    # Verdict objects never nest, so a flat brace pair delimits exactly one record.
    for m in re.finditer(r"\{[^{}]*\}", txt):
        try:
            out.append(json.loads(m.group(0)))
        except json.JSONDecodeError:
            continue
    if not out:
        raise ValueError(f"no parseable record in model reply: {txt[:160]!r}")
    print(f"[llm-type] salvaged {len(out)} records from a malformed reply")
    return out


def run(user: str, donor: str | None = None, limit: int = 0, redo: bool = False,
        apply: bool = True, pass2: bool = False, shard: int = 0, shards: int = 1) -> dict:
    """`shard`/`shards` split the work so N of these can run in parallel — a full re-read of ~6,700
    files is 270 sequential batches otherwise. Sharding is by position in the candidate list, the
    same scheme reorg's desc_worker fleet uses. Writes are single-row UPDATEs and _conn() carries
    timeout=30, so concurrent shards queue on the write lock rather than failing."""
    webdb.ensure_schema()
    rows = _candidates(donor, redo, pass2)
    if shards > 1:
        # Shard on a HASH OF THE FILE ID, not on position in the candidate list. Position is not
        # stable: as one shard writes verdicts the list shrinks, so a later shard recomputing it
        # sees different indices and files fall between the cracks — 7 of 10 in the test that
        # caught this. A hash makes membership a property of the file, needing no coordination.
        rows = [r for r in rows
                if int(hashlib.sha1(r["file_id"].encode()).hexdigest(), 16) % shards == shard]
    if limit:
        rows = rows[:limit]
    by_short = {r["file_id"][:12]: r for r in rows}

    done = failed = 0
    verdicts: list[dict] = []
    for i in range(0, len(rows), BATCH):
        batch = rows[i:i + BATCH]
        try:
            got = _read_batch(batch)
        except Exception as e:  # noqa: BLE001
            # One bad batch must not sink a long run — log it and keep going; the rows simply
            # keep their old llm_seen and get picked up next time.
            print(f"[llm-type] batch {i // BATCH} failed: {type(e).__name__}: {e}")
            failed += len(batch)
            continue
        for v in got:
            r = by_short.get(str(v.get("id") or ""))
            if not r:
                continue
            vtype = (v.get("type") or "").strip()
            vtype = _RETIRED.get(vtype, vtype)
            if vtype not in TYPES:
                # Unknown AND not a retired name we can map: skip without stamping llm_seen, so
                # the row is retried rather than left silently carrying whatever it had before.
                print(f"[llm-type] unknown type {vtype!r} for {v.get('id')} — retrying next run")
                continue
            rec = {"file_id": r["file_id"], "name": r.get("name"), "donor": r.get("donor"),
                   "stored": (r.get("type_section") or "").strip(), "llm_type": vtype,
                   "confidence": (v.get("confidence") or "low").strip(),
                   "reason": (v.get("reason") or "")[:200]}
            verdicts.append(rec)
            if apply:
                h = _hash(_fingerprint(r))
                fields = ({"llm2_type": vtype, "llm2_confidence": rec["confidence"],
                           "llm2_seen": h} if pass2 else
                          {"llm_type": vtype, "llm_confidence": rec["confidence"],
                           "llm_reason": rec["reason"], "llm_seen": h})
                webdb.update_fields("donor_files", "file_id", r["file_id"], fields)
            done += 1
        tag = f"[llm-type shard {shard}/{shards}]" if shards > 1 else "[llm-type]"
        print(f"{tag} {done}/{len(rows)} read", flush=True)

    agree = sum(1 for v in verdicts if v["llm_type"] == v["stored"])
    return {"candidates": len(rows), "read": done, "failed": failed,
            "agrees_with_stored": agree, "disagrees": done - agree, "verdicts": verdicts}


def report(donor: str | None = None) -> dict:
    """Where the model and the stored type disagree — the review queue."""
    rows = [r for r in webdb.rows("donor_files") if (r.get("llm_type") or "").strip()
            and (not donor or (r.get("donor") or "") == donor)]
    diff = [r for r in rows if (r.get("llm_type") or "") != (r.get("type_section") or "")]
    by_conf: dict[str, int] = {}
    for r in diff:
        c = r.get("llm_confidence") or "?"
        by_conf[c] = by_conf.get(c, 0) + 1
    return {"with_verdict": len(rows), "disagree": len(diff), "disagree_by_confidence": by_conf}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--donor")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--redo", action="store_true", help="re-read rows that already have a verdict")
    ap.add_argument("--dry-run", action="store_true", help="read but do not store the verdicts")
    ap.add_argument("--pass2", action="store_true",
                    help="the INDEPENDENT second read, stored separately for the promotion gate")
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=1,
                    help="run N of these in parallel, each with a different --shard")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--user", default="system")
    a = ap.parse_args()

    if a.report:
        print(json.dumps(report(a.donor), indent=2))
        return 0
    res = run(a.user, a.donor, a.limit, a.redo, apply=not a.dry_run, pass2=a.pass2,
              shard=a.shard, shards=a.shards)
    print(json.dumps({k: v for k, v in res.items() if k != "verdicts"}, indent=2))
    for v in res["verdicts"][:40]:
        if v["llm_type"] != v["stored"]:
            print(f"   [{v['confidence']:<6}] {(v['name'] or '')[:40]:<40} "
                  f"{v['stored'] or '(blank)'} -> {v['llm_type']}   {v['reason'][:60]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
