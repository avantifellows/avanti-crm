#!/usr/bin/env python3
"""AF India 80G receipts → the CRM, and every receipt filed in one place.

WHY. A gift to AF India paid by bank transfer (NEFT / RTGS / IMPS / cheque) never reaches the CRM
on its own: there is no India bank feed, Razorpay covers only the online page, and the audited
financials arrive once a year, a year late (india_donor_backfill.py). In FY27 that left individual
donors invisible. Two individuals had 80G
receipts issued and filed, but no grant and no gift in the CRM, so they fell off the donor list
and missed the Diwali 2026 thank-you round (found 11 Nov 2026).

An 80G receipt is issued only after the money is in the bank, so it is the most reliable per-gift
record India has. equant (the accountants) send every receipt as a PDF attachment, usually on the
"80G Receipts FY <year>" email thread with the CEO copied; the team then files some of them in the
donor's Drive folder. On 11 Nov 2026, 34 of about 52 FY27 receipts were on Drive and the rest
lived only in email, so this reads BOTH and merges them by receipt number.

WHAT, per receipt (receipt number = the key, so a re-run changes nothing):
  * AF-RPnnn receipts are for Razorpay gifts, which razorpay_api_import already records. The
    receipt number and link are stamped on that Razorpay row instead of adding a second gift.
  * Every other receipt becomes one donations row, platform '80G Receipts', entity AF India,
    matched to an account by donations_ingest's matcher (alias table → contact → account name),
    then by a conservative company-name fallback (_fallback_account). Unmatched rows are still
    written, with no account, so they show on Bank Recon's "80G Receipts" tab for tagging; tagging
    one there with "remember" adds the alias and later receipts from that donor match on their own.
  * The PDF is filed in the AF India receipts archive (drive_config.RECEIPTS['AF India'],
    "05. 80G Receipts" in the Finance drive) under "FY 2026-27" as "AF027 2026-27.pdf", unless a
    file of that name is already there. Copies the team keeps in donor folders are left alone.
  * The report lists what needs a person: receipts with no account, matched accounts with no
    grant for that FY (the case that hid two donors), and gaps in the receipt numbering.

NEVER STORED: the donor's PAN and address. The parser reads only the receipt number, dates,
name, amount, payment mode and purpose. The PDFs themselves go only to the Finance drive.

SCOPE: FY 2026-27 onwards (MIN_FY). FY26 and earlier come from the audited financials, and
india_donor_backfill skips an account's year when receipts for it are already here, so the two
never count the same money twice.

    ./venv/bin/python india_80g_receipts.py                 # dry run: report only
    ./venv/bin/python india_80g_receipts.py --apply         # write rows + file PDFs
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
from datetime import date

import org_config
import webdb

ACTION = "india-80g-receipts"
SOURCE = "india_80g_receipts"
PLATFORM = "80G Receipts"
MIN_FY = 2027                       # FY 2026-27 → 2027 (fyNN columns use the end year)
# The mailbox copied on every equant receipt (its token label) and the address equant sends
# from are org config: `india_80g_mailbox`, `india_80g_sender`.
# Sender AND subject since Dec 2026: "any PDF from that sender, or any PDF mentioning 80G" also read
# other people's receipts and unrelated mail. Checked on 23 Dec 2026 against every PDF email from our own
# domain that year: all 76 receipts are found this way.
GMAIL_QUERY = "has:attachment filename:pdf after:2026/04/01 subject:80G {{{}from:avantifellows.org}}"
# A Razorpay row and its RP receipt can be dated a few days apart (receipt date ≠ capture date).
RP_MATCH_DAYS = 10

_NO = re.compile(r"Receipt\s*No\.?\s*:?\s*(AF[- ]?(?:RP)?\s?\d+)\s*/\s*(\d{2})\s*-\s*(\d{2})", re.I)
_DATE = r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})"
_RDATE = re.compile(r"Receipt\s*No\.?.*?Date\s*:?\s*" + _DATE, re.I | re.S)
_PDATE = re.compile(r"Bank\s*Transfer.*?Date\s*:?\s*" + _DATE, re.I | re.S)
_FROM = re.compile(r"Received\s+with\s+thanks\s+from\s*:?\s*([^_\n]+)", re.I)
_AMT = re.compile(r"Amount\s*:?\s*Rs\.?\s*([\d,]+(?:\.\d+)?)", re.I)
_MODE = re.compile(r"Bank\s*Transfer\s*:?\s*No\.?\s*_*\s*([A-Za-z]+)", re.I)
_PURPOSE = re.compile(r"Purpose\s+of\s+Donation\s*:?\s*([^_\n]+)", re.I)
_FILENAME = re.compile(r"(AF[- ]?(?:RP)?\s?\d+).*?(20\d\d)-(\d\d)", re.I)


# ------------------------------------------------------------------ parsing

def _iso(m) -> str:
    if not m:
        return ""
    d, mth, y = (int(x) for x in m.groups()[-3:])
    try:
        return date(y, mth, d).isoformat()
    except ValueError:
        return ""


def receipt_key(prefix: str, fy_a: str, fy_b: str) -> str:
    """'AF 027', '26', '27' → 'AF027/26-27'. RP receipts keep their series: 'AF-RP003/26-27'."""
    p = re.sub(r"\s+", "", prefix.upper())
    rp = "RP" in p
    num = int(re.sub(r"\D", "", p))
    return f"AF-RP{num:03d}/{fy_a}-{fy_b}" if rp else f"AF{num:03d}/{fy_a}-{fy_b}"


def parse_receipt(text: str) -> dict | None:
    """The fields of one AF India 80G receipt, from its extracted text; None if it isn't one.
    Deliberately reads nothing else off the page: the PAN and address never leave the PDF."""
    m = _NO.search(text or "")
    if not m:
        return None
    no = receipt_key(*m.groups())
    amt = _AMT.search(text)
    who = _FROM.search(text)
    if not (amt and who):
        return None
    paid = _iso(_PDATE.search(text))
    issued = _iso(_RDATE.search(text))
    mode = _MODE.search(text)
    purpose = _PURPOSE.search(text)
    series_fy = 2000 + int(m.group(3))
    return {
        "receipt_no": no,
        # The year the money came in, from the payment date. Not the number's suffix: one donor's two
        # FY27 receipts were issued as AF011/25-26 and AF043/25-26 (Sep 2026).
        "fy": fy_end(paid or issued) or series_fy,
        "series_fy": series_fy,
        "date": paid or issued,
        "issued": issued,
        "donor": who.group(1).strip().rstrip("."),
        "amount": float(amt.group(1).replace(",", "")),
        "mode": (mode.group(1).upper() if mode else ""),
        "purpose": (purpose.group(1).strip() if purpose else ""),
        "is_rp": "-RP" in no,
    }


def fy_end(iso: str) -> int:
    """Indian FY end year of a date: 2026-07-06 → 2027, 2027-03-31 → 2027. 0 if blank."""
    try:
        y, mth = int(iso[:4]), int(iso[5:7])
    except ValueError:
        return 0
    return y + 1 if mth >= 4 else y


def pdf_text(data: bytes) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages[:2])


def canonical_filename(receipt_no: str) -> str:
    """'AF027/26-27' → 'AF027 2026-27.pdf', the name equant already uses."""
    num, fy = receipt_no.split("/")
    a, b = fy.split("-")
    return f"{num} 20{a}-{b}.pdf"


# ------------------------------------------------------------------ sources

def _drive():
    import server
    return server._drive_rw_svc()


def from_drive(svc) -> list[dict]:
    """Receipt PDFs anywhere on the shared drives the runner SA can see, by file name."""
    q = ("trashed = false and mimeType = 'application/pdf' and "
         "(name contains '26-27' or name contains '2026-27' or name contains '27-28' "
         "or name contains '2027-28' or name contains '80G')")
    out, token = [], None
    while True:
        r = svc.files().list(q=q, corpora="allDrives", includeItemsFromAllDrives=True,
                             supportsAllDrives=True, pageSize=500, pageToken=token,
                             fields="nextPageToken, files(id, name, parents, webViewLink, md5Checksum)").execute()
        for f in r.get("files", []):
            out.append({"source": "drive", "id": f["id"], "name": f["name"],
                        "key": f"drive:{f['id']}:{f.get('md5Checksum', '')}",
                        "parents": f.get("parents") or [], "link": f.get("webViewLink", ""),
                        "fetch": (lambda fid=f["id"]: svc.files().get_media(
                            fileId=fid, supportsAllDrives=True).execute())})
        token = r.get("nextPageToken")
        if not token:
            return out


def from_gmail() -> list[dict]:
    """PDF attachments in the mailbox equant copies on every receipt. Empty (not an error)
    when that mailbox's token is not on this machine, so a local dry run still works."""
    import email_common
    from googleapiclient.discovery import build
    mailbox = org_config.get("india_80g_mailbox", "")
    path = next((p for p, label in email_common.discover_user_tokens("token")
                 if mailbox and label == mailbox), None)
    if not path:
        print(f"[80g] no Gmail token for {mailbox!r}; reading Drive only", flush=True)
        return []
    g = build("gmail", "v1", credentials=email_common.load_user_credentials(path),
              cache_discovery=False)
    seen = _cached("gmailmsg:")
    out, token, fresh = [], None, {}
    sender = org_config.get("india_80g_sender", "")
    query = GMAIL_QUERY.format(f"from:{sender} " if sender else "")
    while True:
        r = g.users().messages().list(userId="me", q=query, maxResults=500,
                                      pageToken=token).execute()
        for m in r.get("messages", []):
            mid = m["id"]
            names = seen.get(f"gmailmsg:{mid}")
            if names is None:              # a message is immutable: read its attachment names once
                msg = g.users().messages().get(
                    userId="me", id=mid, format="full",
                    fields="payload(filename,body/attachmentId,parts(filename,body/attachmentId,"
                           "parts(filename,body/attachmentId,parts(filename,body/attachmentId))))").execute()
                names = [p.get("filename") or "" for p in _parts(msg.get("payload", {}))
                         if (p.get("body") or {}).get("attachmentId")
                         and (p.get("filename") or "").lower().endswith(".pdf")]
                fresh[f"gmailmsg:{mid}"] = names
            for i, name in enumerate(names):
                out.append({"source": "gmail", "id": f"{mid}:{i}", "name": name,
                            "key": f"gmail:{mid}:{i}:{name}",
                            "link": f"https://mail.google.com/mail/u/0/#all/{mid}",
                            "fetch": (lambda mid=mid, i=i: _gmail_attachment(g, mid, i))})
        token = r.get("nextPageToken")
        if not token:
            _cache_put(fresh)
            return out


def _gmail_attachment(g, mid: str, i: int) -> bytes:
    """The i-th PDF attachment of a message. Attachment ids are not stable between reads of a
    message, so the id is looked up again here rather than cached."""
    msg = g.users().messages().get(userId="me", id=mid, format="full").execute()
    aids = [(p.get("body") or {}).get("attachmentId") for p in _parts(msg.get("payload", {}))
            if (p.get("body") or {}).get("attachmentId")
            and (p.get("filename") or "").lower().endswith(".pdf")]
    return base64.urlsafe_b64decode(g.users().messages().attachments().get(
        userId="me", messageId=mid, id=aids[i]).execute()["data"])


# ------------------------------------------------------------------ parse cache
# Every receipt PDF used to be downloaded and parsed every day: 305 files, 377 s, plus 363
# full-message reads (117 s) — 8 minutes of housekeeping that found nothing new (job_runs,
# 22 Nov 2026). A Drive file is keyed by id + md5 (a replaced file re-parses), an email
# attachment by message id + position + name (mail is immutable). The cache holds only what
# parse_receipt returns (no PAN, no address) or null for "not a receipt". A read that fails is
# not cached, so it is retried the next day.
CACHE_DDL = ("CREATE TABLE IF NOT EXISTS receipt_pdf_cache "
             "(key TEXT PRIMARY KEY, parsed TEXT, cached_at TEXT)")


def _cached(prefix: str = "") -> dict:
    try:
        with webdb._conn() as c:
            c.execute(CACHE_DDL)
            rows = c.execute("SELECT key, parsed FROM receipt_pdf_cache WHERE key LIKE ?",
                             (prefix + "%",)).fetchall()
        return {k: json.loads(v) for k, v in rows}
    except Exception as e:  # noqa: BLE001 — no cache only makes the run slower, never wrong
        print(f"[80g] parse cache unreadable, reading every PDF: {type(e).__name__}: {e}", flush=True)
        return {}


def _cache_put(entries: dict) -> None:
    if not entries:
        return
    try:
        with webdb._conn() as c:
            c.execute(CACHE_DDL)
            c.executemany("INSERT OR REPLACE INTO receipt_pdf_cache (key, parsed, cached_at) VALUES (?,?,?)",
                          [(k, json.dumps(v), webdb.now_iso()) for k, v in entries.items()])
    except Exception as e:  # noqa: BLE001
        print(f"[80g] parse cache not saved: {type(e).__name__}: {e}", flush=True)


def _parts(p):
    yield p
    for c in p.get("parts") or []:
        yield from _parts(c)


def collect(files: list[dict]) -> dict[str, dict]:
    """Parse every candidate PDF; one entry per receipt number. A Drive copy wins over an email
    copy for the link (it is the filed one); both are remembered."""
    out: dict[str, dict] = {}
    cache, fresh = _cached(), {}
    for f in files:
        m = _FILENAME.search(f["name"])
        if not (m or "80g" in f["name"].lower()):      # not named like a receipt: don't download
            continue
        if m and 2000 + int(m.group(3)) < MIN_FY:      # '2025-26' → FY2026: an older year
            continue
        key = f.get("key")
        if key and key in cache:
            r, data = cache[key], None
        else:
            try:
                data = f["fetch"]()
                r = parse_receipt(pdf_text(data))
            except Exception as e:  # noqa: BLE001 — one unreadable PDF must not stop the run
                print(f"[80g] skipped {f['source']} {f['name']!r}: {type(e).__name__}: {e}", flush=True)
                continue
            if key:
                fresh[key] = r
        if not r or r["fy"] < MIN_FY:
            continue
        cur = out.setdefault(r["receipt_no"], {**r, "drive": [], "gmail": [], "pdf": None, "fetch": None})
        cur[f["source"]].append(f)
        cur["pdf"] = cur["pdf"] or data
        cur["fetch"] = cur["fetch"] or f["fetch"]
    _cache_put(fresh)
    return out


# ------------------------------------------------------------------ matching

# Words that say what KIND of organisation it is, not which one. Matching on them is how
# one bank's foundation once landed on an engineering firm's foundation (dry run, 11 Nov 2026).
_GENERIC = {"the", "ltd", "limited", "pvt", "private", "india", "llp", "co", "company", "inc",
            "na", "and", "of", "for", "services", "technologies", "technology", "group",
            "foundation", "trust", "fund", "charitable", "society", "education", "educational"}


_KIND = {"foundation", "trust", "fund", "charitable", "society"}


def _kind(s: str) -> bool:
    """Does the name say it is a foundation / trust / fund? Two names that disagree on that are
    different organisations: "The Example Consulting Group" is not "The Example Foundation"."""
    return bool(_KIND & set(re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split()))


def _words(s: str) -> list[str]:
    """The distinctive words of a name, in the order written."""
    return [t for t in re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).split()
            if len(t) > 1 and t not in _GENERIC]


def _tokens(s: str) -> set[str]:
    return set(_words(s))


def _spelt(s: str) -> str:
    """The name with the spaces taken out: 'ACME EDGE (India) Limited' and 'Acmeedge' agree."""
    return "".join(_words(s))


def _fallback_account(donor: str, accounts: list[dict]) -> str:
    """A company name the exact matcher misses ('Northwind Analytics Limited' → 'Northwind',
    'ACME EDGE (India) Limited' → 'Acmeedge'): the ONE live account whose distinctive words are
    all in the donor's, or vice versa, or that spell the same with the spaces taken out. Two or
    more candidates → no match; a person decides on Bank Recon."""
    dt = _tokens(donor)
    if not dt:
        return ""
    spelt = _spelt(donor)
    kind = _kind(donor)
    hits = set()
    for a in accounts:
        if _archived(a) or _kind(a.get("account_name")) != kind:
            continue
        at = _tokens(a.get("account_name"))
        if at and (at <= dt or dt <= at or _spelt(a.get("account_name")) == spelt):
            hits.add(a["account_id"])
    return hits.pop() if len(hits) == 1 else ""


def _archived(a: dict) -> bool:
    return str(a.get("archived") or "").strip() == "1"


def match(receipts: dict[str, dict]) -> None:
    """Set account_id / contact_id / how on each receipt, in place.

    Order: an account of exactly that name, then donations_ingest's matcher (alias → email →
    contact → account), then the company-name fallback. The account name goes first because the
    matcher's contact step credits a person's EMPLOYER when their contact is filed there: a
    receipt in a donor's own name went to his employer's account in the first dry run."""
    import donations_ingest
    idx = donations_ingest.build_match_indexes()
    acct_by_norm = idx[0]
    accounts = webdb.rows("accounts")
    for r in receipts.values():
        r["contact_id"] = ""
        aid = (acct_by_norm.get(donations_ingest._norm(r["donor"]))
               or acct_by_norm.get(donations_ingest._norm_donor(r["donor"])))
        r["how"] = "account name" if aid else ""
        if not aid:
            d = donations_ingest.match_donation(
                {"donor_name": r["donor"], "account_name": r["donor"]}, idx)
            aid, r["contact_id"] = d.get("account_id") or "", d.get("contact_id") or ""
            r["how"] = "alias or contact" if aid else ""
        if not aid:
            aid = _fallback_account(r["donor"], accounts)
            r["how"] = "company name" if aid else "unmatched"
        r["account_id"] = aid


def grants_by_account_fy() -> set[tuple[str, int]]:
    """{(account_id, fy)} for every live AF India grant carrying money that year."""
    acc_by_name = {(a.get("account_name") or "").strip(): a["account_id"]
                   for a in webdb.rows("accounts")}
    have = set()
    for g in webdb.rows("grants"):
        if str(g.get("archived") or "").strip() == "1":
            continue
        aid = acc_by_name.get((g.get("account") or "").strip())
        for k, v in g.items():
            m = re.fullmatch(r"fy(\d\d)_amount", k)
            try:
                if m and aid and float(v or 0) > 0:
                    have.add((aid, 2000 + int(m.group(1))))
            except ValueError:
                pass
    return have


def numbering_gaps(receipts: dict[str, dict]) -> dict[int, list[str]]:
    """Missing numbers in the main AF series per FY, up to the highest seen."""
    by_fy: dict[int, set[int]] = {}
    for no, r in receipts.items():
        if not r["is_rp"] and r.get("series_fy", r["fy"]) >= MIN_FY:
            by_fy.setdefault(r.get("series_fy", r["fy"]), set()).add(
                int(re.sub(r"\D", "", no.split("/")[0])))
    return {fy: [f"AF{n:03d}" for n in range(1, max(ns) + 1) if n not in ns]
            for fy, ns in by_fy.items()}


# ------------------------------------------------------------------ plan + apply

def donation_id(receipt_no: str) -> str:
    return "DON-80G-" + receipt_no.replace("/", "-")


def _razorpay_row(r: dict, rzp: list[dict]) -> dict | None:
    """The Razorpay gift an RP receipt is for: same amount, within RP_MATCH_DAYS, preferring the
    same account. One candidate on amount and date alone is enough: one donor has two
    duplicate accounts, and her receipt and her Razorpay gift sat on different ones. Ambiguous → None."""
    def days(a, b):
        try:
            return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)
        except ValueError:
            return 999
    near = [d for d in rzp if abs(float(d.get("amount") or 0) - r["amount"]) < 0.5
            and days(d.get("date") or "", r["date"]) <= RP_MATCH_DAYS]
    same = [d for d in near if r["account_id"] and d.get("account_id") == r["account_id"]]
    for hits in (same, near):
        if len(hits) == 1:
            return hits[0]
    return None


def plan(receipts: dict[str, dict]) -> dict:
    """What a run would do. Pure: reads the DB, writes nothing."""
    existing = {d["donation_id"]: d for d in webdb.rows("donations")}
    rzp = [d for d in existing.values() if d.get("platform") == "Razorpay"]
    acct_type = {a["account_id"]: (a.get("type") or "") for a in webdb.rows("accounts")}
    acct_name = {a["account_id"]: (a.get("account_name") or "") for a in webdb.rows("accounts")}
    grants = grants_by_account_fy()
    p = {"insert": [], "stamp": [], "unchanged": [], "rp_unmatched": [], "no_account": [],
         "no_grant": [], "gaps": numbering_gaps(receipts)}
    for no, r in sorted(receipts.items()):
        if r["is_rp"]:
            row = _razorpay_row(r, rzp)
            if not row:
                p["rp_unmatched"].append(r)
            elif row.get("receipt_no") != no:
                p["stamp"].append((row["donation_id"], r))
            continue
        did = donation_id(no)
        if did in existing:
            p["unchanged"].append(r)
        else:
            p["insert"].append(_row(r, did, acct_type, acct_name))
        if not r["account_id"]:
            p["no_account"].append(r)
        elif (r["account_id"], r["fy"]) not in grants:
            p["no_grant"].append(r)
    return p


def _row(r: dict, did: str, acct_type: dict, acct_name: dict) -> dict:
    aid = r["account_id"]
    kind = acct_type.get(aid, "")
    now = webdb.now_iso()
    return {
        "donation_id": did, "platform": PLATFORM, "source": SOURCE,
        "entity": "AF India", "legal_entity": "AF India", "currency": "INR",
        "date": r["date"], "year": (r["date"] or "")[:4], "amount": r["amount"],
        "amount_usd": "", "net_amount": r["amount"], "fees": "", "match_amount": "",
        "donor_name": r["donor"], "account_name": acct_name.get(aid, r["donor"]),
        "account_id": aid, "contact_id": r["contact_id"],
        "tag_type": ("Individual" if kind == "Individual" else "Institution") if aid else "",
        "tag_source": ("auto_match_80g" if aid else ""), "tag_reason": r["how"],
        "tagged_by": ACTION if aid else "", "tagged_at": now if aid else "",
        "payment_method": r["mode"], "receipt_no": r["receipt_no"],
        "receipt_type": "80G", "receipt_donor": r["donor"],
        "notes": f"80G receipt {r['receipt_no']}, issued {r['issued'] or '?'}. "
                 f"Purpose: {r['purpose'] or '—'}.",
        "ingested_at": now, "bank_ref": "", "bank_deposit_id": "", "parent_donation_id": "",
        "donor_email": "", "donor_phone": "", "company": "", "poc": "",
        "source_link": "", "source_tab": "", "source_row": "",
    }


UNMATCHED = "Unmatched"


def _listing(svc, folder: str, drive_id: str, archive: dict) -> dict:
    if folder not in archive:
        lst = svc.files().list(q=f"'{folder}' in parents and trashed = false",
                               corpora="drive", driveId=drive_id, includeItemsFromAllDrives=True,
                               supportsAllDrives=True, pageSize=1000,
                               fields="files(id, name, webViewLink)").execute()
        archive[folder] = {f["name"]: f for f in lst.get("files", [])}
    return archive[folder]


def _link(f: dict) -> str:
    return f.get("webViewLink") or f"https://drive.google.com/file/d/{f['id']}/view"


def file_pdf(svc, r: dict, matched: bool, cache: dict, archive: dict) -> str:
    """The receipt's link in the AF India archive, filing a copy there first if none is.

    Matched receipts go in "05. 80G Receipts › FY 2026-27", ones with no account yet in its
    "Unmatched" subfolder (11 Nov 2026), so what still needs tagging is one folder to
    look at. Once a receipt is tagged, the next run moves the same file up: its id, and so the
    link on the gift, stay the same."""
    import drive_config
    import server
    drive_id, root = drive_config.receipts_target("AF India")
    fy = f"FY {r['fy'] - 1}-{r['fy'] % 100:02d}"       # the year the money came in
    main = server._rw_folder(svc, fy, root, cache, drive_id=drive_id)
    unm = server._rw_folder(svc, UNMATCHED, main, cache, drive_id=drive_id)
    want, other = (main, unm) if matched else (unm, main)
    name = canonical_filename(r["receipt_no"])
    have = _listing(svc, want, drive_id, archive).get(name)
    if have:
        return _link(have)
    moved = _listing(svc, other, drive_id, archive).pop(name, None)
    if moved:
        f = svc.files().update(fileId=moved["id"], addParents=want, removeParents=other,
                               supportsAllDrives=True, fields="id, webViewLink").execute()
    else:
        from googleapiclient.http import MediaIoBaseUpload
        f = svc.files().create(
            body={"name": name, "parents": [want], "appProperties": {"af_80g": r["receipt_no"]}},
            media_body=MediaIoBaseUpload(io.BytesIO(r.get("pdf") or r["fetch"]()), mimetype="application/pdf"),
            supportsAllDrives=True, fields="id, webViewLink").execute()
    archive[want][name] = f
    return _link(f)


def apply(p: dict, receipts: dict[str, dict], svc) -> dict:
    """Upsert-only: inserts new receipt rows, stamps receipt numbers on Razorpay rows, files PDFs.
    Never deletes a row and never overwrites a field a person set."""
    cache, archive, filed = {}, {}, 0
    links = {}
    # Matched = an account now, from this run's matching or from a person tagging the gift on
    # Bank Recon since. RP receipts are Razorpay gifts, which carry their own donor.
    tagged = {d["donation_id"] for d in webdb.rows("donations", "IFNULL(account_id,'') <> ''")}
    # Staging runs this same nightly job with the same Drive service account. The Finance drive is
    # prod's, so staging writes its own DB rows but files and moves nothing.
    staging = os.environ.get("AVANTI_ENV") == "staging"
    for r in ([] if staging else receipts.values()):
        matched = bool(r["is_rp"] or r["account_id"] or donation_id(r["receipt_no"]) in tagged)
        try:
            links[r["receipt_no"]] = file_pdf(svc, r, matched, cache, archive)
            filed += 1
        except Exception as e:  # noqa: BLE001 — filing failure is reported; the row still lands
            print(f"[80g] filing {r['receipt_no']} FAILED: {type(e).__name__}: {e}", flush=True)
    with webdb._conn() as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(donations)")}
        for row in p["insert"]:
            row = {k: v for k, v in {**row, "receipt_link": links.get(row["receipt_no"], "")}.items()
                   if k in cols}
            c.execute(f"INSERT OR IGNORE INTO donations({','.join(row)}) "
                      f"VALUES({','.join('?' * len(row))})", list(row.values()))
        for did, r in p["stamp"]:
            c.execute("UPDATE donations SET receipt_no = ?, "
                      "receipt_link = CASE WHEN IFNULL(receipt_link,'') = '' THEN ? ELSE receipt_link END "
                      "WHERE donation_id = ? AND IFNULL(receipt_no,'') = ''",
                      (r["receipt_no"], links.get(r["receipt_no"], ""), did))
        # Rows already in: fill a receipt link the first run could not file.
        for r in receipts.values():
            if not r["is_rp"] and links.get(r["receipt_no"]):
                c.execute("UPDATE donations SET receipt_link = ? WHERE donation_id = ? "
                          "AND IFNULL(receipt_link,'') = ''",
                          (links[r["receipt_no"]], donation_id(r["receipt_no"])))
    for row in p["insert"]:
        webdb.log("donations", row["donation_id"], "insert",
                  f"80G receipt {row['receipt_no']} ₹{row['amount']:,.0f} {row['donor_name']}", ACTION)
    for did, r in p["stamp"]:
        webdb.log("donations", did, "update", f"receipt_no={r['receipt_no']}", ACTION)
    return {"inserted": len(p["insert"]), "stamped": len(p["stamp"]), "filed": filed}


def run(apply_changes: bool = False, mail: bool = True) -> dict:
    """The CLI, the admin's search (mail_searches.py), and with mail=False the money-chain step
    (`housekeeping step 80g_receipts`), which reads Drive only. Returns the counts + the worklists."""
    svc = _drive()
    receipts = collect(from_drive(svc) + (from_gmail() if mail else []))
    match(receipts)
    p = plan(receipts)
    out = {"receipts": len(receipts), "insert": len(p["insert"]), "stamp": len(p["stamp"]),
           "unchanged": len(p["unchanged"]),
           "rp_unmatched": [r["receipt_no"] for r in p["rp_unmatched"]],
           "no_account": [f"{r['receipt_no']} {r['donor']}" for r in p["no_account"]],
           "no_grant": [f"{r['receipt_no']} {r['donor']}" for r in p["no_grant"]],
           "gaps": p["gaps"]}
    if apply_changes:
        out.update(apply(p, receipts, svc))
    return {**out, "_plan": p, "_receipts": receipts}


def _report(res: dict) -> None:
    p, rs = res["_plan"], res["_receipts"]
    print(f"{res['receipts']} receipts (FY{MIN_FY - 2001}-{MIN_FY - 2000} on)")
    print(f"\nNEW gift rows ({len(p['insert'])}):")
    for row in p["insert"]:
        r = rs[row["receipt_no"]]
        src = "+".join(k for k in ("drive", "gmail") if r[k])
        print(f"  {row['receipt_no']:<14}{row['date']:<12}₹{row['amount']:>14,.0f}  "
              f"{row['donor_name'][:38]:<38} → {row['account_name'][:30] or '—'} ({r['how']}; {src})")
    print(f"\nRazorpay rows to stamp with their receipt ({len(p['stamp'])}):")
    for did, r in p["stamp"]:
        print(f"  {r['receipt_no']:<16} → {did}")
    for key, title in (("rp_unmatched", "RP receipts with no single Razorpay gift"),
                       ("no_account", "Receipts with NO account (tag on Bank Recon)"),
                       ("no_grant", "Accounts with NO grant for that FY (add one)")):
        print(f"\n{title} ({len(p[key])}):")
        for r in p[key]:
            print(f"  {r['receipt_no']:<16}{r['date']:<12}₹{r['amount']:>12,.0f}  {r['donor']}")
    print("\nOnly in email, not yet on Drive:",
          ", ".join(no for no, r in sorted(rs.items()) if not r["drive"]) or "none")
    for fy, gaps in res["gaps"].items():
        print(f"Numbering gaps FY{fy}: {', '.join(gaps) or 'none'}")
    if "inserted" in res:
        print(f"\nAPPLIED: {res['inserted']} inserted, {res['stamped']} stamped, {res['filed']} filed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write rows and file PDFs")
    _report(run(apply_changes=ap.parse_args().apply))
