"""What each grant has spent and is projected to spend, from the daily Budget connector pull.

The grant page's Budget section (18 Dec 2026) shows three numbers per grant and per donor
line item, and they come from three different places:

  Budget      the grant's own budget: the CRM's fyNN_amount + carry forward for the year
              (funds available), and the donor's line budget from the Budget app.
  Actuals     what Tally has booked to the grant, up to the last closed month.
  Projection  the Budget app's forecast for the months not yet closed.

The year-end figure is actuals + projection, the Budget app's own rule. The Budget app's
board-approved budget is not used here (Akshay, 18 Dec 2026).

WHERE IT COMES FROM. Actuals are not on the budget app's token API (`projection.csv?view=actuals`
answers 400), and the Avanti Budget connector, which has them, is reachable only through Claude
with a Google sign-in. So a Claude task on the maintainer's Mac runs four read-only queries on
the connector each morning and writes their answers to one text file, which `upload.sh` copies
to file_path() on the VM. The VM's pickup cron (vm/cron/tasks/committed_pickup.sh, 03:15, 05:15,
08:15 and 12:15 UTC) loads it here, so a pull at 08:20 IST is live by 08:45 IST. Nothing on the Mac writes to the database.

The file is copied out of a tool result by a model, so every section carries the md5 the
connector computed over its own rows; a section whose rows do not hash to it is refused and the
previous snapshot is kept. The actuals cut-off is not a field anywhere: it is in the connector's
column name (`actuals_apr_oct`), which the task reads from information_schema and writes into the
file's first line, so it moves by itself when finance closes a month.

The snapshot is one JSON value in app_config (`budget_util:<fy>`), replaced whole on each load.
It names donors against amounts, so the file lives in /data/budget_exports, never in git.

THE COMMITTED MEASURE. The same load also writes each donor line's funds into
`grant_allocations` as the `Committed` measure (source='connector'), which the Giving page's
Budget mismatch / Under-allocated flags compare against CRM funds (grant_budget_flags). Until
18 Dec 2026 that measure came from a hand-exported CSV that had gone two months stale; the
connector's line funds are the same figure (the donor's per-line budget) and current. Keyed on
the grant's CRM code, since the flags compare against the CRM grant. Lines with no funds are
left out: they promise nothing. A file whose lines carry no funds at all is refused, so a bad
pull can never blank the measure.

    python budget_utilisation.py --pickup            # the cron: load the file if it changed
    python budget_utilisation.py --check <file>      # the Mac: validate before upload, no DB
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys

FY = "2026-27"                   # bump each April, with the Mac task's FILE name
FILE_NAME = f"grant_utilisation_fy{FY}.txt"
_MONTHS = ["apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec", "jan", "feb", "mar"]
SECTIONS = {   # section -> its columns, in the order the connector query emits them
    "grants": ("crm_code", "grant_code", "on_hold", "funds", "actuals", "projection"),
    "lines": ("grant_code", "line", "funds", "actuals", "projection"),
    "heads": ("grant_code", "category", "kind", "amount"),
}
_INTS = {"on_hold", "funds", "actuals", "projection", "amount"}


def file_path() -> str:
    """Beside the live database, in budget_exports/ (never in git: it names donors against amounts)."""
    import webdb
    return (os.environ.get("AVANTI_UTILISATION_FILE")
            or os.path.join(os.path.dirname(os.path.abspath(webdb.DB_PATH)), "budget_exports", FILE_NAME))


def _key(fy: str) -> str:
    return f"budget_util:{fy}"


def actuals_through(column: str, fy: str = FY) -> tuple[str, int]:
    """('2026-10', 7) from 'actuals_apr_oct' in FY 2026-27: the last closed month and how many
    months of the year it closes. ValueError when the name is not actuals_<mon>_<mon>."""
    m = re.fullmatch(r"actuals_([a-z]{3})_([a-z]{3})", (column or "").strip().lower())
    if not m or m.group(1) != "apr" or m.group(2) not in _MONTHS:
        raise ValueError(f"cannot read an actuals cut-off from column {column!r}")
    n = _MONTHS.index(m.group(2)) + 1
    start = int(fy[:4])
    year = start if n <= 9 else start + 1
    return f"{year}-{(n + 3 - 1) % 12 + 1:02d}", n


def parse(text: str) -> dict:
    """The file -> the snapshot. Raises ValueError, naming the problem, on anything off:
    a missing section, a row count or md5 that does not match, a malformed row."""
    lines = text.replace("\r\n", "\n").split("\n")
    head = lines[0].strip() if lines else ""
    meta = dict(re.findall(r"(\w+)=(\S+)", head))
    if not head.startswith("#budget-utilisation") or "actuals" not in meta:
        raise ValueError("first line must be '#budget-utilisation fy=… actuals=… projection=… pulled=…'")
    if meta.get("fy", FY) != FY:
        raise ValueError(f"file is for FY {meta.get('fy')}, the loader for {FY}")
    through, months = actuals_through(meta["actuals"])
    out = {"fy": FY, "actuals_column": meta["actuals"], "projection_column": meta.get("projection", ""),
           "actuals_through": through, "months_closed": months, "pulled_at": meta.get("pulled", "")}
    marks = [i for i, ln in enumerate(lines) if ln.startswith("@")]
    seen = set()
    for j, i in enumerate(marks):
        tag = dict(re.findall(r"(\w+)=(\S+)", lines[i]))
        name = lines[i][1:].split()[0]
        if name not in SECTIONS:
            raise ValueError(f"unknown section @{name}")
        end = marks[j + 1] if j + 1 < len(marks) else len(lines)
        body = [ln for ln in lines[i + 1:end]]
        while body and body[-1] == "":            # a trailing newline is not a row
            body.pop()
        if str(len(body)) != tag.get("n"):
            raise ValueError(f"@{name}: {len(body)} rows, the connector said {tag.get('n')}")
        digest = hashlib.md5("\n".join(body).encode("utf-8")).hexdigest()
        if digest != tag.get("md5"):
            raise ValueError(f"@{name}: rows do not match the connector's md5 (copy error?)")
        cols, rows = SECTIONS[name], []
        for ln in body:
            parts = ln.split("|")
            if len(parts) != len(cols):
                raise ValueError(f"@{name}: row has {len(parts)} fields, want {len(cols)}: {ln[:80]!r}")
            r = dict(zip(cols, parts))
            for c in _INTS & set(cols):
                r[c] = int(r[c])
            rows.append(r)
        out[name] = rows
        seen.add(name)
    missing = set(SECTIONS) - seen
    if missing:
        raise ValueError(f"missing section(s): {', '.join(sorted(missing))}")
    return out


COMMITTED = "Committed"


def committed_rows(snap: dict) -> list[dict]:
    """The donor line budgets as `grant_allocations` Committed rows (see the module docstring).
    Raises ValueError when no line carries funds: writing nothing would blank the measure."""
    crm = {g["grant_code"]: (g["crm_code"] or g["grant_code"]) for g in snap["grants"]}
    rows = [{"grant_code": crm.get(l["grant_code"]) or l["grant_code"],
             "line_item": l["line"] or "(grant level)", "measure": COMMITTED, "annual_inr": l["funds"]}
            for l in snap["lines"] if l["funds"] > 0]
    if not rows:
        raise ValueError("no donor line carries any funds; refusing to blank the Committed measure")
    return rows


def load(text: str) -> dict:
    """Validate and store: the snapshot, and the Committed measure in grant_allocations.
    Raises before writing anything if the file is bad."""
    import webdb
    snap = parse(text)
    rows = committed_rows(snap)
    snap["committed_rows"] = webdb.replace_grant_allocations(FY, rows, source="connector",
                                                             measures=[COMMITTED])
    webdb.config_set(_key(FY), json.dumps(snap, separators=(",", ":")), user="budget-utilisation")
    return snap


def pickup(path: str | None = None) -> tuple[str, str]:
    """The cron's job: load the file if it changed since the last load. Returns (status, note),
    status one of missing / unchanged / loaded / refused. A refused file keeps the previous
    snapshot and is retried on the next tick (its md5 is not recorded)."""
    import webdb
    p = path or file_path()
    try:
        raw = open(p, "rb").read()
    except FileNotFoundError:
        return "missing", f"no file at {p}"
    digest = hashlib.md5(raw).hexdigest()
    if webdb.config_get(f"budget_util_md5:{FY}") == digest:
        return "unchanged", f"{os.path.basename(p)} already loaded (md5 {digest[:8]})"
    try:
        snap = load(raw.decode("utf-8"))
    except ValueError as e:
        print(f"[budget_utilisation] ERROR: {os.path.basename(p)} REFUSED, previous snapshot kept: {e}", flush=True)
        return "refused", str(e)
    webdb.config_set(f"budget_util_md5:{FY}", digest, user="budget-utilisation")
    return "loaded", (f"{len(snap['grants'])} grants, {len(snap['lines'])} lines, {len(snap['heads'])} "
                      f"expense heads, {snap['committed_rows']} committed line budgets; "
                      f"actuals through {snap['actuals_through']}")


def snapshot(fy: str = FY) -> dict:
    import webdb
    raw = webdb.config_get(_key(fy))
    return json.loads(raw) if raw else {}


def for_grant(grant_code: str, fy: str = FY, grant_id: str = "") -> dict:
    """One grant's slice for the grant page, matched on the CRM grant code (the connector's
    crm_code). Empty `found` when the pull has nothing for it (no code, an AF USA grant, a
    grant the Budget app does not carry, or no pull yet). With `grant_id`, `check` carries the
    FR check of its Committed line budgets (check_state), or None when it has none to check."""
    snap, code = snapshot(fy), (grant_code or "").strip().upper()
    base = {"fy": fy, "found": False, "actuals_through": snap.get("actuals_through", ""),
            "months_closed": snap.get("months_closed", 0), "pulled_at": snap.get("pulled_at", "")}
    if not snap or not code:
        return base
    g = next((r for r in snap.get("grants", []) if r["crm_code"].strip().upper() == code), None)
    if not g:
        return base
    bcode = g["grant_code"]
    heads: dict[str, dict] = {}
    for r in snap.get("heads", []):
        if r["grant_code"] == bcode:
            h = heads.setdefault(r["category"] or "other", {"category": r["category"] or "other", "actual": 0, "projection": 0})
            h["actual" if r["kind"] == "actual" else "projection"] += r["amount"]
    lines = _committed_lines(snap, bcode)
    check = (check_state(lines, _checks().get(grant_id)) if grant_id and lines else None)
    return dict(base, found=True, budget_app_code=bcode, on_hold=bool(g["on_hold"]), check=check,
                funds=g["funds"], actuals=g["actuals"], projection=g["projection"],
                lines=[{k: r[k] for k in ("line", "funds", "actuals", "projection")}
                       for r in snap.get("lines", []) if r["grant_code"] == bcode],
                heads=sorted(heads.values(), key=lambda h: -(h["actual"] + h["projection"])))


# --- The FR check: Committed line budgets against the grant's own documents ----------------
#
# The Committed figures are pulled from the Budget app daily (load), but the record of what a
# donor committed to is the signed MoU or grant document. So FR checks each grant's line budgets
# against that document, once, on the grant page (Akshay, 18 Dec 2026: "FR needs to match from
# the MoU or grant document and where not available leave the current figures but FR can
# separately check"). A verdict is stored with a fingerprint of the lines it was given on; when
# the Budget app's lines change, the grant reads "changed since the check" until FR looks again.
# One row per grant (the latest verdict); the history is in the change log.

CHECK_DDL = ("CREATE TABLE IF NOT EXISTS grant_budget_checks (grant_id TEXT PRIMARY KEY, "
             "verdict TEXT, note TEXT, lines_fp TEXT, committed_total REAL, checked_by TEXT, "
             "checked_at TEXT)")
VERDICTS = {"matches": "Matches the MoU or grant document",
            "differs": "Differs from the document",
            "no_document": "No document to check against"}


def _committed_lines(snap: dict, bcode: str) -> list[tuple[str, int]]:
    """A grant's Committed lines as committed_rows() writes them: (line, funds), funds > 0, sorted."""
    return sorted((l["line"] or "(grant level)", l["funds"])
                  for l in snap.get("lines", []) if l["grant_code"] == bcode and l["funds"] > 0)


def _fp(lines) -> str:
    return hashlib.md5("\n".join(f"{a}|{b}" for a, b in lines).encode()).hexdigest()


def _checks() -> dict:
    import webdb
    with webdb._conn() as c:
        c.execute(CHECK_DDL)
        cur = c.execute("SELECT * FROM grant_budget_checks")
        cols = [d[0] for d in cur.description]
        return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def check_state(lines, row) -> dict:
    """state: unchecked | matches | differs | no_document | changed (the lines moved since the
    verdict). `total` is today's Committed total; `checked_total` the one FR saw."""
    total = sum(f for _, f in lines)
    if not row or not row.get("verdict"):
        return {"state": "unchecked", "total": total}
    return {"state": "changed" if row.get("lines_fp") != _fp(lines) else row["verdict"],
            "verdict": row["verdict"], "label": VERDICTS.get(row["verdict"], row["verdict"]),
            "note": row.get("note") or "", "by": row.get("checked_by") or "",
            "at": row.get("checked_at") or "", "total": total,
            "checked_total": row.get("committed_total") or 0}


def check_context(fy: str = FY) -> dict:
    """Built ONCE per list request (compliance.health_context): every grant's Committed lines by
    CRM code, and every stored verdict."""
    snap, by_code = snapshot(fy), {}
    for g in snap.get("grants", []):
        lines = _committed_lines(snap, g["grant_code"])
        if lines:
            by_code[(g["crm_code"] or g["grant_code"]).strip().upper()] = lines
    return {"lines": by_code, "checks": _checks() if by_code else {}}


def check_for(g: dict, ctx: dict) -> dict | None:
    """One grant's check_state from a check_context(), or None when the pull has no Committed
    lines for it (nothing to check)."""
    lines = (ctx or {}).get("lines", {}).get((g.get("grant_code") or "").strip().upper())
    return check_state(lines, ctx["checks"].get(g.get("grant_id") or "")) if lines else None


# --- Utilised, for list views (Giving) ----------------------------------------------------
#
# Giving's per-grant Utilised figure (19 Dec 2026) is the grant page's: actuals from the pull
# against the grant's funds available for the pull's year, and the hand-entered
# utilised_amount / utilised_as_of (grant_mou_utilised.view) only for a grant the pull does not
# carry, on exactly for_grant()'s `found` rule. Until then Giving read the hand-entered field for
# every grant, so the two pages could show different spend for the same grant.

def fy_year(fy: str = FY) -> int:
    """'2026-27' -> 27: the fyNN column the pull's year is (AF India's fiscal year)."""
    return int(fy[-2:])


def pull_year(entity, fy: str = FY) -> dict:
    """{label, matches}: the year the pull's figures are for, and whether that is the year the
    grant page shows a budget for (giving_export.year_of). The pull is always one April-March
    year, bumped by hand (FY above), so from 1 April until that bump an AF India grant's FY28
    budget sits beside FY27 actuals; an AF USA budget is a calendar year and never matches.
    The page then names the pull's year and shows no percentages."""
    import giving_export as ge
    nn = fy_year(fy)
    return {"label": ge.year_label("AF India", nn),
            "matches": ge.year_bounds(entity, ge.year_of(entity)) == ge.year_bounds("AF India", nn)}


def utilised_context(fy: str = FY) -> dict:
    """Built ONCE per list request (server.getPipeline): every pulled grant by CRM code, the
    pull's year and its actuals cut-off. Empty `by_code` before the first pull."""
    snap = snapshot(fy)
    by_code = {(g.get("crm_code") or "").strip().upper(): g
               for g in snap.get("grants", []) if (g.get("crm_code") or "").strip()}
    return {"by_code": by_code, "year": fy_year(fy), "through": snap.get("actuals_through", "")}


def _pct(part, whole):
    """The grant page's rounding (grant_budget.js _gbPct: Math.round, halves up), so Giving and
    the grant page never differ by one on a half. '' when there is nothing to divide by."""
    return int(math.floor(100 * part / whole + 0.5)) if whole and whole > 0 else ""


def utilised(g: dict, funds_available, ctx: dict) -> dict:
    """One grant's Utilised for a Giving row, from a utilised_context():

      utilised_source   budget_app | hand | '' (no figure)
      utilised_spent    the amount spent: the pull's actuals, else the hand-entered amount
      utilised_through  the pull's last closed month ('2026-10'), else the hand as-of date
      utilised_year / utilised_base / utilised_pct   the year it is measured against, that
                        year's funds available (server._funds_available) and the percentage

    Blank strings where there is no figure, as grant_mou_utilised.view."""
    import grant_mou_utilised as gmu
    code = (g.get("grant_code") or "").strip().upper()
    row = (ctx or {}).get("by_code", {}).get(code) if code else None
    if row is None:   # not in the pull: the hand-entered figure, as the grant page's !found branch
        out = gmu.view(g, funds_available)
        hand = out["utilised_year"] != ""
        try:
            spent = float(str(g.get("utilised_amount") or "").strip()) if hand else ""
        except ValueError:
            spent, hand = "", False
        out.update(utilised_source="hand" if hand else "", utilised_spent=spent,
                   utilised_through=str(g.get("utilised_as_of") or "").strip() if hand else "")
        return out
    year = ctx["year"]
    base = funds_available(g, year)
    return {"utilised_source": "budget_app", "utilised_spent": row["actuals"],
            "utilised_through": ctx.get("through", ""), "utilised_year": year,
            "utilised_base": base, "utilised_pct": _pct(row["actuals"], base)}


# --- RPCs (registered in server.RPC; getGrantBudget is a read, in server._READ_OK) ---------

def getGrantBudget(user, grant_id):
    """The grant page's Budget section: this grant's actuals, projection, line items and
    expense heads from the daily pull. The budget and carry forward are the grant's own
    fields, which the page already has."""
    import webdb
    g = webdb.one("grants", "grant_id", grant_id) or {}
    return for_grant(g.get("grant_code", ""), grant_id=grant_id)


def setGrantBudgetCheck(user, grant_id, verdict, note=""):
    """Record FR's check of a grant's Committed line budgets against its MoU or grant document.
    verdict: matches / differs (say what, in `note`) / no_document; '' clears it. Returns the
    grant's refreshed Budget section payload."""
    import webdb
    verdict, note = (verdict or "").strip(), (note or "").strip()
    if verdict and verdict not in VERDICTS:
        raise ValueError(f"invalid verdict {verdict!r} (allowed: {', '.join(VERDICTS)})")
    if verdict == "differs" and not note:
        raise ValueError("say what differs from the document")
    g = webdb.one("grants", "grant_id", grant_id)
    if not g:
        raise ValueError(f"no grant {grant_id!r}")
    snap, code = snapshot(), (g.get("grant_code") or "").strip().upper()
    bg = next((r for r in snap.get("grants", []) if r["crm_code"].strip().upper() == code), None) if code else None
    lines = _committed_lines(snap, bg["grant_code"]) if bg else []
    if not lines:
        raise ValueError("the Budget app pull has no line budgets for this grant, so there is nothing to check")
    with webdb._conn() as c:
        c.execute(CHECK_DDL)
        if not verdict:
            c.execute("DELETE FROM grant_budget_checks WHERE grant_id=?", (grant_id,))
        else:
            c.execute("INSERT INTO grant_budget_checks(grant_id, verdict, note, lines_fp, committed_total, "
                      "checked_by, checked_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(grant_id) DO UPDATE SET "
                      "verdict=excluded.verdict, note=excluded.note, lines_fp=excluded.lines_fp, "
                      "committed_total=excluded.committed_total, checked_by=excluded.checked_by, "
                      "checked_at=excluded.checked_at",
                      (grant_id, verdict, note, _fp(lines), sum(f for _, f in lines), user, webdb.now_iso()))
    webdb.log("grants", grant_id, "budget-check",
              (VERDICTS[verdict] + (f": {note}" if note else "")) if verdict else "check cleared", user)
    return for_grant(g.get("grant_code", ""), grant_id=grant_id)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--check"] and len(argv) == 2:
        try:
            snap = parse(open(argv[1], encoding="utf-8").read())
            committed = committed_rows(snap)
        except ValueError as e:
            print(f"REFUSED: {e}", file=sys.stderr)
            return 1
        print(f"ok: {len(snap['grants'])} grants, {len(snap['lines'])} lines, {len(snap['heads'])} heads, "
              f"{len(committed)} committed line budgets; actuals through {snap['actuals_through']}")
        return 0
    if argv == ["--pickup"]:
        status, note = pickup()
        print(f"[budget_utilisation] {status}: {note}", flush=True)
        return 1 if status == "refused" else 0
    print(__doc__.split("\n\n")[-1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
