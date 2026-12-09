#!/usr/bin/env python3
"""Apply a reviewed sheets-to-CRM plan through the CRM's agent API, with a reversible write log.

Why it exists. In Dec 2026 the fundraising team's Google Sheet trackers were read and their open
actions turned into a plan (gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/audits/FUNDRAISING-SHEETS-AUDIT-2026-12.md is the map from sheet
to CRM home). The owner reviewed the plan as a dry run first; this script is the only thing that
writes it. It never touches SQLite: every row is one call to /api/agent/rpc, the bridge the Avanti
connector uses (agent_rpc.py), so the CRM's own validation runs (enums, team refs, links by id,
dates) and every change is stamped changelog.source='agent' ("From Claude" in the Edit log).

The bridge only answers a loopback peer, so reach it through an SSH tunnel from a laptop; no code
runs on the VM:

    ssh -i ~/.ssh/google_compute_engine -N -L 18080:127.0.0.1:8080 "$DEPLOY_USER"@"$(cat ~/.config/avanti-crm/vm_ip)" &
    export AVANTI_AGENT_TOKEN="$(gcloud secrets versions access latest \
        --secret=avanti-agent-token --project=avantifellows)"
    export AVANTI_ACTING_USER=<your CRM login email>       # who the writes are made as
    ./venv/bin/python scripts/apply_sheets_to_crm.py PLAN.csv --log LOG.jsonl              # dry run
    ./venv/bin/python scripts/apply_sheets_to_crm.py PLAN.csv --log LOG.jsonl --apply      # write

PLAN.csv columns (the reviewed dry-run file): id, batch, action, values (JSON), plus
free-text context columns that are ignored here. Actions:

    new account            saveRecord Accounts     values = account fields
    new contact            saveRecord Contacts     values = contact form fields (account by name); a
                           contact's own email or phone belongs nowhere in a plan, so leave them out
    new task               saveRecord Tasks        values = task fields (account/grant by id)
    add reporting row      addReporting + setReportingInputs
    add reporting series   addReportingSeries + setReportingInputs(series=True)
    set grant field        agentPatch Grants (preview, refuse unless the field is blank, confirm)
    change grant field     agentPatch Grants       values = {"set": {field: new}, "expect": {field: old}};
                           overwrites, but only while every field still holds its `expect` value
                           (blank when not listed), so a change made since the dry run wins
    new grant              saveRecord Grants       values = grant fields (account by name); a blank
                           grant_code is filled from suggestGrantCode, as the website's form does
                           (a create writes every field the bridge accepts, rejection_reason and
                           fy28+ money included; until Dec 2026 saveRecord silently dropped the ones
                           off the short form, and now it refuses any key it would not write)

A grant create always moves money (account / entity / currency are money fields in agent_rpc.MONEY),
so the bridge answers the first saveRecord with a 409 carrying a `money_confirmation` phrase and
writes nothing. The dry run prints the phrase this script expects for every new grant; the reviewer
confirms those exact phrases, and --apply sends the create again with the phrase only when the
server's phrase is identical to the one printed (and names no amount the plan did not carry).

The log is JSONL, one line per write, with what is needed to undo it: the new record id, or the
field's before and after. A re-run skips every plan id the log already records as done, so a
failure part-way is fixed by re-running. Reversal: the bridge has no delete, so a created task is
closed (agentPatch Tasks status=Done), a reporting row is marked done with a note, an account, a
contact or a grant is archived (setArchived), and a patched field is patched back to its logged `before`.

Plan and log name donors, so they live outside git (gitignored data/, mirrored to GCS
local-state), not in the repo.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

URL = os.environ.get("AVANTI_AGENT_URL", "http://127.0.0.1:18080") + "/api/agent/rpc"
ACTIONS = {"new account", "new contact", "new task", "add reporting row", "add reporting series", "set grant field",
           "change grant field", "new grant"}
_MONEY = {"account", "entity", "currency"}   # plus fyNN_amount / fyNN_carry: agent_rpc.MONEY["Grants"]


class RpcError(Exception):
    pass


class MoneyAsk(RpcError):
    """The bridge refused a create until its money_confirmation phrase is sent back (HTTP 409)."""
    def __init__(self, phrase: str):
        super().__init__(f"needs money confirmation: {phrase}")
        self.phrase = phrase


def rpc(method: str, args: list):
    tok = os.environ.get("AVANTI_AGENT_TOKEN")
    if not tok:
        raise SystemExit("AVANTI_AGENT_TOKEN is not set (see the module docstring)")
    actor = os.environ.get("AVANTI_ACTING_USER")
    if not actor:
        raise SystemExit("AVANTI_ACTING_USER is not set: the CRM login the writes are made as")
    req = urllib.request.Request(
        URL, data=json.dumps({"method": method, "args": args}).encode(),
        headers={"Authorization": f"Bearer {tok}", "X-Acting-User": actor,
                 "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        text = e.read().decode(errors="replace")
        if e.code == 409:
            try:
                phrase = json.loads(text).get("money_confirmation")
            except ValueError:
                phrase = None
            if phrase:
                raise MoneyAsk(phrase) from None
        raise RpcError(f"{method}: HTTP {e.code} {text[:500]}") from None
    if isinstance(body, dict) and body.get("error"):
        raise RpcError(f"{method}: {body['error']}")
    # run_rpc wraps results as {"result": ...} on some paths; accept both shapes.
    return body.get("result", body) if isinstance(body, dict) and set(body) == {"result"} else body


def _is_money(field: str) -> bool:
    return field in _MONEY or field.endswith(("_amount", "_carry"))


def money_phrase(v: dict) -> str:
    """The phrase agent_rpc._money_phrase builds for a grant create: every non-blank, non-zero money
    field in the order sent, blank -> new, amounts suffixed with the currency."""
    cur = str(v.get("currency") or "").strip()
    parts = []
    for f, x in v.items():
        x = str(x).strip()
        if not _is_money(f) or not x or x == "0":
            continue
        new = f"{x} {cur}" if cur and f.endswith(("_amount", "_carry")) else x
        parts.append(f"{f} (blank) -> {new}")
    return f"CONFIRM MONEY on grant (new) {v.get('grant_name', '')}".strip() + ": " + "; ".join(parts)


def with_code(v: dict) -> dict:
    """Fill a blank grant_code the way the website's create form does (suggestGrantCode)."""
    if str(v.get("grant_code") or "").strip():
        return v
    code = rpc("suggestGrantCode", [v["account"], v.get("grant_name", ""), v.get("entity", "")])
    return {**v, "grant_code": (code or {}).get("code", "")}


def _flags(v: dict) -> tuple[bool, bool]:
    return v.get("needs_program") == "1", v.get("needs_finance") == "1"


def plan_calls(action: str, v: dict) -> str:
    """One-line description of what --apply would send, for the dry run."""
    if action == "new account":
        return f"saveRecord Accounts {v}"
    if action == "new contact":
        return f"saveRecord Contacts {v}"
    if action == "new task":
        return f"saveRecord Tasks {v}"
    if action in ("add reporting row", "add reporting series"):
        prog, fin = _flags(v)
        head = f"{v['parentType']}:{v['parentId']} {v['reportType']!r}"
        if action.endswith("series"):
            call = f"addReportingSeries {head} {v['frequency']} from {v['start']} x{v['count']}"
        else:
            call = f"addReporting {head} due {v['deadline']}"
        return f"{call}, then setReportingInputs program={prog} finance={fin}"
    if action == "set grant field":
        return f"agentPatch Grants {v}"
    if action == "change grant field":
        return " ; ".join(f"{f}: {v['expect'].get(f, '')!r} -> {x!r}" for f, x in v["set"].items())
    if action == "new grant":
        v = with_code(v)
        shown = {k: (x if len(str(x)) < 80 else str(x)[:77] + "...") for k, x in v.items()}
        return f"saveRecord Grants {shown}\n      money confirmation: {money_phrase(v)}"
    raise ValueError(action)


def apply_row(row: dict, v: dict) -> dict:
    """Write one plan row; return the log entry (without id/ts)."""
    action = row["action"]
    if action == "new account":
        res = rpc("saveRecord", [{"table": "Accounts", "values": v}])
        return {"method": "saveRecord", "table": "Accounts", "created": res.get("id"), "values": v}
    if action == "new contact":
        res = rpc("saveRecord", [{"table": "Contacts", "values": v}])
        return {"method": "saveRecord", "table": "Contacts", "created": res.get("id"), "values": v}
    if action == "new task":
        res = rpc("saveRecord", [{"table": "Tasks", "values": v}])
        return {"method": "saveRecord", "table": "Tasks", "created": res.get("id"), "values": v}
    if action == "add reporting row":
        prog, fin = _flags(v)
        res = rpc("addReporting", [v["parentType"], v["parentId"], v["reportType"], v.get("reportFormat", ""),
                                   v["deadline"]])
        rid = res.get("id")
        rpc("setReportingInputs", [rid, prog, fin, False])
        return {"method": "addReporting", "created": rid, "values": v}
    if action == "add reporting series":
        prog, fin = _flags(v)
        res = rpc("addReportingSeries", [v["parentType"], v["parentId"], v["reportType"],
                                         v.get("reportFormat", ""), v["frequency"], v["start"],
                                         int(v["count"]), v.get("end", "")])
        sid = res.get("series_id")
        rpc("setReportingInputs", [sid, prog, fin, True])
        return {"method": "addReportingSeries", "created": sid, "ids": res.get("ids"), "values": v}
    if action == "set grant field":
        gid = row["grant_id"]
        prev = rpc("agentPatch", ["Grants", gid, v, False])
        diff = prev.get("diff") or []
        nonblank = [d for d in diff if str(d.get("old") or "").strip()]
        if nonblank:   # the plan only fills blanks; a value that appeared since the dry run wins
            raise RpcError(f"{gid}: field no longer blank, not overwriting: {nonblank}")
        if not diff:
            return {"method": "agentPatch", "grant_id": gid, "noop": True, "values": v}
        rpc("agentPatch", ["Grants", gid, v, True, prev["if_unchanged"]])
        return {"method": "agentPatch", "grant_id": gid, "before": {d["field"]: d.get("old", "") for d in diff},
                "after": {d["field"]: d.get("new", "") for d in diff}}
    if action == "change grant field":
        gid, want, expect = row["grant_id"], v["set"], v.get("expect", {})
        prev = rpc("agentPatch", ["Grants", gid, want, False])
        diff = prev.get("diff") or []
        moved = [d for d in diff if str(d.get("old") or "").strip() != str(expect.get(d["field"], "")).strip()]
        if moved:   # someone changed it since the dry run: theirs wins
            raise RpcError(f"{gid}: not the value the plan expected, not overwriting: {moved}")
        if not diff:
            return {"method": "agentPatch", "grant_id": gid, "noop": True, "values": v}
        if prev.get("money"):   # this action is for non-money fields; money goes through `new grant` review
            raise RpcError(f"{gid}: change touches money, not supported here: {prev.get('money_confirmation')}")
        rpc("agentPatch", ["Grants", gid, want, True, prev["if_unchanged"]])
        return {"method": "agentPatch", "grant_id": gid, "before": {d["field"]: d.get("old", "") for d in diff},
                "after": {d["field"]: d.get("new", "") for d in diff}}
    if action == "new grant":
        v = with_code(v)
        if not v.get("grant_code"):
            raise RpcError(f"{v.get('account')}: suggestGrantCode returned no code")
        expected = money_phrase(v)
        try:   # the bridge writes nothing on this first call: it answers 409 with the phrase
            res = rpc("saveRecord", [{"table": "Grants", "values": v}])
        except MoneyAsk as ask:
            if ask.phrase != expected:
                raise RpcError(f"server's money phrase differs from the reviewed one, not writing:\n"
                               f"  server:   {ask.phrase}\n  reviewed: {expected}") from None
            res = rpc("saveRecord", [{"table": "Grants", "values": v, "money_confirmation": ask.phrase}])
            return {"method": "saveRecord", "table": "Grants", "created": res.get("id"), "values": v,
                    "money_confirmation": ask.phrase}
        # No 409 means the bridge saw no money in it; it has already written, so log it as created.
        return {"method": "saveRecord", "table": "Grants", "created": res.get("id"), "values": v}
    raise ValueError(f"unknown action {action!r}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("plan")
    ap.add_argument("--log", required=True)
    ap.add_argument("--batches", default="", help="comma list of batch letters to include, e.g. A,B,C")
    ap.add_argument("--only", default="", help="comma list of plan ids")
    ap.add_argument("--apply", action="store_true", help="write; without it, print what would be sent")
    a = ap.parse_args()

    rows = list(csv.DictReader(open(a.plan, newline="")))
    want_b = {b.strip().upper() for b in a.batches.split(",") if b.strip()}
    want_id = {i.strip() for i in a.only.split(",") if i.strip()}
    rows = [r for r in rows if (not want_b or r["batch"][:1].upper() in want_b)
            and (not want_id or r["id"] in want_id)]
    done = set()
    if os.path.exists(a.log):
        done = {json.loads(l)["id"] for l in open(a.log) if l.strip() and json.loads(l).get("ok")}

    failed = 0
    for r in rows:
        if r["action"] not in ACTIONS:
            print(f"SKIP {r['id']}: unknown action {r['action']!r}")
            continue
        v = json.loads(r["values"])
        if r["id"] in done:
            print(f"done {r['id']} (in log)")
            continue
        if not a.apply:
            print(f"plan {r['id']}: {plan_calls(r['action'], v)}")
            continue
        entry = {"id": r["id"], "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            entry.update(apply_row(r, v), ok=True)
            print(f"ok   {r['id']}: {entry.get('created') or entry.get('grant_id')}")
        except RpcError as e:
            entry.update(ok=False, error=str(e))
            failed += 1
            print(f"FAIL {r['id']}: {e}", file=sys.stderr)
        with open(a.log, "a") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
