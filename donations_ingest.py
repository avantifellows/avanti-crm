"""The shared toolkit for donations — matching gifts to donors and banks.

This module is mostly a LIBRARY the per-platform importers (Stripe, Chase,
Benevity, Razorpay, …) and the web app all import. It holds the common logic
for the donations table: normalising a raw platform row into our schema,
matching a gift to the right donor account (`match_donation`), reconciling a
gift against the matching bank deposit (`reconcile_bank_deposits`), and the
bank-aggregator keyword rules. A gift it can't match to a donor is flagged
`unmapped=1` for review in the web app.

History: this file once also *pulled* a Google "Donor Tracker" sheet via its
`run()` entry point; that's legacy and `__main__` is now a no-op. The nightly
reconcile entry point is `reconcile_only.py`; new donations are uploaded /
API-pulled through the web app and handled by the per-platform `*_import.py`.

Schema: see webdb.HUMAN_DDL["donations"].
"""
from __future__ import annotations
import drive_config

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import donor_match
import webdb
from constants import secret_path

SHEET_ID = drive_config.SHEETS["donations"]
SA_PATH = secret_path("service_account.json")
SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]

TABS: dict[str, str] = {}
# All Google Sheet ingest tabs retired. CSVs / API are the canonical
# sources now:
#   Chase            → chase_csv_import.py / chase_pdf_import.py
#   Benevity USA+IN  → benevity_csv_import.py
#   Fidelity         → fidelity_csv_import.py
#   Razorpay         → razorpay_api_import.py
#   Chariot (DAFs)   → chariot_api_import.py
#   Bonterra         → bonterra_csv_import.py
#   Give Freely      → givefreely_csv_import.py
#   Crowdrise        → crowdrise_csv_import.py
# `donations_ingest.run()` is kept as a library import (other modules
# pull match_donation, reconcile_bank_deposits, etc.) but `__main__`
# is now a no-op. The nightly cron entry uses reconcile_only.py.
# Avanti receiving entity per platform.
ENTITY = {
    "Chase": "AF USA", "Benevity-USA": "AF USA", "Fidelity": "AF USA", "Chariot": "AF USA",
    "Benevity-India": "AF India", "Razorpay": "AF India",
}
# bank_ref / donor_name substrings used to match a Chase aggregator row back
# to its platform-detail rows during reconciliation.
PLATFORM_BANK_KEYWORDS = {
    # AOGF (American Online Giving Foundation) is Benevity's USA payout
    # entity. Chase bank descriptions abbreviate it as 'Amer Online Giv1';
    # we accept both the full name and the truncated form.
    "Benevity-USA": ["benevity", "american online giving foundation",
                     "amer online giv", "aogf"],
    "Benevity-India": ["benevity"],
    "Razorpay": ["razorpay"],
    "Fidelity": ["fidelity", "fidelity investm"],
    # Transfers out of the Chariot Deposit Account. A guess until the first transfer lands:
    # add Chase's actual words here if it names them differently (chariot_api_import).
    "Chariot": ["chariot", "givechariot"],
    # Bonterra disabled for auto-reconciliation: only 3 specific CAF America
    # matching-gift CSV rows are tracked, while Chase Bonterratech.Com small
    # credits are a separate direct-donate flow. Keyword matching would
    # mis-pair them. Re-enable when full CSV coverage exists.
    # "Bonterra": ["bonterra", "bonterratech", "cybergrants",
    #              "charities aid foundation", "caf america"],
    # Give Freely browser-extension donations are paid out via Our Change
    # Foundation; Chase row says 'Orig CO Name:Ourchangefoundat'.
    "Give-Freely": ["ourchangefoundat", "our change foundation",
                    "give freely", "givefreely"],
    # Stripe payouts roll up many small per-donor donations into a single
    # ACH transfer. Awaiting stripe_csv_import.py for per-donor children.
    "Stripe": ["stripe", "stripe payments"],
}
# Broader set: ANY Chase row whose bank_ref / donor_name / account_name
# contains one of these substrings is a platform-aggregator bank deposit.
# Lives in constants.py — re-exported here for backwards compat.
from constants import BANK_DEPOSIT_KEYWORDS, PENDING_SOURCES  # noqa: E402,F401


def _credentials():
    """env var (VM, set by sync_individuals.sh) → file (local) → ADC."""
    from google.oauth2 import service_account
    sa_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if sa_json:
        return service_account.Credentials.from_service_account_info(json.loads(sa_json), scopes=SCOPES)
    if Path(SA_PATH).exists():
        return service_account.Credentials.from_service_account_file(SA_PATH, scopes=SCOPES)
    import google.auth
    creds, _ = google.auth.default(scopes=SCOPES)
    return creds


def _svc():
    from googleapiclient.discovery import build
    return build("sheets", "v4", credentials=_credentials(), cache_discovery=False).spreadsheets()


def _fetch(svc, tab: str) -> list[list[str]]:
    r = svc.values().get(spreadsheetId=SHEET_ID, range=f"'{tab}'!A1:AC").execute()
    return r.get("values", [])


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _num(v) -> float:
    s = re.sub(r"[^\d.\-]", "", _s(v))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def _parse_date(s: str) -> tuple[str, str]:
    """→ (iso_date, year). Tolerates several formats; returns ("","") if junk."""
    s = _s(s)
    if not s:
        return "", ""
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ",
                "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%d/%m/%y",
                "%d/%m/%Y %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s.split("T")[0] if fmt.startswith("%Y-%m-%d") and "T" not in fmt else s, fmt)
            return d.strftime("%Y-%m-%d"), str(d.year)
        except ValueError:
            continue
    # last-ditch: extract a YYYY out of the string
    m = re.search(r"(20\d{2})", s)
    return ("", m.group(1)) if m else ("", "")


def _did(platform: str, row_idx: int, payload: dict) -> str:
    """Stable per-row id so re-runs upsert in place. Hash includes a few
    payload fields so a manual cell tweak shifts the id and shows as a new
    row — surface in changelog rather than silently overwrite."""
    sig = "|".join(_s(payload.get(k)) for k in ("date", "amount", "donor_name", "account_name", "bank_ref"))
    h = hashlib.sha1(f"{platform}:{row_idx}:{sig}".encode()).hexdigest()[:10]
    return f"DON-{platform.upper().replace('-','')}-{row_idx:04d}-{h}"


# ---------------- parsers (one per tab) -----------------

def parse_chase(rows: list[list[str]]) -> list[dict]:
    """Chase Bank Credits: left A-K bank statement, right L-X reconciliation tag."""
    if len(rows) < 2:
        return []
    out = []
    # header row is row 0; data starts row 1
    for i, r in enumerate(rows[1:], start=2):  # row 2 = first data row in sheet
        r = list(r) + [""] * (max(0, 25 - len(r)))
        bank_ref = _s(r[2])
        donor_n_left = _s(r[3])
        amount = _num(r[4])
        pay_method = _s(r[5])
        ind_inst = _s(r[7]).rstrip()  # "Individual"/"Institution"
        date_iso, year = _parse_date(r[0])
        # right block (cols L=11 .. X=23, Y=24)
        ind_donor = _s(r[16])  # Individal Donor / Contact
        inst_tag = _s(r[17])   # Insitutional Donor Name / Donation Type
        poc = _s(r[22])
        notes = " | ".join(x for x in (_s(r[23]), _s(r[24])) if x)
        # tag_type + account_name + donor_name
        ti = ind_inst.lower()
        if not amount and not bank_ref and not donor_n_left:
            continue  # blank/sep row
        # Col R sometimes holds a label ("Individual"/"Institution"/"Institutional"
        # / "Reconciliation") rather than a real org name. In that case the
        # actual account name lives in col Q (Individal Donor / Contact) — a
        # DAF / wire from an institution where the underlying human donor is
        # named on col Q (e.g. a centre's wire → the individual behind it).
        inst_label = inst_tag.strip().lower()
        IS_LABEL = inst_label in ("individual", "institution", "institutional", "reconciliation", "")
        legal = ""
        if "reconciliation" in inst_label:
            tag_type = "Reconciliation"
            account_name = ""
            donor_name = donor_n_left or bank_ref
        elif IS_LABEL and ind_donor:
            # Col R is a label, col Q has the real donor → tag to that human.
            tag_type = "Individual"
            donor_name = ind_donor
            account_name = ind_donor
            # Legal donor on the wire = the institution/sender (the bank ref
            # OR the col D donor name, e.g. "Shri Example Center for Education").
            legal = bank_ref or donor_n_left or ind_donor
        elif ti.startswith("ind"):
            tag_type = "Individual"
            donor_name = ind_donor or donor_n_left or bank_ref
            account_name = ind_donor or donor_name
        elif ti.startswith("inst"):
            tag_type = "Institution"
            account_name = inst_tag or bank_ref
            donor_name = donor_n_left or bank_ref
        else:
            tag_type = ""
            donor_name = ind_donor or donor_n_left or bank_ref
            account_name = inst_tag or ind_donor or bank_ref
        out.append({
            "platform": "Chase", "entity": "AF USA",
            "date": date_iso, "year": year, "currency": "USD",
            "amount": amount, "amount_usd": amount,
            "donor_name": donor_name, "donor_email": "", "donor_phone": "", "company": "",
            "bank_ref": bank_ref, "payment_method": pay_method,
            "account_name": account_name, "tag_type": tag_type,
            "legal_entity": legal or account_name or donor_name,
            "match_amount": 0.0, "fees": 0.0, "net_amount": amount,
            "source_link": "", "source_tab": "Chase Bank Credits", "source_row": i,
            "poc": poc, "notes": notes,
        })
    return out


def _parse_benevity(rows: list[list[str]], tab_label: str, currency_hint: str | None) -> list[dict]:
    """Benevity USA / India: split into two donations.py rows when both an
    employee donation AND an employer match exist on a single sheet row.
    Donation row credits the employee; Workplace-Match row credits the employer
    foundation (matched via `company`). `parent_donation_id` links the pair.
    Row 1 of the sheet is 'Last Updated: …'; headers live on row 2."""
    if len(rows) < 3:
        return []
    hdr = [h.strip() for h in rows[1]]
    def col(name: str, after: int = 0) -> int:
        for i in range(after, len(hdr)):
            if hdr[i].lower() == name.lower():
                return i
        return -1
    iC, iF, iL, iE = col("Company"), col("Donor First Name"), col("Donor Last Name"), col("Email")
    iCur, iAmt, iMatch = col("Currency"), col("Total Donation to be Acknowledged"), col("Match Amount")
    iFee1, iFee2 = col("Cause Support Fee"), col("Merchant Fee")
    iCred = col("Benevity Credit")  # India only
    iDate, iLink = col("Donation Date"), col("Source Link")
    iPeriod = col("Period End Date")  # when Benevity paid out → bank date is shortly after
    # Right-block team-mapped canonical fields (cols S+U on USA tab, T+V on
    # India tab) — used in preference to the raw First+Last / Company headers
    # so the team's manual donor attribution wins over the Benevity export.
    iIndDonorR = col("Individal Donor / Contact", after=13)
    iCompanyR = col("Company", after=13)
    out = []
    platform = "Benevity-USA" if "USA" in tab_label else "Benevity-India"
    for i, r in enumerate(rows[2:], start=3):
        r = list(r) + [""] * (max(0, len(hdr) - len(r)))
        first, last = _s(r[iF]) if iF >= 0 else "", _s(r[iL]) if iL >= 0 else ""
        first = "" if first.lower() == "not shared by donor" else first
        last = "" if last.lower() == "not shared by donor" else last
        raw_name = (first + " " + last).strip()
        # Team's canonical donor lives in col S (USA) / col T (India). Prefer
        # it; fall back to the raw Benevity First+Last if blank.
        team_donor = _s(r[iIndDonorR]) if iIndDonorR >= 0 else ""
        donor_name = team_donor or raw_name
        email = _s(r[iE]) if iE >= 0 else ""
        email = "" if email.lower() == "not shared by donor" else email
        # Same: team col U/V company beats Benevity-export col A company.
        team_company = _s(r[iCompanyR]) if iCompanyR >= 0 else ""
        company = team_company or (_s(r[iC]) if iC >= 0 else "")
        currency = _s(r[iCur]) if iCur >= 0 else (currency_hint or "")
        amount = _num(r[iAmt]) if iAmt >= 0 else 0.0
        match = _num(r[iMatch]) if iMatch >= 0 else 0.0
        fees = (_num(r[iFee1]) if iFee1 >= 0 else 0.0) + (_num(r[iFee2]) if iFee2 >= 0 else 0.0)
        net_base = (_num(r[iCred]) if iCred >= 0 else 0.0)  # Benevity-India net field, if present
        date_iso, year = _parse_date(r[iDate]) if iDate >= 0 else ("", "")
        period_end_iso, _ = _parse_date(r[iPeriod]) if iPeriod >= 0 else ("", "")
        link = _s(r[iLink]) if iLink >= 0 else ""
        if not (amount or match) and not donor_name and not company:
            continue
        base = {"platform": platform, "entity": ENTITY.get(platform, ""),
                "date": date_iso, "year": year, "currency": currency,
                "donor_email": email, "donor_phone": "", "company": company,
                "bank_ref": "", "payment_method": "Benevity",
                "fees": fees, "match_amount": match,
                "source_link": link, "source_tab": tab_label, "source_row": i,
                "poc": "", "notes": "",
                # Carried only through reconciliation — not persisted on the row.
                "_period_end": period_end_iso}
        # Employee donation row (omit if no donor_name OR amount==0)
        anon_label = f"Anonymous ({ENTITY.get(platform, '')})"  # e.g. "Anonymous (AF USA)"
        # Anonymous donor path — covers both blank donor_name and team's
        # placeholder strings ("Anonymous (TBD)" etc.). Single
        # Individual row to the entity's Anonymous account. Benevity sometimes
        # duplicates the same money in both Total Donation + Match Amount
        # columns for employer-only matching gifts, so take max(amount, match).
        is_anon = (not donor_name) or "anonymous" in donor_name.lower()
        if is_anon:
            paid = max(amount, match)
            if paid > 0:
                out.append({**base, "amount": paid,
                            "amount_usd": paid if currency == "USD" else 0.0,
                            "donor_name": "", "account_name": anon_label,
                            "legal_entity": anon_label,
                            "tag_type": "Individual",
                            "net_amount": net_base or max(0.0, paid - fees),
                            "_pair_role": "donation"})
            continue
        # Named donor — credit them for amount AND/OR match per the rules:
        #  amount > 0           → explicit donation row (always to the donor).
        #  amount > 0, match > 0 → also emit Workplace-Match row to company.
        #  amount = 0, match > 0 → Benevity reported as employer-match alone
        #                         (Cisco/Tower payroll pattern) — credit the
        #                         employee.
        if amount > 0:
            out.append({**base, "amount": amount,
                        "amount_usd": amount if currency == "USD" else 0.0,
                        "donor_name": donor_name, "account_name": donor_name,
                        "legal_entity": donor_name,
                        "tag_type": "Individual",
                        "net_amount": max(0.0, amount - (fees if not match else 0)),
                        "_pair_role": "donation"})
        if match > 0 and amount == 0:
            out.append({**base, "amount": match,
                        "amount_usd": match if currency == "USD" else 0.0,
                        "donor_name": donor_name, "account_name": donor_name,
                        "legal_entity": donor_name,
                        "tag_type": "Individual",
                        "net_amount": net_base or match,
                        "_pair_role": "donation"})
        elif match > 0 and amount > 0:
            out.append({**base, "amount": match,
                        "amount_usd": match if currency == "USD" else 0.0,
                        "donor_name": donor_name,  # kept for traceability
                        "account_name": company or anon_label,
                        "legal_entity": company or anon_label,
                        "tag_type": "Workplace-Match",
                        "net_amount": net_base or match,
                        "_pair_role": "match"})
    return out


def parse_benevity_usa(rows): return _parse_benevity(rows, "Online Giving/ Benevity/USA", "USD")
def parse_benevity_india(rows): return _parse_benevity(rows, "Benevity India List", "INR")


def parse_razorpay(rows: list[list[str]]) -> list[dict]:
    if len(rows) < 3:
        return []
    hdr = [h.strip() for h in rows[1]]
    def col(n):
        for i, h in enumerate(hdr):
            if h.lower() == n.lower():
                return i
        return -1
    iF, iL, iE, iPh = col("Donor First Name"), col("Donor Last Name"), col("Email"), col("Phone")
    iCur, iAmt = col("Currency"), col("Amount")
    iFee, iTax, iCred = col("Platform Fee"), col("Tax deduction"), col("Razorpay Credit")
    iDate, iLink = col("Donation Date"), col("Source Link")
    out = []
    for i, r in enumerate(rows[2:], start=3):
        r = list(r) + [""] * (max(0, len(hdr) - len(r)))
        donor_name = (_s(r[iF]) + " " + _s(r[iL])).strip() if iF >= 0 and iL >= 0 else ""
        amount = _num(r[iAmt]) if iAmt >= 0 else 0.0
        if not amount:
            continue
        donor_label = donor_name or "Anonymous (AF India)"
        fees = (_num(r[iFee]) if iFee >= 0 else 0.0) + (_num(r[iTax]) if iTax >= 0 else 0.0)
        net = _num(r[iCred]) if iCred >= 0 else max(0.0, amount - fees)
        date_iso, year = _parse_date(r[iDate]) if iDate >= 0 else ("", "")
        out.append({
            "platform": "Razorpay", "entity": "AF India",
            "date": date_iso, "year": year,
            "currency": _s(r[iCur]) if iCur >= 0 else "INR",
            "amount": amount, "amount_usd": 0.0,
            "donor_name": donor_name, "donor_email": _s(r[iE]) if iE >= 0 else "",
            "donor_phone": _s(r[iPh]) if iPh >= 0 else "", "company": "",
            "bank_ref": "", "payment_method": "Razorpay",
            "account_name": donor_label, "legal_entity": donor_label,
            "tag_type": "Individual",
            "match_amount": 0.0, "fees": fees, "net_amount": net,
            "source_link": _s(r[iLink]) if iLink >= 0 else "",
            "source_tab": "Razorpay India", "source_row": i,
            "poc": "", "notes": "",
        })
    return out


def parse_fidelity(rows: list[list[str]]) -> list[dict]:
    """Fidelity Charitable Giving — each row is a DAF grant from a giving
    fund to Avanti. The human donor is the Addressee Name (the DAF
    recommender); legal_entity is the Giving Account Name (the fund itself,
    which shows on the receipt). Per the sheet tab title these are
    'already in statement credit' — i.e. they sum into Chase Fidelity
    deposits; the reconciler links them via bank_deposit_id."""
    if len(rows) < 2:
        return []
    hdr = [h.strip() for h in rows[0]]
    def col(name: str) -> int:
        for i, h in enumerate(hdr):
            if h.lower() == name.lower():
                return i
        return -1
    iAmt = col("Grant Amount")
    iDate = col("Effective Date")
    iGiving = col("Giving Account Name")
    iAddr = col("Addressee Name")
    iIndDonor = col("Individal Donor / Contact")  # right-block: team-tagged human donor
    iAck = col("Special Purpose")
    iGrantId = col("Grant Id")
    # NOTE: col 'Primary Name' is always 'AVANTI FELLOWS USA' (we're the payee)
    # — must NOT be used as the donor. Real donor priority:
    #   col 'Individal Donor / Contact' → col 'Addressee Name' → col 'Giving Account Name'.
    out = []
    seen_grant_ids: set[str] = set()
    for i, r in enumerate(rows[1:], start=2):
        r = list(r) + [""] * (max(0, len(hdr) - len(r)))
        amount = _num(r[iAmt]) if iAmt >= 0 else 0.0
        date_iso, year = _parse_date(r[iDate]) if iDate >= 0 else ("", "")
        giving = _s(r[iGiving]) if iGiving >= 0 else ""
        addressee = _s(r[iAddr]) if iAddr >= 0 else ""
        ind_donor = _s(r[iIndDonor]) if iIndDonor >= 0 else ""
        donor_name = ind_donor or addressee or giving  # human if available, else the fund
        if not amount and not donor_name:
            continue
        # Fidelity grant_id is the immutable Fidelity Charitable reference;
        # if the same id appears twice in the sheet (user accidentally
        # added the row twice) we drop the second occurrence.
        gid = _s(r[iGrantId]) if iGrantId >= 0 else ""
        if gid and gid in seen_grant_ids:
            continue
        if gid:
            seen_grant_ids.add(gid)
        out.append({
            "platform": "Fidelity", "entity": "AF USA",
            "date": date_iso, "year": year, "currency": "USD",
            "amount": amount, "amount_usd": amount,
            "donor_name": donor_name, "donor_email": "", "donor_phone": "", "company": "",
            "bank_ref": "", "payment_method": "Fidelity DAF",
            "account_name": donor_name, "legal_entity": giving or donor_name,
            "tag_type": "Individual",
            "match_amount": 0.0, "fees": 0.0, "net_amount": amount,
            "source_link": "", "source_tab": "Fidelity Reports (already in statement credit)",
            "source_row": i, "poc": "",
            "notes": (f"Fidelity grant_id={_s(r[iGrantId])}" if iGrantId >= 0 and _s(r[iGrantId]) else "")
                   + (f" · {_s(r[iAck])}" if iAck >= 0 and _s(r[iAck]) else ""),
        })
    return out


PARSERS = {
    "Chase": parse_chase,
    "Benevity-USA": parse_benevity_usa,
    "Benevity-India": parse_benevity_india,
    # "Razorpay" sheet ingest dropped 2026-05-29 — DB is master, fed via
    # razorpay_api_import.py (API pull). Sheet tab kept as archive.
    "Fidelity": parse_fidelity,
}


# ---------------- matching -----------------

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# Honorifics we strip when normalizing donor names for dedup matching, so
# "Dr. Asha Rao" (CSV) and "Asha Rao" (sheet) collide.
_HONORIFIC_RE = re.compile(r"\b(dr|mr|mrs|ms|sir|jr|sr|prof)\.?\b", re.I)


def _norm_donor(s: str) -> str:
    """Like _norm but also drops honorifics before stripping punctuation."""
    s = _HONORIFIC_RE.sub("", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", s)


def dedup_sheet_row(c, platform: str, date: str, amount: float,
                    donor_name: str) -> tuple[int, dict | None]:
    """A CSV importer is about to insert a row from a richer source than
    the legacy sheet. Find legacy sheet rows that represent the SAME
    donation (same platform + date + amount + donor) and delete them so
    we don't double-count.

    Returns (deleted_count, carry_dict). carry_dict carries the deleted
    row's account_id / tag_type / notes so the caller can merge them
    into the new CSV row (preserves any manual tagging the team had
    applied via the right-block reconciliation cols).
    """
    if not (platform and date and amount and donor_name):
        return 0, None
    csv_n = _norm_donor(donor_name)
    if not csv_n:
        return 0, None
    candidates = c.execute(
        "SELECT donation_id, donor_name, account_id, tag_type, notes "
        "FROM donations WHERE platform = ? AND date = ? "
        "AND ABS(amount - ?) < 0.01 "
        "AND (source IS NULL OR source = '' OR source = 'sheet')",
        (platform, date, amount)).fetchall()
    deleted_ids: list[str] = []
    carry: dict | None = None
    for cid, sname, acct, tag, notes in candidates:
        sn = _norm_donor(sname or "")
        if not sn:
            continue
        # Match if normalized donor names overlap meaningfully:
        # one is a substring of the other (handles "Shankar" vs
        # "Asha Rao"), OR they share the last token.
        if (csv_n in sn or sn in csv_n
                or sn.endswith(csv_n[-6:]) and len(csv_n) >= 6):
            deleted_ids.append(cid)
            if carry is None and (acct or tag or notes):
                carry = {"account_id": acct or "", "tag_type": tag or "",
                         "notes": notes or ""}
    for cid in deleted_ids:
        c.execute("DELETE FROM donations WHERE donation_id = ?", (cid,))
    return len(deleted_ids), carry


def merge_carry_onto_row(row: dict, carry: dict | None) -> None:
    """If we deleted a manually-tagged sheet row in favour of a CSV row,
    pull its human edits onto the CSV row (only where the CSV is silent)."""
    if not carry:
        return
    if carry.get("account_id") and not row.get("account_id"):
        row["account_id"] = carry["account_id"]
    if carry.get("tag_type") and not row.get("tag_type"):
        row["tag_type"] = carry["tag_type"]
    if carry.get("notes"):
        existing = row.get("notes") or ""
        clue = "[from sheet] " + carry["notes"]
        if clue not in existing:
            row["notes"] = (existing + " · " + clue).lstrip(" ·") if existing else clue


def absorb_email_provisional(c, date: str, amount: float,
                             window_days: int = 3) -> tuple[int, dict | None]:
    """A canonical Chase statement row (PDF/CSV) is about to land. Supersede
    any provisional `chase_email:*` stub for the same amount within
    ±`window_days` of this date — these are placeholder credits added from a
    Chase email alert before the statement existed — so the canonical row
    enriches/replaces the stub instead of duplicating it. The date window
    absorbs received-vs-posted drift (a QuickDeposit "received" date can lag
    the statement "posted" date by a day or two).

    Returns (deleted_count, carry). carry holds any donor tagging the team
    added to the stub (account_id / contact_id / donor_name / account_name)
    so the caller can fill those onto the richer canonical row.
    """
    if not (date and amount):
        return 0, None
    stubs = c.execute(
        "SELECT donation_id, account_id, contact_id, donor_name, account_name "
        "FROM donations WHERE source LIKE 'chase_email:%' "
        "AND ABS(amount - ?) < 0.005 "
        "AND ABS(julianday(date) - julianday(?)) <= ?",
        (amount, date, window_days)).fetchall()
    if not stubs:
        return 0, None
    carry: dict | None = None
    deleted: list[str] = []
    for did, acct, cid, dname, aname in stubs:
        deleted.append(did)
        if carry is None:
            carry = {"account_id": acct or "", "contact_id": cid or "",
                     "donor_name": dname or "", "account_name": aname or ""}
    for did in deleted:
        c.execute("DELETE FROM donations WHERE donation_id = ?", (did,))
    return len(deleted), carry


def merge_email_carry_onto_row(row: dict, carry: dict | None) -> None:
    """Fill donor fields the canonical Chase row leaves blank from a
    superseded email-alert stub's manual tagging."""
    if not carry:
        return
    for k in ("account_id", "contact_id", "donor_name", "account_name"):
        if carry.get(k) and not row.get(k):
            row[k] = carry[k]


def build_match_indexes():
    accts = webdb.rows("accounts")
    contacts = webdb.rows("contacts")
    aliases = webdb.rows("donation_aliases")
    acct_by_norm = {}
    for a in accts:
        nm = a.get("account_name") or ""
        n  = _norm(nm)
        nd = _norm_donor(nm)
        if n:  acct_by_norm.setdefault(n,  a["account_id"])
        # Also index the honorific-stripped form so 'Dr. Asha Rao'
        # in a donation row finds the existing 'Asha Rao' account
        # (and vice versa).
        if nd and nd != n:
            acct_by_norm.setdefault(nd, a["account_id"])
    contact_by_norm = {}
    contact_by_email = {}
    for c in contacts:
        nm = c.get("full_name") or ""
        n  = _norm(nm)
        nd = _norm_donor(nm)
        if n:  contact_by_norm.setdefault(n,  c["contact_id"])
        if nd and nd != n:
            contact_by_norm.setdefault(nd, c["contact_id"])
        em = (c.get("primary_email") or "").lower().strip()
        if em:
            contact_by_email[em] = c["contact_id"]
    contact_account_lookup = {c["contact_id"]: (c.get("account") or "") for c in contacts}
    # alias: normalized name → (account_id, contact_id). Persists manual maps
    # across re-ingest so a user-tagged donor doesn't bounce back to unmapped.
    alias_by_norm: dict[str, tuple[str, str]] = {}
    for a in aliases:
        al = a.get("alias") or ""
        val = (a.get("account_id") or "", a.get("contact_id") or "")
        n  = _norm(al)
        nd = _norm_donor(al)
        if n:  alias_by_norm.setdefault(n,  val)
        if nd and nd != n:
            alias_by_norm.setdefault(nd, val)
    return (acct_by_norm, contact_by_norm, contact_by_email, contact_account_lookup, alias_by_norm,
            donor_match.People(accts, contacts))


def match_donation(d: dict, idx) -> dict:
    """Annotate the donation with account_id/contact_id/unmapped. Lookup
    order: alias table → email → contact-name → account-name. All exact
    normalized matches (no fuzzy). Workplace-Match rows credit the EMPLOYEE
    (donor-primary), with the employer recorded as text — see the WM branch.

    A name (alias, contact or account) that points to a person whose email we hold does not
    credit them when the gift came from a different one: the email's own contact is used if there
    is one, else the gift stays untagged with the match in tag_hint for a person to confirm
    (donor_match.py)."""
    acct_by_norm, contact_by_norm, contact_by_email, contact_account, alias_by_norm = idx[:5]
    people = idx[5] if len(idx) > 5 else donor_match.People([], [], [])
    email = d.get("donor_email") or ""
    def _lookup(idx_map, key):
        """Try both _norm and _norm_donor so honorifics on either side
        ('Dr. Foo' donor row → 'Foo' account, or vice versa) still hit."""
        if not key:
            return None
        return (idx_map.get(_norm(key)) or idx_map.get(_norm_donor(key)))
    if d.get("tag_type") == "Workplace-Match":
        # Donor-primary model (mirrors mapDonation + cleanWorkplaceMatches): the
        # EMPLOYEE whose gift triggered the match keeps the giving credit; the
        # employer is recorded as TEXT only, never credited as the account. The
        # old behaviour here credited the employer, which cleanWorkplaceMatches
        # then had to keep undoing every re-ingest. The paired parser puts the
        # employer in account_name/legal_entity and keeps the employee in
        # donor_name — so stash the employer, point account_name at the donor,
        # and fall through to the standard matcher (which resolves the employee).
        employer = (d.get("account_name") or d.get("company")
                    or d.get("legal_entity") or "").strip()
        if employer:
            d["company"] = employer
            d["legal_entity"] = employer
            # Soft-credit link to the employer's account (account_id stays the
            # EMPLOYEE). Blank if the employer isn't a CRM account.
            d["employer_account_id"] = _lookup(acct_by_norm, employer) or ""
        d["account_name"] = d.get("donor_name") or ""
        # no early return — standard matching below credits the employee
    aid, cid = "", ""
    # 1. alias — manual mapping wins
    for key in (d.get("donor_name"), d.get("account_name")):
        if key:
            a = _lookup(alias_by_norm, key)
            if a and (a[0] or a[1]):
                aid, cid = aid or a[0], cid or a[1]
                if aid:
                    break
    by_email = people.contact_for(email) or contact_by_email.get(email.lower().strip(), "")
    held = ("", "")                 # the match a different email stopped
    if people.differs(email, aid, cid):
        held, aid, cid = (aid, cid), "", ""
    # 2. email
    if not aid:
        aid = people.account_for(email)
    if not cid:
        cid = by_email
    # 3. contact name → contact → its account
    if not cid and not any(held) and d.get("donor_name"):
        cid = _lookup(contact_by_norm, d["donor_name"]) or ""
        if people.differs(email, "", cid):
            held, cid = ("", cid), ""
    if cid and not aid:
        acct_name = contact_account.get(cid, "")
        if acct_name:
            aid = _lookup(acct_by_norm, acct_name) or ""
    # 4. account name
    if not aid and not any(held) and d.get("account_name"):
        aid = _lookup(acct_by_norm, d["account_name"]) or ""
        if people.differs(email, aid):
            held, aid = (aid, ""), ""
    if any(held) and not aid and not cid:
        d["tag_hint"] = people.suggestion(email, *held)
    d["account_id"] = aid
    d["contact_id"] = cid
    return d


# --- Manual-tag preservation across re-imports -----------------------------
# CSV importers re-ingest by DELETE-ing every row for a source and re-inserting.
# Without preserving manual tagging, each re-upload wipes the account/contact a
# human assigned via the Tag UI or a batch script. These two helpers snapshot the
# manual tagging before the DELETE and re-apply it to the freshly-built rows
# (matched by donation_id, which importers derive deterministically).
#
# Only GENUINE human decisions are restored — tag_source manual_*/alias_*/tag_ui_*.
# Auto-matched rows (tag_source csv_donor/importer/blank) are left to the fresh
# importer logic + match_donation, which re-derive the same account_id; this avoids
# freezing a stale auto tag_type (e.g. a row the importer now classifies as
# Workplace-Match must not be pinned back to its old 'Individual').

_MANUAL_TAG_PREFIXES = ("manual", "alias", "tag_ui")
_PRESERVE_COLS = ("account_id", "contact_id", "donor_name", "account_name",
                  "tag_type", "company", "tag_source", "tag_reason",
                  "tagged_by", "tagged_at")


def snapshot_manual_tags(c, source: str) -> dict:
    """Capture the tagging columns of existing rows for `source`, keyed by
    donation_id, so restore_manual_tags() can re-apply manual decisions after a
    DELETE + re-insert. Call BEFORE the DELETE, on the same connection."""
    cols = ", ".join(("donation_id",) + _PRESERVE_COLS)
    snap = {}
    for row in c.execute(
        f"SELECT {cols} FROM donations WHERE source = ?", (source,)
    ).fetchall():
        snap[row[0]] = {k: (row[i + 1] or "") for i, k in enumerate(_PRESERVE_COLS)}
    return snap


def restore_manual_tags(row: dict, snapshot: dict) -> None:
    """Re-apply a manual tag captured by snapshot_manual_tags() onto a freshly
    built row (matched by donation_id), in place. Only fires for genuine human
    decisions; auto rows are left alone so the importer's own logic stands."""
    prev = snapshot.get(row.get("donation_id"))
    if not prev:
        return
    is_manual = (prev.get("tag_source") or "").startswith(_MANUAL_TAG_PREFIXES)
    from constants import NOISE_TAG_SET
    if is_manual and (prev.get("tag_type") or "") in NOISE_TAG_SET:
        # A person marked it Reimbursement / Not a donation (Bank Recon status, or Not a gift
        # on the Receipts queue). That decision has no account, so the branch below never
        # fired and match_donation re-credited the donor on the next re-import.
        row["tag_type"] = prev["tag_type"]
        row["account_id"] = row["contact_id"] = ""
        for k in ("tag_source", "tag_reason", "tagged_by", "tagged_at"):
            row[k] = prev.get(k) or ""
    elif is_manual and prev.get("account_id"):
        for k in ("account_id", "contact_id", "account_name", "donor_name",
                  "company", "tag_source", "tag_reason", "tagged_by", "tagged_at"):
            if prev.get(k):
                row[k] = prev[k]
        if prev.get("tag_type") and prev["tag_type"] != row.get("tag_type"):
            row["tag_type"] = prev["tag_type"]
    elif prev.get("contact_id") and not donor_match.held(row):
        row["contact_id"] = prev["contact_id"]


# Donor-name → tag_type reclassification for rows we don't want to count as
# real donations. Lives in constants.POST_CLASSIFY_RULES — re-exported
# here as NOISE_TAGS for backwards compat (reconcile_only.py imports it).
from constants import POST_CLASSIFY_RULES as NOISE_TAGS  # noqa: E402,F401


def persist_import(source: str, rows: list[dict], skip_reconcile: bool = False,
                   rows_in_csv: int | None = None) -> dict:
    """Shared tail for every CSV/API importer — the wipe-and-replace + match + reconcile
    that each `*_import.py` used to copy verbatim. The caller owns the format-specific
    parse + row-build (producing fully-formed donation dicts, each carrying `source` =
    `source`); this owns the DB side, so a fix here lands for every importer.

    Steps: snapshot this source's manual tags → DELETE the source's rows → for each row
    auto-match the donor + re-apply any manual tag → INSERT → (unless skip_reconcile)
    reconcile bank deposits and write the resolved bank_deposit_id/tag_type/account_id
    back → backfill contact_ids → auto fee adjustments. Returns the standard stats dict."""
    idx = build_match_indexes()
    period_end = max((r.get("date") or "" for r in rows if r.get("date")), default="")
    inserted = 0
    with webdb._conn() as c:
        snap = snapshot_manual_tags(c, source)
        c.execute("DELETE FROM donations WHERE source = ?", (source,))
        for row in rows:
            match_donation(row, idx)
            restore_manual_tags(row, snap)
            cols = ",".join(row.keys())
            qs = ",".join("?" * len(row))
            c.execute(f"INSERT INTO donations ({cols}) VALUES ({qs})", tuple(row.values()))
            inserted += 1
    rec_stats = None
    if not skip_reconcile:
        all_rows = webdb.rows("donations")
        rec_stats = reconcile_bank_deposits(all_rows)
        with webdb._conn() as c:
            for r in all_rows:
                c.execute("UPDATE donations SET bank_deposit_id=?, tag_type=?, account_id=? "
                          "WHERE donation_id=?",
                          (r.get("bank_deposit_id"), r.get("tag_type"),
                           r.get("account_id"), r["donation_id"]))
    contacts_linked = webdb.backfill_contact_ids(source_like=source)
    fee_adj = webdb.auto_fee_adjustments()
    return {"rows_in_csv": len(rows) if rows_in_csv is None else rows_in_csv,
            "rows_inserted": inserted, "source_tag": source, "period_end": period_end,
            "reconciliation": rec_stats, "contacts_linked": contacts_linked,
            "fee_adjustments": fee_adj}


# A Chase credit carrying one of these and an account IS the gift (the money came straight to the
# bank, or through a payer that names nobody), so no reconcile pass may turn it into a Bank-Deposit.
# Workplace-Match was missing until Dec 2026: an employer match paid through Fidelity lost its tag
# at the next reconcile and dropped out of the donor's giving.
DIRECT_GIFT_TAGS = ("Individual", "Institution", "Workplace-Match")


def reconcile_bank_deposits(rows: list[dict]) -> dict:
    """Period-driven reconciliation per the team's recipe:

      For each Benevity / Fidelity *Period Ending Date*, find the FIRST
      unused Chase deposit ON OR AFTER that date whose bank_ref matches
      the platform (Benevity ⇔ 'benevity' / 'american online giving' /
      'aogf'; Fidelity ⇔ 'fidelity'), within a 45-day window. Link every
      detail row in that period to that Chase deposit; flip the Chase
      row's tag_type to 'Bank-Deposit'.

      Previously we did a Chase-driven greedy match by date proximity,
      but the sheet's 'Statement Credit' column is unreliable, so this
      rebuilds the link purely from period_end + the next-Chase-after
      rule.

      Sum check: |sum(children) − deposit| ≤ max($50, 5% of deposit) ⇒
      'matched'; otherwise still linked but 'partial'.

      Razorpay India is not reconciled here (no India bank statement in
      the source sheet).

      Post-pass: any Chase row whose bank_ref looks like a platform
      aggregator (PayPal / Crowdrise / NFG / BonterraTech / Merlin /
      Our Change / INDIEGOGO / Americares) but wasn't picked up by any
      detail group is still flipped to 'Bank-Deposit' so it shows up on
      Bank Recon as an orphan deposit awaiting attribution.
    """
    from datetime import date as _date

    def _d(s: str):
        try:
            y, m, d = (s or "")[:10].split("-")
            return _date(int(y), int(m), int(d))
        except Exception:
            return None

    def _is_aggregator(r):
        if r.get("platform") != "Chase":
            return False
        if not (r.get("amount") or 0) > 0:
            return False
        if r.get("account_id") and r.get("tag_type") in DIRECT_GIFT_TAGS:
            return False
        return True

    # Reset bank_deposit_id on every non-Chase detail row so a previous
    # pass's wrong link (e.g. when a platform's keywords were since removed)
    # doesn't survive. We rebuild from scratch on each run.
    for r in rows:
        if r.get("platform") != "Chase":
            r["bank_deposit_id"] = ""
    # Bucket candidate Chase rows by platform (first keyword wins).
    chase_by_platform: dict[str, list[dict]] = {p: [] for p in PLATFORM_BANK_KEYWORDS}
    for r in rows:
        if not _is_aggregator(r):
            continue
        ref = ((r.get("bank_ref") or "") + " " + (r.get("donor_name") or "")
               + " " + (r.get("account_name") or "")).lower()
        for p, keys in PLATFORM_BANK_KEYWORDS.items():
            if any(k in ref for k in keys):
                chase_by_platform[p].append(r)
                break
    for lst in chase_by_platform.values():
        lst.sort(key=lambda r: r.get("date") or "")

    # Bucket detail rows by platform, then by period_end (fall back to
    # donation date when period_end is absent — e.g. Fidelity).
    detail_by_platform: dict[str, list[dict]] = {}
    for r in rows:
        p = r.get("platform")
        # Money still on its way (a clearing bank transfer, an undeposited cheque) is in no
        # deposit yet. Bucketed by date it rode along with a same-day gift into that gift's
        # payout (one donor's clearing $1,530 under another's 4 Nov Stripe deposit, Nov 2026).
        if (p in PLATFORM_BANK_KEYWORDS and (r.get("amount") or 0) > 0
                and not (r.get("source") or "").startswith(PENDING_SOURCES)):
            detail_by_platform.setdefault(p, []).append(r)

    stats = {"reconciled": 0, "partial": 0, "no_match": 0,
             "linked_rows": 0, "orphan_deposits_added": 0}
    # Track Chase rows already claimed across ALL platforms (period-driven
    # AND amount-match passes), so a single Chase deposit can't be linked
    # to children from two different platforms.
    used: set = set()
    # Benevity names the exact bank payment on every gift: link those first, deterministically,
    # and leave only what it can't name to the date guess below (benevity_link).
    import benevity_link
    stats["bank_ref_linked"] = benevity_link.link_by_bank_ref(rows, chase_by_platform, used)
    # Chariot bundles deposits into one transfer whenever someone moves the money out, so a
    # date guess would hang them on the wrong credit: its own pass matches whole deposits to the
    # cent, and anything it can't match stays unlinked (the date pass below skips Chariot).
    import chariot_api_import
    stats["chariot_linked"] = chariot_api_import.link_to_chase(rows, chase_by_platform, used)

    for platform, details in detail_by_platform.items():
        if platform == "Chariot":
            continue            # linked above, to the cent, or not at all
        details = [d for d in details if not d.get("bank_deposit_id")]
        chases = chase_by_platform.get(platform, [])
        if not chases:
            continue
        # Group details by period_end / donation date. period_end is the
        # persisted column; _period_end is the transient ingest-only field
        # (we read both so the function works during a sheet ingest AND on
        # already-persisted rows fetched from the DB).
        groups: dict[str, list[dict]] = {}
        for d in details:
            pe = (d.get("period_end") or d.get("_period_end") or d.get("date") or "")[:10]
            if not pe:
                continue
            groups.setdefault(pe, []).append(d)
        for pe in sorted(groups.keys()):
            pe_date = _d(pe)
            if not pe_date:
                continue
            chosen = None
            for cr in chases:
                cid = cr.get("donation_id")
                if cid in used:
                    continue
                cd = _d(cr.get("date") or "")
                if cd and cd >= pe_date and (cd - pe_date).days <= 45:
                    chosen = cr
                    break
            if not chosen:
                stats["no_match"] += 1
                continue
            grp = groups[pe]
            for d in grp:
                d["bank_deposit_id"] = chosen["donation_id"]
            chosen["tag_type"] = "Bank-Deposit"
            # Bank-Deposit row with children is purely a bank-side aggregator;
            # the donor identity belongs on the children. Clearing account_id
            # prevents donor totals from double-counting (parent + child).
            chosen["account_id"] = ""
            used.add(chosen["donation_id"])
            stats["linked_rows"] += len(grp)
            det_sum = sum(float(d.get("amount") or 0) for d in grp)
            tgt = float(chosen.get("amount") or 0)
            tol = max(50.0, tgt * 0.05)
            if abs(det_sum - tgt) <= tol:
                stats["reconciled"] += 1
            else:
                stats["partial"] += 1

    # Amount-match fallback. The period-driven keyword loop above only links
    # rows whose Chase deposit's bank_ref matches a platform keyword (e.g.
    # 'Fidelity Investm', 'Amer Online Giv1'). One-off CSV payments often
    # land on Chase under a generic descriptor instead — Bonterra's CAF
    # America matching gifts arrive as 'Remote Online Deposit' (paper
    # checks); some Fidelity DAF grants come labeled 'Mobile Deposit'.
    # For any platform CSV row still unlinked, scan unclaimed Chase
    # candidates within ±30 days whose amount matches to the cent.
    # Single-best match wins; if more than one candidate has the same
    # amount in the window, leave unmatched to avoid wrong pairing.
    _AF_USA_ENTITIES = {"AF USA"}
    _NON_DON_TAGS = {"Reimbursement", "Revenue", "Reconciliation",
                     "Udhyam-Pass-Through", "Platform-Payout"}
    chase_pool_by_entity: dict[str, list[dict]] = {}
    for r in rows:
        if (r.get("platform") == "Chase"
                and (r.get("amount") or 0) > 0
                and r.get("tag_type") not in _NON_DON_TAGS):
            chase_pool_by_entity.setdefault(r.get("entity") or "AF USA", []).append(r)
    # Group unlinked platform CSV rows by (entity, cents, ~date_bucket) and
    # match against available Chase rows of the same amount, pairwise.
    for entity, chases in chase_pool_by_entity.items():
        if entity not in _AF_USA_ENTITIES:
            continue
        # cents → list of Chase rows still available for amount-match.
        # NOTE: we include even Chase rows already tagged Individual/
        # Institution. When a user has manually directly-tagged the Chase
        # row AND we have a platform CSV row for the same money, they
        # represent the SAME donation. We collapse: Chase becomes
        # Bank-Deposit (account_id cleared by invariant), platform CSV
        # row becomes the donor-bearing child.
        by_cents: dict[int, list[dict]] = {}
        for c in chases:
            if c.get("donation_id") in used:
                continue
            by_cents.setdefault(int(round(float(c["amount"]) * 100)), []).append(c)
        # Bucket unlinked platform CSV rows by amount too. Money not yet in the bank
        # (a pending cheque, a clearing transfer) is never a child: its real gift IS the
        # deposit, which must keep its donor tag (constants.PENDING_SOURCES).
        platform_by_cents: dict[int, list[dict]] = {}
        for r in rows:
            if (r.get("platform") in (None, "", "Chase")
                    or (r.get("source") or "").startswith(PENDING_SOURCES)
                    or r.get("bank_deposit_id")
                    or not (r.get("amount") or 0) > 0
                    or (r.get("entity") or "") != entity):
                continue
            platform_by_cents.setdefault(
                int(round(float(r["amount"]) * 100)), []).append(r)
        for cents, plat_rows in platform_by_cents.items():
            chase_rows = list(by_cents.get(cents, []))
            if not chase_rows:
                continue
            # Sort both by date so 1:1 pairing is deterministic + minimal.
            plat_rows.sort(key=lambda r: r.get("date") or "")
            chase_rows.sort(key=lambda r: r.get("date") or "")
            # Greedy 1:1: each platform row claims the closest unused Chase
            # row in the ±30-day window (preferring on-or-after the CSV date).
            for pr in plat_rows:
                d_csv = _d(pr.get("date") or "")
                if not d_csv:
                    continue
                best = None
                best_score = None
                for cr in chase_rows:
                    if cr.get("donation_id") in used:
                        continue
                    d_chase = _d(cr.get("date") or "")
                    if not d_chase:
                        continue
                    delta_days = (d_chase - d_csv).days
                    if -2 <= delta_days <= 30:
                        score = (abs(delta_days), delta_days < 0)
                        if best_score is None or score < best_score:
                            best, best_score = cr, score
                if not best:
                    continue
                pr["bank_deposit_id"] = best["donation_id"]
                best["tag_type"] = "Bank-Deposit"
                best["account_id"] = ""  # invariant: parent has no donor id
                used.add(best["donation_id"])
                stats["linked_rows"] += 1
                stats["reconciled"] += 1
                stats.setdefault("amount_matched", 0)
                stats["amount_matched"] += 1

    # Orphan-deposit surfacing (platforms with no detail tab).
    from constants import NOISE_TAG_SET as _NOISE   # the one owner; includes "Not a donation"
    for r in rows:
        if r.get("platform") != "Chase" or not (r.get("amount") or 0) > 0:
            continue
        if r.get("tag_type") == "Bank-Deposit":
            continue
        if r.get("account_id") and r.get("tag_type") in DIRECT_GIFT_TAGS:
            continue
        # Don't overwrite explicit noise tags (PayPal ACCTVERIFY cents,
        # wire-fee refunds, etc.). Bank-Deposit is for actionable inflows.
        if r.get("tag_type") in _NOISE:
            continue
        ref = ((r.get("bank_ref") or "") + " " + (r.get("donor_name") or "")
               + " " + (r.get("account_name") or "")).lower()
        if any(k in ref for k in BANK_DEPOSIT_KEYWORDS):
            r["tag_type"] = "Bank-Deposit"
            stats["orphan_deposits_added"] += 1
    return stats


def _post_classify(rows: list[dict]) -> int:
    """Override tag_type for known noise donors so they exit the unmapped queue
    and don't count toward account totals. Idempotent — runs every ingest."""
    n = 0
    for r in rows:
        # Never reclassify synthetic reconciliation rows. Auto fee-adjustment rows
        # (webdb.auto_fee_adjustments) are labelled "<Platform> fee adjustment" and
        # carry tag_type 'Reconciliation' on purpose — but the platform name (e.g.
        # "Benevity-USA fee adjustment") matches a POST_CLASSIFY keyword, so without
        # this guard the nightly reconcile flipped them to Platform-Payout every run.
        did = r.get("donation_id") or ""
        if did.startswith("DON-ADJUST-") or (r.get("source") or "").startswith("auto_adjustment:"):
            continue
        nm = ((r.get("donor_name") or "") + " " + (r.get("account_name") or "")).lower()
        if not nm.strip():
            continue
        for tag, keys in NOISE_TAGS.items():
            if any(k in nm for k in keys):
                r["tag_type"] = tag
                n += 1
                break
    return n


# ---------------- main -----------------

def run(dry_run: bool = False, limit_tab: str | None = None) -> dict:
    webdb.ensure_schema()
    # No sheet tabs left to ingest (all retired to CSV/API importers) → there is nothing
    # to re-ingest, so DO NOT fall through to the wipe-and-replace below (it would DELETE
    # every sheet-sourced row and re-insert none). Bare `python donations_ingest.py` is a
    # no-op now; real ingest is the per-platform *_import.py + reconcile_only.py.
    if not TABS:
        return {"by_platform": {}, "total": 0, "matched": 0, "unmapped": 0,
                "note": "no sheet tabs configured — ingest is via *_import.py; run() is a no-op"}
    svc = _svc()
    idx = build_match_indexes()
    now = datetime.now(timezone.utc).isoformat()
    stats: dict = {"by_platform": {}, "total": 0, "matched": 0, "unmapped": 0}
    all_rows: list[dict] = []
    for platform, tab in TABS.items():
        if limit_tab and limit_tab.upper() != platform.upper():
            continue
        raw = _fetch(svc, tab)
        parsed = PARSERS[platform](raw)
        prev = None
        for r in parsed:
            r["donation_id"] = _did(platform, r["source_row"], r)
            if r.get("_pair_role") == "match":
                r["donation_id"] += "-M"
                # Pair to the donation row immediately preceding it (same source_row)
                r["parent_donation_id"] = (prev or {}).get("donation_id", "") \
                    if prev and prev.get("source_row") == r["source_row"] and prev.get("_pair_role") == "donation" else ""
            else:
                r["parent_donation_id"] = ""
            match_donation(r, idx)
            r["ingested_at"] = now
            r.pop("_pair_role", None)
            prev = r
        stats["by_platform"][platform] = len(parsed)
        stats["total"] += len(parsed)
        all_rows.extend(parsed)
    # Reclassify noise donors (payment-platform aggregators, opening balances,
    # platform ad revenue, partner reimbursements) so they leave the unmapped queue but don't
    # count as donations.
    stats["reclassified_noise"] = _post_classify(all_rows)
    # Link platform-detail rows (Benevity/Razorpay/Fidelity) back to their
    # Chase aggregator deposit; Chase row's tag becomes 'Bank-Deposit'.
    stats["reconciliation"] = reconcile_bank_deposits(all_rows)
    # Non-donation rows (reimbursements, revenue, reconciliation entries,
    # platform payouts, bank-deposits, Udhyam pass-through) never need an
    # account — drop them from the unmapped queue regardless of match state.
    _NON_DONATION = {"Bank-Deposit", "Reconciliation", "Reimbursement",
                     "Revenue", "Platform-Payout", "Udhyam-Pass-Through"}
    # Import diagnostic: a row is "matched" if the auto-matcher found a donor
    # (account/contact) or it carries a non-donation tag that needs no donor.
    def _resolved(r):
        return bool(r.get("account_id") or r.get("contact_id")) or \
            r.get("tag_type") in _NON_DONATION
    stats["matched"] = sum(1 for r in all_rows if _resolved(r))
    stats["unmapped"] = len(all_rows) - stats["matched"]
    if dry_run:
        return stats
    # Promote the transient _period_end onto the persisted period_end column
    # (so the reconciler doesn't need a transient field, and so manually-
    # imported Benevity CSV rows can sit alongside sheet-derived rows).
    for r in all_rows:
        if "_period_end" in r:
            r["period_end"] = r.pop("_period_end")
        r.setdefault("source", "sheet")
    # Wipe sheet-sourced rows only; manually-imported CSV rows persist
    # across nightly re-ingests (their source column is 'csv:DISBURSEMENT_ID'
    # or 'csv:fidelity:<file>' etc.).
    with webdb._conn() as c:
        # Skip sheet rows that duplicate a CSV-import row. Today this
        # matters most for Fidelity: the CSV importer writes
        # donation_id = 'DON-FID-<grant_id>' with source LIKE 'csv:fidelity:%'.
        # The sheet's grant_id ends up in notes as 'Fidelity grant_id=NNNN'.
        # If both exist for the same grant we'd double-count.
        fid_rows = c.execute(
            "SELECT donation_id FROM donations "
            "WHERE source LIKE 'csv:fidelity:%' "
            "AND donation_id LIKE 'DON-FID-%'"
        ).fetchall()
        existing_csv_fid_ids = {row[0].removeprefix("DON-FID-")
                                for row in fid_rows if row and row[0]}
        # Wipe-and-replace ONLY the sheet-sourced rows for the platforms we actually
        # re-ingested this run. A global delete would let run(limit_tab='Benevity-USA')
        # nuke every OTHER platform's sheet rows (which aren't re-inserted) — the audit's
        # limit-tab data-loss footgun. Scope it to `all_rows`' platforms.
        ingested_platforms = sorted({r.get("platform") for r in all_rows if r.get("platform")})
        if ingested_platforms:
            marks = ",".join("?" * len(ingested_platforms))
            c.execute(
                "DELETE FROM donations WHERE (source IS NULL OR source = '' OR source = 'sheet') "
                f"AND platform IN ({marks})", tuple(ingested_platforms))
        skipped_fid_dup = 0
        for r in all_rows:
            if r.get("platform") == "Fidelity":
                m = re.search(r"grant_id=(\S+)", r.get("notes") or "")
                gid = m.group(1) if m else ""
                if gid and gid in existing_csv_fid_ids:
                    skipped_fid_dup += 1
                    continue
            cols = ",".join(r.keys())
            qs = ",".join("?" * len(r))
            c.execute(f"INSERT INTO donations ({cols}) VALUES ({qs})", tuple(r.values()))
        if skipped_fid_dup:
            stats["skipped_fid_csv_dup"] = skipped_fid_dup
    return stats


if __name__ == "__main__":
    args = sys.argv[1:]
    lim = None
    if "--limit-tab" in args:
        lim = args[args.index("--limit-tab") + 1]
    print(("[dry-run] " if "--dry-run" in args else "") + "ingesting donations...")
    print("result:", run(dry_run="--dry-run" in args, limit_tab=lim))
