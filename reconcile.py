"""L4 — derive donor updates + action items from the unified timeline.

Reads account_events (L3) and, for each account with recent activity, runs one
LLM pass over its chronological history to produce TWO structured feeds:

  * account_updates — material developments (proposal sent, amount committed,
    MoU signed, meeting held), each tagged Account · Contact · Owner.
  * account_tasks   — the current open/done action items, each tagged
    Account · Contact · Owner, with the same explicit-close policy as before.

The two are reconciled in the SAME pass: when an update completes a task
("send proposal" task + "proposal sent" update) the model marks the task done
and records which update closed it (closed_by_update) — an auditable auto-close.

Status policy: explicit human closes win. A task already marked done in the
prior account_tasks is never reopened by the model — the LLM only fills gaps
(infers done from a reply/payment/resolution in the timeline, opens new asks).
"""

from __future__ import annotations

import difflib
import json
import os
import re
from datetime import datetime, timedelta, timezone

import pandas as pd

import account_events
import datastore
import llm_utils
import task_states
from llm_utils import strip_fences

PATH = datastore.path("account_tasks")
UPDATES_PATH = datastore.path("account_updates")
# Per account: the newest timeline event the last reconcile saw, and when it ran. An account
# whose timeline has not moved since is carried forward instead of asked again — the prompt
# would be the same log. Every active account used to be re-asked every night: 15 minutes of
# Gemini calls (job_runs, 22 Nov 2026). REFRESH_DAYS still re-reads a quiet account weekly,
# as briefs.py does, since its 90-day window keeps sliding.
REFRESH_DAYS = 7
RECONCILE_DAYS = int(os.environ.get("AVANTI_RECONCILE_DAYS", "14"))
TIMELINE_DAYS = 90
UPDATES_KEEP_DAYS = 180  # bound the updates feed; older facts live in account_events
MAX_TIMELINE_CHARS = 16000
# Output budget for one account's reply. Was 2500, which sat right on the edge: on
# the first real run (2026-09-22) 4 of 127 accounts — including Michael & Susan Dell
# Foundation, our largest donor — returned JSON truncated mid-object and were dropped
# entirely. Re-measuring the same four showed only ONE failed deterministically, so
# the cut is probabilistic: any account can vanish on any night. Observed largest
# complete reply is ~7.4k chars, so this is ~3x headroom, and a parse failure is
# retried once before the account is skipped.
MAX_OUTPUT_TOKENS = int(os.environ.get("AVANTI_RECONCILE_MAX_TOKENS", "8000"))
# A human/earlier close must survive the LLM rephrasing the task next run (esp. a
# deadline slip baked into the text). Match a fresh task to a prior DONE row by
# canonical text first, then fuzzy ratio. Keep done rows as tombstones this long so
# a closed task can't reappear while its source events are still in the window.
TASK_MATCH_RATIO = float(os.environ.get("AVANTI_TASK_MATCH_RATIO", "0.88"))
TASK_TOMBSTONE_DAYS = int(os.environ.get("AVANTI_TASK_TOMBSTONE_DAYS", "180"))

TASK_COLS = ["task_id", "account_id", "account_name", "contact", "owner", "owner_override",
             "text", "status", "deadline", "evidence", "closed_by_update",
             "source", "mailbox", "created_at", "updated_at"]

UPDATE_COLS = ["update_id", "account_id", "account_name", "contact", "owner",
               "text", "ts", "evidence", "source", "created_at"]

SYSTEM_PROMPT = """You reconcile a donor's status from a chronological activity log (Discord, email, WhatsApp, and notes the team wrote after calls and meetings) for Avanti Fellows, an Indian education non-profit. The log is for ONE donor or prospect.

You are given: (1) the current list of known OPEN tasks for this donor, (2) sometimes, tasks the team already tracks by hand, and (3) the recent activity log, oldest first. A note's next steps ("X will do Y", "the team will arrange Z") are action items like any other.

Produce TWO lists.

UPDATES — material developments worth recording: a meeting held, a proposal/MoU/budget sent or signed, an amount committed/received/discussed, a decision made, a blocker raised, a status change. Skip pleasantries, scheduling noise, FYIs, and file uploads with no context.

TASKS — the current action items (what Avanti must do next for this donor). Apply a HIGH BAR: a task is a specific, external, donor-facing next action with a clear deliverable — send/share a document, follow up on a named ask or amount, respond to a request they made, hold a specific meeting, send a thank-you for a gift.
- Mark a task "done" ONLY when the log shows it was completed (a reply sent, money received, document shared, an explicit resolved/closed/done). When you mark a task done, set "closed_by" to the short update/quote that proves completion.
- These are NOT completion, so the task stays "open": a request or ask ("X requested the report", "asked for access"), a promise or plan ("will send", "going to share", "agreed to send"), a question ("is it done?"), work in progress ("working on the note", "drafting"), partial progress ("two points are still open"), anything not yet received, still pending or awaited, and an invitation sent when the task is to attend or join. A "closed_by" quote must itself say the thing was done; if you have to infer or guess that it was, it was not.
- When unsure, keep the task "open". A wrongly closed task hides real work; a task left open costs one click to close.
- Keep a task "open" if it is still pending.
- Add any new action item the log reveals that is not already listed.
- Do NOT create a task for: pleasantries, scheduling noise, FYIs; INTERNAL admin or data-entry ("create/add/write notes", "update the CRM", "log/record the meeting", "capture minutes", "review the thread"); or vague relationship upkeep with no concrete next step ("stay in touch", "keep the relationship warm"). If the only "action" is recording what happened, that is an UPDATE, not a task.
- Prefer FEWER, higher-value tasks. If nothing genuinely actionable is pending, return an empty tasks list.

For EVERY item, name the donor-side CONTACT (the external person it concerns) when identifiable from the log; otherwise use "".

Output ONLY a JSON object, no preamble, no code fences:
{
  "updates": [{"text": "<=16 words", "contact": "<name or empty>", "ts": "<YYYY-MM-DD>", "evidence": "<short quote/date, <=12 words>"}],
  "tasks": [{"text": "<short imperative action, <=14 words>", "contact": "<name or empty>", "status": "open|done", "deadline": "<YYYY-MM-DD or empty>", "evidence": "<short quote/date, <=12 words>", "closed_by": "<the update/quote that closed it, empty if open>"}]
}"""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


_MONTHS = ("jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|"
           "march|april|june|july|august|september|october|november|december")
# An END-anchored deadline clause introduced by by/due/before/… whose tail actually
# carries a date (a digit or month) — e.g. "… by 21 June", "… due 2026-06-22". The
# lookahead means a non-date "by" (e.g. "signed off by finance") is left intact, so
# distinct tasks stay distinct. Interior periods ("… for Apr-Jun 2026 …") are kept.
_DEADLINE_TAIL = re.compile(
    r"\s+(by|due|before|deadline|eod|cob)\b[\s:–-]*"
    r"(?=[\w\s,./-]*(?:\d|" + _MONTHS + r"))[\w\s,./-]*$", re.I)


def _canon(text: str) -> str:
    """Match key for carrying a close forward: like `_norm` but with a trailing
    dated deadline clause stripped, so a date slip on the same task ("…by 21 June"
    → "…by 22 June") reads as the same task, not a new one."""
    return _norm(_DEADLINE_TAIL.sub("", (text or "").lower().strip()))


# Belt-and-suspenders for the prompt bar (#12): even when the LLM emits one anyway, a
# trivial / self-referential / vague task never becomes a row. Matches the approved drop
# list: note-taking / data-entry, "update the CRM", log/record the meeting, review the
# thread, and bare "stay in touch" / "keep warm".
# Narrow on purpose: only genuine note-taking / CRM-hygiene / vague-upkeep. Must NOT catch
# real deliverables like "update utilization summary" or "send the quarterly report" — so
# "update"/"summary"/"report" are deliberately excluded from the note-taking clause.
_TRIVIAL_RE = re.compile(
    r"\b(create|add|take|write|jot|capture|note down)\b[\w\s]{0,20}\b(notes?|minutes|mo?ms?)\b"
    r"|\bupdate the (crm|record|sheet|tracker|system)\b"
    r"|\b(log|record|capture|document|write ?up) (the )?(meeting|call|conversation|discussion|notes?)\b"
    r"|\breview (the )?(thread|email|log|history|conversation)\b"
    r"|\bstay in touch\b|\bkeep (in touch|.{0,20}warm)\b",
    re.I)


def _is_trivial(text: str) -> bool:
    return bool(_TRIVIAL_RE.search((text or "").strip()))


# Belt-and-suspenders for the prompt's completion bar: the model's `closed_by` is
# supposed to QUOTE the completion, but on the 18 Dec 2026 backfill about half of its
# closes of open tasks quoted a request ("requested access to the shared link"), work in
# progress ("are working on the note to send", "will put"), plain non-completion ("data
# not received yet", "two points are still open", "is it done?") or its own doubt ("The
# log doesn't explicitly confirm completion"). A proof that says any of these keeps the
# task open. Errs toward open on purpose: a wrong close hides work nobody then does; a
# task wrongly kept open costs one click to close. Applies only to the MODEL's closes —
# a prior human/earlier close is authoritative and handled before this is consulted.
_NOT_DONE_RE = re.compile(
    # not received / not yet / no reply was received
    r"\bnot (?:yet |been |even )*(?:received|sent|shared|done|completed?|confirmed|signed|paid"
    r"|submitted|finali[sz]ed|attended|approved|available|ready|resolved|scheduled|started)\b"
    r"|\bnot yet\b|\byet to\b"
    r"|\bno\b[\w\s]{0,30}\b(?:was |were |has been |have been )?(?:received|sent|shared|response|reply|update)\b"
    # still open / pending / awaited
    r"|\bstill (?:open|pending|outstanding|awaited|awaiting|waiting|to\b|in progress|being|under|not|needs?)"
    r"|\bpending\b|\bawait(?:ing|ed)?\b|\bwaiting\b|\bin progress\b|\boutstanding\b"
    r"|\bunder (?:review|discussion|process|consideration)\b"
    # a promise or plan: will / going to / plan to / to be sent
    r"|\bwill\b|\bshall\b|\bgoing to\b|\bplan(?:s|ning|ned)? to\b|\bintend(?:s|ed)? to\b"
    r"|\bpromis(?:e|es|ed) to\b"
    r"|\bto be (?:sent|shared|done|completed|signed|submitted|scheduled|arranged|finali[sz]ed"
    r"|confirmed|reviewed|paid|prepared|drafted)\b"
    # work in progress
    r"|\bworking on\b|\b(?:is|are|am|was|were) (?:working|preparing|drafting|finali[sz]ing"
    r"|reviewing|compiling|putting|collating|checking)\b"
    # a request or ask — the ask itself is not its answer. "as requested" / "sent what
    # Asha asked for." are completions, so a trailing ask word does not count.
    r"|(?<!\bas )\b(?:requested|requesting|asked|asking)\b(?!\s*(?:for\s*)?(?:[.,;:!)\]'\"]|$))"
    r"|\brequests? (?:for|to)\b"
    # a question is not an answer
    r"|\?"
    # the model admitting it does not know
    r"|\b(?:doesn'?t|does not|didn'?t|did not|hasn'?t|has not|haven'?t|have not|isn'?t|is not"
    r"|wasn'?t|was not|aren'?t|are not)\b"
    r"|\b(?:unclear|unconfirmed|unknown|presumably|probably|likely|suggests?|assum(?:e|ed|ing)"
    r"|appears? to|seems? to|may have|might have|implies|implied)\b",
    re.I)
# "Attend the Bay Area gathering" closed by "sent invitations for two gatherings": an
# invite is the start of attending, not attendance. Only when the TASK is to be there
# and the proof is an invitation with no word that someone actually was.
_ATTEND_TASK_RE = re.compile(r"\b(attend|join|participate|be (?:at|on|there)|visit)\w*\b", re.I)
_INVITE_RE = re.compile(r"\binvit(?:e|es|ed|ation|ations)\b", re.I)
_WAS_THERE_RE = re.compile(r"\b(attended|joined|participated|visited|came|was there|were there"
                           r"|confirmed attendance|held|took place)\b", re.I)


def _not_completion(task_text: str, closed_by: str) -> str:
    """Why `closed_by` does not prove `task_text` was completed, or "" if it may.
    An empty proof is left alone here (the run already counts only closes that carry
    one as auto-closed)."""
    proof = (closed_by or "").strip()
    if not proof:
        return ""
    m = _NOT_DONE_RE.search(proof)
    if m:
        return f"proof says {m.group(0).strip()!r}"
    if (_ATTEND_TASK_RE.search(task_text or "") and _INVITE_RE.search(proof)
            and not _WAS_THERE_RE.search(proof)):
        return "an invitation is not attendance"
    return ""


TASK_OPEN_CAP = int(os.environ.get("AVANTI_TASK_OPEN_CAP", "5"))  # soft cap on open auto-tasks per donor
# Over the cap, only shed a task that is BOTH undated AND older than this — a dated or recent
# task is never dropped, so a legitimately busy donor keeps all its live work (a big grant can
# have 8+ real deliverables); only vague, aged piles get trimmed.
CAP_SHED_DAYS = int(os.environ.get("AVANTI_TASK_CAP_SHED_DAYS", "60"))


def _match_prior_done(text: str, prior_done: list) -> dict | None:
    """Best prior DONE row matching `text`, or None. Canonical-exact first (zero
    false-merge for a pure date slip), then `difflib` ratio ≥ TASK_MATCH_RATIO.
    DONE-only on purpose: the only failure mode is suppressing a near-identical
    brand-new task (rare, and visible), never resurrecting a closed one."""
    c = _canon(text)
    if not c or not prior_done:
        return None
    best, best_r = None, 0.0
    for r in prior_done:
        pc = _canon(str(r.get("text", "")))
        if pc and pc == c:
            return r
        ratio = difflib.SequenceMatcher(None, c, pc).ratio()
        if ratio > best_r:
            best, best_r = r, ratio
    return best if best_r >= TASK_MATCH_RATIO else None


def dedup_tasks(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse rows sharing a `task_id`, preferring `done` — a human/earlier close
    wins over a regenerated open duplicate (slug collisions truncate at 60 chars, so
    two tasks can share an id). Safe: downstream replaces the SQLite table wholesale
    from this parquet and the web writeback matches by `task_id`."""
    if df.empty or "task_id" not in df.columns:
        return df
    rank = (~df["status"].map(task_states.is_closed)).astype(int)  # closed (done/cancelled)→0
    return (df.assign(_rank=rank)
              .sort_values("_rank", kind="stable")
              .drop_duplicates(subset="task_id", keep="first")
              .drop(columns="_rank")
              .reset_index(drop=True))


_STOP = {"the", "a", "an", "to", "and", "of", "for", "in", "on", "is", "be", "will",
         "with", "at", "by", "this", "that", "they", "we", "you", "it", "as", "from"}


def _email_mailbox_for(text: str, email_events: list) -> str:
    """The inbox (mailbox slug) of the email whose text best contains the task's words,
    so a task is owned by whoever's inbox it arrived in. '' if nothing clears the bar.
    email_events: list of (mailbox, word-set). Word-containment, not difflib.ratio —
    a short task vs a long email scores ~0 on ratio."""
    pw = {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in _STOP}
    if not pw:
        return ""
    best, best_s = "", 0.0
    for mb, cw in email_events:
        if cw:
            s = len(pw & cw) / len(pw)
            if s > best_s:
                best, best_s = mb, s
    return best if best_s >= 0.5 else ""


def _for_account(account_id: str, df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return df[df["account_id"] == account_id]


# A stub that yields NOTHING is the safe shape here: in fake/replay mode with no
# recorded response, producing zero tasks is inert, whereas inventing a task would
# put fabricated work in front of the team.
_STUB_REPLY = json.dumps({"updates": [], "tasks": []})


def team_open_tasks() -> dict:
    """Open tasks the team made by hand (the `tasks` table), as titles by account name.
    Reconcile only ever saw its own account_tasks, so once notes reached the timeline a call
    write-up whose action someone had already turned into a task would be raised a second
    time. Passing these in, and dropping a near-copy, stops that."""
    import live_db             # the pipeline's own SQLite is an empty mirror; see live_db
    out: dict = {}
    for t in live_db.rows("tasks"):
        if task_states.is_open(t.get("status")) and str(t.get("title") or "").strip():
            out.setdefault(str(t.get("account") or "").strip().lower(), []).append(
                str(t["title"]).strip())
    return out


def _reconcile_account(aid: str, aname: str, owner: str, events: pd.DataFrame,
                       existing_tasks: pd.DataFrame,
                       existing_updates: pd.DataFrame,
                       team_tasks: list[str] | None = None) -> tuple[list[dict], list[dict]]:
    lines = []                         # one line per email, not one per mailbox it reached
    for _, e in account_events.collapse(events).sort_values("ts").iterrows():
        lines.append(f"[{str(e['ts'])[:16]} · {e['source']} · {e.get('author','')}] {e.get('content','')}")
    log = "\n".join(lines)[-MAX_TIMELINE_CHARS:]

    cur = [{"text": r["text"], "status": r["status"]} for _, r in existing_tasks.iterrows()]
    team_tasks = team_tasks or []
    user_msg = (f"Donor: {aname}\n\n"
                f"Current known OPEN tasks:\n{json.dumps(cur, ensure_ascii=False) if cur else '(none)'}\n\n"
                + (f"Tasks the team already tracks by hand (do NOT add these again, in any wording; "
                   f"never list them):\n{json.dumps(team_tasks, ensure_ascii=False)}\n\n" if team_tasks else "")
                + f"Activity log (oldest first):\n{log}")

    # Goes through llm_utils rather than a directly-constructed Anthropic client:
    # llm_complete prefers Gemini via the GCE metadata SA (which the VM has) and
    # falls back to Claude, and _llm_cached makes the call replay/stub under
    # AVANTI_FAKE_LLM so this module no longer reaches the network in tests.
    def _ask(tag: str) -> str:
        return llm_utils._llm_cached(
            "reconcile", [aid, user_msg, tag],
            lambda: llm_utils.llm_complete(SYSTEM_PROMPT, user_msg,
                                           max_tokens=MAX_OUTPUT_TOKENS),
            _STUB_REPLY)

    raw = _ask("")
    try:
        payload = json.loads(strip_fences(raw or "{}"))
    except Exception as e:  # noqa: BLE001
        # One retry: the cut is probabilistic, so the same prompt usually succeeds on
        # a second ask. Losing a donor for a night is the failure this whole step
        # exists to prevent.
        print(f"[reconcile] {aname} ({aid}): unparseable LLM reply "
              f"({type(e).__name__}) — retrying once: {str(raw)[:100]!r}")
        raw = _ask("retry")
        try:
            payload = json.loads(strip_fences(raw or "{}"))
        except Exception as e2:  # noqa: BLE001
            # Loud: a silent [] here is indistinguishable from "this donor has nothing
            # pending", which is how a broken feed stays invisible.
            print(f"[reconcile] {aname} ({aid}): unparseable on retry too "
                  f"({type(e2).__name__}) — skipping: {str(raw)[:120]!r}")
            return [], []
    if not isinstance(payload, dict):
        print(f"[reconcile] {aname} ({aid}): LLM reply was not a JSON object "
              f"({type(payload).__name__}) — skipping")
        return [], []

    now = datetime.now(timezone.utc).isoformat()
    items = payload.get("tasks", [])
    if team_tasks and isinstance(items, list):
        hand = [{"text": t} for t in team_tasks]
        items = [it for it in items
                 if not (isinstance(it, dict) and str(it.get("status", "")).lower() != "done"
                         and _match_prior_done(str(it.get("text", "")), hand))]
    tasks = _process_tasks(aid, aname, owner, items, existing_tasks, now)
    # Per-task inbox: match each fresh task to the email it came from and stamp the
    # mailbox slug (resolved to a team member at the web layer). Carried-forward tasks
    # keep their prior mailbox; Discord-only tasks (no email match) stay blank.
    email_events = [(str(e.get("mailbox") or ""),
                     set(re.findall(r"[a-z0-9]+", str(e.get("content") or "").lower())))
                    for _, e in events.iterrows()
                    if str(e.get("source")) == "email" and str(e.get("mailbox") or "")]
    if email_events:
        for t in tasks:
            if not str(t.get("mailbox") or ""):
                mb = _email_mailbox_for(t.get("evidence") or t.get("text", ""), email_events)
                if mb:
                    t["mailbox"] = mb
    updates = _process_updates(aid, aname, owner, payload.get("updates", []), existing_updates, now)
    return tasks, updates


def _process_tasks(aid, aname, owner, items, existing, now) -> list[dict]:
    if not isinstance(items, list):
        items = []
    # Index prior tasks by normalized text to preserve ids/created_at + honor
    # authoritative human closes (a prior "done" is never reopened).
    prior = {_norm(r["text"]): r for _, r in existing.iterrows()}
    # "Done" here means closed by a person or an earlier run: done, dismissed or cancelled
    # (task_states). A cancelled task stays cancelled — the model re-proposing it never reopens it.
    prior_done = [r for r in prior.values() if task_states.is_closed(r.get("status", ""))]
    prior_open = [r for r in prior.values() if task_states.is_open(r.get("status", ""))]
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text", "")).strip()
        if not text:
            continue
        status = "done" if str(it.get("status", "")).lower() == "done" else "open"
        closed_by = str(it.get("closed_by", "") or "")[:160] if status == "done" else ""
        key = _norm(text)
        p = prior.get(key)
        # Completion bar: the model may close a task that is new or was OPEN only on a
        # proof that says it was done. A request / promise / question / "not received
        # yet" keeps it open. A prior human or earlier close (done/dismissed/cancelled)
        # is untouched — it is applied below and stays authoritative.
        held = ""
        if status == "done" and (p is None or not task_states.is_closed(p.get("status", ""))):
            held = _not_completion(text, closed_by)
            if held:
                print(f"[reconcile] {aname}: HELD auto-close, kept open ({held}): "
                      f"{text[:90]!r} <- {closed_by[:120]!r}")
                status, closed_by = "open", ""
        # High bar (#12): never emit a trivial / self-referential OPEN task even if the
        # model produced one anyway (that content is an UPDATE, not a task).
        if status == "open" and _is_trivial(text):
            continue
        seen.add(key)
        # No exact match: match a rephrase to a prior row so a reworded repeat isn't a new
        # dupe — a prior DONE (deadline slip → the close sticks) OR a prior OPEN (#12: a
        # reworded still-open task reuses its id/created_at). Mark its key seen so the
        # carry-forward loop doesn't also re-emit it as a separate row.
        if p is None and status != "done":
            p = _match_prior_done(text, prior_done)
            if p is None:
                p = _match_prior_done(text, prior_open)   # a reworded still-open task
            if p is not None:
                seen.add(_norm(str(p.get("text", ""))))
        if p is not None and task_states.is_closed(p["status"]):
            status = task_states.norm(p["status"])  # human/earlier close is authoritative
            closed_by = closed_by or str(p.get("closed_by_update", "") or "")
        # A human transfer (owner_override) is authoritative too — keep it instead of
        # re-deriving the owner from the account PoC each run. NaN-safe: the column may
        # be freshly added (absent on old rows) or null on read.
        ov = p.get("owner_override", "") if p is not None else ""
        override = "" if (ov is None or (isinstance(ov, float) and pd.isna(ov))) else str(ov).strip()
        out.append({
            "task_id": (p["task_id"] if p is not None else f"{aid}:{_slug(text)}"),
            "account_id": aid, "account_name": aname,
            "contact": str(it.get("contact", "") or "")[:80],
            "owner": override or owner, "owner_override": override,
            "text": text, "status": status,
            "deadline": str(it.get("deadline", "") or ""),
            "evidence": str(it.get("evidence", "") or "")[:160],
            "closed_by_update": closed_by,
            "source": "discord-reconcile",
            "mailbox": (str(p.get("mailbox", "") or "") if p is not None else ""),
            "created_at": (p["created_at"] if p is not None else now),
            "updated_at": now,
            # Not a stored column (TASK_COLS drops it on write): lets run() count holds.
            "_held_close": bool(held) and task_states.is_open(status),
        })
    # Keep prior tasks the model didn't mention (don't silently drop open work) — EXCEPT
    # a lingering trivial OPEN task, which we auto-retire (#12). Done rows stay as tombstones.
    for k, r in prior.items():
        if k in seen:
            continue
        if task_states.is_open(r.get("status", "")) and _is_trivial(str(r.get("text", ""))):
            continue
        out.append({c: r.get(c) for c in TASK_COLS})
    # Soft cap on open auto-tasks per donor: over the cap, shed ONLY the LOW-VALUE excess —
    # a task that is BOTH undated AND older than CAP_SHED_DAYS. Never drop a dated or recent
    # task, so a busy donor with real live deliverables keeps them all. Done rows never capped.
    open_rows = [r for r in out if task_states.is_open(r.get("status", ""))]
    if len(open_rows) > TASK_OPEN_CAP:
        from datetime import date, timedelta
        try:
            cutoff = (date.fromisoformat(str(now)[:10]) - timedelta(days=CAP_SHED_DAYS)).isoformat()
        except ValueError:
            cutoff = ""
        open_rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)   # newest first
        open_rows.sort(key=lambda r: (str(r.get("deadline") or "").strip() == ""))    # deadline-bearing first (stable)
        shed = {id(r) for r in open_rows[TASK_OPEN_CAP:]
                if not str(r.get("deadline") or "").strip()
                and cutoff and str(r.get("created_at") or "")[:10] < cutoff}
        if shed:
            out = [r for r in out if id(r) not in shed]
    return out


def _process_updates(aid, aname, owner, items, existing, now) -> list[dict]:
    if not isinstance(items, list):
        items = []
    prior = {_norm(r["text"]): r for _, r in existing.iterrows()}
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text", "")).strip()
        if not text:
            continue
        key = _norm(text)
        if key in seen:
            continue
        seen.add(key)
        p = prior.get(key)
        out.append({
            "update_id": (p["update_id"] if p is not None else f"{aid}:u:{_slug(text)}"),
            "account_id": aid, "account_name": aname,
            "contact": str(it.get("contact", "") or "")[:80], "owner": owner,
            "text": text,
            "ts": str(it.get("ts", "") or ""),
            "evidence": str(it.get("evidence", "") or "")[:160],
            "source": "discord-reconcile",
            "created_at": (p["created_at"] if p is not None else now),
        })
    # Keep prior updates the model didn't re-mention (facts don't disappear).
    for k, r in prior.items():
        if k not in seen:
            out.append({c: r.get(c) for c in UPDATE_COLS})
    return out


def _carry_forward(existing: pd.DataFrame, cols: list[str], touched: set,
                   live_ids: set, label: str) -> pd.DataFrame:
    """Keep rows for accounts not re-reconciled this run, dropping orphans whose
    account was renamed/retired (else they ride forward forever, unroutable)."""
    if existing.empty:
        return pd.DataFrame(columns=cols)
    kept = existing[~existing["account_id"].isin(touched)]
    if kept.empty:
        return kept
    orphan = kept[~kept["account_id"].isin(live_ids)]
    if not orphan.empty:
        print(f"[reconcile] dropping {len(orphan)} orphan {label} for "
              f"{orphan['account_id'].nunique()} retired account(s): "
              f"{sorted(orphan['account_id'].unique())}")
        kept = kept[kept["account_id"].isin(live_ids)]
    return kept


def run(dry_run: bool = False, limit: int = 0) -> None:
    """Reconcile donor tasks/updates from the timeline.

    dry_run: compute everything and report, write nothing. Used to size the first
    run after this step was dead (2026-07-14 → 2026-09-22): it reasons over a
    90-day window for every recently-active account at once, so the volume and the
    output quality both want eyeballing before the stores are replaced.
    limit: only process the first N active accounts (dry-run sizing)."""
    if not llm_utils.gemini_available():
        # Was `have_api_key()` alone, which skipped this step on the VM for 70 days:
        # prod has no ANTHROPIC_API_KEY, it has a Vertex-enabled metadata SA. The
        # skip was logged but an optional step's failure leaves rc=0, so nothing
        # alerted. See docs/DAILY_FLOW.md stage 4.
        print("[reconcile] Gemini not configured on this host — skipping")
        return
    try:
        events = pd.read_parquet(datastore.path("account_events"))
    except FileNotFoundError:
        print("[reconcile] account_events missing — nothing to do")
        return
    if events.empty:
        print("[reconcile] account_events empty — nothing to do")
        return

    accounts = pd.read_parquet(datastore.path("accounts"))
    name = dict(zip(accounts["account_id"], accounts["account_name"]))
    poc = dict(zip(accounts["account_id"],
                   accounts.get("fr_poc_initials", pd.Series(dtype=str)).fillna("")))
    live_ids = set(accounts["account_id"])

    existing_tasks = pd.read_parquet(PATH) if os.path.exists(PATH) else \
        pd.DataFrame(columns=TASK_COLS)
    existing_updates = pd.read_parquet(UPDATES_PATH) if os.path.exists(UPDATES_PATH) else \
        pd.DataFrame(columns=UPDATE_COLS)

    recent_cut = (datetime.now(timezone.utc) - timedelta(days=RECONCILE_DAYS)).isoformat()
    window_cut = (datetime.now(timezone.utc) - timedelta(days=TIMELINE_DAYS)).isoformat()
    active = events[events["ts"] >= recent_cut]["account_id"].unique()
    # A dead account id in the timeline costs an LLM call and produces tasks no
    # view can show: a stale channel_links tag put 28 events on a dead account id, which
    # is not in `accounts`, and the dry run generated 36 tasks for it — more than
    # for any real donor. carry_forward already drops non-live rows on the way
    # out; this stops them being made in the first place.
    dead = [a for a in active if a not in live_ids]
    if dead:
        print(f"[reconcile] skipping {len(dead)} account id(s) with recent events but no "
              f"account record: {', '.join(map(str, dead[:8]))}"
              + (" …" if len(dead) > 8 else ""))
        active = [a for a in active if a in live_ids]
    if limit:
        active = active[:limit]
        print(f"[reconcile] limit={limit} — processing {len(active)} of the active accounts")
    if dry_run:
        print(f"[reconcile] DRY RUN — {len(active)} active account(s), nothing will be written")

    try:
        state = {r["account_id"]: r for r in pd.read_parquet(datastore.path("reconcile_state")).to_dict("records")}
    except (FileNotFoundError, OSError):
        state = {}
    team = team_open_tasks()
    now = datetime.now(timezone.utc)
    new_tasks, new_updates = [], []
    failed: list[str] = []
    touched = set()
    unchanged = 0
    for aid in active:
        slice_ = events[(events["account_id"] == aid) & (events["ts"] >= window_cut)]
        slice_ = slice_.sort_values("ts")
        if slice_.empty:
            continue
        last_ts = str(slice_["ts"].astype(str).max())
        st = state.get(aid)
        if st and st.get("last_event_ts") == last_ts and \
                (now - datetime.fromisoformat(str(st.get("reconciled_at")))).days < REFRESH_DAYS:
            unchanged += 1          # nothing new: last run's tasks/updates are carried forward
            continue
        aname = name.get(aid, aid)
        owner = str(poc.get(aid) or "").strip()
        try:
            tasks, updates = _reconcile_account(
                aid, aname, owner, slice_,
                _for_account(aid, existing_tasks), _for_account(aid, existing_updates),
                team.get(str(aname).strip().lower(), []))
        except Exception as e:  # noqa: BLE001
            # Loud, and keep going. Everything computed so far is still written at the
            # end of the loop; before this, one exception on account N discarded
            # accounts 1..N-1 as well, and the step being optional meant the run still
            # exited 0 with nothing written at all.
            failed.append(f"{aname} ({type(e).__name__})")
            print(f"[reconcile] {aname} ({aid}): FAILED ({type(e).__name__}: "
                  f"{str(e)[:150]}) — skipping this account, run continues")
            continue
        new_tasks.extend(tasks)
        new_updates.extend(updates)
        touched.add(aid)
        state[aid] = {"account_id": aid, "last_event_ts": last_ts,
                      "reconciled_at": now.isoformat(timespec="seconds")}
        n_open = sum(1 for r in tasks if r["status"] == "open")
        n_closed = sum(1 for r in tasks if r["status"] == "done" and r.get("closed_by_update"))
        n_held = sum(1 for r in tasks if r.get("_held_close"))
        print(f"[reconcile] {aname}: {len(tasks)} tasks ({n_open} open, "
              f"{n_closed} auto-closed, {n_held} close(s) held) · {len(updates)} updates")

    print(f"[reconcile] {len(touched)} account(s) reconciled, {unchanged} unchanged since the last run")
    # Always printed, 0 included, so the nightly log shows the completion guard ran.
    n_held = sum(1 for r in new_tasks if r.get("_held_close"))
    print(f"[reconcile] completion guard: HELD {n_held} model close(s) whose proof showed "
          f"no completion — kept open (each listed above as 'HELD auto-close')")
    if dry_run:
        _report_dry_run(new_tasks, new_updates, name)
        return

    # --- tasks store ---
    kept_t = _carry_forward(existing_tasks, TASK_COLS, touched, live_ids, "task(s)")
    final_t = pd.concat([kept_t, pd.DataFrame(new_tasks, columns=TASK_COLS)],
                        ignore_index=True).reindex(columns=TASK_COLS)
    final_t = dedup_tasks(final_t)
    # Prune DONE tombstones older than the window (never prune open work). Keeps a
    # closed task as an authoritative tombstone well past the window in which its
    # source events could still make the model re-propose it, then lets it expire.
    if not final_t.empty:
        cut = (datetime.now(timezone.utc) - timedelta(days=TASK_TOMBSTONE_DAYS)).isoformat()
        age = final_t["updated_at"].fillna("").mask(
            final_t["updated_at"].fillna("") == "", final_t["created_at"].fillna(""))
        stale_done = final_t["status"].map(task_states.is_closed) & (age < cut)
        if stale_done.any():
            print(f"[reconcile] pruned {int(stale_done.sum())} done task tombstone(s) "
                  f"older than {TASK_TOMBSTONE_DAYS}d")
            final_t = final_t[~stale_done].reset_index(drop=True)
    final_t.to_parquet(PATH, index=False)

    # --- updates store (carry forward, then prune the feed by age) ---
    kept_u = _carry_forward(existing_updates, UPDATE_COLS, touched, live_ids, "update(s)")
    final_u = pd.concat([kept_u, pd.DataFrame(new_updates, columns=UPDATE_COLS)],
                        ignore_index=True).reindex(columns=UPDATE_COLS)
    if not final_u.empty:
        keep_cut = (datetime.now(timezone.utc) - timedelta(days=UPDATES_KEEP_DAYS)).isoformat()
        before = len(final_u)
        final_u = final_u[final_u["created_at"].fillna("") >= keep_cut]
        if len(final_u) < before:
            print(f"[reconcile] pruned {before - len(final_u)} update(s) older than {UPDATES_KEEP_DAYS}d")
    final_u.to_parquet(UPDATES_PATH, index=False)
    pd.DataFrame([r for a, r in state.items() if a in live_ids],
                 columns=["account_id", "last_event_ts", "reconciled_at"]).to_parquet(datastore.path("reconcile_state"), index=False)

    if failed:
        print(f"[reconcile] {len(failed)} account(s) FAILED and were skipped: "
              + ", ".join(failed[:10]) + (" …" if len(failed) > 10 else ""))
    print(f"[reconcile] wrote {len(final_t)} tasks "
          f"({int((final_t['status'] == 'open').sum()) if not final_t.empty else 0} open) · "
          f"{len(final_u)} updates for "
          f"{final_t['account_id'].nunique() if not final_t.empty else 0} accounts")


def _report_dry_run(new_tasks: list[dict], new_updates: list[dict], name: dict) -> None:
    """Size AND smell-test the run: counts to judge volume, samples to judge quality
    (this step is moving from Claude to Gemini, so the prose is worth reading)."""
    n_open = sum(1 for r in new_tasks if r["status"] == "open")
    n_closed = sum(1 for r in new_tasks if r["status"] == "done" and r.get("closed_by_update"))
    accts = {r["account_id"] for r in new_tasks} | {r["account_id"] for r in new_updates}
    print("\n" + "=" * 72)
    print(f"DRY RUN — would write {len(new_tasks)} task(s) "
          f"({n_open} open, {n_closed} auto-closed) and {len(new_updates)} update(s) "
          f"across {len(accts)} account(s). Nothing was written.")
    print("=" * 72)
    by_acct: dict[str, int] = {}
    for r in new_tasks:
        by_acct[r["account_id"]] = by_acct.get(r["account_id"], 0) + 1
    if by_acct:
        print("\nTop accounts by new tasks:")
        for aid, n in sorted(by_acct.items(), key=lambda kv: -kv[1])[:15]:
            print(f"  {n:3d}  {name.get(aid, aid)}")
    for label, rows in (("TASKS", new_tasks), ("UPDATES", new_updates)):
        if rows:
            print(f"\nSample {label} (first 8, read these for quality):")
            for r in rows[:8]:
                extra = f"  [closed_by: {r['closed_by_update']}]" if r.get("closed_by_update") else ""
                print(f"  · {name.get(r['account_id'], r['account_id'])}: {r['text']}{extra}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="compute and report, write nothing")
    ap.add_argument("--limit", type=int, default=0,
                    help="only process the first N active accounts")
    a = ap.parse_args()
    run(dry_run=a.dry_run, limit=a.limit)
