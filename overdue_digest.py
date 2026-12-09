"""The Monday overdue email: each person's overdue tasks and reporting rows, sent to them once a week.

Why. On 5 Dec 2026, five event follow-up tasks had sat overdue since early October and a funder's two
reports were 12 days late, with nothing telling their owners. The Tasks page now leads with an
Overdue tab (task_overdue.py), but only for someone who opens it. This email reaches the owner.

Worked example. Monday 7 Dec, 03:00 IST, the nightly chain runs `housekeeping step overdue_digest`.
getTodos returns every open row; task_overdue.by_owner keeps the overdue ones and groups them by
owner. A funder's REP-30d6f749 and REP-9055d462 (due 23 Nov) are owned by TM-634d8a86, Asha, so
she gets one email, "You have 2 overdue items in the CRM", from crm@avantifellowsusa.org, listing
both with "12 days late" and a button into Tasks → Overdue in Grid mode. Anyone with nothing overdue
gets nothing. A row whose owner is not a live team member (left, or a name that matches nobody) is
added to the admin's email under "No live owner", so it is never silently dropped.

Channel. Email from the CRM's system mailbox (receipts.SENDER_EMAIL), the one connector_health
already alerts from. Not Discord: scheduled Discord writes were removed on purpose in July 2026
(PR-D1, docs/DAILY_FLOW.md).

Safety.
  * `python -m overdue_digest --dry-run` prints every email and sends nothing.
  * email_common.send_gmail sends nothing under pytest or on staging.
  * app_config `overdue_digest_disabled = 1` stops it.
  * Each person is recorded per ISO week (app_config `overdue_digest_sent:<year>-W<week>`), so a
    re-run in the same week does not send twice.
"""
from __future__ import annotations

import html
import json
import os
import sys

import org_config
import task_overdue
import webdb

MAX_ROWS = 25
ADMIN_EMAIL = os.environ.get("AVANTI_ADMIN_EMAIL", "")   # override; else org config admin_email
KILL_KEY = "overdue_digest_disabled"


def _week_key(today) -> str:
    y, w, _ = today.isocalendar()
    return f"overdue_digest_sent:{y}-W{w:02d}"


def _members(team: list[dict]) -> dict:
    """Every way getTodos may write an owner → the team row: team_id, initials (any case), name."""
    out = {}
    for t in team:
        for k in (t.get("team_id"), (t.get("initials") or "").upper(), (t.get("name") or "").lower()):
            if k:
                out.setdefault(k.strip(), t)
    return out


def _resolve(token: str, members: dict) -> dict | None:
    return members.get(token) or members.get(token.upper()) or members.get(token.lower())


def build(items: list[dict], team: list[dict], today) -> list[dict]:
    """One entry per person to email: {member, rows, unowned}. Pure, so tests and --dry-run share it."""
    members = _members(team)
    live = lambda m: m is not None and str(m.get("active") or "") == "1" and (m.get("email") or "").strip()  # noqa: E731
    per: dict[str, dict] = {}
    unowned: list[dict] = []
    for token, rows in task_overdue.by_owner(items, today).items():
        m = _resolve(token, members) if token else None
        if not live(m):
            unowned += rows
            continue
        e = per.setdefault(m["team_id"], {"member": m, "rows": [], "unowned": []})
        e["rows"] += [r for r in rows if r not in e["rows"]]
    if unowned:
        admin_email = (ADMIN_EMAIL or org_config.get("admin_email", "")).strip().lower()
        admin = next((t for t in team if (t.get("email") or "").strip().lower() == admin_email), None)
        if admin:
            e = per.setdefault(admin["team_id"], {"member": admin, "rows": [], "unowned": []})
            seen = set()
            e["unowned"] = [r for r in unowned if not (id(r) in seen or seen.add(id(r)))]
    for e in per.values():
        for k in ("rows", "unowned"):
            e[k].sort(key=lambda r: -task_overdue.days_late(r.get("deadline"), today))
    return sorted(per.values(), key=lambda e: e["member"].get("name") or "")


def _table(rows: list[dict], today) -> str:
    cell = "padding:6px 12px 6px 0;border-bottom:1px solid #eee;vertical-align:top"
    out = []
    for r in rows[:MAX_ROWS]:
        late = task_overdue.days_late(r.get("deadline"), today)
        kind = "Report" if r.get("store") == "reporting" else "Task"
        out.append(f"<tr><td style='{cell}'>{html.escape(r.get('text') or '')}"
                   f"<div style='color:#888;font-size:12px'>{kind}</div></td>"
                   f"<td style='{cell};color:#555'>{html.escape(r.get('account_name') or '')}</td>"
                   f"<td style='{cell};white-space:nowrap'>{html.escape(str(r.get('deadline') or '')[:10])}</td>"
                   f"<td style='{cell};white-space:nowrap;color:#be123c;font-weight:600'>{late} day{'s' * (late != 1)} late</td></tr>")
    more = (f"<p style='color:#555'>…and {len(rows) - MAX_ROWS} more.</p>" if len(rows) > MAX_ROWS else "")
    head = "".join(f"<th style='text-align:left;padding:0 12px 6px 0;color:#888;font-size:12px'>{h}</th>"
                   for h in ("What", "Account", "Due", "Late"))
    return f"<table style='border-collapse:collapse;width:100%'><tr>{head}</tr>{''.join(out)}</table>{more}"


def compose(entry: dict, today, web: str) -> tuple[str, str]:
    m, rows, unowned = entry["member"], entry["rows"], entry["unowned"]
    n = len(rows)
    first = (m.get("name") or "").split(" ")[0] or "there"
    subject = (f"You have {n} overdue item{'s' * (n != 1)} in the CRM" if n
               else f"{len(unowned)} overdue CRM item{'s' * (len(unowned) != 1)} with no live owner")
    body = ["<div style='font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;font-size:14px;color:#18181b;max-width:680px'>"]
    if n:
        body += [f"<p>Hi {html.escape(first)}, {n} of your tasks and reports {'is' if n == 1 else 'are'} past due.</p>",
                 _table(rows, today)]
    if unowned:
        body += ["<p style='margin-top:20px'><b>No live owner.</b> These are owned by someone who has left, "
                 "or by a name that matches no team member. Reassign them in the CRM:</p>", _table(unowned, today)]
    body += [f"<p style='margin-top:18px'><a href='{web}/#needs/overdue' style='background:#0f766e;color:#fff;"
             "text-decoration:none;padding:9px 14px;border-radius:8px;font-weight:600'>Fix them in the grid →</a></p>",
             "<p style='color:#888;font-size:12px;margin-top:18px'>Sent every Monday to anyone with overdue tasks or "
             "reports. Done, or the date moved? Update it in the CRM and it drops off next week's list.</p></div>"]
    return subject, "".join(body)


def run(dry: bool = False) -> dict:
    """Send this week's emails (or print them, dry=True). Returns counts for job_runs."""
    import email_common
    import receipts
    import server
    if not dry and webdb.config_get(KILL_KEY) == "1":
        print("[overdue_digest] disabled (app_config overdue_digest_disabled = 1)")
        return {"disabled": True}
    today = task_overdue.today_ist()
    entries = build(server.getTodos("system")["items"], server._rows("team"), today)
    key = _week_key(today)
    sent_ids = set(json.loads(webdb.config_get(key) or "[]"))
    out = {"people": len(entries), "sent": 0, "already": 0, "skipped": 0, "failed": [], "week": key[-8:]}
    for e in entries:
        m = e["member"]
        subject, body = compose(e, today, server.WEB_BASE_URL)
        if dry:
            print(f"\n=== To: {m.get('name')} <{m.get('email')}>\n=== Subject: {subject}\n"
                  f"--- {len(e['rows'])} own row(s), {len(e['unowned'])} unowned")
            for r in e["rows"] + e["unowned"]:
                print(f"  {task_overdue.days_late(r.get('deadline'), today):>4}d  {r.get('store'):9} "
                      f"{r.get('task_id')}  {(r.get('text') or '')[:70]}  [{r.get('account_name') or ''}]")
            continue
        if m["team_id"] in sent_ids:
            out["already"] += 1
            continue
        try:
            res = email_common.send_gmail(receipts.SENDER_EMAIL, to=m["email"], subject=subject,
                                          html_body=body, from_name="Avanti CRM",
                                          token_slug=server._token_slug(receipts.SENDER_EMAIL))
        except Exception as e:  # noqa: BLE001 — one person's failure must not stop the rest; it is reported below
            out["failed"].append(f"{m.get('name')}: {type(e).__name__}: {e}"[:200])
            continue
        if isinstance(res, dict) and res.get("skipped"):
            out["skipped"] += 1           # test / staging: nothing was sent, nothing is recorded
            continue
        sent_ids.add(m["team_id"])
        webdb.config_set(key, json.dumps(sorted(sent_ids)), "system")
        out["sent"] += 1
    if out["failed"]:
        # Loud: the chain's job_runs row records the step as failed, with who was missed.
        raise RuntimeError(f"overdue_digest: {len(out['failed'])} send(s) failed: {out['failed']} (sent {out['sent']})")
    return out


if __name__ == "__main__":
    print(run(dry="--dry-run" in sys.argv))
