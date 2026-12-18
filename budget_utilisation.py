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

    python budget_utilisation.py --pickup            # the cron: load the file if it changed
    python budget_utilisation.py --check <file>      # the Mac: validate before upload, no DB
"""
from __future__ import annotations

import hashlib
import json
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
    """Beside the live database, like the Committed export (budget_api.ALLOC_CSV_PATH)."""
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


def load(text: str) -> dict:
    """Validate and store. Raises before writing anything if the file is bad."""
    import webdb
    snap = parse(text)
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
                      f"expense heads; actuals through {snap['actuals_through']}")


def snapshot(fy: str = FY) -> dict:
    import webdb
    raw = webdb.config_get(_key(fy))
    return json.loads(raw) if raw else {}


def for_grant(grant_code: str, fy: str = FY) -> dict:
    """One grant's slice for the grant page, matched on the CRM grant code (the connector's
    crm_code). Empty `found` when the pull has nothing for it (no code, an AF USA grant, a
    grant the Budget app does not carry, or no pull yet)."""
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
    return dict(base, found=True, budget_app_code=bcode, on_hold=bool(g["on_hold"]),
                funds=g["funds"], actuals=g["actuals"], projection=g["projection"],
                lines=[{k: r[k] for k in ("line", "funds", "actuals", "projection")}
                       for r in snap.get("lines", []) if r["grant_code"] == bcode],
                heads=sorted(heads.values(), key=lambda h: -(h["actual"] + h["projection"])))


# --- RPC (registered in server.RPC; a read, in server._READ_OK) --------------------------

def getGrantBudget(user, grant_id):
    """The grant page's Budget section: this grant's actuals, projection, line items and
    expense heads from the daily pull. The budget and carry forward are the grant's own
    fields, which the page already has."""
    import webdb
    g = webdb.one("grants", "grant_id", grant_id) or {}
    return for_grant(g.get("grant_code", ""))


def main(argv: list[str]) -> int:
    if argv[:1] == ["--check"] and len(argv) == 2:
        try:
            snap = parse(open(argv[1], encoding="utf-8").read())
        except ValueError as e:
            print(f"REFUSED: {e}", file=sys.stderr)
            return 1
        print(f"ok: {len(snap['grants'])} grants, {len(snap['lines'])} lines, {len(snap['heads'])} heads; "
              f"actuals through {snap['actuals_through']}")
        return 0
    if argv == ["--pickup"]:
        status, note = pickup()
        print(f"[budget_utilisation] {status}: {note}", flush=True)
        return 1 if status == "refused" else 0
    print(__doc__.split("\n\n")[-1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
