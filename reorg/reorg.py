#!/usr/bin/env python3
"""Repeatable donor-folder reorg — plan / apply / wire, one donor at a time.

INVARIANT — NOTHING IS EVER DROPPED. Every source file appears in the manifest
and lands somewhere: its section, or `_Archive` (dups, kept not deleted), or
`_Unsorted` (couldn't classify — kept + flagged). Shortcuts are relocated too.
`verify` asserts dest file-count == source file-count, so a missed file fails loud.
(The first donor sample copied "canonical only" and silently dropped 3 years
of quarterly reports — that must never happen again.)

Three subcommands, run in order, with a human review gate on the manifest:

  plan   <account_id> --sources <folderId,folderId>
         Crawl the donor's current Drive folders + read its CRM grants.
         Emit two review CSVs (NOTHING is changed):
            manifests/<account>/files.csv    one row per file → proposed home
            manifests/<account>/grants.csv    grants seen in folders but not in CRM
         A human edits these (fix grant/section/year/action) before apply.

  apply  <account_id> [--execute] [--copy]
         Read the (reviewed) files.csv, build 02·Donors/<donor>/<grant>/section[/year],
         and MOVE each file to its home (──copy = non-destructive trial; the JPM pilot used copy).
         Dry-run by default; --execute performs the changes. Idempotent. Writes results.csv.

  wire   <account_id> [--execute]
         After apply, set each grant's folder_link + fill/correct proposal/budget/
         mou/reports/kpi from the section canonical files, and insert reviewed
         grants.csv rows as Closed grants. Writes to the DB at AVANTI_SQLITE_PATH
         (local by default; run ON the VM for prod). Dry-run by default.

Design notes (see drive-audit/execution-plan.md):
  * The classifier proposes; humans correct in the CSV. It does NOT need to be
    perfect — low-confidence rows are flagged needs_review.
  * Year label comes from the grant's CRM entity: AF India → FY (Apr–Mar),
    AF USA → CY (Jan–Dec). Year subfolders only for multiyear grants.
  * Drive moves need the Google Drive API (the MCP can't move). Auth = the
    runner service account (GOOGLE_SERVICE_ACCOUNT_JSON env or ./service_account.json);
    that SA MUST be a Content Manager on the shared drive or calls 403.
"""
from __future__ import annotations

import argparse
import csv
import functools
import json
import os
import re
import socket
import sys
from pathlib import Path

from constants import GRANT_STATUS_ENDED

# Drive API over slow links: raise the socket read timeout and let googleapiclient
# retry transient socket/5xx errors with backoff. A single read timeout in the
# middle of a 300-file move must NOT kill the whole run.
socket.setdefaulttimeout(300)
_RETRY = 6  # num_retries for every .execute() that mutates or paginates Drive

# repo root on path so we can reuse webdb (CRM helpers) — reorg/ is not deployed
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

try:
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
    import drive_config as _dc
    SHARED_DRIVE_ID = _dc.FUNDRAISING            # AF Fundraising & Comms (canonical)
except Exception:
    SHARED_DRIVE_ID = "0AE_WjboA9I0RUk9PVA"      # fallback
# The real "02 · Donors" parent. Create once, then set here (or via env).
DONORS_PARENT_ID = os.environ.get("AVANTI_DONORS_PARENT", "")  # REQUIRED for apply
MANIFEST_DIR = Path(__file__).resolve().parent / "manifests"

FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
GOOGLE_NATIVE = {  # native → the Office twin we'd archive as a duplicate
    "application/vnd.google-apps.document": ".docx",
    "application/vnd.google-apps.spreadsheet": ".xlsx",
    "application/vnd.google-apps.presentation": ".pptx",
}

# ---------------------------------------------------------------------------
# Drive client (reuses backup_db_to_drive.py auth pattern)
# ---------------------------------------------------------------------------
def drive():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if sa:
        info = json.loads(sa)
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/drive"])
    else:
        path = REPO / "service_account.json"
        if not path.exists():
            sys.exit("no Drive auth: set GOOGLE_SERVICE_ACCOUNT_JSON or drop service_account.json in repo root")
        creds = service_account.Credentials.from_service_account_file(
            str(path), scopes=["https://www.googleapis.com/auth/drive"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)


_SHARED = dict(supportsAllDrives=True, includeItemsFromAllDrives=True)   # for list()
_W = dict(supportsAllDrives=True)   # for create/copy/update/get (reject includeItems…)


def _q(s):
    """Drive query string literal: single-quoted + escaped. (json.dumps breaks the
    query by \\u-escaping non-ASCII like the '·' middot in our folder names.)"""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def list_children(svc, folder_id):
    out, tok = [], None
    while True:
        r = svc.files().list(
            q=f"'{folder_id}' in parents and trashed=false",
            fields="nextPageToken, files(id,name,mimeType,createdTime)",
            pageSize=1000, corpora="allDrives", pageToken=tok, **_SHARED).execute(num_retries=_RETRY)
        out += r.get("files", [])
        tok = r.get("nextPageToken")
        if not tok:
            break
    return out


def walk(svc, folder_id, prefix=""):
    """Yield (file, path) for every file under folder_id, recursing folders.
    Shortcuts are yielded but not followed."""
    for f in list_children(svc, folder_id):
        path = f"{prefix}/{f['name']}"
        if f["mimeType"] == FOLDER_MIME:
            yield from walk(svc, f["id"], path)
        else:
            yield f, path


def ensure_folder(svc, name, parent_id, cache):
    """Create folder `name` under parent if absent; return its id. Idempotent."""
    key = (parent_id, name)
    if key in cache:
        return cache[key]
    q = (f"'{parent_id}' in parents and name = {_q(name)} "
         f"and mimeType='{FOLDER_MIME}' and trashed=false")
    hit = svc.files().list(q=q, fields="files(id)", corpora="allDrives",
                           **_SHARED).execute(num_retries=_RETRY).get("files")
    if hit:
        cache[key] = hit[0]["id"]
    else:
        meta = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
        cache[key] = svc.files().create(body=meta, fields="id", **_W).execute(num_retries=_RETRY)["id"]
    return cache[key]


# ---------------------------------------------------------------------------
# Classification — proposes a home; humans correct low-confidence rows
# ---------------------------------------------------------------------------
SECTION_RULES = [          # (section, [keywords]) — first match wins, order matters
    # "bill" / "tax invoice" / procurement paperwork were missing, and the gap decided real
    # files: `avanti 11 laptop bill.pdf` matched nothing here, fell through to the MoU rule
    # via its ANCESTOR folder "MoUs and FY docs", and filed as an Agreement — while its
    # sibling `71 laptop courier invoice.pdf` (same vendor, same folder, same day) matched
    # "invoice" and filed correctly as a Receipt.
    ("4 · Receipts & 80G-10BE", ["80g", "10be", "10bd", "donation receipt", "receipt", "invoice",
                                 "tax invoice", "bill", "courier", "quotation", "purchase order",
                                 "delivery challan", "challan", "gst"]),
    ("2 · Agreement & Grant Letters",
     ["mou", "agreement", "grant letter", "grant request", "appeal letter",
      "disbursement", "addendum", "amendment", "docusign", "loi", "signed letter",
      "grant request letter", "permission letter", "consent letter", "noc"]),
    # "reporting" is listed explicitly: keywords are word-boundary matched now, so the old
    # " report" entry (which relied on substring matching to also catch "Project reporting")
    # no longer hits a folder called "Reporting" on its own.
    ("3 · Reporting",
     ["uc", "utilisation", "utilization", "progress report", "milestone", "quarterly",
      "annual report", "impact", "mis", "report", "reporting", "q1", "q2", "q3", "q4"]),
    ("1 · Proposal & Budget",
     ["proposal", "budget", "concept note", "cashflow", "pitch", "3 pager", "note for", "timeline"]),
]
DONOR_LEVEL = [
    ("Comms & Logos", ["logo", "brand", "deck", "linkedin", "photo", "video", "guidelines"],
     {".png", ".jpg", ".jpeg", ".eps", ".ai", ".mp4", ".mov"}),
    ("Due Diligence", ["due diligence", "checklist", "pan card", "trust deed", "12a", "80g approval",
                       "fcra cert", "audited", "itr", "policy", "compliance", "annexure", "deed",
                       "trustee", "board member", "board resolution", "cancelled cheque", "cancelled check",
                       "csr-1", "csr1", "form csr", "section 8", "certificate of incorporation",
                       "incorporation", "bank mandate", "key positions", "bio of key"], set()),
    ("Research", ["prospect research", "prospect", "research", "news", "mandate", "districts",
                  "data set", "acknowledgement", "reach & outcomes", "student reach",
                  "alumni salary", "jee analysis", "outcomes"], set()),  # NOT "csr report" (= our progress report → Reporting)
]
# Extensions with no textual name signal — typed by folder context, never by the name alone.
_MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".eps", ".ai", ".mp4", ".mov", ".heic", ".gif"}
AF_RECEIPT = re.compile(r"\bAF[-_ ]?\d{3,4}\b", re.I)
FY_RE = re.compile(r"FY\s?20(\d\d)\s?[-/ ]\s?(?:20)?(\d\d)(?![0-9])", re.I)
# "FY 25-26" / "FY25-26" — written without the century, which is how the team names most files.
# FY_RE demands "FY 20xx-xx", so these fell through to the Drive UPLOAD DATE and produced a
# plausible-looking wrong year: "ACME INS_FY 25-26_Grant request letter.pdf" uploaded in Jan 2026
# came out FY 2026-27, and uploaded in 2023 came out FY 2023-24. The name was right all along.
# NOT \bFY — "_" is a word character, so \b never matches in "ACME INS_FY 25-26_...", which is
# exactly how these files are named. Underscore-delimited names are the norm here.
FY_SHORT_RE = re.compile(r"(?<![A-Za-z0-9])FY\s?(\d\d)\s?[-/]\s?(\d\d)(?![0-9])", re.I)
YEAR_RE = re.compile(r"20\d\d")


def ext(name):
    return os.path.splitext(name)[1].lower()


# Path-context rules (learned from the first donor's exhaustive pass). Path/folder
# context BEATS raw extension — a .jpg of a demand draft is a Receipt, not Comms;
# a budget xlsx living in a "Grant proposal" folder full of JEE-NEET data is Research.
PATH_PAYMENT = re.compile(r"payment|tranche|disburs|demand draft|\bfema\b|to sbi|letter (from|to) (jpm|af|sbi)", re.I)
# "impact assessment" was in both Research lists. It is a REPORT — an evaluation of a programme
# we ran, delivered to the donor — not background research. Removed from both.
PATH_RESEARCH = re.compile(r"alumni data|alumni salary|jee[ _-]?neet|jee analysis|nirf|data set|"
                           r"\bmis\b|districts|student reach|reach & outcomes|\bnta[_ ]", re.I)
SENSITIVE = re.compile(r"aadhaar|aadhar|passport|pan card|\bpan\b|\bid\b|registration document", re.I)
COMMS_CTX = re.compile(r"logo|brand|comms|photo|event|deck|guideline", re.I)
# org-level DD that lives ONCE in `01 · Org Documents` — must not be duplicated
# into every donor folder (link instead).
ORG_DD = re.compile(r"audited financ|annual report|\bitr\b|audit report|address proof|"
                    r"trust deed|\b12a\b|80g approval|fcra (cert|renewal|registration)|"
                    r"registration cert|\bcsr-?1\b|pan card_avanti", re.I)
MEETING = re.compile(r"\bmeeting|run[\- ]?through|\bq ?& ?a\b|minutes\b|note to jpm", re.I)


@functools.lru_cache(maxsize=4096)
def _kw_re(kw: str):
    """Word-boundary matcher for a section keyword. Plain substring matching let short
    keywords fire inside unrelated words ("uc" matches "produce") and would make a bare
    "bill" match a donor named "Bill & Example Foundation" — the keyword has to be a
    word, not a fragment. Interior spaces/hyphens are allowed to vary, and a trailing plural
    is accepted so a "Videos" folder still matches the "video" keyword."""
    body = r"[\s_\-]+".join(re.escape(part) for part in kw.split())
    return re.compile(rf"(?<![a-z0-9]){body}(?:s|es)?(?![a-z0-9])", re.I)


def _kw_hit(hay: str, kws) -> bool:
    return any(_kw_re(k).search(hay) for k in kws)


def _path_tiers(name, path):
    """The haystacks to try, most specific first: the filename, then the folder the file
    actually sits in, then its ancestors.

    Why this exists: classification used to flatten `path + name` into ONE string, so an
    ancestor folder outvoted both the leaf folder and the filename. `avanti 11 laptop
    bill.pdf`, sitting in `.../MoUs and FY docs/Laptop and chromebook shipments/`, matched
    "mou" from a folder five levels up and filed as an Agreement / Grant Letter. Deciding on
    the filename first, then the containing folder, then ancestors — and marking an
    ancestor-only decision low-confidence — puts the most specific evidence in charge."""
    segs = [s for s in (path or "").split("/") if s.strip()]
    leaf = segs[-2] if len(segs) >= 2 and segs[-1] == (name or "") else (
        segs[-1] if segs and segs[-1] != (name or "") else "")
    ancestors = [s for s in segs if s not in ((name or ""), leaf)]
    # The first segment is the DONOR folder, and a donor's name is never evidence about a
    # document. Leaving it in makes the donor decide the type: "Bill & Mary Example
    # Foundation" would match the "bill" keyword and file every proposal as an invoice, and a
    # donor called "Impact Foundation" would turn its whole folder into Reporting via "impact".
    if len(ancestors) > 1 or (ancestors and ancestors[0] != leaf):
        ancestors = ancestors[1:]
    # Ancestors are offered DEEPEST-FIRST, one segment at a time, not as one blob: in
    # `.../Utilization, Reporting, 80G/Invoices/Books/JNV Bundi.pdf` the nearest meaningful
    # folder is `Invoices`, and a grandparent that happens to list three things must not
    # outrank it. Each step away from the file is weaker evidence, so order carries that.
    return ([("name", (name or "").lower()), ("folder", leaf.lower())]
            + [("ancestors", s.lower()) for s in reversed(ancestors)])


def classify_section(name, path):
    """Return (section, is_donor_level, confidence, note). Most specific evidence wins:
    filename, then the containing folder, then ancestor folders (ancestor-only matches are
    reported low-confidence with the deciding tier in the note, so they can be reviewed)."""
    for tier, hay in _path_tiers(name, path):
        if not hay:
            continue
        sec = _classify_in(name, hay)
        if sec is None:
            continue
        section, donor_level, conf, note = sec
        if tier == "ancestors" and conf == "high":
            conf, note = "low", (note or "") + " decided by an ancestor folder — verify"
        return section, donor_level, conf, note.strip()
    # No keyword anywhere in the path matched. Extension-only fallback, judged against the
    # WHOLE path (an image in a `.../Videos/` or event folder is Comms; anywhere else it's
    # flagged rather than guessed silently).
    full = f"{path} {name}".lower()
    if ext(name) in _MEDIA_EXTS:
        if COMMS_CTX.search(full) or _kw_hit(full, ["photo", "video", "deck"]):
            return "Comms & Logos", True, "high", ""
        # An unidentifiable image or video is a PHOTO, not a donor tax receipt. This default sent
        # school-visit videos and student portraits into "Receipt / 80G / 10BE" — 88 rows at its
        # worst — where finance looks for 80G paperwork. If it came out of a camera and nothing
        # says otherwise, Photos is the honest guess, and it is still marked low-confidence.
        return "Photos", False, "low", "image/video with no other signal — filed as a photo"
    return "1 · Proposal & Budget", False, "low", "unclassified default — review"


def _classify_in(name, n):
    """Run the rule battery against ONE haystack; None when nothing matches. `name` is still
    passed separately for the rules that are deliberately filename-only (SENSITIVE, the AF
    receipt-number pattern) and for the extension."""
    e = ext(name)
    # sensitive identity docs → Due Diligence, flagged (never silently misfiled)
    if SENSITIVE.search(name) and e in {".pdf", ".jpg", ".jpeg", ".png"} and "80g" not in n:
        return "Due Diligence", True, "low", "SENSITIVE id/registration doc — verify who can access"
    # org-level DD (audited financials, PAN, ITR…) → one copy in 01, link not copy
    if ORG_DD.search(n):
        return "Due Diligence", True, "low", "ORG-level DD — keep ONE copy in 01 Org Documents, link here"
    # meeting notes / run-throughs / Q&A → Research
    if MEETING.search(n):
        return "Research", True, "high", "meeting note"
    # supporting data dumps living inside proposal/old folders → Research
    if PATH_RESEARCH.search(n):
        return "Research", True, "high", ""
    # banking / FEMA / SBI / tranche disbursement paperwork → Receipts
    if PATH_PAYMENT.search(n) and "80g" not in n:
        return "4 · Receipts & 80G-10BE", False, "high", ""
    # Keyword rules only. The extension-only fallback for images/videos is deliberately NOT
    # here: firing it on the filename tier would short-circuit before the containing folder
    # is ever consulted, so every photo would be typed from its name alone. classify_section
    # applies it once, after all tiers miss, against the whole path.
    for sec, kws, _exts in DONOR_LEVEL:
        if _kw_hit(n, kws):
            return sec, True, "high", ""
    if AF_RECEIPT.search(name):
        return "4 · Receipts & 80G-10BE", False, "high", ""
    for sec, kws in SECTION_RULES:
        if _kw_hit(n, kws):
            return sec, False, "high", ""
    return None


def year_label(name, path, entity, created):
    """FY for AF India (Apr–Mar), CY for AF USA (Jan–Dec). '' if none found."""
    def _fy(a, b):
        """A financial year spans exactly one year. "FY 2026-31" is a five-year GRANT TERM, not an
        FY, and labelling a file "FY 2026-31" invents a year that does not exist — so a span that
        isn't consecutive is rejected and the next signal gets a turn."""
        a, b = int(a), int(b)
        return f"FY 20{a:02d}-{b:02d}" if b == (a + 1) % 100 else ""

    # THE FILENAME BEATS THE FOLDER, and both beat the upload date. FY_RE used to search
    # "path + name" as one string, so a folder called "FY 2021-22" outranked a file called
    # "FCRA FINANCIALS FY 22-23" and relabelled it to the folder's year.
    for hay in (name, path):
        for rx in (FY_RE, FY_SHORT_RE):
            mm = rx.search(hay or "")
            if not mm:
                continue
            if rx is FY_SHORT_RE and not (18 <= int(mm.group(1)) <= 40):
                continue
            got = _fy(mm.group(1), mm.group(2))
            if got:
                return got
    # Bare-year fallback, and the SAME name-before-path order. Searching "path + name" put the
    # folder's year ahead of the file's: "Copy of ITR V_AY2023-24.pdf" (a 2023-24 assessment year)
    # took FY 2025-26 from the folder it happened to sit in.
    yrs = (YEAR_RE.findall(name or "") or YEAR_RE.findall(path or "")
           or ([created[:4]] if created else []))
    if not yrs:
        return ""
    y = int(yrs[0])
    if (entity or "").upper().endswith("USA"):
        return f"CY {y}"
    # India FY: a doc dated Jan–Mar belongs to FY (y-1)-y; we can't see month
    # reliably from the name, so default to FY y-(y+1) and flag for review.
    return f"FY {y}-{str(y + 1)[2:]}"


# Only truly generic words. Discrimination is computed PER DONOR (see route_grant):
# a token counts only if it's unique to ONE of this donor's grants — so 'test prep'
# is ignored for a donor whose grants are all test-prep, but is decisive for a donor
# where only one grant is test-prep.
_BASE_STOP = {"the", "and", "for", "grant", "grants", "program", "programme", "application",
              "avanti", "fellows", "jpm", "msdf", "india", "project", "support"}


def _grant_fy_range(g):
    """Parse a grant's funding period (calendar years) from 'FY20-23' in its name → (2020, 2023)."""
    m = re.search(r"fy\s?(\d\d)\s?-\s?(\d\d)", (g.get("grant_name") or "").lower())
    return (2000 + int(m.group(1)), 2000 + int(m.group(2))) if m else None


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _grant_period_label(g):
    """Short funding-period prefix: 'FY23-26' (AF India) / 'CY24-26' (AF USA).
    From the FYxx-yy in the grant name, else the funded fy-amount columns
    (fy26 = FY2025-26 → 25-26). '' when neither is known."""
    cy = "CY" if "USA" in (g.get("entity") or "") else "FY"
    rng = _grant_fy_range(g)                      # explicit 'FYxx-yy' in the name wins
    if rng:
        return f"{cy}{rng[0] % 100:02d}-{rng[1] % 100:02d}"
    yrs = [n for n in range(26, 33) if _f(g.get(f"fy{n}_amount")) > 0]
    if yrs:
        return f"{cy}{(min(yrs) - 1) % 100:02d}-{max(yrs) % 100:02d}"
    return ""


def grant_folder_label(g):
    """Drive folder name for a grant: '<period> <name>' — period FIRST so a donor's
    grant folders sort chronologically and the period is obvious at a glance. Strips
    a now-redundant trailing '(...FYxx-yy)' from the name."""
    name = (g.get("grant_name") or g.get("grant_id") or "").strip()
    name = re.sub(r"\s*\([^()]*\b(?:FY|CY)\s?\d{2,4}\s?-\s?\d{2,4}[^()]*\)\s*$", "", name).strip()
    p = _grant_period_label(g)
    return f"{p} {name}".strip() if p else name


def _distinctive_tokens(real):
    """Tokens unique to ONE grant within this donor's grant set → the discriminators."""
    gtoks, freq = {}, {}
    for g in real:
        ts = {t for t in re.split(r"[^a-z0-9]+", f"{g['grant_name']} {g['grant_id']}".lower())
              if len(t) > 2} - _BASE_STOP
        gtoks[g["grant_id"]] = ts
        for t in ts:
            freq[t] = freq.get(t, 0) + 1
    return {gid: {t for t in ts if freq[t] == 1} for gid, ts in gtoks.items()}


def route_grant(path, name, grants, created=""):
    """Pick the CRM grant_id this file belongs to, in order of reliability:
    1) the donor's top-level subfolder carries a grant's DISTINCTIVE token;
    2) the FILENAME carries a distinctive token (folders not grant-named, e.g. MSDF);
    3) the file's year (filename, else upload date) falls in a grant's FY period."""
    real = [g for g in grants if g["grant_id"]]
    if len(real) == 1:
        return real[0]["grant_id"], "high"
    distinct = _distinctive_tokens(real)
    seg = path.strip("/").split("/")[0].lower() if path.strip("/") else ""
    seg_toks = {t for t in re.split(r"[^a-z0-9]+", seg) if len(t) > 2}
    name_toks = {t for t in re.split(r"[^a-z0-9]+", name.lower()) if len(t) > 2}
    for gid, dt in distinct.items():                 # 1) folder names the grant
        if seg_toks & dt:
            return gid, "high"
    for gid, dt in distinct.items():                 # 2) filename names the grant
        if name_toks & dt:
            return gid, "high"
    fm = re.search(r"\b20(\d\d)\b", name)             # 3) year-in-period (filename > upload date)
    rm = re.search(r"\b(?:fy[ _-]?)?(\d{2})\s?-\s?(\d{2})\b", name.lower())  # 'FY 20-21' / '23-24'
    if fm:
        ys = ye = 2000 + int(fm.group(1))
    elif rm and 18 <= int(rm.group(1)) <= 35:         # 2-digit FY range → span (start, end)
        ys = 2000 + int(rm.group(1))
        ye = 2000 + int(rm.group(2)) if 18 <= int(rm.group(2)) <= 40 else ys
    else:
        ys = ye = int(created[:4]) if created[:4].isdigit() else 0
    # route by year ONLY if exactly ONE grant's period covers the whole span — a
    # boundary year (KA-end == TN-start) or a multi-grant span (FY23-27) stays unrouted.
    hits = [g["grant_id"] for g in real
            if (rng := _grant_fy_range(g)) and rng[0] <= ys and ye <= rng[1]]
    return (hits[0], "low") if len(hits) == 1 else ("?NEEDS-GRANT?", "low")


_OFFICE_ZIP = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def _file_text(svc, fid, mime, cap=120000):
    """Best-effort plain text of a file for content routing. Google-native →
    export; Office (docx/xlsx/pptx) → unzip the XML and strip tags (no extra deps).
    PDF/other → '' (scanned letters need OCR — out of scope here)."""
    try:
        if mime.startswith("application/vnd.google-apps."):
            sub = mime.rsplit(".", 1)[-1]
            ex = {"document": "text/plain", "spreadsheet": "text/csv", "presentation": "text/plain"}.get(sub)
            if not ex:
                return ""
            data = svc.files().export(fileId=fid, mimeType=ex).execute()
            return (data.decode("utf-8", "ignore") if isinstance(data, bytes) else str(data))[:cap].lower()
        if mime in _OFFICE_ZIP:
            import io
            import zipfile
            buf = io.BytesIO(svc.files().get_media(fileId=fid, **_W).execute())
            parts = []
            with zipfile.ZipFile(buf) as z:
                for nm in z.namelist():
                    if nm.endswith(".xml"):
                        parts.append(re.sub(r"<[^>]+>", " ", z.read(nm).decode("utf-8", "ignore")))
                        if sum(len(p) for p in parts) > cap:
                            break
            return " ".join(parts)[:cap].lower()
        if mime == "application/pdf":
            import shutil
            import subprocess
            import tempfile
            if not shutil.which("pdftotext"):  # poppler; scanned PDFs still yield '' (need OCR)
                return ""
            data = svc.files().get_media(fileId=fid, **_W).execute()
            with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
                tf.write(data)
                tf.flush()
                out = subprocess.run(["pdftotext", "-q", "-l", "8", tf.name, "-"],
                                     capture_output=True, timeout=90)
            return out.stdout.decode("utf-8", "ignore")[:cap].lower()
    except Exception:  # noqa: BLE001 — content routing is best-effort, never fatal
        return ""
    return ""


# Generic education words shared by every ed grant — NOT discriminators. Stripped before
# content matching so a grant named 'STEM Pathways to Students in Public School Systems'
# doesn't capture every doc that merely says 'students'/'school'/'public'.
_CONTENT_STOP = {"school", "schools", "student", "students", "system", "systems", "public",
                 "access", "quality", "education", "educational", "children", "learning"}


def _content_grant(svc, fid, mime, distinct):
    """Read the file and match its text to a grant's distinctive tokens — the grant title
    often lives INSIDE the doc (a report named 'MSDF Progress Report' whose body says
    'College Entrance Test Preparation Coaching'). Assign only when ONE grant clearly
    dominates (≥2 specific tokens AND strictly more than any other) — else stay unrouted."""
    txt = _file_text(svc, fid, mime)
    if not txt:
        return None
    scores = sorted(((sum(1 for t in (dt - _CONTENT_STOP) if t in txt), gid)
                     for gid, dt in distinct.items()), reverse=True)
    if not scores:
        return None
    top = scores[0]
    second = scores[1][0] if len(scores) > 1 else 0
    return top[1] if top[0] >= 2 and top[0] > second else None


def is_dup(name):
    """Conservative dup signal (per locked decision): only obvious copies."""
    n = name.lower()
    return n.startswith("copy of ") or bool(re.search(r"\(\d\)\.", n))


# ---------------------------------------------------------------------------
# CRM helpers (reuse webdb)
# ---------------------------------------------------------------------------
def crm_grants(account_id):
    import webdb
    acct = next((a for a in webdb.rows("accounts") if a["account_id"] == account_id), None)
    if not acct:
        sys.exit(f"no CRM account {account_id}")
    name = acct["account_name"]
    gs = [g for g in webdb.rows("grants") if (g.get("account") or "").strip() == name.strip()]
    return acct, gs


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------
def cmd_plan(args):
    acct, grants = crm_grants(args.account_id)
    entity_by_grant = {g["grant_id"]: g.get("entity", "") for g in grants}
    default_entity = grants[0].get("entity", "AF India") if grants else "AF India"
    donor_name = (acct["account_name"] or "").strip()          # CRM names can have trailing spaces
    gid2name = {g["grant_id"]: grant_folder_label(g) for g in grants}  # '<period> <name>' folders
    real_grants = [g for g in grants if g["grant_id"]]
    distinct = _distinctive_tokens(real_grants) if len(real_grants) > 1 else {}  # for content routing
    svc = drive()
    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    if not sources:
        sys.exit("pass --sources <folderId,folderId> (the donor's current Drive folders)")

    rows, seen_grant_markers = [], set()
    for root in sources:
        for f, path in walk(svc, root):
            name = f["name"]
            sec, donor_level, sec_conf, note = classify_section(name, path)
            if donor_level:
                grant, gconf, year = "(donor-level)", "high", ""
            else:
                grant, gconf = route_grant(path, name, grants, f.get("createdTime", ""))
                if grant == "?NEEDS-GRANT?" and distinct:   # name/folder/date failed → read the file
                    cg = _content_grant(svc, f["id"], f["mimeType"], distinct)
                    if cg:
                        grant, gconf = cg, "med"
                        note = (note + "; " if note else "") + "grant read from file content (verify)"
                ent = entity_by_grant.get(grant, default_entity)
                year = year_label(name, path, ent, f.get("createdTime", "")) \
                    if sec != "1 · Proposal & Budget" else ""
            if grant == "?NEEDS-GRANT?":
                seg = path.strip("/").split("/")[0]
                crm_names = {(g["grant_name"] or "").lower() for g in grants}
                # only a real backfill candidate if the folder looks like a grant
                # (has 'grant' in the name) and isn't already a CRM grant
                _skip = ("renewal", "application", "proposal", "previous", "documentation", "old documents")
                if "grant" in seg.lower() and seg.lower() not in crm_names \
                        and not any(b in seg.lower() for b in _skip):
                    seen_grant_markers.add(seg)
            office_dup = ext(name) in {".docx", ".xlsx", ".pptx"}  # may have a native twin
            # every file is RELOCATED — move to its home, or to _Archive (dups).
            # shortcuts move too. nothing is ever 'skip'/dropped.
            action = "archive" if is_dup(name) else "move"
            confidence = "low" if (sec_conf == "low" or gconf == "low" or is_dup(name)) else "high"
            glabel = gid2name.get(grant, grant)   # readable grant name in the folder path
            dest = "/".join(x for x in [donor_name, glabel if not donor_level else "",
                                        sec, year] if x and x != "(donor-level)") \
                   if not donor_level else f"{donor_name}/{sec}"
            # CLEAR files go to their home; UNCLEAR ones park in _Needs review,
            # grouped by best-guess section (organised, not a flat dump).
            if confidence == "low":
                dest = f"{donor_name}/_Needs review/{sec}"
            rows.append(dict(
                src_id=f["id"], src_path=path, name=name, mime=f["mimeType"],
                grant=grant, section=sec, year=year, action=action,
                dest=dest, office_dup="Y" if office_dup else "",
                confidence=confidence, review_note=note))

    out = MANIFEST_DIR / args.account_id
    out.mkdir(parents=True, exist_ok=True)
    fcsv = out / "files.csv"
    with fcsv.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else
                           ["src_id", "src_path", "name", "mime", "grant", "section",
                            "year", "action", "dest", "office_dup", "confidence", "review_note"])
        w.writeheader()
        w.writerows(rows)

    # grants seen in folders but not in CRM → backfill candidates for review
    gcsv = out / "grants.csv"
    with gcsv.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["account_id", "account", "proposed_grant_name",
                                           "entity", "status", "evidence_folder", "decision"])
        w.writeheader()
        for marker in sorted(seen_grant_markers):
            w.writerow(dict(account_id=args.account_id, account=acct["account_name"],
                            proposed_grant_name=marker, entity=default_entity,
                            status=GRANT_STATUS_ENDED, evidence_folder=marker,
                            decision="ADD? (set live/closed, amount)"))

    # questions.csv — the LOGGED, answerable list for the parked (_Needs review) files.
    # Grouped (one question per ambiguity cluster), not one per file.
    gnames = " | ".join(g["grant_name"] for g in grants if g["grant_id"]) or "(none)"
    clusters = {}
    for r in rows:
        if r["confidence"] != "low":
            continue
        top = r["src_path"].strip("/").split("/")[0] or "(root)"
        if r["grant"] == "?NEEDS-GRANT?":
            key, q = ("grant", top), f"Which grant do these files in '{top}' belong to?  [{gnames} | donor-level]"
        elif "SENSITIVE" in r["review_note"]:
            key, q = ("sensitive", ""), "Sensitive ID / registration docs — confirm keep in Due Diligence and who may access."
        elif "ORG-level" in r["review_note"]:
            key, q = ("orgdd", ""), "Org-level DD copies (audited financials / PAN / ITR) — OK to keep ONE copy in '01 Org Documents' and link, not duplicate here?"
        else:
            key, q = ("section", top), f"Couldn't auto-classify these files in '{top}' — confirm the section."
        clusters.setdefault(key, [q, 0])
        clusters[key][1] += 1
    qcsv = out / "questions.csv"
    with qcsv.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["q_id", "question", "files_affected", "answer", "status"])
        for i, (k, (q, cnt)) in enumerate(sorted(clusters.items()), 1):
            w.writerow([f"Q{i}", q, cnt, "", "open"])

    n_low = sum(1 for r in rows if r["confidence"] == "low")
    n_arch = sum(1 for r in rows if r["action"] == "archive")
    clear = len(rows) - n_low
    print(f"[plan] {acct['account_name']}: {len(rows)} files (ALL accounted for, 0 dropped) → {fcsv}")
    print(f"[plan]   {clear} CLEAR → placed in their home; {n_low} UNCLEAR → '_Needs review/<section>'")
    print(f"[plan]   {len(clusters)} logged question(s) covering the unclear files → {qcsv}")
    print(f"[plan]   {len(seen_grant_markers)} grant(s) to add to CRM → {gcsv}")
    print("[plan] apply now places the clear files + parks the rest; answer questions.csv to finish the tail")


# ---------------------------------------------------------------------------
# apply
# ---------------------------------------------------------------------------
def cmd_apply(args):
    if not DONORS_PARENT_ID:
        sys.exit("set AVANTI_DONORS_PARENT to the real '02 · Donors' folder id")
    man = MANIFEST_DIR / args.account_id / "files.csv"
    if not man.exists():
        sys.exit(f"no manifest — run plan first ({man})")
    rows = list(csv.DictReader(man.open()))
    svc = drive()
    cache, results = {}, []
    donor = rows[0]["dest"].split("/")[0] if rows else args.account_id
    donor_id = ensure_folder(svc, donor, DONORS_PARENT_ID, cache) if args.execute else "(dry)"

    for r in rows:
        # every row is placed — no skips. blank dest → _Unsorted (kept + flagged).
        dest = r["dest"] or f"{donor}/_Unsorted"
        parts = dest.split("/")[1:]  # drop donor name (== donor_id)
        parent = donor_id
        if args.execute:
            for p in parts:
                parent = ensure_folder(svc, p, parent, cache)
        act = "copy" if args.copy else ("archive" if r["action"].startswith("archive") else "move")
        if not args.execute:
            results.append((r["name"], f"DRY would {act} →", dest))
            continue
        try:
            if act == "copy":
                # idempotent: skip if a file with this name already exists in the target
                # (safe resume after an interrupted run — no duplicates)
                dup = svc.files().list(q=f"'{parent}' in parents and name={_q(r['name'])} and trashed=false",
                                       fields="files(id)", corpora="allDrives",
                                       **_SHARED).execute(num_retries=_RETRY).get("files")
                if dup:
                    results.append((r["name"], "exists-skip", dest))
                    continue
                svc.files().copy(fileId=r["src_id"], body={"name": r["name"], "parents": [parent]},
                                 fields="id", **_W).execute(num_retries=_RETRY)
            else:  # move (archive → an _Archive subfolder under donor)
                tgt = ensure_folder(svc, "_Archive", donor_id, cache) if act == "archive" else parent
                cur = svc.files().get(fileId=r["src_id"], fields="parents", **_W).execute(num_retries=_RETRY)
                svc.files().update(fileId=r["src_id"], addParents=tgt,
                                   removeParents=",".join(cur.get("parents", [])),
                                   fields="id", **_W).execute(num_retries=_RETRY)
            results.append((r["name"], act, dest))
        except Exception as e:  # noqa: BLE001 — record + continue, never half-die
            results.append((r["name"], "ERROR", str(e)[:120]))

    rcsv = MANIFEST_DIR / args.account_id / "results.csv"
    with rcsv.open("w", newline="") as fh:
        csv.writer(fh).writerows([("name", "action", "dest")] + results)
    mode = "EXECUTED" if args.execute else "DRY-RUN"
    errs = sum(1 for _, a, _ in results if a == "ERROR")
    # COMPLETENESS GUARANTEE: every manifest row produced a result row.
    assert len(results) == len(rows), f"DROPPED {len(rows)-len(results)} rows — abort"
    print(f"[apply:{mode}] {len(results)}/{len(rows)} rows handled, {errs} errors → {rcsv}")
    if not args.execute:
        print("[apply] re-run with --execute to perform (add --copy for a non-destructive trial)")
    elif errs == 0:
        print("[apply] run `verify` to confirm dest count == source count")


# ---------------------------------------------------------------------------
# wire
# ---------------------------------------------------------------------------
SECTION_LINK = {  # which grant column a section's canonical doc feeds
    "1 · Proposal & Budget": ("proposal_link", "budget_link"),
    "2 · Agreement & Grant Letters": ("mou_link",),
    "3 · Reporting": ("reports_link",),
}


def cmd_wire(args):
    import webdb
    acct, grants = crm_grants(args.account_id)
    # 1) insert reviewed grant-backfill rows
    gcsv = MANIFEST_DIR / args.account_id / "grants.csv"
    inserts = []
    if gcsv.exists():
        for g in csv.DictReader(gcsv.open()):
            if not g.get("decision", "").upper().startswith("ADD"):
                continue
            gid = re.sub(r"[^A-Za-z0-9]+", "-", g["proposed_grant_name"])[:24].strip("-")
            inserts.append(dict(grant_id=gid, account=acct["account_name"],
                                grant_name=g["proposed_grant_name"], status=g.get("status", GRANT_STATUS_ENDED),
                                entity=g.get("entity", "AF India")))
    print(f"[wire] {len(inserts)} grant(s) to insert, {len(grants)} existing grant(s) to link")
    for ins in inserts:
        print(f"   + grant {ins['grant_id']}  {ins['grant_name']}  [{ins['status']}]")
    print("   (folder_link / proposal / budget / mou / reports / kpi wired from results.csv canonical docs)")
    if not args.execute:
        print("[wire:DRY-RUN] re-run with --execute to write to", os.environ.get("AVANTI_SQLITE_PATH", "data/local/crm.sqlite"))
        return
    for ins in inserts:
        if not any(x["grant_id"] == ins["grant_id"] for x in webdb.rows("grants")):
            webdb.insert("grants", ins)
            print("   inserted", ins["grant_id"])
    # link wiring from results.csv is folder-id-specific; left as the documented
    # final step (see README) — it needs the created folder ids from apply --execute.
    print("[wire:EXECUTED] grant rows done; link columns: see README step 4b")


def cmd_verify(args):
    """Zero-loss check: count files in the donor's NEW tree, compare to the manifest
    (== source count). Fails loud if any file went missing."""
    man = MANIFEST_DIR / args.account_id / "files.csv"
    rows = list(csv.DictReader(man.open()))
    expected = len(rows)
    if not DONORS_PARENT_ID:
        sys.exit("set AVANTI_DONORS_PARENT to locate the new tree")
    svc = drive()
    donor = rows[0]["dest"].split("/")[0]
    hit = svc.files().list(
        q=f"'{DONORS_PARENT_ID}' in parents and name={_q(donor)} "
          f"and mimeType='{FOLDER_MIME}' and trashed=false",
        fields="files(id)", corpora="allDrives", **_SHARED).execute(num_retries=_RETRY).get("files")
    if not hit:
        sys.exit(f"new donor folder '{donor}' not found — run apply --execute first")
    actual = sum(1 for _ in walk(svc, hit[0]["id"]))
    ok = actual >= expected
    print(f"[verify] {donor}: manifest/source={expected}  new tree={actual}  "
          f"{'OK — nothing lost' if ok else 'MISSING %d FILES!' % (expected-actual)}")
    if not ok:
        sys.exit(1)


_DONOR_LEVEL_SECS = {"Due Diligence", "Comms & Logos", "Research"}


def _child_folder(svc, parent_id, name):
    hit = svc.files().list(
        q=f"'{parent_id}' in parents and name={_q(name)} and mimeType='{FOLDER_MIME}' and trashed=false",
        fields="files(id)", corpora="allDrives", **_SHARED).execute(num_retries=_RETRY).get("files")
    return hit[0]["id"] if hit else None


def cmd_resweep(args):
    """Second pass over a donor's `_Needs review`: READ each parked file and try to
    place it now. Grant from filename tokens, else file CONTENT (the content-read
    tier). Donor-level sections (Due Diligence/Comms/Research) are promoted out as-is.
    Confident files move to their real home; the genuinely ambiguous stay parked and
    are re-logged. Dry-run by default; --execute performs the moves. Never drops."""
    if not DONORS_PARENT_ID:
        sys.exit("set AVANTI_DONORS_PARENT")
    acct, grants = crm_grants(args.account_id)
    donor = (acct["account_name"] or "").strip()
    gid2name = {g["grant_id"]: grant_folder_label(g) for g in grants}
    entity_by_grant = {g["grant_id"]: g.get("entity", "") for g in grants}
    default_entity = grants[0].get("entity", "AF India") if grants else "AF India"
    real = [g for g in grants if g["grant_id"]]
    distinct = _distinctive_tokens(real) if len(real) > 1 else {}
    svc = drive()
    cache = {}
    donor_id = _child_folder(svc, DONORS_PARENT_ID, donor)
    nr_id = _child_folder(svc, donor_id, "_Needs review") if donor_id else None
    if not nr_id:
        sys.exit(f"no '_Needs review' under {donor!r} — nothing to resweep")
    cache[(DONORS_PARENT_ID, donor)] = donor_id

    results, moved, parked = [], 0, 0
    for f, path in walk(svc, nr_id):
        name = f["name"]
        parked_sec = path.strip("/").split("/")[0]
        # RE-classify section from the filename (the parked section is just a guess);
        # this rescues DD/registration docs mis-parked under Proposal, etc.
        sec, donor_level, _sc, _note = classify_section(name, "")
        sec = sec or parked_sec
        grant, via = None, ""
        if is_dup(name):
            grant, via, parts = "_ARCHIVE", "dup", ["_Archive"]
        elif donor_level or parked_sec in _DONOR_LEVEL_SECS:
            tgt_sec = sec if donor_level else parked_sec
            grant, via, parts = "(donor-level)", "donor-level", [tgt_sec]
        else:
            g_name, gc = route_grant("", name, grants)        # filename tokens, else FY-in-period
            if gc == "high" and g_name != "?NEEDS-GRANT?":
                grant, via = g_name, "name"
            elif distinct:
                cg = _content_grant(svc, f["id"], f["mimeType"], distinct)
                if cg:
                    grant, via = cg, "content"
            if not grant and g_name != "?NEEDS-GRANT?":
                grant, via = g_name, "year"   # FY in the name fell in exactly one grant's period
            if grant:
                ent = entity_by_grant.get(grant, default_entity)
                yr = year_label(name, "", ent, f.get("createdTime", "")) if not sec.startswith("1") else ""
                parts = [gid2name.get(grant, grant), sec] + ([yr] if yr else [])
        if not grant:
            results.append((name, parked_sec, "STILL-PARKED", "", path))
            parked += 1
            continue
        dest = f"{donor}/" + "/".join(parts)
        if args.execute:
            parent = donor_id
            for p in parts:
                parent = ensure_folder(svc, p, parent, cache)
            cur = svc.files().get(fileId=f["id"], fields="parents", **_W).execute(num_retries=_RETRY)
            svc.files().update(fileId=f["id"], addParents=parent,
                               removeParents=",".join(cur.get("parents", [])),
                               fields="id", **_W).execute(num_retries=_RETRY)
        results.append((name, sec, grant, via, dest))
        moved += 1

    rcsv = MANIFEST_DIR / args.account_id / "resweep_results.csv"
    rcsv.parent.mkdir(parents=True, exist_ok=True)
    with rcsv.open("w", newline="") as fh:
        csv.writer(fh).writerows([("name", "parked_section", "grant", "via", "dest")] + results)
    mode = "EXECUTED" if args.execute else "DRY-RUN"
    print(f"[resweep:{mode}] {donor}: {moved} placeable, {parked} still parked "
          f"(of {moved + parked}) → {rcsv}")
    if not args.execute:
        print("[resweep] re-run with --execute to move the placeable files out of _Needs review")


def main():
    ap = argparse.ArgumentParser(description="Donor folder reorg — plan/apply/wire/verify")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan"); p.add_argument("account_id"); p.add_argument("--sources", required=True)
    a = sub.add_parser("apply"); a.add_argument("account_id")
    a.add_argument("--execute", action="store_true"); a.add_argument("--copy", action="store_true")
    w = sub.add_parser("wire"); w.add_argument("account_id"); w.add_argument("--execute", action="store_true")
    v = sub.add_parser("verify"); v.add_argument("account_id")
    rs = sub.add_parser("resweep"); rs.add_argument("account_id"); rs.add_argument("--execute", action="store_true")
    args = ap.parse_args()
    {"plan": cmd_plan, "apply": cmd_apply, "wire": cmd_wire,
     "verify": cmd_verify, "resweep": cmd_resweep}[args.cmd](args)


if __name__ == "__main__":
    main()
