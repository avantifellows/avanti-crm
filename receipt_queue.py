"""Bank Recon's Receipts queue: every AF USA gift that needs a receipt or acknowledgement from
us, in one list, whether or not it has been linked to a bank deposit yet.

Receipt buttons used to sit in the last column of two wide tables (Transactions, and inside
each expanded row of Bank deposits), so sending one meant scrolling sideways; in 2026 only 2 of
88 donor gifts were marked sent from the CRM. The queue groups the gifts by what is left to do:

  ready          filed (a PDF exists), not yet emailed
  not_generated  no PDF yet. Transient: autogenerate() files every one each money run, and
                 Send files one itself, so the page shows these under "ready"
  waiting        money not in the bank yet (server._is_pending_gift): no receipt until it lands
  sent           emailed from the CRM
  skipped        a person decided not to email this one (skipReceipt). Its PDF is still made
                 and kept (and on the donor's Giving page); it just isn't sent, and the sent-mail
                 check doesn't look for it. Unskip puts it back on Ready.

Which gifts get a document, and which kind, is receipts.variant_for (with the account's type,
as getReconciliation passes it). The rows carry the same receipt fields Bank Recon's rows do,
so the page's receipt controls (Generate / Send / View / type) work on them unchanged.
"""
from __future__ import annotations

import re
from datetime import date

import receipt_recipient
import webdb

STATES = ("ready", "not_generated", "waiting", "sent", "skipped", "void")
# Pre-generation reaches back this far. Every gift from 2020-2024 already has a filed receipt;
# 2025 has one gap. The 2012-2017 bank-era gifts are left alone (5 Nov 2026).
AUTOGEN_SINCE = "2025-01-01"


def listReceiptQueue(user, since=""):
    """AF USA gifts dated on or after `since` (ISO date; default 1 Jan this year) that AF issues
    a document for, grouped by STATES, most recent first. Editors only, like generateReceipt."""
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can see the receipts queue")
    return _queue(since)


def _queue(since=""):
    import receipts
    import server
    since = (since or f"{date.today().year}-01-01")[:10]
    types = {a["account_id"]: a.get("type") or "" for a in webdb.rows("accounts")}
    contacts = webdb.rows("contacts")   # once: per-gift LIKE scans made this call take ~20s on prod
    out = {s: [] for s in STATES}
    for d in webdb.rows("donations", "entity = 'AF USA' AND date >= ?", (since,)):
        if not d.get("account_id") or not (float(d.get("amount") or 0) > 0):
            continue
        link = (d.get("receipt_link") or "").strip()
        if link and not link.startswith("http"):
            continue    # a sentinel like "platform-issued": the platform receipted the donor; nothing from us
        row = dict(d, account_type=types.get(d["account_id"], ""))
        void = (d.get("receipt_void") or "").strip()
        # A voided receipt (receipt_void.py) is a refund or a retag, so variant_for gives it no
        # document any more; list it under Void, with the variant it was issued as, so its
        # number is still accounted for.
        variant = receipts.variant_for(dict(row, tag_type="Individual") if void else row)
        if not variant:
            continue
        if void:
            state = "void"
        elif server._is_pending_gift(row):
            state = "waiting"
        elif (d.get("receipt_sent_at") or "").strip():
            state = "sent"
        elif (d.get("receipt_skipped") or "").strip():
            state = "skipped"
        elif link:
            state = "ready"
        else:
            state = "not_generated"
        out[state].append({
            "donation_id": d["donation_id"], "date": d.get("date") or "",
            "amount": float(d.get("amount") or 0), "currency": d.get("currency") or "USD",
            "account_id": d["account_id"], "account_name": d.get("account_name") or "",
            "donor_name": d.get("donor_name") or "", "platform": d.get("platform") or "",
            "payment_method": d.get("payment_method") or "", "tag_type": d.get("tag_type") or "",
            **receipt_recipient.describe(row, contacts),   # to, cc and the Recipients popup's data
            "receipt_variant": variant, "receipt_type": d.get("receipt_type") or "",
            "receipt_link": d.get("receipt_link") or "", "receipt_no": d.get("receipt_no") or "",
            "receipt_sent_at": d.get("receipt_sent_at") or "",
            "receipt_verified": d.get("receipt_verified") or "",
            "receipt_skipped": d.get("receipt_skipped") or "",
            "receipt_void": d.get("receipt_void") or "",
            "receipt_method": receipts.derived_method(row),
            "check_scan_link": d.get("check_scan_link") or "",
            "is_wm": (d.get("tag_type") or "") == "Workplace-Match",
            "ack_receipt_link": d.get("ack_receipt_link") or "",
            "ack_receipt_no": d.get("ack_receipt_no") or "",
            "ack_receipt_sent_at": d.get("ack_receipt_sent_at") or ""})
    for s in STATES:
        # Most recent first on every tab: the gift that just landed is the one being sent now
        # (10 Nov 2026). autogenerate() re-sorts oldest first, so receipt numbers still
        # follow gift dates.
        out[s].sort(key=lambda x: x["date"], reverse=True)
    return {"since": since, "counts": {s: len(out[s]) for s in STATES}, "items": out,
            "standard_cc": receipts.CC_EMAIL}   # the Recipients popup's "Reset to the Avanti team"


def send(donation_id, which="primary", actor="system"):
    """Email one gift's receipt/acknowledgement PDF AS receipts.SENDER_EMAIL (cc the team,
    reply-to contact@), filing the PDF first so the archive and receipt_no persist. `which`
    picks the employer receipt or the employee acknowledgement on a workplace-match gift.
    No permission check: server.sendReceipt (editors) and giving_receipts (the giving pages'
    automatic receipts, as "system") are the callers."""
    import email_common
    import receipts
    import server
    row, kind, data, pdf, filename, cols, to = server._receipt_context(actor, donation_id, which)
    no_col, link_col, sent_col = cols
    if not to:
        raise ValueError(
            f"No email found for {data['donor_name']}. Add one on their contact (or tag this "
            f"gift to the right donor/employer account), then send again.")
    link = server._file_receipt_pdf(pdf, filename, row.get("entity") or "AF USA",
                                    existing_link=row.get(link_col))
    res = email_common.send_gmail(
        receipts.SENDER_EMAIL, to=to, subject=receipts.email_subject(kind, data),
        html_body=receipts.email_body_html(kind, data),
        attachments=[(filename, pdf, "application/pdf")],
        cc=data["cc"], reply_to=receipts.REPLY_TO,
        from_name="Avanti Fellows USA (CRM)",
        token_slug=server._token_slug(receipts.SENDER_EMAIL))
    # send_gmail no-ops under test/staging (returns {skipped}). Only record it as
    # sent when it actually went out — otherwise the row would falsely show ✓ sent.
    skipped = bool(res.get("skipped"))
    fields = {link_col: link, no_col: data["receipt_no"]}
    sent_at = "" if skipped else webdb.now_iso()
    if not skipped:
        fields[sent_col] = sent_at
    webdb.update_fields("donations", "donation_id", donation_id, fields)
    webdb.log("donations", donation_id,
              "receipt-send-skipped" if skipped else "receipt-sent",
              f"{kind} {data['receipt_no']} → {to} (cc {data['cc']})"
              + (" [skipped: staging/test]" if skipped else ""), actor)
    return {"sent": not skipped, "skipped": skipped, "to": to, "cc": data["cc"],
            "kind": kind, "which": which, "receipt_no": data["receipt_no"], "receipt_link": link,
            "sent_at": sent_at, "result": res}


def skipReceipt(user, donationId, skip=True, reason=""):
    """Take a gift off the Ready list without emailing it (skip=True), or put it back (skip=False).
    The receipt itself stays: its PDF is still made and filed, and the donor's Giving page still
    offers it. Stored as receipt_skipped = "<date> by <user> — <reason>" and logged. A sent
    receipt can't be skipped. Editors only, like Send."""
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can skip a receipt")
    d = webdb.one("donations", "donation_id", donationId)
    if not d:
        raise ValueError("Donation not found")
    if skip and (d.get("receipt_sent_at") or "").strip():
        raise ValueError("This receipt has already been sent")
    reason = (reason or "").strip()[:200]
    val = (f"{date.today().isoformat()} by {user}" + (f" — {reason}" if reason else "")) if skip else ""
    webdb.update_fields("donations", "donation_id", donationId, {"receipt_skipped": val})
    webdb.log("donations", donationId, "receipt-skipped" if skip else "receipt-unskipped",
              reason or ("skipped" if skip else "back on the Ready list"), user)
    return {"ok": True, "receipt_skipped": val}


# ------------------------------------------------------------------ did it really go out?
# The CRM records a receipt as sent only when its own Send button emails it, so a receipt sent
# from someone's Gmail never shows as sent, and a CRM send can't be confirmed afterwards. The
# check searches every connected mailbox for an email from an Avanti address that carries the
# receipt's PDF, by its EXACT file name (the Drive file the CRM files and attaches; a manual send
# usually attaches the same downloaded file). Gmail matches the full name; a fragment of it
# ("date_donor") does not, and a donor slug alone also matches unrelated mail.
# It is a background job: a search per receipt per mailbox takes minutes, and the web app runs
# its calls one at a time.
_CHECKS: dict = {}
_CHECKS_MAX = 10
_FROM_AVANTI = "(from:avantifellowsusa.org OR from:avantifellows.org)"


def _drive_names(items: list[dict]) -> dict:
    """{donation_id: Drive file name} for filed receipts (receipt_link → the file's name)."""
    import server
    svc = server._drive_svc()
    out = {}
    for it in items:
        fid = server._drive_id_from_link(it.get("receipt_link") or "")
        if not fid:
            continue
        try:
            f = svc.files().get(fileId=fid, fields="name", supportsAllDrives=True).execute(num_retries=3)
            out[it["donation_id"]] = f.get("name") or ""
        except Exception as e:  # noqa: BLE001 — that receipt is reported as unchecked
            print(f"[receipt check] drive name {it['donation_id']}: {type(e).__name__}: {e}")
    return out


# Searches are batched: one Gmail query per chunk of names (or donor addresses) per mailbox,
# OR-ed in braces, then each hit is attributed back by its own headers. One query per receipt per
# mailbox was ~2,700 API calls a night (157 unconfirmed receipts x 17 mailboxes) and 35 minutes
# (job_runs, 22 Nov 2026); unsent receipts — most of the list — have no hits, so a chunk usually
# costs a single empty search. A hit that matches nothing in its chunk (Gmail's filename: is
# looser than equality) falls back to the old one-query-per-name search for that chunk.
_NAME_CHUNK = 15
_ADDR_CHUNK = 10
_LIST_CAP = 500     # messages read per chunked query, across pages


def _list_ids(svc, q: str) -> list[str]:
    ids, token = [], None
    while len(ids) < _LIST_CAP:
        kw = {"pageToken": token} if token else {}
        r = svc.users().messages().list(userId="me", q=q, maxResults=100, **kw).execute(num_retries=3)
        ids += [m["id"] for m in r.get("messages") or []]
        token = r.get("nextPageToken")
        if not token:
            break
    return ids


def _when(h: dict) -> str:
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(h.get("date", "")).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return ""


def _attachment_names(part: dict | None) -> list[str]:
    if not part:
        return []
    out = [part["filename"]] if part.get("filename") else []
    for p in part.get("parts") or []:
        out += _attachment_names(p)
    return out


def _find_one_name(svc, name: str) -> dict | None:
    """The newest Avanti email carrying this attachment name (the original per-name search)."""
    q = f'filename:"{name}" {_FROM_AVANTI}'
    hit = svc.users().messages().list(userId="me", q=q, maxResults=1).execute(num_retries=3)
    ms = hit.get("messages") or []
    if not ms:
        return None
    m = svc.users().messages().get(userId="me", id=ms[0]["id"], format="metadata",
                                   metadataHeaders=["Date", "To"]).execute(num_retries=3)
    h = {x["name"].lower(): x["value"] for x in m.get("payload", {}).get("headers", [])}
    return {"date": _when(h), "to": h.get("to", "")}


def _sending_mailbox() -> tuple[list, list]:
    """([(token_path, label)], errors) for the mailbox every receipt is sent from (receipts.SENDER_EMAIL),
    the only one this check reads (Dec 2026; it searched every staff inbox before). Not connected is an
    error, so nothing gets marked missing for a mailbox nobody looked in."""
    import discovery_owner
    import email_common
    import receipts
    slug = discovery_owner.mailbox_slug(receipts.SENDER_EMAIL)
    box = [(p, label) for p, label in email_common.discover_user_tokens("token") if label == slug]
    return box, [] if box else [{"mailbox": slug, "error": "not connected"}]


def _find_sent(names: dict) -> tuple[dict, list]:
    """{donation_id: {date, to, mailbox}} for each name found in a mailbox, plus per-mailbox
    errors. Stops looking for a receipt once one mailbox has it. The newest matching email wins
    (Gmail lists newest first)."""
    import gmail_pull
    found = {}
    boxes, errors = _sending_mailbox()
    for token_path, label in boxes:
        todo = [(d, n) for d, n in names.items() if n and d not in found]
        if not todo:
            break
        try:
            svc = gmail_pull.connect(token_path)
            for i in range(0, len(todo), _NAME_CHUNK):
                chunk = todo[i:i + _NAME_CHUNK]
                by_name: dict[str, list[str]] = {}
                for did, name in chunk:
                    by_name.setdefault(name.casefold(), []).append(did)
                q = "{" + " ".join(f'filename:"{n}"' for _, n in chunk) + "} " + _FROM_AVANTI
                stray = False
                for mid in _list_ids(svc, q):
                    m = svc.users().messages().get(
                        userId="me", id=mid, format="full",
                        fields="payload(headers,filename,parts(filename,parts(filename,parts(filename))))",
                    ).execute(num_retries=3)
                    payload = m.get("payload") or {}
                    h = {x["name"].lower(): x["value"] for x in payload.get("headers", [])}
                    dids = [d for f in _attachment_names(payload) for d in by_name.get(f.casefold(), [])]
                    stray = stray or not dids
                    for did in dids:
                        found.setdefault(did, {"date": _when(h), "to": h.get("to", ""), "mailbox": label})
                if stray:
                    for did, name in chunk:
                        if did not in found:
                            hit = _find_one_name(svc, name)
                            if hit:
                                found[did] = {**hit, "mailbox": label}
        except Exception as e:  # noqa: BLE001 — that mailbox is reported; the others still run
            import traceback
            traceback.print_exc()
            errors.append({"mailbox": label, "error": f"{type(e).__name__}: {str(e)[:150]}"})
    return found, errors


# A receipt someone wrote and sent themselves (a staffer's "Thank you for your gift!" from
# their own mailbox) carries their own PDF, or none, so the exact-file-name search never
# finds it and the gift sat under Ready to send although it went out. This second pass looks for
# what such an email looks like: sent to the donor's address within RECIPIENT_WINDOW_DAYS after the
# gift, with a receipt-style SUBJECT. A PDF alone is not enough: donors include board members, and
# the first run (6 Nov 2026) took board pre-reads and an ED-search update for receipts.
RECIPIENT_WINDOW_DAYS = 120
_RECEIPT_PHRASES = ("receipt", "acknowledgement", "acknowledgment", "thank you for your",
                    "thank you for contribution", "thank you for the donation", "thank you note")
_RECEIPTISH = "subject:{" + " ".join(f'"{p}"' if " " in p else p for p in _RECEIPT_PHRASES) + "}"


def receiptish(subject: str) -> bool:
    """Does an email subject read like a receipt or a donation thank-you? (The same phrases the
    Gmail search uses, so a stored match can be re-checked without searching again.)"""
    s = (subject or "").lower()
    return any(p in s for p in _RECEIPT_PHRASES)


_BY_EMAIL = re.compile(r'^found (\S+ \S+) in \S+ — "(.*)" to the donor$')


def _drop_weak_matches(items: list[dict], user: str) -> list[str]:
    """Undo earlier by-email matches the current rule rejects (a PDF-only match from the first
    run): clear receipt_verified, and receipt_sent_at too when it came from that match. Returns
    the donation ids moved back to Ready."""
    undone = []
    for it in items:
        m = _BY_EMAIL.match(it.get("receipt_verified") or "")
        if not m or receiptish(m.group(2)):
            continue
        fields = {"receipt_verified": ""}
        if (it.get("receipt_sent_at") or "")[:16] == m.group(1)[:16]:
            fields["receipt_sent_at"] = ""
            it["receipt_sent_at"] = ""
        it["receipt_verified"] = ""
        webdb.update_fields("donations", "donation_id", it["donation_id"], fields)
        webdb.log("donations", it["donation_id"], "receipt-unverified",
                  f'"{m.group(2)[:80]}" does not read like a receipt; back to unconfirmed', user)
        undone.append(it["donation_id"])
    return undone


def _find_sent_to_donor(items: list[dict]) -> tuple[dict, list]:
    """{donation_id: {date, to, mailbox, subject}} — the first receipt-like email from an Avanti
    mailbox to the gift's donor, within RECIPIENT_WINDOW_DAYS after the gift; plus mailbox errors.
    One search per (mailbox, chunk of donor addresses), from the chunk's earliest gift; each hit
    is credited to the chunk's addresses on its To/Cc line (the per-gift window is applied below).
    A hit naming none of them falls back to one search per address for that chunk."""
    import gmail_pull
    from datetime import datetime, timedelta
    by_addr: dict[str, list[dict]] = {}
    for it in items:
        a = (it.get("to") or "").strip().lower()
        if a and "@" in a:
            by_addr.setdefault(a, []).append(it)
    addrs = sorted(by_addr)
    hits: dict[str, list[dict]] = {}
    boxes, _ = _sending_mailbox()                # "not connected" is _find_sent's to report, once
    errors = []

    def _search(svc, label, chunk: list[str]) -> bool:
        """Credit hits to `chunk`'s addresses; True if some hit named none of them."""
        first = min(str(i["date"])[:10] for a in chunk for i in by_addr[a])
        after = (datetime.fromisoformat(first) - timedelta(days=1)).strftime("%Y/%m/%d")
        to = f"to:{chunk[0]}" if len(chunk) == 1 else "{" + " ".join(f"to:{a}" for a in chunk) + "}"
        q = f"{to} after:{after} {_FROM_AVANTI} {_RECEIPTISH}"
        stray = False
        for mid in _list_ids(svc, q):
            m = svc.users().messages().get(userId="me", id=mid, format="metadata",
                                           metadataHeaders=["Date", "To", "Cc", "Subject"]).execute(num_retries=3)
            h = {x["name"].lower(): x["value"] for x in m.get("payload", {}).get("headers", [])}
            when = _when(h)
            if not when:
                continue
            rcpt = (h.get("to", "") + " " + h.get("cc", "")).lower()
            named = [a for a in chunk if a in rcpt] if len(chunk) > 1 else chunk
            stray = stray or not named
            for a in named:
                hits.setdefault(a, []).append({"date": when, "to": h.get("to", ""), "mailbox": label,
                                               "subject": h.get("subject", "")})
        return stray

    for token_path, label in boxes:
        try:
            svc = gmail_pull.connect(token_path)
            for i in range(0, len(addrs), _ADDR_CHUNK):
                chunk = addrs[i:i + _ADDR_CHUNK]
                if _search(svc, label, chunk) and len(chunk) > 1:
                    for a in chunk:
                        if not any(h["mailbox"] == label for h in hits.get(a, [])):
                            _search(svc, label, [a])
        except Exception as e:  # noqa: BLE001 — that mailbox is reported; the others still run
            import traceback
            traceback.print_exc()
            errors.append({"mailbox": label, "error": f"{type(e).__name__}: {str(e)[:150]}"})
    found = {}
    for addr, its in by_addr.items():
        mails = sorted(hits.get(addr, []), key=lambda h: h["date"])
        for it in its:
            d0 = str(it["date"])[:10]
            d1 = (datetime.fromisoformat(d0) + timedelta(days=RECIPIENT_WINDOW_DAYS)).strftime("%Y-%m-%d")
            hit = next((h for h in mails if d0 <= h["date"][:10] <= d1), None)
            if hit:
                found[it["donation_id"]] = hit
    return found, errors


def autogenerate(since=AUTOGEN_SINCE) -> dict:
    """File the PDF for every gift that will need one, ahead of anyone asking, so sending is one
    click: each gift in `not_generated`, and a workplace match's employee acknowledgement. Runs
    as the system after each money run's reconcile (vm/cron/tasks/receipts_autogen.sh), oldest
    first so receipt numbers follow gift dates. A donor-tag fix afterwards: Regenerate (same
    number). Returns {generated, failed}; a failure is logged with its stack trace and doesn't
    stop the rest."""
    import server
    q = _queue(since)["items"]
    # A skipped gift still gets its PDF: skipping means "don't email it", not "no receipt".
    todo = [(it["donation_id"], "primary") for it in q["not_generated"]]
    todo += [(it["donation_id"], "primary") for it in q["skipped"]
             if not str(it["receipt_link"]).startswith("http")]
    todo += [(it["donation_id"], "employee") for s in ("ready", "not_generated", "sent", "skipped")
             for it in q[s] if it["is_wm"] and not it["ack_receipt_link"]]
    dates = {it["donation_id"]: it["date"] for s in q.values() for it in s}
    todo.sort(key=lambda t: dates[t[0]])
    generated, failed = [], []
    for did, which in todo:
        try:
            r = server._generate_receipt("system", did, which)
            generated.append({"donation_id": did, "which": which, "receipt_no": r["receipt_no"]})
        except Exception as e:  # noqa: BLE001 — reported (cron exits 1); the others still run
            import traceback
            traceback.print_exc()
            failed.append({"donation_id": did, "which": which, "error": f"{type(e).__name__}: {e}"})
    return {"generated": generated, "failed": failed}


def check_sent(user, since="") -> dict:
    """Run the check (the job's body: Verify sends). Each filed receipt
    not yet confirmed is looked up; the result goes in receipt_verified ("found <date> in
    <mailbox>" / "missing (checked <date>)"). Found but not marked sent → receipt_sent_at = the
    email's date. Marked sent but found nowhere → reported and marked missing; never un-sent.
    Receipts already found are not searched again."""
    q = _queue(since)
    undone = _drop_weak_matches(q["items"]["sent"], user)
    items = [it for it in q["items"]["ready"] + q["items"]["not_generated"] + q["items"]["sent"]
             if not it["receipt_verified"].startswith("found")]
    names = _drive_names([it for it in items if str(it.get("receipt_link") or "").startswith("http")])
    found, errors = _find_sent(names)
    # Second pass for the rest: a receipt sent by hand, by the email itself (_find_sent_to_donor).
    by_hand, errors2 = _find_sent_to_donor([it for it in items if it["donation_id"] not in found])
    found.update(by_hand)
    errors += errors2
    newly, confirmed, missing = [], [], []
    for it in items:
        did = it["donation_id"]
        hit = found.get(did)
        label = {"donation_id": did, "donor": it["account_name"] or it["donor_name"],
                 "receipt_no": it["receipt_no"], "file": names.get(did, "")}
        if hit:
            how = f" — \"{hit['subject'][:120]}\" to the donor" if hit.get("subject") else ""
            fields = {"receipt_verified": f"found {hit['date']} in {hit['mailbox']}{how}"}
            if not it["receipt_sent_at"]:
                fields["receipt_sent_at"] = hit["date"]
                newly.append({**label, **hit})
            else:
                confirmed.append({**label, **hit})
            webdb.update_fields("donations", "donation_id", did, fields)
            webdb.log("donations", did, "receipt-verified",
                      f"{label['file'] or hit.get('subject', '')} found in {hit['mailbox']} "
                      f"(to {hit['to'][:80]}, {hit['date']})", user)
        elif it["receipt_sent_at"] and names.get(did):
            missing.append({**label, "marked_sent": it["receipt_sent_at"]})
            # A mailbox we couldn't read may hold it: report, but only record "missing" on a
            # clean pass.
            flag = f"missing (checked {date.today().isoformat()})"
            if not errors and it["receipt_verified"] != flag:
                webdb.update_fields("donations", "donation_id", did, {"receipt_verified": flag})
    return {"checked": len(items), "unchecked": len(items) - len(names), "newly_found": newly,
            "undone": undone,
            "confirmed": confirmed, "marked_but_not_found": missing,
            "not_sent": len(items) - len(newly) - len(confirmed) - len(missing), "errors": errors}


def startReceiptEmailCheck(user, since=""):
    """Start check_sent as a background job → {job_id}; poll getReceiptEmailCheck. Editors only,
    and only when pressed. It reads one mailbox, the one the CRM sends receipts from."""
    import threading
    import uuid
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can check receipt emails")
    job_id = "RC-" + uuid.uuid4().hex[:10]
    _CHECKS[job_id] = {"status": "running", "started": webdb.now_iso(), "by": user}
    for k in sorted(_CHECKS, key=lambda j: _CHECKS[j]["started"])[:-_CHECKS_MAX]:
        _CHECKS.pop(k, None)

    def _run():
        try:
            _CHECKS[job_id].update(status="done", **check_sent(user, since))
        except Exception as e:  # noqa: BLE001 — reported to the page; stack trace in the log
            import traceback
            traceback.print_exc()
            _CHECKS[job_id].update(status="error", error=f"{type(e).__name__}: {e}")
    threading.Thread(target=_run, daemon=True).start()
    return {"job_id": job_id}


def getReceiptEmailCheck(user, jobId=""):
    """Poll a receipt email check → {status: running|done|error|unknown, …check_sent's report}."""
    return _CHECKS.get(jobId) or {"status": "unknown"}
