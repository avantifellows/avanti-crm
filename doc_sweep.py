#!/usr/bin/env python3
"""Emailed donor paperwork → Drive → (existing classifier) → linked on the grant.

The Agreements page shows, per committed grant, whether we hold the MoU, the proposal, the budget
and the reports. Most gaps are not "we never had the document" but "it was emailed and nobody filed
it". This module does the two halves of that loop the CRM did not already have:

    --gather   every document attachment on a gapped donor's email thread that isn't already in
               Drive, uploaded to <donor>/_From email/<year>. A LOOSE net with no opinion about
               what any document IS.
    --link     read the CLASSIFIED donor_files rows and fill the empty grant fields from
               `llm_type`.

Everything in between already exists and is deliberately NOT re-implemented here. The hourly
`vm/cron/tasks/donor_files_sync.sh` runs `reorg/file-dumps/refresh_live.py`, which walks each donor
root by modifiedTime watermark, inserts new files into `donor_files` (insert-only-new, so human
reclassification is never clobbered), has Gemini describe them under a per-run cost cap, and
refreshes the parquet snapshot that makes those rows survive a DB reseed. Then
`donor_file_llm_type.py` types them into one of 18 categories. So gather uploads to Drive and stops:
writing `donor_files` rows here would clash with refresh_live on `file_id`, bypass its watermark and
its cost cap, and skip the snapshot.

Why classification is not done from filenames — the first version of this did, and filenames lie.
`Subaward Sampling - Letter and FAQ_Signed (2).pdf` was put forward as a grant's MoU (it is a
sampling consent letter) and `AOF Highlights Report Video - grantee briefing note - Final.pdf` beat
the actual annual report, because "Signed" and "Final" are what a filename rewards. The donor-files
classifier reads the document and already knows the distinctions that matter: that a donor agreement
titled "Memorandum of Understanding" is a grant letter, that a government permission is not a donor
MoU, that a vendor invoice is not a receipt.

A gather is bulk; classification drains over the following hourly ticks. Run --link after that, not
in the same breath.

    python3 doc_sweep.py --gather --since-days 365      # plan the backfill, write nothing
    python3 doc_sweep.py --gather --since-days 365 --apply
    python3 doc_sweep.py --link                         # plan the linking
    python3 doc_sweep.py --link --apply
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import time

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

import drive_config
import org_config
import webdb
from constants import secret_path
from gmail_pull import header, service_from_user_token

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
STATE = os.environ.get("AVANTI_DOC_SWEEP_STATE", os.path.expanduser("~/doc_sweep_state.json"))
STAGING = "_From email"
# Where the screen's per-document verdicts live, so reading and typing 602 files is paid for once.
JUDGE_CACHE = os.environ.get("AVANTI_DOC_SWEEP_JUDGE", "/tmp/doc_sweep_judge.json")
SCREEN_CACHE = os.environ.get("AVANTI_DOC_SWEEP_SCREEN",
                              os.path.expanduser("~/doc_sweep_screen.json"))


def _vkey(r: dict) -> str:
    """Stable id for one attachment on one message."""
    return f"{r.get('msg_id')}|{r.get('filename')}"

OUR_DOMAINS = {"avantifellows.org", "avantifellowsusa.org"}
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "hotmail.com",
             "outlook.com", "icloud.com", "rediffmail.com", "protonmail.com", "aol.com",
             "live.com", "me.com", "ymail.com"}
DOCUSIGN = ("docusign.net", "docusign.com")

# The loose net. Anything that could be a document; the classifier decides what it is.
DOCISH = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|csv)$", re.I)
JUNK = re.compile(r"^image\d|^att\d|\.(png|jpe?g|gif|ics|vcf|p7s|zip)$|signature|logo", re.I)

# llm_type (donor_file_llm_type.TYPES) → the grant field it can fill. Deliberately partial:
# a type absent here never fills anything. Types are the classifier's, not ours.
TYPE_TO_FIELD = {
    "Agreement / Grant Letter": "mou_link",
    "MoU": "mou_link",
    "Proposal & Budget": "proposal_link",          # a spreadsheet goes to budget_link, below
    "Report / Update": "reports_link",
    "Impact Assessment": "reports_link",
    "Utilization Certificate": "reports_link",
}
SPREADSHEET = re.compile(r"\.(xlsx?|csv)$|spreadsheet", re.I)

# Judgement calls that no rule reaches, kept explicit rather than hand-excluded at the prompt —
# `--link` runs nightly, so anything decided outside the code is silently undecided by tomorrow.
# Reason strings are printed and belong in the change log.
#
# The per-grant holds name real grants, so they live in org config `doc_sweep_never_link`:
# a list of [grant_id, field, reason]. The kinds of case they cover:
#   - a renewal that is still an unsigned draft while the grant's own term spans the last signed
#     MoU, so no staleness rule catches it and FR would read a link as the current agreement;
#     held blank until the renewal is executed.
#   - wrong period: the donor's best-typed document belongs to an EARLIER (or later) grant.
#     Removing these and letting the judge decide unaided was tried: it correctly refused some
#     and re-proposed others, calling a FY25-26 UC and a FY24-25 plan "aligned with the grant".
#     It reads documents well and does term arithmetic badly, so these stay.
#     `pick_grant` only asks which of the donor's GAPPED grants a document fits, so on a donor
#     with one gapped grant every stray document lands on it whatever year it is from. A period
#     rule tuned by hand over these would be a guess; the real signal is the amount
#     reconciliation in the resume doc's footgun list. Held until that exists.
# NEVER_LINK adds holds in code, keyed (grant_id, field) → reason; it wins over the config.
NEVER_LINK: dict = {}


def _w(*words: str) -> str:
    """Alternation of whole words, where "whole" means not butted against a letter or digit.

    `\\b` is wrong for filenames and this module learned it three times: underscore is a word
    character, so `\\bpan card\\b`, `_Grantee_` and `_26_Blank.pptx` all failed to match. Every
    word-ish pattern here goes through this.
    """
    return r"(?<![a-z0-9])(?:" + "|".join(words) + r")(?![a-z0-9])"


# A blank funder template types as whatever it is a template OF, so it has to be named out.
TEMPLATE = re.compile("template|" + _w("blank", "sample", "proforma"), re.I)
# "format" is how the finance team says "template" (`UC format.pdf`,
# `Avanti Fellows_Format_Audited UC.docx`) — but it is ALSO how they say "written in the donor's
# format", and `Acme Proposal FY26-27 Acme Format Mar 2026.xlsx` is a real proposal. What
# separates them is a period: a blank form is for no particular year, a filled one is for one.
FORMAT = re.compile(_w("format", "formats"), re.I)
# A draft is not the document. The classifier is right that a draft agreement is still an
# agreement — that is a question about TYPE — but we file the executed version, and where a draft
# survived here its executable twin was usually in the same batch
# ("s7057 - Subaward - DRAFT" alongside "s7057 - Subaward - Executable Version").
DRAFTY = re.compile(_w("draft", "redline", "unsigned", "wip") + r"|for review|with comments", re.I)
# Avanti's OWN strategy and board material. It is real paperwork and worth filing, but it is not a
# donor's document: it must not land in a donor folder, and it must never be linked to a grant.
# It reaches a funder's thread because some funders get board material — which is exactly why
# name-matching a donor thread is not enough to decide where a file belongs.
INTERNAL = re.compile(
    r"strateg(y|ic) (note|roadmap|plan)|" + _w("roadmap") + r"|executive search|"
    r"board (note|pack|deck|update)|org(anisation|anization)? overview|"
    r"\bAF USA Budgets?\b|annual operating plan|\bAOP\b", re.I)
# Tokens that mark one draft of a document rather than a different document. The boundary is
# "not a letter or digit", NOT \b: filenames separate words with underscores, and \b does not fire
# between "_" and a letter, so `_Grantee_` and `Fellowsv2` both survived a \b-based version.
_VARIANT = re.compile(
    r"(?<![a-z0-9])(final|draft|clean|copy of|grantee|revised|updated|signed|shared|new|old"
    r"|\d{1,2}[-_.]\d{1,2}[-_.]\d{2,4})(?![a-z0-9])"
    r"|v\d+(?![a-z0-9])"          # "…Fellowsv2" — a version suffix welded to the previous word
    r"|\(\d+\)", re.I)


def _family(name: str) -> str:
    """Key that collapses drafts of ONE document: variant words, dates, copy markers and the
    double extension of a Word file exported to PDF all fall away. Both
    `AOF Full Progress Report_2026_Avanti Fellows.docx.pdf` and
    `AOF Full Progress Report_2026_Grantee_Avanti Fellowsv2.docx` land on the same key."""
    n = re.sub(r"\.(pdf|docx?|xlsx?|pptx?|csv)$", "", name or "", flags=re.I)
    n = re.sub(r"\.(docx?|xlsx?|pptx?)$", "", n, flags=re.I)      # "…docx.pdf" leaves "…docx"
    n = _VARIANT.sub(" ", n)
    return re.sub(r"[^a-z0-9]+", "", n.lower())


def _variant_rank(r: dict) -> tuple:
    """Which copy of a document to keep: a PDF over its Word original, then the newest."""
    name = r.get("filename") or ""
    return (name.lower().endswith(".pdf"), _year(name), _year(r.get("date") or ""))

GMAIL_TERMS = ('proposal OR "concept note" OR budget OR report OR utilisation OR utilization '
               'OR MoU OR memorandum OR agreement OR "grant letter" OR "award letter" '
               'OR subaward OR docusign OR signed OR certificate')
CHUNK = 12
CAP_PER_QUERY = 150
MAX_BYTES = 40 * 1024 * 1024


def _after(days: int) -> str:
    """Gmail's `after:` token. The nightly passes a few days; the backfill passes 365."""
    import datetime
    return (datetime.date.today() - datetime.timedelta(days=days)).strftime("%Y/%m/%d")


# --------------------------------------------------------------------------- CRM state
def gap_map():
    """{account: {"grants":[…], "domains":[…], "acc_id":…}} for every ACTIVE grant with a hole."""
    fields = ["proposal_link", "budget_link", "reports_link", "mou_link"]
    out: dict[str, dict] = {}
    import grant_funnel
    fz = grant_funnel.funnel()
    for g in webdb.rows("grants"):
        if str(g.get("archived") or "").strip() or not grant_funnel.is_committed(g.get("status"), fz):
            continue
        missing = [f for f in fields if not (g.get(f) or "").strip()]
        if not missing:
            continue
        acct = g.get("account") or ""
        out.setdefault(acct, {"grants": [], "domains": []})
        out[acct]["grants"].append({
            "grant_id": g["grant_id"], "grant_name": g.get("grant_name") or "",
            "entity": g.get("entity") or "", "period": g.get("period") or "",
            "start_date": g.get("start_date") or "", "end_date": g.get("end_date") or "",
            "missing": missing,
        })
    accounts = {(a.get("account_name") or ""): a for a in webdb.rows("accounts")}
    contacts: dict[str, set] = {}
    for c in webdb.rows("contacts"):
        acct = c.get("account") or ""
        if acct not in out:
            continue
        for e in [c.get("primary_email") or ""] + (c.get("other_emails") or "").replace(";", ",").split(","):
            e = e.strip().lower()
            if "@" in e:
                d = e.split("@")[-1]
                if d and d not in OUR_DOMAINS and d not in FREE_MAIL:
                    contacts.setdefault(acct, set()).add(d)
    for acct, v in out.items():
        doms = set(contacts.get(acct, set()))
        d = ((accounts.get(acct) or {}).get("domain") or "").strip().lower()
        d = d.replace("https://", "").replace("http://", "").strip("/")
        if d and d not in FREE_MAIL:
            doms.add(d)
        v["domains"] = sorted(doms)
        v["acc_id"] = (accounts.get(acct) or {}).get("account_id") or ""
    return out


def _norm(s: str) -> str:
    s = re.sub(r"\.(pdf|docx?|xlsx?|pptx?|csv)$", "", s or "", flags=re.I)
    s = re.sub(r"\((\d+)\)", " ", s)          # "foo (1)" and "foo" are the same document
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def filed_names_by_donor() -> dict[str, set[str]]:
    """{acc_id: {normalised filenames}} in ONE pass over donor_files.

    Was a per-account helper that re-read the whole table each time it was called: 28 gapped
    donors × 6,749 rows is 189k dicts materialised, which is what killed the run on the VM before
    it printed a single line of plan.

    Keyed on `acc_id`, NOT on the donor's name — see `_files_by_account`."""
    out: dict[str, set[str]] = {}
    for f in webdb.rows("donor_files"):
        out.setdefault(_acc_of(f), set()).add(_norm(f.get("name") or ""))
    return out


def _acc_of(f: dict) -> str:
    """The account a donor_files row belongs to. `acc_id` is the real answer; `donor` holds a NAME
    and a name is a display value that changes."""
    return (f.get("acc_id") or "").strip() or (f.get("donor") or "").strip()


def _files_by_account(rows) -> dict[str, list]:
    """donor_files grouped by account, for joining against `gap_map()`.

    On `acc_id`, because joining on the donor NAME breaks the moment an account is renamed — and
    merging two accounts renames one. Merging one donor's two accounts (2026-08-11) rewrote `acc_id` on
    all 176 rows and left `donor` reading the old combined name, a name that then matched no
    account: the donor silently stopped producing link candidates, and gather stopped recognising its
    own uploads as already-in-Drive. Every row on prod has an `acc_id`; the name is a fallback for
    a row that somehow doesn't."""
    out: dict[str, list] = {}
    for f in rows:
        out.setdefault(_acc_of(f), []).append(f)
    return out


def _year(s: str) -> int:
    # Digit-anchored, or "V.120521" (12 May 2021) reads as the year 2052. This function ranks link
    # candidates AND picks the year folder a gathered document is filed into, so an invented year
    # both promotes a stale document and files it under a folder no one will look in.
    m = re.findall(r"(?<!\d)(20\d{2})(?!\d)", s or "")
    return max(int(y) for y in m) if m else 0


# A period in the name: 2026, FY26, FY 25-26. Two-digit FYs are common enough in this corpus
# ("WIP budget acme FY25-26") that _year() alone would read them as undated.
DATED = re.compile(r"(?<!\d)20\d{2}(?!\d)|" + _w(r"fy ?\d{2}")
                   + r"|(?<![0-9])\d{2}-\d{2}(?![0-9])", re.I)


# A folder an importer wrote, rather than one a person chose. `refresh_live` files what it pulls
# from email into `<donor>/_From email/<year>/`, so that path says when the document ARRIVED and
# nothing about what it is — whereas `/Example Foundation/FY 26-27/` is a filing decision a human
# made, and is evidence. The judge is told which it is looking at.
_TOOL_FILED = re.compile(r"/_from email(/|$)", re.I)


def _jkey(r: dict) -> str:
    """Cache key for a verdict. The verdict is a CHOICE between this field's candidates, so the
    key has to cover the whole set — add a document to the folder and the choice is a new one."""
    ids = ",".join(sorted((c["file"] or {}).get("file_id") or ""
                          for c in [r] + list(r.get("_runners_up") or [])))
    return f"{r['grant_id']}|{r['field']}|{ids}"


def _is_blank_form(name: str) -> bool:
    """A blank template, by name alone — the gather screen's cheap gate, applied to an email
    attachment before anything has read it. The LINK side does not use this: there the document
    has been read, and `judge()` decides from its contents with the name as one input.

    "format" only counts when the name carries no period, because a document written in the
    donor's format is a real document (`Acme Proposal FY26-27 Acme Format Mar 2026.xlsx`).
    """
    return bool(TEMPLATE.search(name)
                or (FORMAT.search(name) and not DATED.search(name)))


# --------------------------------------------------------------------------- 1. gather
def _attachments(payload):
    out = []

    def walk(p):
        if p.get("filename"):
            out.append(p)
        for c in p.get("parts", []) or []:
            walk(c)
    walk(payload or {})
    return out


def _msg_domains(h) -> set[str]:
    addrs = " ".join(filter(None, [header(h, "From"), header(h, "To"), header(h, "Cc")]))
    return {m.lower() for m in re.findall(r"@([A-Za-z0-9.\-]+)", addrs)}


def scan_mailbox(label: str, token: str, gaps: dict, after: str, verbose=True) -> list[dict]:
    """Every document attachment on a thread with a gapped donor. No type, no field, no grant —
    the loose net. One query per (mailbox × donor) would be 525 searches, so donor domains are
    OR-ed into chunks and each hit is mapped back to a donor from the message's own addresses."""
    svc = service_from_user_token(token)
    dom2acct: dict[str, set] = {}
    for acct, v in gaps.items():
        for d in v["domains"]:
            dom2acct.setdefault(d, set()).add(acct)
    names = {acct: re.compile(re.escape(acct.split("(")[0].strip()), re.I) for acct in gaps}
    domains = sorted(dom2acct)
    queries = [f"has:attachment after:{after} ("
               + " OR ".join(f"from:{d} OR to:{d} OR cc:{d}" for d in domains[i:i + CHUNK])
               + f") ({GMAIL_TERMS})" for i in range(0, len(domains), CHUNK)]
    # A completed DocuSign envelope comes from docusign.net and never carries the donor's domain.
    queries.append(f"has:attachment after:{after} (from:docusign.net OR from:docusign.com)")

    seen, hits = set(), []
    for qi, q in enumerate(queries, 1):
        tok, n = None, 0
        while n < CAP_PER_QUERY:
            try:
                res = svc.users().messages().list(userId="me", q=q,
                                                  maxResults=min(50, CAP_PER_QUERY - n),
                                                  pageToken=tok).execute()
            except Exception as e:
                print(f"  [{label}] query {qi} list failed: {type(e).__name__}: {e}", flush=True)
                break
            ids = res.get("messages", [])
            if not ids:
                break
            for m in ids:
                n += 1
                if m["id"] in seen:
                    continue
                seen.add(m["id"])
                try:
                    full = svc.users().messages().get(userId="me", id=m["id"], format="full").execute()
                except Exception as e:
                    print(f"  [{label}] get failed: {type(e).__name__}", flush=True)
                    continue
                h = full.get("payload", {}).get("headers", [])
                subject = header(h, "Subject") or ""
                mdoms = _msg_domains(h)
                accts = sorted({a for d in (mdoms & set(dom2acct)) for a in dom2acct[d]})
                via = "domain"
                if not accts and any(d in " ".join(mdoms) for d in DOCUSIGN):
                    accts = sorted(a for a, rx in names.items() if rx.search(subject))
                    via = "docusign-subject"
                if not accts:
                    continue
                for p in _attachments(full.get("payload")):
                    fn = p.get("filename") or ""
                    if not fn or JUNK.search(fn) or not DOCISH.search(fn):
                        continue
                    hits.append({
                        "mailbox": label, "msg_id": m["id"],
                        "attachment_id": (p.get("body") or {}).get("attachmentId") or "",
                        "size": (p.get("body") or {}).get("size") or 0,
                        "mime": p.get("mimeType") or "application/octet-stream",
                        "filename": fn, "accounts": accts, "matched_via": via,
                        "date": header(h, "Date") or "", "subject": subject,
                        "from": header(h, "From") or "",
                    })
            tok = res.get("nextPageToken")
            if not tok:
                break
        if verbose:
            print(f"  [{label}] query {qi}/{len(queries)}: {n} scanned, {len(hits)} attachment(s)",
                  flush=True)
    return hits


def gather_plan(hits: list[dict], gaps: dict) -> tuple[list[dict], list[dict]]:
    """What to file: one row per NEW document per donor. The only judgements here are 'is this a
    document', 'is it already in Drive', and 'have I seen this exact name already'."""
    already = filed_names_by_donor()
    todo, skip = [], []
    best: dict[tuple, dict] = {}
    for h in hits:
        name = h["filename"]
        # Re-applied here, not just in scan_mailbox: the scan is cached to disk and replayed, so
        # this is the gate that actually protects the upload list.
        if JUNK.search(name) or not DOCISH.search(name):
            skip.append({**h, "skip": "not a document"}); continue
        if int(h.get("size") or 0) > MAX_BYTES:
            skip.append({**h, "skip": f"too large ({int(h['size'])//1024//1024}MB)"}); continue
        # A thread can name two donors; file it under each, since Drive is per-donor.
        for acct in h["accounts"]:
            if acct not in gaps:
                continue
            if _norm(name) in already.get(gaps[acct].get("acc_id") or acct, set()):
                skip.append({**h, "account": acct, "skip": "already in Drive"}); continue
            key = (acct, _norm(name))
            cur = best.get(key)
            rank = (name.lower().endswith(".pdf"), _year(h["date"]))   # a PDF over its .docx twin
            if not cur or rank > cur["_rank"]:
                if cur:
                    skip.append({**cur, "skip": "same document from another mailbox"})
                best[key] = {**h, "account": acct, "acc_id": gaps[acct].get("acc_id", ""),
                             "_rank": rank}
            else:
                skip.append({**h, "account": acct, "skip": "same document from another mailbox"})
    todo = [{k: v for k, v in r.items() if k != "_rank"} for r in best.values()]
    todo.sort(key=lambda r: (r["account"], r["filename"]))
    return todo, skip


# --------------------------------------------------------------------------- 2. screen
# Never upload these into a donor's folder, whatever a classifier thinks. Staff pay, personal
# identity documents, student/parent consent and our own internal finance and governance have no
# business in a folder shared per-donor. A 365-day gather planned to copy five named payslips and
# two increment letters into donor folders; that is what this gate exists for, and it is
# deterministic on purpose — an LLM misfire on this class is not recoverable once the file is up.
RISKY_NAME = re.compile(
    r"payslip|pay ?slip|salary|increment letter|offer letter|appointment letter|relieving|"
    r"form ?16|aadhaar|aadhar|\bpan card\b|passport|bank statement|cancelled cheque|"
    r"consent form|medical|insurance card|"
    r"financial statement|tax return|form ?990|\bitr\b|audit report|"
    r"board (meeting|agenda|minutes|packet)|conflict of interest|bylaws|trust deed", re.I)
# The same test against the document's own text, because a payslip is often named "10026_Avanti.pdf".
RISKY_TEXT = re.compile(
    r"payslip|pay ?slip|net pay|gross salary|basic salary|provident fund|\buan\b|"
    r"income tax return|form ?16|aadhaar|permanent account number|"
    r"conflict of interest|minutes of the meeting of the board", re.I)

# Only donor PAPERWORK gets uploaded. Every other type the classifier can return — photos,
# invoices, receipts, due diligence, beneficiary records — may be a perfectly good file, but it
# is not what this sweep is for and it is not what a donor folder needs from a mailbox.
KEEP_TYPES = set(TYPE_TO_FIELD) | {"Request Letters"}


def _extract_local(data: bytes, mime: str, name: str) -> str:
    """First few pages of text from the attachment's own bytes.

    The donor-files extractor (reorg/file-dumps/single_donor_dump.extract_text) reads by Drive file id,
    which is no use before the upload — and reorg/ is gitignored, so it cannot be changed from
    here. This is the same approach on bytes: pdfminer for PDFs (pdftotext is a system binary and
    is absent on the VM), python-docx for Word. Anything else returns '' and is judged on its
    name alone.
    """
    try:
        low = (name or "").lower()
        if mime == "application/pdf" or low.endswith(".pdf"):
            import tempfile
            from pdfminer.high_level import extract_text as _pdfminer
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as t:
                t.write(data); path = t.name
            try:
                return (_pdfminer(path, maxpages=3) or "")[:6000]
            finally:
                os.unlink(path)
        if low.endswith((".docx", ".doc")) or mime.endswith("wordprocessingml.document"):
            import docx
            d = docx.Document(io.BytesIO(data))
            return "\n".join(p.text for p in d.paragraphs if p.text.strip())[:6000]
    except Exception as e:
        print(f"     (could not read {name[:40]}: {type(e).__name__})")
    return ""


def _classify_batch(batch: list[dict]) -> dict[str, str]:
    """Type each candidate with the DONOR-FILES classifier — its prompt, its 18-type vocabulary,
    its parser. Reused rather than reinvented so a file typed here and the same file typed later
    by the hourly job cannot disagree."""
    import json as _json
    import llm_utils
    import donor_file_llm_type as C
    payload = [{"id": str(i), "name": r["filename"], "path": "(email attachment)",
                "mime": r.get("mime") or "", "donor": r.get("account") or "",
                "description": (r.get("_text") or "")[:400]}
               for i, r in enumerate(batch)]
    raw = llm_utils.llm_complete(C.SYSTEM, _json.dumps(payload, ensure_ascii=False),
                                 max_tokens=90 * len(batch) + 200)
    txt = raw.strip()
    if txt.startswith("```"):
        txt = txt.split("```")[1].lstrip("json").strip()
    a, b = txt.find("["), txt.rfind("]")
    if a < 0 or b < 0:
        raise ValueError(f"no JSON array in model reply: {raw[:160]!r}")
    recs = C._parse_records(txt[a:b + 1])
    # Match on the id we sent; fall back to POSITION for anything that doesn't line up. The prompt
    # asks for "one object per input document, same order", and _parse_records salvages a malformed
    # array object-by-object, so a batch can come back with renamed or missing ids. Keying on id
    # alone left 56 of 602 documents with no verdict, and they were then refused as if the
    # classifier had rejected them — a silent miss dressed up as a decision.
    out: dict[str, str] = {}
    unmatched = []
    for pos, rec in enumerate(recs):
        rid = str(rec.get("id", ""))
        if rid.isdigit() and int(rid) < len(batch):
            out[rid] = rec.get("type") or ""
        else:
            unmatched.append((pos, rec))
    free = [str(i) for i in range(len(batch)) if str(i) not in out]
    for (pos, rec), slot in zip(unmatched, free):
        out[slot] = rec.get("type") or ""
    if len(out) < len(batch):
        print(f"     ({len(batch) - len(out)} of {len(batch)} came back without a verdict — "
              f"they stay unscreened and are retried next run)", flush=True)
    return out


RISKY_SENTINELS = ("(risky by name)", "(risky by content)")


def _decide(r: dict, data: bytes | None, t: str, kept: list, dropped: list,
            by_hash: set, by_family: dict) -> bool:
    """Everything that happens AFTER a document has a type. Shared by the freshly-classified path
    and the cached path, because a cached verdict must face exactly the same gates — when it
    didn't, the template and duplicate rules were silently skipped for every cached row.

    Returns True when the row was added to `kept` (the caller then spills its bytes).
    """
    if t not in KEEP_TYPES:
        dropped.append({**r, "drop": f"not donor paperwork (typed '{t or '?'}')"})
        return False
    # A blank funder template is not the document. The classifier types it by what it IS
    # structurally — a report template really is shaped like a report — so this is a name test,
    # applied after typing rather than before it.
    if _is_blank_form(r["filename"]):
        dropped.append({**r, "drop": f"blank template (typed '{t}')"})
        return False
    if DRAFTY.search(r["filename"]):
        dropped.append({**r, "drop": f"draft (typed '{t}')"})
        return False
    # Internal strategy/board material is filed, but to its OWN folder — never a donor's, and
    # never linkable to a grant (it lands outside every donor root, so refresh_live won't index
    # it into donor_files at all, which is the guarantee that it cannot be linked later).
    if INTERNAL.search(r["filename"]):
        r["_internal"] = True
    # Same document, different draft. Ten near-identical "AOF Full Progress Report" variants
    # survived an earlier pass — _Grantee_, v2, .docx and .docx.pdf of each — because their
    # normalised NAMES differ. Identical bytes catch exact copies (only available when we have
    # just downloaded the file); the document family catches the drafts.
    if data is not None:
        digest = hashlib.md5(data).hexdigest()
        if digest in by_hash:
            dropped.append({**r, "drop": "identical bytes to one already kept"})
            return False
        by_hash.add(digest)
    fam = (r["account"], _family(r["filename"]))
    prev = by_family.get(fam)
    if prev is not None:
        keep_new = _variant_rank(r) > _variant_rank(prev)
        loser, winner = (prev, r) if keep_new else (r, prev)
        dropped.append({**loser, "drop": f"same document as '{winner['filename'][:44]}'"})
        if not keep_new:
            return False
        kept.remove(prev)
        if prev.get("_path"):
            try:
                os.unlink(prev["_path"])
            except OSError:
                pass
    by_family[fam] = r
    kept.append(r)
    return True


def screen(rows: list[dict], batch_size: int = 8) -> tuple[list[dict], list[dict]]:
    """Download each candidate, read it, and decide whether it may be uploaded at all.

    Order matters: the name gate first (free), then the document's own text (catches a payslip
    named `10026_Avanti.pdf`), and only then the classifier.

    Chunked deliberately. The first version downloaded all 602 candidates and held every one in
    memory before classifying any — roughly a gigabyte on a box with 969MB, and it died mid-run
    with nothing to show. Now at most `batch_size` documents are in memory at once, and a survivor's
    bytes go to a temp file so the upload does not have to fetch it a second time.
    """
    import tempfile
    by_hash: set[str] = set()          # identical bytes
    by_family: dict[tuple, dict] = {}  # (donor, document family) -> the best copy so far
    verdicts: dict[str, str] = {}
    if os.path.exists(SCREEN_CACHE):
        try:
            verdicts = json.load(open(SCREEN_CACHE))
        except Exception:
            verdicts = {}
    kept, dropped = [], []
    gmail: dict[str, object] = {}
    done = 0
    for i in range(0, len(rows), batch_size):
        batch: list[dict] = []
        for r in rows[i:i + batch_size]:
            done += 1
            # The cache exists to skip the DOWNLOAD and the LLM call, never the judgement. An
            # earlier version let a cached row jump straight to "kept", which silently bypassed
            # the template gate and the duplicate checks — the fixes for those looked like they
            # had done nothing, because every row was being served from cache.
            cached = verdicts.get(_vkey(r))
            if cached in RISKY_SENTINELS:
                dropped.append({**r, "drop": f"risky by {cached.strip('()').split()[-1]} "
                                             f"(personal / internal)"}); continue
            if cached:                                # a real type: still has to pass the gates
                r["screen_type"] = cached
                r["_needs_fetch"] = True              # bytes weren't kept; fetch at upload time
                _decide(r, None, cached, kept, dropped, by_hash, by_family)
                continue
            # cached == "" is not a verdict — it is the old id-matching bug. Re-read the document.
            if RISKY_NAME.search(r["filename"]):
                verdicts[_vkey(r)] = "(risky by name)"
                dropped.append({**r, "drop": "risky by name (personal / internal)"}); continue
            if r["mailbox"] not in gmail:
                gmail[r["mailbox"]] = service_from_user_token(f"tokens/token_{r['mailbox']}.json")
            try:
                att = gmail[r["mailbox"]].users().messages().attachments().get(
                    userId="me", messageId=r["msg_id"], id=r["attachment_id"]).execute()
                data = base64.urlsafe_b64decode(att["data"])
            except Exception as e:
                dropped.append({**r, "drop": f"download failed ({type(e).__name__})"}); continue
            text = _extract_local(data, r.get("mime") or "", r["filename"])
            if RISKY_TEXT.search(text[:4000]):
                verdicts[_vkey(r)] = "(risky by content)"
                dropped.append({**r, "drop": "risky by content (personal / internal)"}); continue
            r["_text"] = text
            batch.append((r, data))
        if not batch:
            continue
        try:
            types = _classify_batch([b[0] for b in batch])
        except Exception as e:
            print(f"  !! classify batch {i // batch_size + 1} failed "
                  f"({type(e).__name__}: {e}) — those files are left for a later run", flush=True)
            continue
        for j, (r, data) in enumerate(batch):
            if str(j) not in types:
                # No verdict came back for this one. NOT cached and NOT refused — an absent
                # answer is not a "no", and caching it would make the miss permanent.
                dropped.append({**r, "drop": "no verdict yet (retried next run)"})
                continue
            t = types[str(j)]
            r["screen_type"] = t
            verdicts[_vkey(r)] = t
            if not _decide(r, data, t, kept, dropped, by_hash, by_family):
                continue
            # Spill to disk rather than keeping bytes on the row: a survivor may wait a long
            # time before the upload reaches it, and holding hundreds of these is what OOMed.
            fd, path = tempfile.mkstemp(prefix="docsweep_")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            r["_path"] = path        # _decide already put the row in `kept`
        del batch
        json.dump(verdicts, open(SCREEN_CACHE, "w"))     # survive a crash mid-run
        print(f"  screened {done}/{len(rows)} — {len(kept)} kept", flush=True)
    return kept, dropped


# --------------------------------------------------------------------------- Drive
def drive():
    creds = service_account.Credentials.from_service_account_file(
        secret_path("service_account.json"), scopes=DRIVE_SCOPES)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _folder(svc, parent: str, name: str) -> str:
    q = f"'{parent}' in parents and name = \"{name}\" and trashed=false"
    got = svc.files().list(q=q, fields="files(id)", supportsAllDrives=True,
                           includeItemsFromAllDrives=True).execute().get("files", [])
    if got:
        return got[0]["id"]
    return svc.files().create(
        body={"name": name, "mimeType": "application/vnd.google-apps.folder", "parents": [parent]},
        fields="id", supportsAllDrives=True).execute()["id"]


def strategy_folder(svc) -> str:
    """`Strategy & Board (from email)/<year>` at the root of the Fundraising shared drive.

    Avanti's own strategy and board documents come in on funder threads but belong to us, not to
    any donor. Filing them here keeps them out of donor folders and — because this sits outside
    every drive_config.donor_roots() folder — out of donor_files, so nothing can later link one to
    a grant as if it were the donor's paperwork.
    """
    root = os.environ.get("AVANTI_DOC_SWEEP_STRATEGY_ROOT") or drive_config.FUNDRAISING
    return _folder(svc, root, "Strategy & Board (from email)")


def target_folder(svc, row: dict) -> tuple[str | None, str]:
    """(year folder, staging folder). A staging area on purpose: these arrived from a mailbox and
    nobody has filed them by hand, so dropping them into the donor's curated sections would hide
    that. `reports_link` points at the staging folder, which is where the reports accumulate."""
    year = str(_year(row["date"]) or _year(row["filename"]) or "undated")
    if row.get("_internal"):
        staging = strategy_folder(svc)          # ours, not the donor's
        return _folder(svc, staging, year), staging
    root = drive_config.donor_roots().get(row.get("acc_id") or "")
    if not root:
        return None, ""
    staging = _folder(svc, root, STAGING)
    return _folder(svc, staging, year), staging


def existing_in_folder(svc, folder_id: str) -> set[str]:
    """Normalised names already in the staging folder. donor_files is not enough on its own:
    a file is invisible there until refresh_live's next hourly tick, so two gathers in one hour
    would upload the same attachment twice. Drive is the only authority for what is already up."""
    out, tok = set(), None
    while True:
        res = svc.files().list(q=f"'{folder_id}' in parents and trashed=false",
                              fields="nextPageToken,files(name)", pageSize=200, pageToken=tok,
                              supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        for f in res.get("files", []):
            out.add(_norm(f.get("name") or ""))
        tok = res.get("nextPageToken")
        if not tok:
            return out


def gather_apply(rows: list[dict], user: str) -> int:
    """Upload each new document into <donor>/_From email/<year>. Deliberately writes NOTHING to
    the CRM: refresh_live.py is the single writer of donor_files, and it will index, describe and
    (via donor_file_llm_type) type these on its next hourly run."""
    svc = drive()
    gmail: dict[str, object] = {}
    seen_hash: set[str] = set()
    folder_names: dict[str, set] = {}
    filed = skipped = 0
    for r in rows:
        if r["mailbox"] not in gmail:
            gmail[r["mailbox"]] = service_from_user_token(f"tokens/token_{r['mailbox']}.json")
        folder, staging = target_folder(svc, r)
        if not folder:
            print(f"  !! {r['account']}: no Drive folder for {r.get('acc_id') or '(no acc_id)'}")
            continue
        if folder not in folder_names:
            folder_names[folder] = existing_in_folder(svc, folder)
        if _norm(r["filename"]) in folder_names[folder]:
            skipped += 1
            continue
        # The screen spilled each survivor's bytes to a temp file; read it back one at a time so
        # only the file being uploaded is ever in memory.
        data = None
        if r.get("_path") and os.path.exists(r["_path"]):
            with open(r["_path"], "rb") as fh:
                data = fh.read()
        if data is None:                     # not screened (shouldn't happen) — fetch it now
            try:
                att = gmail[r["mailbox"]].users().messages().attachments().get(
                    userId="me", messageId=r["msg_id"], id=r["attachment_id"]).execute()
                data = base64.urlsafe_b64decode(att["data"])
            except Exception as e:
                print(f"  !! {r['filename'][:50]}: download failed ({type(e).__name__})")
                continue
        h = hashlib.md5(data).hexdigest()
        if h in seen_hash:
            print(f"  = {r['filename'][:50]}: byte-identical to one filed this run")
            continue
        seen_hash.add(h)
        try:
            svc.files().create(
                body={"name": r["filename"], "parents": [folder]},
                media_body=MediaIoBaseUpload(io.BytesIO(data), mimetype=r["mime"], resumable=False),
                fields="id", supportsAllDrives=True).execute()
        except Exception as e:
            print(f"  !! {r['filename'][:50]}: upload failed ({type(e).__name__}: {e})")
            continue
        folder_names[folder].add(_norm(r["filename"]))
        if r.get("_path"):
            try:
                os.unlink(r["_path"])          # the bytes are in Drive now
            except OSError:
                pass
        filed += 1
        print(f"  + {r['account'][:28]:<28} {r['filename'][:52]}")
    print(f"\nfiled {filed} document(s) into Drive"
          f"{f', {skipped} already there' if skipped else ''}")
    if filed:
        print("  → the hourly donor-files sync will index, describe and type them; "
              "run --link after that")
    return filed


# --------------------------------------------------------------------------- link
def field_for(row: dict) -> str:
    """The grant field a CLASSIFIED file can fill, from its llm_type. 'Proposal & Budget' is one
    type covering both asks and costings (the classifier merged them because they are the same
    act), so the file's own shape decides: a spreadsheet is the budget, anything else the
    proposal."""
    t = (row.get("llm_type") or "").strip()
    field = TYPE_TO_FIELD.get(t, "")
    # Test the name and the mime SEPARATELY: joining them moved the "$" anchor off the end of
    # the filename, so "Budget.xlsx" never matched and every budget filed as a proposal.
    if field == "proposal_link" and (SPREADSHEET.search(row.get("name") or "")
                                     or SPREADSHEET.search(row.get("mime") or "")):
        return "budget_link"
    return field


def pick_grant(row: dict, grants: list[dict], field: str) -> dict | None:
    """Which of the donor's gapped grants? One → that one. Several → the file must name it or fall
    inside exactly one term. Anything else is a guess, and a guess writes a wrong document onto a
    real grant."""
    cands = [g for g in grants if field in g["missing"]]
    if not cands:
        return None
    if len(cands) == 1:
        return {**cands[0], "why": "only gapped grant on this donor"}
    text = f"{row.get('name', '')} {row.get('description', '')}".lower()
    named = [g for g in cands
             if g["grant_name"] and any(w in text for w in
                                        [w for w in re.split(r"[^a-z0-9]+", g["grant_name"].lower())
                                         if len(w) > 4])]
    if len(named) == 1:
        return {**named[0], "why": "grant named in the document"}
    y = _year(row.get("fy") or "") or _year(row.get("name") or "")
    if y:
        in_term = [g for g in (named or cands)
                   if (not g["start_date"] or _year(g["start_date"]) <= y)
                   and (not g["end_date"] or y <= _year(g["end_date"]))]
        if len(in_term) == 1:
            return {**in_term[0], "why": f"only grant whose term covers {y}"}
    return None


def link_url(field: str, row: dict, folder_url: str) -> str:
    """reports_link is a FOLDER field — 45 of the 49 grants that have one point at a folder,
    because a grant accumulates reports for years and a link to one quarter is wrong by the next.
    Every other field links the document itself."""
    return folder_url if field == "reports_link" else (row.get("drive_url") or "")


def link_plan(gaps: dict) -> tuple[list[dict], list[dict]]:
    """Read CLASSIFIED donor_files and propose one link per (grant, field)."""
    by_account = _files_by_account(
        f for f in webdb.rows("donor_files")
        if (f.get("review_status") or "").strip().lower() not in ("rejected", "duplicate"))
    todo, skip = [], []
    never = {(g, f): why for g, f, why in org_config.get("doc_sweep_never_link", [])} | NEVER_LINK
    for acct, v in gaps.items():
        best: dict[str, dict] = {}
        for f in by_account.get(v.get("acc_id") or acct, []):
            field = field_for(f)
            if not field:
                continue
            g = pick_grant(f, v["grants"], field)
            if not g:
                continue
            held = never.get((g["grant_id"], field))
            if held:
                skip.append({"grant_id": g["grant_id"], "field": field, "file": f,
                             "skip": f"held: {held}"})
                continue
            key = f"{g['grant_id']}|{field}"
            # Latest year wins, then a high-confidence type over a hedged one. This orders the
            # candidates; it does not choose between them — `judge()` does that, after reading.
            rank = (_year(f.get("fy") or "") or _year(f.get("name") or ""),
                    (f.get("llm_confidence") or "") == "high",
                    (f.get("name") or "").lower().endswith(".pdf"))
            best.setdefault(key, []).append(
                {"grant_id": g["grant_id"], "grant_name": g["grant_name"], "account": acct,
                 "field": field, "file": f, "why": g["why"], "_rank": rank,
                 "start_date": g["start_date"], "end_date": g["end_date"]})
        for key, cands in best.items():
            # `reports_link` stores the chosen document's PARENT FOLDER, so the folder is the
            # value — and `_From email/<year>/` is an importer's inbox, not a reporting folder.
            # Deterministic rather than left to the judge: it is a fact about what gets written,
            # and the model flapped between a monthly update in the inbox and one in the team's
            # own folder. Only applied when a person-filed candidate actually exists.
            if key.endswith("|reports_link"):
                filed = [c for c in cands
                         if not _TOOL_FILED.search((c["file"].get("orig_path") or ""))]
                if filed:
                    for c in cands:
                        if c not in filed:
                            skip.append({**{k: v for k, v in c.items() if k != "_rank"},
                                         "skip": "in the importer's inbox folder, not a "
                                                 "reporting folder"})
                    cands = filed
            cands.sort(key=lambda r: r["_rank"], reverse=True)
            todo.append({k: val for k, val in cands[0].items() if k != "_rank"})
            todo[-1]["_runners_up"] = [{k: val for k, val in c.items() if k != "_rank"}
                                       for c in cands[1:]]
    todo.sort(key=lambda r: (r["account"], r["grant_id"], r["field"]))
    return todo, skip


JUDGE_SYSTEM = """You decide whether a document may be linked onto a grant record as that grant's
proposal, budget, report or signed agreement. A wrong link is worse than an empty field: the
fundraising team reads a linked document as the current, executed one.

You are given, for each candidate, THREE independent kinds of evidence. Weigh them together —
none of them alone decides.

1. CONTENT — a description written by a reader who had the document open. This is the primary
   evidence for what the document IS: a draft, a blank form, an executed agreement, a report.
2. FOLDER — where the document sits. Strong evidence, and evidence about period: a person put it
   there. `filed_by` tells you who: "person" means a human chose the folder and it outranks the
   filename; "tool" means an importer dropped it in a dated inbox folder and it says little
   beyond arrival date.
3. NAME — one signal, never authority. Filenames lie in both directions: "Final" and "Signed"
   appear on drafts, and a genuinely executed agreement is often named nothing at all.

What each field is for — judge against THIS, not against some ideal document:
- `reports_link` — the grant's REPORTING FOLDER. What gets stored is the folder the chosen
  document sits in, not the document, because a grant accumulates reports for years. So any
  genuine report, impact assessment, utilisation certificate or monthly update from inside the
  grant's term identifies the right folder and is a good choice. It does not have to be a
  comprehensive or final annual report.
- `proposal_link` — the ask put to this donor. `budget_link` — its costing, a plan with numbers.
  Either need only fall INSIDE the grant's term; a proposal for one year of a multi-year grant is
  the proposal. A plan for the grant's period is a proposal or budget, not a mismatch.
- `mou_link` — the executed agreement, and the one field that must cover the grant's WHOLE term.

Refuse (link=false) when:
- the content says draft, unsigned, redline, "for review", or a version still in negotiation;
- the content says blank template, format, proforma — a form to be filled in, not a filled one;
- it is an agreement (field mou_link) that does not cover the grant's whole term. An agreement a
  year out is a different contract, not a near miss. Amendments, addenda and termination letters
  are not the agreement;
- the three kinds of evidence disagree and nothing resolves it;
- you are unsure about what the document IS. Being unsure is a refusal.

Do NOT refuse merely because a better document might exist elsewhere, or because the candidate
covers only part of the grant's period. You are choosing among these candidates, not against an
ideal one; for every field except `mou_link`, part of the period is enough.

Require corroboration: link=true only when the content supports it AND at least one of folder or
name agrees. Reports, proposals and budgets are documents OF a period inside the grant, so they
need only fall within the term — only an agreement must span it.

You see ALL the candidates for one field at once. Compare them and choose at most ONE. Documents
in the same folder are the same kind of document: if that folder is a drafting folder, none of
them is the executed version, however the individual files are named.

When more than one candidate is acceptable, prefer the one that IS the field's document most
directly — a "CSR Project Proposal" over a need-assessment note that supports a proposal, a
finalised report over an earlier version of it — and then the one covering the later period.

Reply with one JSON object, no prose. `choice` is the id of the document to link, or null for
none of them:
{"choice":"0"|null,"reason":"<15 words or fewer>"}"""


def _judge_field(item: dict, cap: int = 6) -> dict:
    """Ask the model to choose between the candidates for ONE (grant, field), or refuse them all.

    One comparative call, not one call per candidate. Judged separately, the model refused
    `9. CB Ext. v3 …` because its folder was "Draft reports by CSR Box" and then approved
    `CB Ext. v2 …` out of that same folder — a contradiction it cannot make when it is shown both
    at once and asked to pick one.
    """
    import json as _json
    import llm_utils
    cands = _candidates(item)[:cap]
    docs = []
    for i, r in enumerate(cands):
        f = r["file"]
        path = f.get("orig_path") or ""
        docs.append({"id": str(i), "content": (f.get("description") or "")[:600],
                     "typed_as": f.get("llm_type") or "", "folder": path,
                     "filed_by": "tool" if _TOOL_FILED.search(path) else "person",
                     "name": f.get("name") or ""})
    payload = {"field": item["field"],
               "grant": {"name": item.get("grant_name") or "", "donor": item.get("account") or "",
                         "term": f"{item.get('start_date') or '?'} to {item.get('end_date') or '?'}"},
               "candidates": docs}
    raw = llm_utils.llm_complete(JUDGE_SYSTEM, _json.dumps(payload, ensure_ascii=False),
                                 max_tokens=200)
    txt = raw.strip()
    if txt.startswith("```"):
        txt = txt.split("```")[1].lstrip("json").strip()
    a, b = txt.find("{"), txt.rfind("}")
    if a < 0 or b < 0:
        raise ValueError(f"no JSON object in model reply: {raw[:160]!r}")
    return _json.loads(txt[a:b + 1])


def _candidates(item: dict) -> list[dict]:
    return [item] + list(item.get("_runners_up") or [])


def judge(todo: list[dict], skip: list[dict]) -> list[dict]:
    """Read the documents before any of them is written onto a grant.

    The alternative — deciding from the filename — is what put `TML MOU Draft FY26-27` forward as
    a signed MoU and `UC format.pdf` forward as a report. A name is one parameter; what the
    document says and the folder a person filed it in are the other two, and the folder outranks
    the name when a person chose it.

    One call per (grant, field) with every candidate in it, so the choice is comparative and the
    runner-up gets read too — refusing after ranking would cost a grant the real document sitting
    behind a draft.
    """
    verdicts: dict[str, dict] = {}
    if os.path.exists(JUDGE_CACHE):
        try:
            verdicts = json.load(open(JUDGE_CACHE))
        except Exception:
            verdicts = {}
    approved: list[dict] = []
    for n, item in enumerate(todo, 1):
        key = _jkey(item)
        v = verdicts.get(key)
        if v is None:
            try:
                v = _judge_field(item)
            except Exception as e:
                print(f"  !! judge failed on {item['grant_id']}.{item['field']} "
                      f"({type(e).__name__}: {e}) — left for a later run", flush=True)
                skip.append({**item, "skip": "no verdict yet (retried next run)"})
                continue
            verdicts[key] = v
            json.dump(verdicts, open(JUDGE_CACHE, "w"))   # survive a crash mid-run
        if n % 10 == 0:
            print(f"  read {n}/{len(todo)}", flush=True)
        cands = _candidates(item)
        choice = v.get("choice")
        picked = None
        if choice is not None and str(choice).isdigit() and int(choice) < len(cands):
            picked = cands[int(choice)]
        reason = v.get("reason") or "?"
        for c in cands:
            if c is picked:
                continue
            skip.append({**c, "skip": f"read and refused: {reason}"})
        if picked:
            picked = {k: val for k, val in picked.items() if k != "_runners_up"}
            picked["verdict"] = reason
            approved.append(picked)
    return approved


def link_apply(rows: list[dict], user: str) -> None:
    import server                                  # deferred: heavy, and only needed to write
    svc = drive()
    linked = 0
    for r in rows:
        f = r["file"]
        folder_url = ""
        if r["field"] == "reports_link":
            try:
                meta = svc.files().get(fileId=f["file_id"], fields="parents",
                                       supportsAllDrives=True).execute()
                p = (meta.get("parents") or [None])[0]
                folder_url = f"https://drive.google.com/drive/folders/{p}" if p else ""
            except Exception as e:
                print(f"  !! {f.get('name', '')[:40]}: parent lookup failed ({type(e).__name__})")
        url = link_url(r["field"], f, folder_url)
        if not url:
            print(f"  !! {r['grant_id']}.{r['field']}: no URL to write"); continue
        cur = webdb.one("grants", "grant_id", r["grant_id"]) or {}
        if (cur.get(r["field"]) or "").strip():
            print(f"  = {r['grant_id']}.{r['field']} filled since the plan — left alone"); continue
        res = server.writeGrantFields(user, r["grant_id"], {r["field"]: url}) or {}
        if res.get("ok"):
            webdb.log("grants", r["grant_id"], "note",
                      f"{r['field']} ← {f.get('name', '')} (typed '{f.get('llm_type')}'; {r['why']})",
                      user)
            linked += 1
            print(f"  + {r['grant_id']}.{r['field']}  ready={res.get('flipped_ready')}")
        else:
            print(f"  !! {r['grant_id']}.{r['field']}: {res.get('error')}")
    print(f"\nlinked {linked}/{len(rows)} field(s)")


# --------------------------------------------------------------------------- cli
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gather", action="store_true", help="email → Drive (loose net)")
    ap.add_argument("--link", action="store_true", help="fill grant fields from the types")
    ap.add_argument("--apply", action="store_true", help="write; otherwise print the plan")
    ap.add_argument("--mailbox", action="append", default=[])
    ap.add_argument("--rescan", action="store_true", help="ignore the cached scan")
    ap.add_argument("--since-days", type=int, default=365,
                    help="how far back to search email (nightly passes a few days)")
    ap.add_argument("--limit", type=int, default=0)
    # acting user for the changelog: org config `cli_user`
    ap.add_argument("--user", default=org_config.get("cli_user", "cli") or "cli")
    args = ap.parse_args()
    stages = [s for s in ("gather", "link") if getattr(args, s)] or ["gather", "link"]

    gaps = gap_map()
    n = sum(len(g["missing"]) for v in gaps.values() for g in v["grants"])
    print(f"{n} open field(s) across {sum(len(v['grants']) for v in gaps.values())} grant(s), "
          f"{len(gaps)} donor(s)\n")

    if "gather" in stages:
        cached = {}
        if os.path.exists(STATE) and not args.rescan:
            cached = json.load(open(STATE)).get("hits_by_mailbox", {})
        labels = [f[len("token_"):-len(".json")] for f in sorted(os.listdir("tokens"))
                  if f.startswith("token_") and f.endswith(".json")]
        if args.mailbox:
            labels = [l for l in labels if l in set(args.mailbox)]
        hits_by_mailbox = dict(cached)
        for label in labels:
            if label in hits_by_mailbox and not args.rescan:
                print(f"[{label}] {len(hits_by_mailbox[label])} attachment(s) (cached)")
                continue
            t0 = time.time()
            print(f"[{label}] scanning…", flush=True)
            try:
                hits_by_mailbox[label] = scan_mailbox(label, f"tokens/token_{label}.json", gaps,
                                                     _after(args.since_days))
            except Exception as e:
                print(f"[{label}] FAILED: {type(e).__name__}: {e}", flush=True)
                hits_by_mailbox[label] = []
            print(f"[{label}] {len(hits_by_mailbox[label])} in {time.time()-t0:.0f}s\n", flush=True)
            json.dump({"hits_by_mailbox": hits_by_mailbox}, open(STATE, "w"))
        hits = [h for v in hits_by_mailbox.values() for h in v]
        todo, skipped = gather_plan(hits, gaps)
        print(f"\n=== GATHER (last {args.since_days} days): {len(todo)} new document(s) to file "
              f"({len(hits)} attachment(s) seen)\n")
        for r in todo[:60]:
            print(f"  {r['account'][:30]:<30} {r['filename'][:56]}")
        if len(todo) > 60:
            print(f"  … and {len(todo)-60} more")
        reasons: dict[str, int] = {}
        for s in skipped:
            reasons[s["skip"]] = reasons.get(s["skip"], 0) + 1
        for k, v in sorted(reasons.items(), key=lambda kv: -kv[1]):
            print(f"    {v:>4}  {k}")
        # Loose net → SCREEN → drop the risky ones → upload. The screen is what stands between a
        # donor's Drive folder and a staff payslip, so it runs on a dry run too: you see exactly
        # what would be filed and what was refused before anything is written.
        if todo:
            candidates = todo[:args.limit] if args.limit else todo
            print(f"\n  screening {len(candidates)} candidate(s): name gate, then the document's "
                  f"own text, then the donor-files classifier", flush=True)
            kept, refused = screen(candidates)
            print(f"\n=== SCREEN: {len(kept)} of {len(candidates)} are donor paperwork, safe to file\n")
            for r in kept[:40]:
                print(f"  [{r.get('screen_type', '?'):<26}] {r['account'][:24]:<24} "
                      f"{r['filename'][:44]}")
            if len(kept) > 40:
                print(f"  … and {len(kept)-40} more")
            why: dict[str, int] = {}
            for d in refused:
                why[d["drop"]] = why.get(d["drop"], 0) + 1
            if why:
                print("\n  refused by the screen:")
                for k, v in sorted(why.items(), key=lambda kv: -kv[1]):
                    print(f"    {v:>4}  {k}")
            risky = [d for d in refused if d["drop"].startswith("risky")]
            if risky:
                print(f"\n  the {len(risky)} risky one(s), never uploaded:")
                for d in risky[:15]:
                    print(f"    {d['filename'][:56]}   ({d['drop']})")
            if args.apply and kept:
                print()
                gather_apply(kept, args.user)

    if "link" in stages:
        gaps = gap_map()                     # re-read: gather/classify may have changed things
        todo, skipped = link_plan(gaps)
        print(f"\n  reading {len(todo)} candidate(s) — contents, folder, then the name", flush=True)
        todo = judge(todo, skipped)
        print(f"\n=== LINK: {len(todo)} field(s) fillable from classified files\n")
        for r in todo:
            f = r["file"]
            print(f"  {r['grant_id']:<34} {r['field']:<14} [{f.get('llm_type')}]  "
                  f"{(f.get('name') or '')[:44]}")
            print(f"     {r['account'][:34]:<34} {r['why']} — {r.get('verdict', '')}")
        # `skipped` used to be computed and thrown away, which reads as "nothing else was
        # considered". A draft or a template refused here is a field left deliberately blank —
        # the one case where someone may want to go and find the executed document by hand.
        refused: dict[str, int] = {}
        for s in skipped:
            refused[s["skip"]] = refused.get(s["skip"], 0) + 1
        if refused:
            print(f"\n  refused {sum(refused.values())}:")
            for k, n in sorted(refused.items(), key=lambda kv: -kv[1]):
                print(f"    {n:>4}  {k}")
            for s in skipped:
                if s["skip"].startswith(("held: ", "read and refused: ")):
                    print(f"      [{s['skip'][:46]:<46}] {s['field']:<14} "
                          f"{(s['file'].get('name') or '')[:40]}")
        if args.apply and todo:
            print()
            link_apply(todo, args.user)

    if not args.apply:
        print("\ndry run — add --apply to write")
    return 0


if __name__ == "__main__":
    sys.exit(main())
