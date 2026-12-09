"""Should this email address become a CRM contact?

The nightly pipeline (link_profiles.collect_candidates) used to create a contact for any
new external address that survived a hardcoded NOISE_SENDERS/NOISE_DOMAINS list. That let
in shared mailboxes, ESP plumbing, campaign senders and bounce addresses, and it also
manufactured junk fields on the way in (see contact_hygiene). This is the gate that
replaces it.

Three layers, cheapest first — an LLM call is the last resort, not the default:

  1. RULE (free)   email_common.non_person_email — role mailbox, ESP, bulk subdomain,
                   domain-as-local, message-id. Decides most addresses outright.
  2. CONTEXT (free) The relevance test: a contact is worth creating when the mail looks
                   like real work — several human participants, and subject/snippet that
                   reads as fundraising or programme business. A 1:1 automated receipt
                   with one participant is not a relationship.
  3. LLM (paid)    Only for what survives both: Gemini judges, from the address, display
                   name and subject lines, whether this is an individual human and
                   whether the correspondence is work-related. Batched, and every verdict
                   is cached, so each address is judged at most once.

Verdicts persist in the `person_checks` table, and a non-person is also written to
ignore_list (the existing GCS-backed "never surface this sender again" list). That is what
stops the nightly run from recreating what we just archived — without it, tomorrow's
pipeline re-adds every contact this week's cleanup removed.

Until Oct 2026 the LLM was told nothing about two-way contact and read a personal Gmail as
"not work", and the verdict was cached for good: a donor writing 1:1 to four of our staff
(one outside participant, so the rule layer deferred) was rejected permanently (a
donor: a call with the CEO, bank details from a staff member, a Zelle gift to AF USA, no contact). Of
the 252 addresses the gate had ever kept, not one was a personal mailbox; 369 people were
rejected as "not work". So:
  * the LLM is told whether our staff wrote to or met the person, that a personal mailbox is
    normal for an individual donor, and what "work" means here — the fundraising and partner
    side, NOT vendors, students, applicants or pitches;
  * a two-way thread is still JUDGED, not waved through: a rule that passed anything we had
    written to on a subject mentioning "Avanti" or "meeting" was tried, and a dry run over the
    backlog let in ~30 payroll, legal and insurance vendors and ~11 students with ~56 donors;
  * a verdict of "a person, but not work" is NOT terminal — it is never ignore-listed, and it
    is re-judged when two-way evidence appears that it was not judged with, or after
    RECHECK_DAYS;
  * only a non-person (role mailbox, ESP, campaign sender) goes on the ignore list.

Fails CLOSED on an LLM error: unknown means "do not create", and the address is left for
the next run rather than silently added.
"""
from __future__ import annotations

import logging

import email_common

# Enough humans on the thread that it reads as correspondence rather than a broadcast or
# an automated 1:1. The rule: several people plus work-related text.
MIN_PARTICIPANTS = 2
# Above this it is a blast, not a relationship (a 270-recipient admin thread is not a
# introduction to 270 donors).
MAX_PARTICIPANTS = 15
# A "person, but not work" verdict is re-asked after this long, so a relationship that turns
# into work later is not locked out by its first email.
RECHECK_DAYS = 30
# The reason prefix of an LLM "is a person, correspondence not work" rejection.
_NOT_WORK_PREFIX = "llm:person=True,work=False"
# Appended to an LLM verdict reached knowing our staff wrote to / met the person, so a verdict
# reached WITHOUT that evidence is re-asked once the evidence appears.
_TWO_WAY_MARK = " [two-way]"

# Vocabulary that marks fundraising / programme business. Cheap pre-filter so the LLM is
# only consulted when the keywords are inconclusive.
WORK_HINTS = (
    "grant", "donat", "donor", "funding", "fund ", "proposal", "csr", "philanthrop",
    "partnership", "mou", "budget", "report", "impact", "students", "fellows",
    "scholarship", "school", "programme", "program", "cohort", "avanti", "meeting",
    "introduction", "intro ", "connect", "follow up", "invoice", "80g", "fcra",
    "due diligence", "site visit", "board", "trustee", "pledge", "contribution",
)
NOT_WORK_HINTS = (
    "unsubscribe", "webinar invite", "newsletter", "your order", "receipt for",
    "verify your", "password", "otp", "invoice paid automatically", "job application",
    "resume", "cv attached", "hiring", "internship application", "sale", "% off",
    "flight", "booking confirm", "ticket", "policy renewal",
)


def _table_ready(webdb) -> None:
    """person_checks is created here rather than in HUMAN_DDL because it is a derived
    cache, not human-owned data. A new column on an existing table would need
    webdb._COLUMN_MIGRATIONS — CREATE TABLE IF NOT EXISTS does not ALTER."""
    with webdb._conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS person_checks (
            email TEXT PRIMARY KEY, is_person TEXT, reason TEXT,
            source TEXT, checked_at TEXT)""")


def cached_verdicts(webdb) -> dict:
    _table_ready(webdb)
    with webdb._conn() as c:
        rows = c.execute(
            "SELECT email, is_person, reason, source, checked_at FROM person_checks").fetchall()
    return {r[0]: {"is_person": r[1] == "1", "reason": r[2], "source": r[3],
                   "checked_at": r[4] or ""} for r in rows}


def remember(webdb, email: str, is_person: bool, reason: str, source: str,
             ignore: bool | None = None) -> None:
    """Persist one verdict. is_person is TEXT '1'/'' — flag columns in this schema are
    TEXT, and an int 0 written into one once hid 51 accounts. (The column records the
    CREATE decision — person AND work — not personhood alone; the reason says which.)

    `ignore` puts a rejected address on the ignore list. It defaults to "rejected", but a
    caller that knows the address IS a person (rejected only as not-work, or as a blast)
    passes False: a person is never permanently suppressed by one inconclusive thread."""
    _table_ready(webdb)
    with webdb._conn() as c:
        c.execute("""INSERT INTO person_checks (email, is_person, reason, source, checked_at)
                     VALUES (?,?,?,?,?)
                     ON CONFLICT(email) DO UPDATE SET
                        is_person=excluded.is_person, reason=excluded.reason,
                        source=excluded.source, checked_at=excluded.checked_at""",
                  (email.lower(), "1" if is_person else "", reason, source,
                   webdb.now_iso()))
    if ignore is None:
        ignore = not is_person
    if ignore:
        # Belt and braces: the ignore list is what other paths (detect_questions,
        # tagging tasks) already consult, so a non-person stays suppressed everywhere.
        try:
            import ignore_list
            ignore_list.add_email(email.lower())
        except Exception:  # noqa: BLE001
            logging.warning("[person_gate] could not add %s to ignore_list", email)


def looks_work_related(text: str) -> bool | None:
    """True / False / None (inconclusive → ask the LLM)."""
    t = (text or "").lower()
    if any(h in t for h in NOT_WORK_HINTS):
        return False
    if any(h in t for h in WORK_HINTS):
        return True
    return None


def rule_verdict(email: str, participants: int, text: str,
                 we_wrote: bool = False) -> tuple[bool | None, str]:
    """Free layers 1+2. Returns (True/False/None, reason); None means ask the LLM.

    `we_wrote`: one of our staff addressed this person directly (or met them). It does not
    decide on its own — almost every thread we write on mentions "Avanti" or a "meeting", so a
    keyword pass let vendors and students in — but it is the context the LLM judges with."""
    flag = email_common.non_person_email(email)
    if flag:
        return False, f"rule:{flag}"
    if participants and participants > MAX_PARTICIPANTS:
        return False, f"rule:blast({participants} recipients)"
    work = looks_work_related(text)
    if work is False:
        return False, "rule:not-work-related"
    if participants and participants < MIN_PARTICIPANTS:
        return None, "rule:two-way" if we_wrote else "rule:too-few-participants"
    if work is True:
        return True, "rule:work-related"
    return None, "rule:inconclusive"


def _ignore_on_reject(reason: str) -> bool:
    """Only a non-person is ignore-listed. A blast or a not-work thread says nothing
    about whether the address is someone we will later want as a contact."""
    return not (reason.startswith("rule:blast") or reason == "rule:not-work-related")


def ask_llm(batch: list[dict]) -> dict:
    """Judge the ambiguous ones. batch items: {email, name, text, we_wrote}.

    Returns {email: {"is_person": bool, "work": bool, "why": str}}. An address missing
    from the reply stays unjudged (fail closed) rather than defaulting to create.
    """
    import llm_utils
    listing = "\n".join(
        f'- {b["email"]} | name: {b.get("name") or "?"} | subjects: {(b.get("text") or "")[:220]}'
        + (" | our staff wrote to or met them directly" if b.get("we_wrote") else "")
        for b in batch)
    prompt = (
        "You screen new contacts for an Indian education nonprofit's fundraising CRM "
        "(Avanti Fellows). For each address decide two things:\n"
        "1. is_person — is this an individual human's mailbox, as opposed to a shared or "
        "functional address (hr@, info@, finance@, community@), an automated or "
        "transactional sender, a mailing-list or campaign address, or a vendor "
        "no-reply?\n"
        "2. work — is this person on our FUNDRAISING or PARTNER side: a donor or "
        "prospective donor (individual or corporate), a funder, foundation or CSR "
        "contact, a partner organisation, a guest at our donor events, a mentor or "
        "volunteer? NOT work: vendors and service providers to us (payroll, provident "
        "fund, legal, audit, tax, insurance, software, consultants who bill us), "
        "students and school pupils, job applicants and candidates, people pitching "
        "their own product or asking us for money, marketing, newsletters, receipts "
        "and personal admin.\n"
        "A personal mailbox (gmail.com, yahoo.com, outlook.com …) is NOT evidence "
        "against work: individual donors, mentors and volunteers write from personal "
        "addresses, and many of our donors are individuals. When our staff wrote to "
        "or met the person, judge from what the thread is about.\n"
        "Judge from the address, the display name and the subject lines only. Do not "
        "guess who the person is and do not search. If you are unsure about either "
        "answer, say false — a wrongly created contact ends up emailed as a donor.\n\n"
        f"{listing}\n\n"
        'Reply ONLY with a JSON array: '
        '[{"email":"...","is_person":true,"work":true,"why":"short reason"}]'
    )
    out = {}
    try:
        text = llm_utils.llm_complete(
            "You are a precise data-quality screener. Reply with JSON only.",
            prompt, max_tokens=4000)
    except Exception as e:  # noqa: BLE001
        logging.warning("[person_gate] LLM screen failed, failing closed: %s", str(e)[:200])
        return out
    for item in llm_utils.parse_json_list(text, tag="person_gate"):
        if not isinstance(item, dict):
            continue
        em = (item.get("email") or "").strip().lower()
        if em:
            out[em] = {"is_person": bool(item.get("is_person")),
                       "work": bool(item.get("work")),
                       "why": str(item.get("why") or "")[:120]}
    return out


def screen(candidates: dict, webdb=None, use_llm: bool = True,
           batch: int = 10) -> tuple[dict, dict]:
    """Screen {email: {name, participants, text, we_wrote?}} → (keep, rejected).

    keep/rejected map email → reason. Cached verdicts are reused, new ones persisted —
    except a cached "person, but not work", which is re-asked when the free rule now passes,
    when two-way evidence appears that it was not judged with, or once it is RECHECK_DAYS old.
    """
    if webdb is None:
        import webdb as _w
        webdb = _w
    cache = cached_verdicts(webdb)
    keep, rejected, ask = {}, {}, []

    for email, info in candidates.items():
        el = email.lower()
        verdict, reason = rule_verdict(el, int(info.get("participants") or 0),
                                      info.get("text") or "", bool(info.get("we_wrote")))
        hit = cache.get(el)
        newly_two_way = bool(info.get("we_wrote")) and _TWO_WAY_MARK not in str(hit.get("reason") if hit else "")
        if hit and not (_reopenable(hit) and (verdict is True or newly_two_way or _stale(hit))):
            (keep if hit["is_person"] else rejected)[el] = f'cached:{hit["reason"]}'
            continue
        if verdict is True:
            keep[el] = reason
            remember(webdb, el, True, reason, "rule")
        elif verdict is False:
            rejected[el] = reason
            remember(webdb, el, False, reason, "rule", ignore=_ignore_on_reject(reason))
        else:
            ask.append({"email": el, "name": info.get("name"), "text": info.get("text"),
                        "we_wrote": bool(info.get("we_wrote"))})

    if not use_llm:
        for a in ask:
            rejected[a["email"]] = "unscreened (llm off) — left for the next run"
        return keep, rejected

    for i in range(0, len(ask), batch):
        chunk = ask[i:i + batch]
        got = ask_llm(chunk)
        for a in chunk:
            em = a["email"]
            v = got.get(em)
            if not v:
                # fail closed, and do NOT cache: a transient LLM failure must not
                # permanently blacklist a real person.
                rejected[em] = "llm-no-verdict — left for the next run"
                continue
            ok = v["is_person"] and v["work"]
            reason = (f'llm:person={v["is_person"]},work={v["work"]} ({v["why"]})'
                      + (_TWO_WAY_MARK if a.get("we_wrote") else ""))
            (keep if ok else rejected)[em] = reason
            remember(webdb, em, ok, reason, "llm", ignore=not v["is_person"])
    return keep, rejected


def _reopenable(hit: dict) -> bool:
    """A cached rejection of a PERSON as not-work — the one verdict new evidence can change."""
    return not hit["is_person"] and str(hit.get("reason") or "").startswith(_NOT_WORK_PREFIX)


def _stale(hit: dict) -> bool:
    from datetime import datetime, timedelta, timezone
    try:
        at = datetime.fromisoformat(str(hit.get("checked_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - at > timedelta(days=RECHECK_DAYS)
