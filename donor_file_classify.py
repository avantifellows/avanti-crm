"""Re-type donor files with the fixed classifier, and fall back to the file's description.

Three things were wrong with how `type_section` got set, all visible in one row: a donor's
laptop invoice whose Gemini description reads *"tax invoice from Intech Computer to Avanti
Fellows for 11 Lenovo laptops"* was stored as **Agreement / Grant Letter**.

  1. The description — the one signal that knows what the document IS — played no part in
     typing it. Classification ran on name + path only.
  2. `reorg.classify_section` flattened the whole path into one haystack, so the ancestor
     folder `MoUs and FY docs` outvoted the leaf folder `Laptop and chromebook shipments`
     AND the filename. (Fixed in reorg.py: filename → containing folder → ancestors, with
     ancestor-only decisions marked low-confidence.)
  3. "bill" was absent from the receipts vocabulary, so the file matched nothing there and
     fell through to the MoU rule. Its sibling `71 laptop courier invoice.pdf` — same vendor,
     same folder, same day — said "invoice", matched, and filed correctly. (Vocabulary
     widened, and keywords are now word-boundary matched so a bare "bill" can't match the
     donor "Bill Example Family Foundation".)

This module re-runs the fixed path classifier over existing rows and, where the path is still
inconclusive, types from the description with a small set of anchored phrases (deterministic —
no LLM call; the description was already generated and paid for).

**Human edits are never overwritten.** `setInlineField` doesn't stamp `updated_by` on
donor_files, so the changelog is the only reliable record of a human having touched a row —
any file with an `inline-edit` entry is skipped, as is anything with a review status set.
"""

from __future__ import annotations

import os
import sys

import webdb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "reorg"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "reorg", "file-dumps"))

# Anchored document-type phrases, most specific first, mapped to the donor_file_type
# vocabulary. Deliberately narrow: a description mentioning a grant in passing must not
# retype a receipt, so these are phrases that name the document itself.
_DESC_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("Receipt / 80G / 10BE", ("80g", "10be", "10bd", "donation receipt")),
    ("Financials", ("fund utilisation report", "fund utilization report",
                    "budget versus utilization", "budget vs utilisation", "budget vs utilization",
                    "utilization report", "utilisation report", "statement of expenditure")),
    ("Utilization Certificate", ("utilisation certificate", "utilization certificate")),
    # A vendor bill is NOT a donor receipt: 80G/10BE are tax receipts issued TO donors, and
    # mixing purchase invoices in with them makes donor receipts unfindable. "is a receipt"
    # stays on the donor-facing type above — only procurement language lands here.
    ("Agreement / Grant Letter", ("purchase order from", "purchase order issued to avanti")),
    ("Invoice / Bill", ("tax invoice", "is an invoice", "bill of supply", "delivery challan",
                        "courier charges", "quotation", "for the purchase of")),
    ("Receipt / 80G / 10BE", ("is a receipt",)),
    # `L-1-A.pdf` names nothing; only its description says "a service agreement between Avanti
    # Fellows and L1 Coaching Private Limited". 12 real rows are typed by this alone.
    ("Service Agreement / Contract", ("service agreement", "evaluation agreement",
                                      "consultancy agreement", "consulting agreement")),
    # ORDER MATTERS, and it cost a near-miss: most donor grant agreements ARE called a
    # Memorandum of Understanding ("an MoU between Sample Corp (the Donor) and Avanti
    # Fellows (the Grantee) outlining the terms"). With a bare "memorandum of understanding"
    # rule first, 164 donor grant agreements retyped to MoU, scattering the funding instrument
    # across two types. The funding language claims them first; "MoU" is left for a memorandum
    # that is NOT the grant — e.g. a hospital partner's mental-wellness MoU, where no money moves.
    # Application (pitching for a grant) / Request (asking under an agreed grant) / the
    # instrument itself are three different documents. Collapsing them is what made three grant
    # applications read as agreements.

    ("Request Letters", ("appeal letter", "fund request", "payment request", "tranche request",
                         "grant request letter", "disbursement request", "requesting the second",
                         "requesting the third")),
    ("Agreement / Grant Letter", ("grant agreement", "csr grant agreement", "grant letter",
                                  "sanction letter", "permission letter", "consent letter",
                                  "is an addendum", "is an agreement", "is a letter of intent",
                                  "the donor", "the grantee", "csr grant", "csr contribution",
                                  "financial contribution", "for a grant of", "grant of rs",
                                  "outlining the terms and conditions")),
    ("MoU", ("memorandum of understanding",)),
    # An impact assessment — the evaluation itself, its questionnaires and its response sheets —
    # is its own type. It had been scattered across Report / Update, Research and Due Diligence.
    ("Impact Assessment", ("impact assessment", "impact evaluation", "self-evaluation questionnaire")),
    ("Report / Update", ("progress report", "impact report", "annual report",
                         "quarterly report", "project update", "monthly report")),
    # Whose money: Avanti's OWN org financials are what a donor vets us with, so they sit with
    # the rest of the org paperwork. Grant-specific spend reporting is Financials.
    ("Due Diligence", ("audited financial", "audited account", "annual accounts", "form fc-4",
                       "fcra return", "income tax return", "itr for", "balance sheet of avanti")),
    ("Financials", ("balance sheet", "income and expenditure", "trial balance")),
    ("Due Diligence", ("due diligence", "pan card", "certificate of incorporation",
                       "certificate of registration", "board resolution", "trust deed")),
    ("Meeting Notes", ("minutes of the meeting", "meeting minutes")),
    ("Report / Update", ("attendance report", "activity report")),
    # "is a grant proposal" did not match "is a proposal" — the word "grant" sits between them,
    # so the commonest phrasing of all fell through to no verdict.
    # Grant applications live here too (merged 2026-08-04): proposing and applying are the same
    # act — asking a donor to fund something — and as separate types the model oscillated on 97 files.
    ("Proposal & Budget", ("is a proposal", "grant proposal", "programme proposal",
                           "program proposal", "concept note", "project proposal",
                           "grant application", "application form", "applying for a grant",
                           "is a budget", "budget spreadsheet")),
    # Last: a photo OF a receipt is a receipt, so every document-type phrase gets first refusal.
    # This one matters at scale — 1,445 of the 6,695 rows are images, and their filenames
    # (IMG_4843.JPG, WhatsApp Image 2022-02-11…) carry no signal at all.
    # Photos vs Comms & Logos, settled 2026-08-03: if it came out of a CAMERA it is "Photos";
    # if it was DESIGNED it is "Comms & Logos". A thousand image rows sat between the two
    # because the line was never drawn, so whoever classified last won.
    ("Comms & Logos", ("is a logo", "brand guideline", "press release", "newsletter",
                       "social media post", "designed", "poster", "banner", "letterhead")),
    ("Photos", ("is a photo", "photograph", "photo of", "students in a classroom",
                "group photo", "this image shows", "inauguration", "school visit",
                "cheque handover", "felicitation")),
]

# Types the path classifier structurally cannot produce: `reorg`'s section vocabulary has no
# Utilization Certificate section (a UC keyword lands in "3 · Reporting" → "Report / Update"),
# but the CRM's donor_file_type list has a dedicated value for it and finance needs UCs
# findable on their own. Checked against name + path BEFORE the section classifier, and left
# out of reorg.py deliberately — those sections define real Drive folders, and re-pointing
# them is a separate decision from what the CRM calls the document.
# ORDER IS THE RULE: the donor-facing tax documents claim their files first, so a "Form 10BE"
# or "80G receipts" folder can never be captured by the procurement vocabulary below it.
_TYPE_OVERRIDES: list[tuple[str, tuple[str, ...]]] = [
    ("Receipt / 80G / 10BE", ("80g", "10be", "10bd", "form 10be", "donation receipt")),
    # A fund-utilisation REPORT is a statement of spend — Financials. Only an actual
    # CERTIFICATE is a Utilization Certificate. "fund utilisation" was in this override, so
    # every spend report was filed as a compliance certificate.
    ("Utilization Certificate", ("utilisation certificate", "utilization certificate")),
    # The filename saying "Grant request letter" is about as explicit as evidence gets, and it
    # beat us: reorg's SECTION_RULES has "grant request" under Agreements, so the path returned
    # Agreement / Grant Letter at high confidence and nothing downstream could correct it.
    ("Request Letters", ("grant request letter", "fund request letter", "payment request letter",
                         "appeal letter", "tranche request", "disbursement request")),

    # Avanti as the BUYER of a service: a coaching vendor, an evaluation firm, a program
    # coordinator engaged individually. Distinct from the donor's grant agreement (money in)
    # and from a memorandum of understanding (no money either way). Sits above the
    # procurement rule so "work order" doesn't get read as a purchase.
    ("Service Agreement / Contract", ("service agreement", "evaluation agreement",
                                      "consultancy agreement", "consulting agreement",
                                      "statement of work", "work order")),
    # Procurement / asset paperwork. This is the folder-level fix for the numbered PDFs
    # (`881.pdf` … `901.pdf`, 81 of them) that sit in `Laptop and chromebook shipments` and
    # `sign bills`: the FOLDER always said what they were, but there was no word for
    # shipments or hardware in any vocabulary, so they fell through to the MoU rule via a
    # grandparent folder and only the description could rescue them — at medium confidence,
    # and not at all for the ~30 whose descriptions don't happen to say "invoice"/"bill".
    ("Invoice / Bill", ("invoice", "bill", "sign bills", "shipment", "laptop", "chromebook",
                        "tablet", "hardware", "courier", "delivery challan", "challan",
                        "quotation", "vendor", "procurement")),
]


# Two different documents both read as "an agreement": one signed with the DONOR (the CSR
# grant agreement, its addenda, the grant letter) and one signed with GOVERNMENT — an MoU with
# a state or with Navodaya Vidyalaya Samiti, a school permission letter, a govt circular.
# They serve different purposes (funding vs. permission to operate), so they get different types.
#
# Matched on the FILENAME ONLY, never the folder. Folders like "MoU + Govt permission" and
# "Permissions & Agreements" hold both kinds — a folder rule there would retype real donor
# addenda as government documents. The exclusions keep a donor CSR agreement out even when it
# names the school it runs in ("AIG CSR Grant Agreement_JNV Coaching" is donor-side).
#
# Every phrase here must name the COUNTERPARTY, not merely a government-sounding document kind.
# "govt circular" was in this list and got it wrong: `Govt Circular-Pilot-100_Avanti_Fellows.pdf`
# is, per its own description, "a proposal FROM Avanti Fellows TO the Uttarakhand government" —
# the filename lies, and a high-confidence filename verdict also stops the description from
# correcting it. Naming a document kind is not evidence of who issued it.
_GOVT_DOC = ("permission letter", "no objection", "approval for",
             "navodaya vidyalaya samiti", "govt of ", "government of ")
_GOVT_DOC_NOT = ("csr", "grant agreement", "proposal")

# The coarse "an agreement of some kind" bucket. A path can land in it confidently and still be
# wrong about WHO the counterparty is, so a description that names one of these overrules it.
# Grant Application and Request Letters MUST be in here: the description correctly reads
# "grant request letter" and returns Request Letters, but the family override only accepts a
# verdict already in this set, so it was silently discarded and three request letters
# stayed "Agreement / Grant Letter" at HIGH confidence with their names saying otherwise.
_AGREEMENT_FAMILY = {"Agreement / Grant Letter", "MoU", "Govt MoU / Permission",
                     "Service Agreement / Contract", "Request Letters"}


def govt_doc_type(name: str) -> str:
    """"Govt MoU / Permission" when the filename shows GOVERNMENT as the counterparty."""
    n = (name or "").lower()
    if any(x in n for x in _GOVT_DOC_NOT):
        return ""
    return "Govt MoU / Permission" if any(p in n for p in _GOVT_DOC) else ""


def _override_tiered(name: str, path: str) -> tuple[str, str]:
    """(type, confidence) — the override, decided most-specific-first like the section rules.
    An ancestor folder is weaker evidence: a `Consultant Invoices` folder shouldn't retype an
    addendum that happens to live inside it, so an ancestor-decided override is low
    confidence and the description still gets a say."""
    import reorg
    if reorg.ext(name) in reorg._MEDIA_EXTS:
        return "", ""
    govt = govt_doc_type(name)
    if govt:
        return govt, "high"
    seen_ancestors = 0
    for tier, hay in reorg._path_tiers(name, path):
        if tier == "ancestors":
            seen_ancestors += 1
        if not hay:
            continue
        for label, phrases in _TYPE_OVERRIDES:
            if reorg._kw_hit(hay, phrases):
                if tier != "ancestors":
                    return label, "high"
                # Distance is the whole signal here. The file's immediate parent is real
                # evidence — `.../Invoices/Books/JNV Bundi.pdf` is a bill for books filed
                # under Invoices — so it rates medium and still applies. A folder further
                # up is describing a neighbourhood, not this file: low, and held back.
                return label, ("medium" if seen_ancestors == 1 else "low")
    return "", ""


def _override_type(name: str, path: str) -> str:
    """A CRM type read straight off the name/path, for types the section classifier cannot
    reach, or where a folder is strong enough evidence to beat the section rules.

    Matched on word boundaries via reorg's matcher — a substring "bill" would claim every
    "Bill Example Family Foundation" file. Media files are exempt: a classroom photo in a
    `Fund utilisation certificate` folder is a photo, because the folder describes its
    neighbours, not the image."""
    import reorg
    if reorg.ext(name) in reorg._MEDIA_EXTS:
        return ""
    # Same reason as reorg._path_tiers: strip the leading donor folder, or the donor's own
    # name decides the type ("Bill Example Family Foundation" → Invoice / Bill).
    segs = [s for s in (path or "").split("/") if s.strip()]
    hay = (" ".join(segs[1:]) + " " + (name or "")).lower()
    for label, phrases in _TYPE_OVERRIDES:
        if reorg._kw_hit(hay, phrases):
            return label
    return ""


# Whether money moves is what separates a donor grant MoU from a plain memorandum. A flat
# phrase list can't do this: the wording varies too much ("the Donor / the Grantee", "a financial
# grant of INR 14,00,000", "Acme's financial contribution", "a two-year CSR grant").
# "fund"/"support" as verbs matter — one donor's MoUs say "to fund STEM subject training" and
# "to support STEM education", never the noun forms. ("fund" cannot match "foundation".)
# Counterparties that make an MoU government-side rather than donor-side.
_GOVT_WORDS = ("government", "govt", "directorate of education", "navodaya", "vidyalaya samiti",
               "municipal corporation", "district administration", "state education")
_FUNDING_WORDS = ("grant", "csr", "fund", "contribution", "donation", "donor", "grantee",
                  "sponsor", "support", "inr", "rs.", "rs ", "₹", "usd", "$")


def type_from_description(desc: str) -> str:
    """The document type the description names, or "" when it names none."""
    d = (desc or "").lower()
    if not d or d.startswith("(no extractable"):
        return ""
    # Most donor grant agreements are titled "Memorandum of Understanding", so the instrument's
    # name cannot decide the type — what it DOES can. An MoU that moves money to Avanti is the
    # grant agreement; one that doesn't (a hospital partner's mental-wellness partnership) is a
    # plain memorandum. Without this, 164 donor grant agreements retyped to MoU on prod.
    if "memorandum of understanding" in d or " mou " in d:
        if any(w in d for w in _FUNDING_WORDS):
            return "Agreement / Grant Letter"
        # No money named — then who signed it decides. `Govt of NCT of Delhi <> Avanti Fellows`
        # is an MoU with the Directorate of Education; without this it fell to the generic MoU
        # and DEMOTED the correct government verdict the filename had already produced.
        if any(w in d for w in _GOVT_WORDS):
            return "Govt MoU / Permission"
        return "MoU"
    for label, phrases in _DESC_RULES:
        if any(p in d for p in phrases):
            return label
    return ""


# Actions that represent a decision somebody stands behind — a click in the UI or a reviewed
# bulk pass. donor_files rows keep `updated_by='seed'` through an inline edit (setInlineField
# writes only the edited field), so the changelog is the only durable signal.
_DECIDED_ACTIONS = ("inline-edit", "dup-mark", "dup-merge", "aig-backfill",
                    "reviewed-backfill", "llm-promote", "fy-fix")


def decided_fields() -> dict:
    """file_id -> the set of FIELDS somebody has decided for it.

    Per-FIELD, because per-row protection kept blocking work nobody had an opinion about. It has
    now cost four separate jobs: the insurer-donor backfill was reverted for logging an unlisted
    action; the FY backfill found 3,026 of ~6,700 rows "already decided" purely because a TYPE
    promotion had touched them; the impact-assessment move needed the guard dropped by hand; and
    it is what makes marking a file `Reviewed` freeze fields nobody looked at.

    A decision about `type_section` says nothing about `fy`, and vice versa. The changelog records
    which field each action wrote, in two shapes — "fy=FY 2025-26" from an inline edit, and
    "type_section: X -> Y" from a backfill — so both are parsed here."""
    out: dict = {}
    ph = ",".join("?" * len(_DECIDED_ACTIONS))
    with webdb._conn() as c:
        for rid, new in c.execute(
                f"SELECT row_id, new FROM changelog WHERE table_name='donor_files' "
                f"AND action IN ({ph})", _DECIDED_ACTIONS):
            txt = (new or "").strip()
            field = ""
            for sep in ("=", ":"):
                if sep in txt:
                    head = txt.split(sep, 1)[0].strip().lower()
                    if head.replace("_", "").isalpha():
                        field = head
                    break
            out.setdefault(rid, set()).add(field or "*")   # "*" = the whole row (dup-mark etc.)
    return out


def _decided_ids(field: str) -> set[str]:
    """Rows where THIS field is settled — either explicitly, or by a row-level action."""
    return {rid for rid, fields in decided_fields().items() if field in fields or "*" in fields}


def _human_edited_ids() -> set[str]:
    """Back-compat: every row with any decision at all. Prefer `_decided_ids(field)`."""
    return set(decided_fields())


def account_entities() -> dict:
    """acc_id -> "AF India" / "AF USA", or "" when it cannot be settled.

    Entity decides FY vs CY (AF India books Apr-Mar, AF USA books Jan-Dec), so getting it wrong
    mislabels the period on every file for that donor.

    The chain that works is acc_id -> accounts.account_name -> grants.entity. Two earlier attempts
    failed silently and each looked like it worked: joining on `grants.account_id` resolved ZERO
    rows (grants link by account NAME and their account_id is largely blank), and keying on the
    donor FOLDER name resolved most donors but not the ones that matter — the folder
    "AFUSAEXAMPLE" is nothing like the account "Jane B. Example, Jr. Family Foundation", so
    its AF USA files were labelled FY.

    An account with grants in BOTH entities returns "" rather than a guess. Falling back to the
    account's donations (entity, else currency) covers donors with no grant at all.
    Measured on prod: 6,584 of 6,728 file rows resolve, 21 ambiguous, 123 unresolved."""
    accs = {a["account_id"]: (a.get("account_name") or "").strip() for a in webdb.rows("accounts")}
    by_name: dict = {}
    for g in webdb.rows("grants"):
        n, e = (g.get("account") or "").strip(), (g.get("entity") or "").strip()
        if n and e:
            by_name.setdefault(n, set()).add(e)
    out = {}
    for aid, name in accs.items():
        seen = by_name.get(name)
        if seen and len(seen) == 1:
            out[aid] = next(iter(seen))
    from collections import Counter
    votes: dict = {}
    for d in webdb.rows("donations"):
        aid = (d.get("account_id") or "").strip()
        if not aid or aid in out:
            continue
        e = (d.get("entity") or "").strip() or (
            "AF USA" if (d.get("currency") or "") == "USD" else "AF India")
        votes.setdefault(aid, Counter())[e] += 1
    for aid, c in votes.items():
        out[aid] = c.most_common(1)[0][0]
    return out


def _classifiers():
    import reorg
    import seed_donor_files
    return reorg, seed_donor_files


def reclassify(user: str, donor: str | None = None, apply: bool = False,
               min_confidence: str = "medium") -> dict:
    """Re-type candidate rows. Dry-run by default; returns the full change list either way.

    A row is a candidate only if nobody has edited it and it carries no review status. Path
    classification runs first; if it lands low-confidence, the description gets a say.

    `min_confidence` gates only the RETYPES that get written — a low-confidence verdict is a
    guess, and overwriting a human-legible type with a guess is worse than leaving it wrong
    and visible. Held rows still get their `confidence`/`class_note` stamped, so they surface
    in the "Type confidence → low" review queue instead of being silently rewritten. Pass
    "low" to write everything. The dry run always returns the full list regardless."""
    reorg, seed = _classifiers()
    protected = _decided_ids("type_section")
    rows = webdb.rows("donor_files")
    if donor:
        rows = [r for r in rows if (r.get("donor") or "") == donor]

    changes, skipped, unchanged = [], 0, 0
    for r in rows:
        fid = r["file_id"]
        if fid in protected or (r.get("review_status") or "").strip() not in ("", "Unreviewed"):
            skipped += 1
            continue
        # Both classifiers run, and the more confident one wins. An override decided by a
        # distant ancestor folder must NOT beat a filename the section rules read clearly:
        # `.../Consultant Invoices/UCs FY 20-23/TML addendum AF signed.pdf` is an addendum,
        # whatever the folder above it is called. Ties go to the override — it exists to
        # reach types the section vocabulary structurally cannot produce.
        override, ov_conf = _override_tiered(r.get("name") or "", r.get("orig_path") or "")
        section, _donor_level, conf, note = reorg.classify_section(
            r.get("name") or "", r.get("orig_path") or "")
        new_type = seed.classify_type(section)
        if override and (ov_conf == "high" or conf != "high"):
            section, conf = "", ov_conf
            note = ("explicit document-type match" if ov_conf == "high"
                    else "document type from an ancestor folder — verify")
            new_type = override
        if conf != "high":
            from_desc = type_from_description(r.get("description") or "")
            if from_desc:
                new_type, conf = from_desc, "medium"
                note = "typed from the file description"
        elif new_type in _AGREEMENT_FAMILY:
            # "Agreement / Grant Letter" is a COARSE bucket that a path can reach confidently
            # while still being wrong: 488 rows landed in it, and the thing that separates them
            # — who the counterparty is — appears only in the description. A folder called
            # "Agreements" or a filename containing "MoU" cannot tell a donor grant agreement
            # from a vendor service contract, a partner memorandum or a state MoU. So within
            # this family only, the description gets the final say.
            from_desc = type_from_description(r.get("description") or "")
            if from_desc in _AGREEMENT_FAMILY and from_desc != new_type:
                # LOW on purpose, so the default floor HOLDS it: this is a proposal for a human,
                # not a write. Three rounds of keyword tuning failed to make counterparty
                # deterministic — 164 donor grant agreements wanted to become MoU, then 10 more
                # slipped through because their descriptions never say "grant" or "fund", and
                # "government schools" in a donor MoU read as a government counterparty. The
                # signal is real but it needs judgement, so it lands in the review queue with
                # its reasoning attached instead of overwriting a legible type.
                # ...except when the description NAMES the instrument outright ("a service
                # agreement between Avanti Fellows and L1 Coaching"). That is a fact read off
                # the document, not a counterparty inferred from who is mentioned, so it keeps
                # medium and still applies. Every failure above was an inference; none was a
                # document naming itself.
                if from_desc == "Service Agreement / Contract":
                    new_type, conf = from_desc, "medium"
                    note = "the description names it a service agreement"
                else:
                    new_type, conf = from_desc, "low"
                    note = f"description suggests {from_desc} — counterparty needs a human check"
        old_type = (r.get("type_section") or "").strip()
        if new_type == old_type and (r.get("confidence") or "") == conf:
            unchanged += 1
            continue
        changes.append({"file_id": fid, "donor": r.get("donor"), "name": r.get("name"),
                        "path": r.get("orig_path"), "from": old_type, "to": new_type,
                        "confidence": conf, "note": note,
                        "retyped": new_type != old_type})

    _RANK = {"high": 3, "medium": 2, "low": 1}
    floor = _RANK.get(min_confidence, 2)
    for ch in changes:
        ch["held"] = bool(ch["retyped"] and _RANK.get(ch["confidence"], 1) < floor)

    if apply:
        for ch in changes:
            # A held row still gets its confidence/class_note so it lands in the review
            # queue — we just don't overwrite its Type with a low-confidence guess.
            fields = {"confidence": ch["confidence"], "class_note": ch["note"]}
            if not ch["held"]:
                fields["type_section"] = ch["to"]
            webdb.update_fields("donor_files", "file_id", ch["file_id"], fields)
            if ch["retyped"] and not ch["held"]:
                webdb.log("donor_files", ch["file_id"], "reclassify",
                          f"{ch['from'] or '(none)'} → {ch['to']} [{ch['confidence']}] {ch['note']}",
                          user)
        webdb.export_donor_files_to_parquet(push=True)

    return {"donor": donor or "(all)", "applied": bool(apply), "candidates": len(rows) - skipped,
            "min_confidence": min_confidence,
            "protected_skipped": skipped, "unchanged": unchanged,
            "retyped": sum(1 for c in changes if c["retyped"] and not c["held"]),
            "held_low_confidence": sum(1 for c in changes if c["held"]),
            "confidence_only": sum(1 for c in changes if not c["retyped"]),
            "changes": changes}


if __name__ == "__main__":   # dry-run: python donor_file_classify.py ["<donor>"]
    import collections
    import json
    who = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else None
    res = reclassify("cli", who, apply=False)
    print(json.dumps({k: v for k, v in res.items() if k != "changes"}, indent=2))
    moves = collections.Counter((c["from"] or "(none)", c["to"]) for c in res["changes"] if c["retyped"])
    for (a, b), n in moves.most_common(30):
        print(f"  {n:>5}  {a}  →  {b}")
