"""Import a Benevity Disbursement CSV (one report = one Disbursement ID
covering a single Period Ending date) directly into the donations table.

Benevity emails a monthly CSV per disbursement; the team copies it onto
the master sheet, but occasionally a report gets missed. This route is
the off-sheet path: the user uploads the CSV in the UI, the rows land
in donations with source='csv:<DISBURSEMENT_ID>', and the next
reconciler pass links them to the Chase deposit that paid them out
(period_end → first Chase deposit after).

The schema:
  - One Individual row per gift (donor_name = employee, account = donor). Gross
    "Total Donation" is acknowledged; the Benevity fee is expensed so net = gross
    - fees (Stripe-style — net is what reconciles to the bank).
  - A Workplace-Match row for the employer match, credited to the SAME individual
    (their account carries the employer's institution_id, so it rolls up to the
    institution). The employer is recorded in company/legal_entity. The match leg
    carries no fee (the fee is expensed once, on the donation leg).
    - When the gift and match are in one row, the match leg links to the donation
      via parent_donation_id.
    - When the match is disbursed on its own (match-only row), it is a standalone
      Workplace-Match assigned to the individual — no parent chain.
  - Anonymous rows roll up to ACC-ANON.

Idempotent: re-uploading the same CSV deletes prior rows tagged with
that disbursement_id and re-inserts.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone

import webdb
from apierrors import UserError


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _num(v) -> float:
    s = re.sub(r"[^\d.\-]", "", _s(v))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def _parse_donation_date(s: str) -> tuple[str, str]:
    s = _s(s)
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ",
                "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s.split("T")[0] if fmt.startswith("%Y-%m-%d") and "T" not in fmt else s, fmt)
            return d.strftime("%Y-%m-%d"), str(d.year)
        except ValueError:
            continue
    m = re.search(r"(20\d{2})", s)
    return ("", m.group(1)) if m else ("", "")


def _parse_period_end(s: str) -> str:
    """Benevity header: 'Sat 1 Nov 2025 0:00:00' or similar.

    The Disbursement Report gives an ISO instant instead ('2026-06-15T00:00:00Z'), which none of the
    formats below matched — so period_end came out blank and the reconciler had nothing to date the
    payout by, silently leaving the donations unlinked to their Chase deposit.
    """
    s = _s(s)
    iso, _year = _parse_donation_date(s)
    if iso:
        return iso
    for fmt in ("%a %d %b %Y %H:%M:%S", "%a %d %b %Y",
                "%d %b %Y %H:%M:%S", "%d %b %Y",
                "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def _row_get(row: list[str], headers: list[str], name: str) -> str:
    for i, h in enumerate(headers):
        if h.lower() == name.lower():
            return _s(row[i]) if i < len(row) else ""
    return ""


def _validate(parsed: dict, layout: str) -> None:
    """Refuse a file that parsed but cannot be a real disbursement.

    Recognising the header is not the same as understanding the file. Before this, four near-misses
    imported silently and reported success:

      * a Disbursement-Report-shaped file with the amount column renamed imported a $0 row, because a
        missing column reads as "" and "" is 0.00;
      * a file with no Disbursement ID VALUE imported under `source='csv:'` — and the importer's
        DELETE-then-reinsert is keyed on exactly that string, so it would also clear any other rows
        that had landed under the same empty key;
      * a header with no data rows reported a successful import of nothing;
      * a file where every gift and match is zero imported rows worth nothing;
      * a file holding TWO disbursements (the AF USA ops lead merged two reports into one CSV, 2026-10-02) took the
        id and period from the first row only, so every gift filed under the first disbursement, the
        lot linked to one Chase deposit, and the second bank credit was left with no donors at all.

    A silent bad import is worse than a failed one here: the team's next move after "it worked" is to
    stop looking, and a donation that is present but worth $0 is harder to notice than one that never
    arrived. The AF USA ops lead spent two uploads and a message on a file that never imported at all — the errors
    below say which layout was read and exactly what is missing.
    """
    if not (parsed.get("disbursement_id") or "").strip():
        raise UserError(
            f"Read this as Benevity's {layout}, but it has no Disbursement ID value. Every row of a "
            "disbursement report carries one; without it the import cannot be keyed or re-run safely.")
    ids = parsed.get("disbursement_ids") or []
    if len(ids) > 1:
        raise UserError(
            f"This file holds {len(ids)} disbursements ({', '.join(ids)}). The import reads one "
            "disbursement per file — upload each Benevity report separately, as downloaded.")
    rows = parsed.get("rows") or []
    if not rows:
        raise UserError(
            f"Read this as Benevity's {layout} for disbursement {parsed['disbursement_id']}, but it "
            "has no donation rows — only a header. Is this the right export?")
    if not any(float(r.get("amount") or 0) or float(r.get("match") or 0) for r in rows):
        raise UserError(
            f"Read this as Benevity's {layout} for disbursement {parsed['disbursement_id']}: "
            f"{len(rows)} row(s), every one worth 0.00. The gift and match columns are probably named "
            "differently in this export — check it against the column names in benevity_csv_import.")


_NEW_REQUIRED = ("Disbursement ID", "Donation Date", "Donation Amount", "Match Amount",
                 "Donor First Name", "Donor Last Name")


def _parse_disbursement_report(rows: list[list[str]], hdr_at: int) -> dict:
    """Benevity's CURRENT "Disbursement Report" layout: ONE flat header, no metadata block.

    The legacy "Donations Report" carries the disbursement id, period and currency in key-value lines
    ABOVE a `Company,Project,…` header. This one repeats all of that on every data row, starting
    `"Nonprofit Name","Nonprofit ID","Disbursement ID","Disbursement Date","Bank Date",
    "Bank Reference ID",…`. The AF USA ops lead's upload of 2026-08-04 failed with "Header row not found" because
    only the legacy shape was understood, so nothing imported at all.

    Two column names differ in a way that matters: the gift is `Donation Amount` here versus
    `Total Donation to be Acknowledged` there, and there is a third fee column (`Check Fee`) on top of
    Cause Support and Merchant. Both formats keep the gift and the employer `Match Amount` in separate
    columns, which is what lets each row split into an Individual leg and a Workplace-Match leg — the
    disbursement totals confirm it: (100+100)+(100+100)+(20+20) less 0.51 in fees is the 439.49 that
    landed in Chase.
    """
    headers = [(c or "").strip() for c in rows[hdr_at]]
    # Say which columns are missing rather than importing zeros for them.
    lower = {h.lower() for h in headers}
    missing = [c for c in _NEW_REQUIRED if c.lower() not in lower]
    if missing:
        raise UserError(
            "Read this as Benevity's Disbursement Report, but these expected columns are missing: "
            + ", ".join(missing)
            + ". Either it is a different export, or Benevity has renamed them.")
    data = []
    for r in rows[hdr_at + 1:]:
        if not r or not any((c or "").strip() for c in r):
            continue
        first = (r[0] or "").strip().lower()
        if first.startswith(("totals", "total donations", "net total", "check fee")):
            break
        data.append(r)

    rows_out = []
    for r in data:
        first = _row_get(r, headers, "Donor First Name")
        last = _row_get(r, headers, "Donor Last Name")
        first = "" if first.lower() == "not shared by donor" else first
        last = "" if last.lower() == "not shared by donor" else last
        email = _row_get(r, headers, "Donor Email")
        email = "" if email.lower() == "not shared by donor" else email
        date_iso, year = _parse_donation_date(_row_get(r, headers, "Donation Date"))
        rows_out.append({
            "txn_id": _row_get(r, headers, "Transaction ID"),
            "donor_name": (first + " " + last).strip(),
            "donor_email": email,
            "company": _row_get(r, headers, "Company Name"),
            "currency": _row_get(r, headers, "Donation Currency"),
            "amount": _num(_row_get(r, headers, "Donation Amount")),
            "match": _num(_row_get(r, headers, "Match Amount")),
            "fees": (_num(_row_get(r, headers, "Cause Support Fee"))
                     + _num(_row_get(r, headers, "Merchant Fee"))
                     + _num(_row_get(r, headers, "Check Fee"))),
            "date": date_iso, "year": year,
            "comment": _row_get(r, headers, "Donor Comment"),
            "source": _row_get(r, headers, "Donation Method"),
            "reason": _row_get(r, headers, "Donation Type"),
            "frequency": _row_get(r, headers, "Donation Frequency"),
            # Only this layout carries it, and it is exactly what the Chase reconciler wants:
            # the bank reference on the payout that settled these donations.
            "bank_ref": _row_get(r, headers, "Bank Reference ID"),
        })

    head = data[0] if data else []
    disb = _row_get(head, headers, "Disbursement ID")
    # Every row repeats its own id; more than one distinct value means a combined file (_validate).
    ids = list(dict.fromkeys(i for i in (_row_get(r, headers, "Disbursement ID") for r in data) if i))
    return {
        "disbursement_id": disb,
        "disbursement_ids": ids,
        # No "Period Ending" here; the disbursement date is the equivalent, and the reconciler uses
        # it the same way (first Chase deposit on or after).
        "period_end": _parse_period_end(_row_get(head, headers, "Disbursement Date")),
        "currency": _row_get(head, headers, "Donation Currency") or "USD",
        "charity": _row_get(head, headers, "Nonprofit Name"),
        "charity_id": _row_get(head, headers, "Nonprofit ID"),
        "bank_ref": _row_get(head, headers, "Bank Reference ID"),
        "rows": rows_out,
    }


def parse_csv(text: str) -> dict:
    """Returns {disbursement_id, period_end, currency, charity, rows[]}.

    Handles BOTH Benevity layouts — the legacy "Donations Report" (metadata block then a
    `Company,Project,…` header) and the current "Disbursement Report" (one flat header). Which one
    arrives depends on where in the Benevity portal the report was downloaded from, and the team hits
    both.
    """
    all_rows = list(csv.reader(io.StringIO(text)))
    # Sniff for the current layout first: its header names the disbursement AND the amount, which the
    # legacy header never does.
    for i, row in enumerate(all_rows):
        low = [(c or "").strip().lower() for c in row]
        if "disbursement id" in low and "donation amount" in low:
            parsed = _parse_disbursement_report(all_rows, i)
            _validate(parsed, "Disbursement Report")
            return parsed

    reader = iter(all_rows)
    meta: dict[str, str] = {}
    headers: list[str] | None = None
    data: list[list[str]] = []
    in_data = False
    for row in reader:
        if not row:
            continue
        first = (row[0] or "").strip()
        if not in_data:
            if first.startswith("#") or first.lower().startswith("donations report"):
                continue
            if first.lower() in ("charity name", "charity id", "period ending",
                                 "currency", "payment method", "disbursement id", "note", "charity"):
                if len(row) >= 2:
                    meta[first.lower()] = row[1].strip()
                continue
            if first == "Company" and any("project" in (c or "").lower() for c in row):
                headers = [(c or "").strip() for c in row]
                in_data = True
                continue
        else:
            if first.lower().startswith("totals") or first.lower().startswith("total donations") \
                    or first.lower().startswith("check fee") or first.lower().startswith("net total"):
                break
            data.append(row)
    if not headers:
        # Name BOTH shapes: the old message sent the AF USA ops lead looking for a report-title problem when the
        # real answer was that they had downloaded the other report type.
        raise UserError(
            "Unrecognised Benevity CSV. Expected either the Donations Report (a 'Company,Project,…' "
            "header row) or the Disbursement Report (a header containing 'Disbursement ID' and "
            "'Donation Amount'). Got neither — is this a Benevity export?")

    def col(name: str) -> int:
        for i, h in enumerate(headers or []):
            if h.lower() == name.lower():
                return i
        return -1

    iC = col("Company"); iF = col("Donor First Name"); iL = col("Donor Last Name")
    iE = col("Email"); iTxn = col("Transaction ID"); iDate = col("Donation Date")
    iAmt = col("Total Donation to be Acknowledged"); iMatch = col("Match Amount")
    iCSF = col("Cause Support Fee"); iMF = col("Merchant Fee")
    iCur = col("Currency"); iComment = col("Comment"); iReason = col("Reason")
    iSource = col("Source"); iFreq = col("Donation Frequency")

    rows_out = []
    for r in data:
        r = list(r) + [""] * max(0, (len(headers) - len(r)))
        first = _s(r[iF]) if iF >= 0 else ""
        last = _s(r[iL]) if iL >= 0 else ""
        first = "" if first.lower() == "not shared by donor" else first
        last = "" if last.lower() == "not shared by donor" else last
        donor_name = (first + " " + last).strip()
        email = _s(r[iE]) if iE >= 0 else ""
        email = "" if email.lower() == "not shared by donor" else email
        company = _s(r[iC]) if iC >= 0 else ""
        amount = _num(r[iAmt]) if iAmt >= 0 else 0.0
        match = _num(r[iMatch]) if iMatch >= 0 else 0.0
        fees = (_num(r[iCSF]) if iCSF >= 0 else 0.0) + (_num(r[iMF]) if iMF >= 0 else 0.0)
        date_iso, year = _parse_donation_date(r[iDate]) if iDate >= 0 else ("", "")
        rows_out.append({
            "txn_id": _s(r[iTxn]) if iTxn >= 0 else "",
            "donor_name": donor_name, "donor_email": email,
            "company": company,
            "currency": _s(r[iCur]) if iCur >= 0 else "",
            "amount": amount, "match": match, "fees": fees,
            "date": date_iso, "year": year,
            "comment": _s(r[iComment]) if iComment >= 0 else "",
            "source": _s(r[iSource]) if iSource >= 0 else "",
            "reason": _s(r[iReason]) if iReason >= 0 else "",
            "frequency": _s(r[iFreq]) if iFreq >= 0 else "",
        })
    parsed = {
        "disbursement_id": meta.get("disbursement id", ""),
        "period_end": _parse_period_end(meta.get("period ending", "")),
        "currency": meta.get("currency", "USD") or "USD",
        "charity": meta.get("charity name", ""),
        "charity_id": meta.get("charity id", ""),
        "rows": rows_out,
    }
    _validate(parsed, "Donations Report")
    return parsed


def _infer_entity(charity_name: str, charity_id: str = "") -> tuple[str, str, str]:
    """Returns (entity, platform, anon_label) inferred from the Benevity
    CSV header. Charity ID is the reliable signal — Benevity prefixes US
    charities with '840-' (ISO 840 = USA) and Indian charities with
    '356-' (ISO 356 = India). Charity Name only got 'USA' added in 2024+
    files; older USA CSVs say just 'Avanti Fellows'.

    Pass `entity_hint='AF USA'` / `'AF India'` to import_csv to override
    when the header is missing or ambiguous (UI-driven uploads).
    """
    cid = (charity_id or "").strip()
    if cid.startswith("840-"):
        return "AF USA", "Benevity-USA", "Anonymous (AF USA)"
    if cid.startswith("356-"):
        return "AF India", "Benevity-India", "Anonymous (AF India)"
    nm = (charity_name or "").upper().strip()
    if "USA" in nm:
        return "AF USA", "Benevity-USA", "Anonymous (AF USA)"
    if nm:
        return "AF India", "Benevity-India", "Anonymous (AF India)"
    return "AF USA", "Benevity-USA", "Anonymous (AF USA)"


def import_csv(text: str, filename: str = "", skip_reconcile: bool = False,
               entity_hint: str | None = None) -> dict:
    parsed = parse_csv(text)
    disb = parsed["disbursement_id"]
    if not disb:
        raise UserError("Disbursement ID missing in CSV header")
    period_end = parsed["period_end"]
    currency = parsed["currency"] or "USD"
    src = f"csv:{disb}"
    now = webdb.now_iso()
    # Import lazily so the test suite can stub these.
    from donations_ingest import (build_match_indexes, match_donation,
                                  reconcile_bank_deposits,
                                  dedup_sheet_row, merge_carry_onto_row,
                                  snapshot_manual_tags, restore_manual_tags)
    idx = build_match_indexes()
    entity, platform, anon_label = _infer_entity(parsed.get("charity") or "",
                                                  parsed.get("charity_id") or "")
    if entity_hint:
        # Caller forces it (UI button explicitly chose India/USA).
        entity = entity_hint
        platform = "Benevity-USA" if entity == "AF USA" else "Benevity-India"
        anon_label = ("Anonymous (AF USA)" if entity == "AF USA"
                      else "Anonymous (AF India)")
    # AF India has no Chase aggregator yet — period-driven reconciliation
    # against Chase deposits is a no-op; skip it to save a full scan.
    if entity == "AF India":
        skip_reconcile = True
    src_tab = f"Benevity Disbursement {disb}"
    inserted = 0
    deduped = 0
    # Keep the file as uploaded: only parsed rows used to survive, so a statement that looked
    # wrong later (1VZEU0Q6H2, Nov 2026) couldn't be checked against what Benevity sent.
    import gcs_sync
    raw_blob = (f"imports/benevity/{disb}__{now.replace(':', '').replace('-', '')[:15]}__"
                f"{re.sub(r'[^A-Za-z0-9._-]', '_', filename or 'upload.csv')}")
    raw_saved = gcs_sync.push_text(raw_blob, text)
    with webdb._conn() as c:
        # A gift is one Benevity transaction, whichever statement lists it. Statement 1VZEU0Q6H2
        # also listed five gifts paid (and reported) in the next two statements, so the same
        # gifts were imported twice and $520 counted twice. Skip a leg already held under
        # another statement; say so in the result.
        held: dict[tuple[str, bool], str] = {}
        for did, notes in c.execute(
                "SELECT donation_id, IFNULL(notes,'') FROM donations "
                "WHERE platform LIKE 'Benevity%' AND source LIKE 'csv:%' AND source <> ?", (src,)):
            m = re.search(r"txn=(\S+)", notes)
            if m:
                held[(m.group(1), did.endswith("-M"))] = did
        already: list[str] = []
        # Snapshot manual tagging before the DELETE so re-import doesn't wipe the
        # account assignments the team set via the Tag UI / batch. Benevity
        # donation_ids are deterministic (DON-CSV-<disb>-<row>[ -M]) so they survive
        # a re-import and restore_manual_tags() re-applies by id. (Shared helper —
        # Chase/BoA and the other CSV importers use the same pair.)
        snap = snapshot_manual_tags(c, src)
        c.execute("DELETE FROM donations WHERE source = ?", (src,))
        for i, r in enumerate(parsed["rows"], start=2):
            amt = r["amount"]; match = r["match"]
            donor_name = r["donor_name"]
            is_anon = (not donor_name) or "anonymous" in donor_name.lower()
            base = {
                "platform": platform, "entity": entity,
                "date": r["date"], "year": r["year"],
                "currency": r["currency"] or currency,
                "donor_email": r["donor_email"], "donor_phone": "",
                "company": r["company"],
                # The Disbursement Report carries the payout's bank reference; the legacy Donations
                # Report has no such column and leaves this blank as before. It is what ties these
                # donations to the Chase credit that settled them.
                "bank_ref": r.get("bank_ref", ""), "payment_method": "Benevity",
                "match_amount": match, "fees": r["fees"],
                "source_link": "", "source_tab": src_tab,
                "source_row": i, "poc": "",
                "notes": " · ".join(x for x in (r["comment"], "txn=" + r["txn_id"],
                                                ("freq=" + r["frequency"]) if r["frequency"] else "") if x),
                "ingested_at": now,
                "period_end": period_end, "source": src,
            }
            def _insert(row, *, dedup_donor: str | None = None):
                """Insert a CSV row. If dedup_donor is set, also delete any
                pre-existing sheet row representing the same donation
                (platform + date + amount + donor) and carry its account_id
                / tag_type / notes onto this CSV row before insert."""
                nonlocal deduped
                if r["txn_id"] and (r["txn_id"], row["donation_id"].endswith("-M")) in held:
                    already.append(held[(r["txn_id"], row["donation_id"].endswith("-M"))])
                    return
                if dedup_donor:
                    n_del, carry = dedup_sheet_row(c, row["platform"],
                                                   row["date"], row["amount"],
                                                   dedup_donor)
                    deduped += n_del
                    merge_carry_onto_row(row, carry)
                # Re-apply manual tagging captured before the DELETE (shared helper —
                # only genuine human tags; auto rows are re-derived by match_donation).
                restore_manual_tags(row, snap)
                cols = ",".join(row.keys()); qs = ",".join("?" * len(row))
                c.execute(f"INSERT INTO donations ({cols}) VALUES ({qs})", tuple(row.values()))
            if is_anon:
                if amt <= 0 and match <= 0:
                    continue
                donation_id = f"DON-CSV-{disb}-{i:04d}"
                # Anonymous donor (Google employee opted out of sharing).
                # Same split as named donors: an Individual row for the
                # employee gift + a Workplace-Match row for the employer
                # match. Earlier this branch collapsed to a single
                # max(amt, match) row, halving the disbursement total
                # whenever match > 0.
                if amt > 0:
                    # Donation leg — acknowledge gross, expense the fee (see named
                    # branch). Fee netted here only, not on the match leg.
                    row = dict(base, donation_id=donation_id,
                               amount=amt,
                               amount_usd=amt if base["currency"] == "USD" else 0.0,
                               donor_name="", account_name=anon_label,
                               legal_entity=anon_label,
                               tag_type="Individual",
                               net_amount=max(0.0, amt - r["fees"]))
                    match_donation(row, idx); _insert(row); inserted += 1
                elif match > 0:
                    # Anonymous match-only: employer match disbursed separately.
                    # Book as Workplace-Match (not the anon donor's own gift),
                    # routed to ACC-ANON; employer in company/legal_entity.
                    row = dict(base, donation_id=donation_id,
                               amount=match,
                               amount_usd=match if base["currency"] == "USD" else 0.0,
                               donor_name="", account_name=anon_label,
                               legal_entity=r["company"] or anon_label,
                               tag_type="Workplace-Match",
                               net_amount=max(0.0, match - r["fees"]))
                    match_donation(row, idx); _insert(row); inserted += 1
                if amt > 0 and match > 0:
                    # Anonymous donor → match leg routes to ACC-ANON (anon_label) so
                    # both legs aggregate under the same anonymous account. Employer
                    # in company/legal_entity. Fee expensed once on the donation leg.
                    row = dict(base, donation_id=f"{donation_id}-M",
                               amount=match,
                               amount_usd=match if base["currency"] == "USD" else 0.0,
                               donor_name="",
                               account_name=anon_label,
                               legal_entity=r["company"] or anon_label,
                               tag_type="Workplace-Match", net_amount=match, fees=0.0,
                               parent_donation_id=donation_id)
                    match_donation(row, idx); _insert(row); inserted += 1
                continue
            # Donation row (employee gift) — amount > 0 OR match-only with named donor
            donation_id = f"DON-CSV-{disb}-{i:04d}"
            if amt > 0:
                # Donation (employee gift). Acknowledge the gross "Total Donation"
                # and expense the Benevity fee (cause-support + merchant) so net is
                # what reconciles to the bank — Stripe-style. The fee belongs to the
                # donation, so it is netted here and NOT again on the match leg below.
                row = dict(base, donation_id=donation_id,
                           amount=amt, amount_usd=amt if base["currency"] == "USD" else 0.0,
                           donor_name=donor_name, account_name=donor_name, legal_entity=donor_name,
                           tag_type="Individual",
                           net_amount=max(0.0, amt - r["fees"]))
                match_donation(row, idx); _insert(row, dedup_donor=donor_name); inserted += 1
            elif match > 0:
                # Match-only: the employer match was disbursed separately from the
                # employee's gift (which lives in an earlier disbursement or another
                # platform). Book it as a Workplace-Match, still assigned to the
                # individual — their ACC-IND account carries the employer's
                # institution_id, so it rolls up to the institution. Employer goes in
                # company/legal_entity for display. No parent chain: the match is a
                # standalone leg linked to the individual (and, via the account, the
                # institution).
                row = dict(base, donation_id=donation_id,
                           amount=match, amount_usd=match if base["currency"] == "USD" else 0.0,
                           donor_name=donor_name,
                           # The EMPLOYER goes in account_name: that is the convention
                           # match_donation documents and reads first when it stashes the employer
                           # into company/legal_entity, before pointing account_name back at the
                           # donor. Passing the donor here made it stash the DONOR as the employer,
                           # so Google's match recorded its company as "Example Asha".
                           account_name=r["company"] or donor_name,
                           legal_entity=r["company"] or donor_name,
                           tag_type="Workplace-Match",
                           net_amount=max(0.0, match - r["fees"]))
                match_donation(row, idx); _insert(row, dedup_donor=donor_name); inserted += 1
            # Workplace-Match row (only when both gift and match are present in the
            # same row). The match credits the employee (account stays the
            # individual); the employer is in company/legal_entity and rolls up via
            # the account's institution. The fee was expensed once on the donation
            # leg above, so the match leg carries no fee.
            if amt > 0 and match > 0:
                row = dict(base, donation_id=f"{donation_id}-M",
                           amount=match, amount_usd=match if base["currency"] == "USD" else 0.0,
                           donor_name=donor_name,
                           # Employer first, for the same reason as the match-only leg above.
                           account_name=r["company"] or donor_name or anon_label,
                           legal_entity=r["company"] or donor_name or anon_label,
                           tag_type="Workplace-Match", net_amount=match, fees=0.0,
                           parent_donation_id=donation_id)
                match_donation(row, idx); _insert(row); inserted += 1

    if skip_reconcile:
        rec_stats = {"skipped": True}
    else:
        # Re-run reconciler over ALL donation rows so the new CSV rows link
        # to their Chase deposit (period_end → first Chase deposit after).
        all_rows = webdb.rows("donations")
        rec_stats = reconcile_bank_deposits(all_rows)
        with webdb._conn() as c:
            for r in all_rows:
                c.execute("UPDATE donations SET bank_deposit_id=?, tag_type=? WHERE donation_id=?",
                          (r.get("bank_deposit_id"), r.get("tag_type"), r["donation_id"]))
    contacts_linked = webdb.backfill_contact_ids(source_like=src)
    # reconcile_bank_deposits re-matched Stripe gifts by date: restore the ledger links, then
    # book fees against them (stripe_api_import.settle_links) — as every other reconcile does.
    import stripe_api_import
    settled = stripe_api_import.settle_links()
    fee_adj = settled["fee_adjustments"]
    return {
        "disbursement_id": disb,
        "period_end": period_end,
        "currency": currency,
        "rows_in_csv": len(parsed["rows"]),
        "rows_inserted": inserted - len(already),
        # Gifts already held under another statement (same Benevity transaction): not re-added.
        "already_imported": sorted(set(already)),
        "raw_file": raw_blob if raw_saved else "",
        "stripe_relink": settled["stripe_relink"],
        "sheet_rows_deduped": deduped,
        "source_tag": src,
        "reconciliation": rec_stats,
        "contacts_linked": contacts_linked,
        "fee_adjustments": fee_adj,
    }
