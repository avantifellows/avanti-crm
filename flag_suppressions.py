"""Switching a grant flag off: "Don't flag", "Not needed", and admin defaults by kind of grant.

WHY. Every box on the redesigned grant page checks itself and turns red when a flag fires
(docs/PLAN-grant-page-redesign.md). Some flags are wrong for a given grant: an AF USA transfer
has no MoU because it is signed in the US, a donor asks for no reports. Before this module the
only way to quiet one was a bare "1" in a column (`grants.no_renewal`) or a dismissal with no
note, so nobody could see why a flag was off or who turned it off. Decided 19 Dec 2026
(docs/FLAGS.md, "Two rules for every flag"): every switch-off carries a note, and the note
stays visible with who set it and when.

THE TABLES (all TEXT, created on first write; reads never create them).

    flag_suppressions  one row per Don't flag / Not needed on ONE grant, or (grant_id blank)
                       on one whole account: the AI concern's "Not a concern" (cleanup PR, Dec
                       2026, concern_tasks.dismissConcern):
                       suppression_id, grant_id, account_id, flag_code, item (the document,
                       field or row it covers; blank = the whole flag), kind ("dont_flag" |
                       "not_needed"), note (required), until (optional YYYY-MM-DD; past it the
                       switch-off no longer applies), set_by, set_at, and lifted_by, lifted_at,
                       lift_note.
    flag_defaults      one row per admin default by kind of grant:
                       default_id, entity (grants.entity, blank = any), donor_type
                       (grants.grant_type, blank = any), flag_code, item, kind, note,
                       set_by, set_at, lifted_by, lifted_at, lift_note.

A row is never deleted. Lifting a switch-off fills the lifted_* fields, so the history of who
switched what off, and why, stays. Saving a second switch-off for the same grant, flag and item
lifts the first (lift note "Replaced") and adds the new one, so editing a note keeps the old one.

THE RPCS. Each refuses with apierrors.UserError (HTTP 400, its message shown) when the note is
blank, checks permission like the other grant writes (editor; admin for defaults, 403 when
refused), and writes the change log.

    dontFlag(grant_id, code, item, note)         kind dont_flag
    setNotNeeded(grant_id, code, item, note)     kind not_needed
    liftSuppression(id, note)                    an FS- id (editor) or an FD- id (admin)
    setFlagDefault(kind, code, note)             admin. `kind` names the kind of grant:
                                                 "AF USA", "AF India|CSR" or "|Foundation"
                                                 (entity, then donor type, either may be blank)

HOW IT REACHES EVERY PAGE. `snapshot()` reads both tables once (served from webdb's whole-table
cache, which follows SQLite's own change counter, so a write from any process shows at once).
compliance.health_context() and grant_budget_flags.flags() put it in the flag context as
`suppress`, and flag_engine.run() hands every grant's results to `apply()`. A switched-off
result stays in the list, carrying `switched_off`, and flag_engine.fired_only(), counts() and
the two adapters skip it. So Agreements, Giving, the account page and the connector all drop it
together, and the health rating and the Issues counts move as one (FLAGS.md, problem 7).

With no rows in either table `snapshot()` is empty and nothing is touched: the engine's output
is byte-for-byte what it was (tests/test_flag_engine_parity.py).

PRECEDENCE. A switch-off on the grant beats a default for its kind. A grant cannot yet ask to be
flagged in spite of a default (FLAGS.md: "One grant can override a default"): that comes with
the page that would offer it.
"""
from __future__ import annotations

import datetime as _dt

import webdb
from apierrors import Forbidden, UserError

DONT_FLAG, NOT_NEEDED = "dont_flag", "not_needed"
KINDS = (DONT_FLAG, NOT_NEEDED)
NOTE_MAX = 2000

S_COLS = ("suppression_id", "grant_id", "account_id", "flag_code", "item", "kind", "note", "until",
          "set_by", "set_at", "lifted_by", "lifted_at", "lift_note")
D_COLS = ("default_id", "entity", "donor_type", "flag_code", "item", "kind", "note",
          "set_by", "set_at", "lifted_by", "lifted_at", "lift_note")
_TABLES = {"flag_suppressions": ("suppression_id", S_COLS), "flag_defaults": ("default_id", D_COLS)}
_INDEXES = ("CREATE INDEX IF NOT EXISTS ix_flag_supp_grant ON flag_suppressions(grant_id)",)


# --- storage --------------------------------------------------------------------------------

def ensure_tables() -> None:
    """Create both tables, and add any column a later version introduces. Upgrade-only and
    idempotent: it never drops or rewrites anything, so it is safe to run on every write."""
    with webdb._conn() as c:
        for table, (pk, cols) in _TABLES.items():
            body = ", ".join(f"{col} TEXT PRIMARY KEY" if col == pk else f"{col} TEXT" for col in cols)
            c.execute(f"CREATE TABLE IF NOT EXISTS {table} ({body})")
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for col in cols:
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
        for ix in _INDEXES:
            c.execute(ix)


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _today() -> str:
    return _dt.date.today().isoformat()


def _live(r: dict, today: str) -> bool:
    """Not lifted, and not past its `until`."""
    if _s(r.get("lifted_at")):
        return False
    until = _s(r.get("until"))[:10]
    return not until or until >= today


# --- reading: the snapshot the flag context carries -----------------------------------------

_SNAP: dict = {}   # db stamp -> snapshot, so Giving's per-row adapter calls index the rows once


def snapshot(today: str | None = None) -> dict:
    """The switch-offs in force, read once per request:
        {"by_grant": {grant_id: [row]}, "defaults": [row], "today": date}
    or {} when there are none, so a context that carries it costs nothing and changes nothing.
    Reads go through webdb.rows (cached against SQLite's change counter); a database without the
    tables yet reads as empty."""
    today = today or _today()
    stamp = webdb._db_stamp()
    key = (stamp, today)
    if stamp is not None and key in _SNAP:
        return _SNAP[key]
    by_grant: dict[str, list] = {}
    for r in webdb.rows("flag_suppressions"):
        if _live(r, today):
            by_grant.setdefault(_s(r.get("grant_id")), []).append(r)
    defaults = [r for r in webdb.rows("flag_defaults") if _live(r, today)]
    snap = {"by_grant": by_grant, "defaults": defaults, "today": today} if (by_grant or defaults) else {}
    if stamp is not None:
        _SNAP.clear()            # one entry: the newest stamp is the only one worth keeping
        _SNAP[key] = snap
    return snap


def _covers(row: dict, res: dict) -> bool:
    # A document's Not needed is stored once, as DOC-NEEDED, and covers today's DOC-MOU /
    # DOC-BUDGET too (flag_decisions.ALIASES), so it holds whichever document rule is live.
    import flag_decisions
    return flag_decisions.covers(_s(row.get("flag_code")), _s(row.get("item")),
                                 _s(res.get("code")), _s(res.get("item")))


def kind_label(entity: str, donor_type: str) -> str:
    """'AF USA', 'AF India · CSR', 'CSR': how a default's kind of grant reads on the page."""
    return " · ".join(x for x in (_s(entity), _s(donor_type)) if x)


def _default_fits(d: dict, g: dict) -> bool:
    ent, dt = _s(d.get("entity")), _s(d.get("donor_type"))
    return ((not ent or ent == _s(g.get("entity")))
            and (not dt or dt.lower() == _s(g.get("grant_type")).lower()))


def _off(row: dict, source: str) -> dict:
    """What the page reads off a switched-off result."""
    out = {"source": source, "kind": _s(row.get("kind")) or NOT_NEEDED, "note": _s(row.get("note")),
           "by": _s(row.get("set_by")), "at": _s(row.get("set_at")), "item": _s(row.get("item"))}
    if source == "grant":
        out.update(id=_s(row.get("suppression_id")), until=_s(row.get("until")))
    else:
        out.update(id=_s(row.get("default_id")),
                   default_for=kind_label(row.get("entity"), row.get("donor_type")))
    return out


def apply(results: list[dict], grant: dict, snap: dict | None) -> list[dict]:
    """Mark each result a switch-off covers with `switched_off` (see _off). The result stays in
    the list; flag_engine.fired_only / counts and the adapters skip it. A switch-off on the grant
    wins over a default for its kind. With an empty snapshot the list is returned untouched."""
    if not snap or not results:
        return results
    own = snap["by_grant"].get(_s(grant.get("grant_id")), [])
    defaults = [d for d in snap["defaults"] if _default_fits(d, grant)]
    if not own and not defaults:
        return results
    for res in results:
        hit = next((r for r in own if _covers(r, res)), None)
        if hit:
            res["switched_off"] = _off(hit, "grant")
            continue
        d = next((d for d in defaults if _covers(d, res)), None)
        if d:
            res["switched_off"] = _off(d, "default")
    return results


def covering(snap: dict | None, grant: dict, code: str, item: str) -> dict | None:
    """The switch-off (as _off) that covers one item of a flag on this grant, or None: the grant's
    own row first, then a default for its kind. For a rule that names several items in one result
    (FIELDS-STAGE lists its blank fields) and must leave out the ones marked Not needed, and for
    the Documents box, which shows each document's Not needed whether or not its rule runs."""
    if not snap:
        return None
    import flag_decisions
    probe = {"code": code, "item": item}
    one = lambda r: flag_decisions.per_item(_s(r.get("flag_code")), _s(r.get("item")))  # noqa: E731
    own = snap["by_grant"].get(_s(grant.get("grant_id")), [])
    hit = next((r for r in own if one(r) and _covers(r, probe)), None)
    if hit:
        return _off(hit, "grant")
    d = next((d for d in snap["defaults"] if one(d) and _default_fits(d, grant)
              and _covers(d, probe)), None)
    return _off(d, "default") if d else None


def history(grant_id: str) -> list[dict]:
    """Every switch-off ever set on a grant, lifted ones included, newest first."""
    return sorted(webdb.rows("flag_suppressions", "grant_id=?", (_s(grant_id),)),
                  key=lambda r: _s(r.get("set_at")), reverse=True)


def defaults(include_lifted: bool = False) -> list[dict]:
    """The admin defaults by kind of grant (live only unless asked)."""
    today = _today()
    return [r for r in webdb.rows("flag_defaults") if include_lifted or _live(r, today)]


# --- writing ----------------------------------------------------------------------------------

def _note(note, what: str = "switching a flag off") -> str:
    n = _s(note)
    if not n:
        raise UserError(f"A note is required when {what}: say why, so the next person can see it.")
    if len(n) > NOTE_MAX:
        raise UserError(f"Keep the note under {NOTE_MAX} characters.")
    return n


def _editor(user) -> None:
    import server  # late: server imports this module
    if not server._is_editor(user):
        raise Forbidden("Only an editor can switch a grant's flags off or back on.")


def _admin(user) -> None:
    import server
    if not server._is_admin(user):
        raise Forbidden("Only an admin can set or lift a default for a kind of grant.")


def _rule(code):
    """The registered, switchable rule for a code, or a refusal."""
    import flag_engine
    code = _s(code).upper()
    try:
        r = flag_engine.rule(code)
    except KeyError:
        raise UserError(f"There is no flag {code or '(blank)'}.") from None
    if not r.suppressible:
        raise UserError(f"{code} can't be switched off here: fix what it points at instead.")
    return r


def _grant(grant_id) -> dict:
    g = webdb.one("grants", "grant_id", _s(grant_id))
    if not g or _s(g.get("archived")):
        raise UserError(f"Grant {_s(grant_id) or '(blank)'} not found.")
    return g


def _account_id(g: dict) -> str:
    a = webdb.one("accounts", "account_name", _s(g.get("account")))
    return _s((a or {}).get("account_id"))


def _until(v) -> str:
    u = _s(v)[:10]
    if not u:
        return ""
    try:
        _dt.date.fromisoformat(u)
    except ValueError:
        raise UserError("`until` must be a date, YYYY-MM-DD.") from None
    return u


def _lift(c, table: str, pk: str, row_id: str, user: str, note: str, ts: str) -> None:
    c.execute(f"UPDATE {table} SET lifted_by=?, lifted_at=?, lift_note=? WHERE {pk}=?",
              (user, ts, note, row_id))


def _log(table, row_id, action, user, row: dict, fields) -> None:
    webdb.log_change(table, row_id, action, user,
                     [{"field": f, "old": "", "new": _s(row.get(f))} for f in fields if _s(row.get(f))])


def _switch_off(user, grant_id, code, item, note, kind, until="") -> dict:
    _editor(user)
    note = _note(note)
    r = _rule(code)
    g = _grant(grant_id)
    return _write(user, g["grant_id"], _account_id(g), r.code, _s(item), note, kind, _until(until))


def account_switch_off(user, account_id, code, note, until="", what="switching a flag off") -> dict:
    """A switch-off on a whole account (grant_id blank, item = the account id): the AI concern's
    "Not a concern". Editor, note required, the same row and history as a grant's."""
    _editor(user)
    note = _note(note, what)
    r = _rule(code)
    aid = _s(account_id)
    if not aid or not webdb.one("accounts", "account_id", aid):
        raise UserError(f"Account {aid or '(blank)'} not found.")
    return _write(user, "", aid, r.code, aid, note, DONT_FLAG, _until(until))


def account_rows(account_id: str, live_only: bool = True) -> list[dict]:
    """The whole-account switch-offs on one account, newest first."""
    today = _today()
    rows = [r for r in webdb.rows("flag_suppressions", "account_id=?", (_s(account_id),))
            if not _s(r.get("grant_id")) and (not live_only or _live(r, today))]
    return sorted(rows, key=lambda r: _s(r.get("set_at")), reverse=True)


def _write(user, grant_id, account_id, code, item, note, kind, until) -> dict:
    ensure_tables()
    ts = webdb.now_iso()
    row = {"suppression_id": webdb.new_id("FS"), "grant_id": grant_id, "account_id": account_id,
           "flag_code": code, "item": item, "kind": kind, "note": note, "until": until,
           "set_by": user, "set_at": ts, "lifted_by": "", "lifted_at": "", "lift_note": ""}
    replaced = [x for x in webdb.rows("flag_suppressions", "grant_id=? AND flag_code=? AND item=? "
                                      "AND IFNULL(lifted_at,'')=''", (grant_id, code, item))]
    with webdb._conn() as c:
        for old in replaced:
            _lift(c, "flag_suppressions", "suppression_id", old["suppression_id"], user, "Replaced", ts)
        cols = ",".join(S_COLS)
        c.execute(f"INSERT INTO flag_suppressions ({cols}) VALUES ({','.join('?' * len(S_COLS))})",
                  [row[k] for k in S_COLS])
    for old in replaced:
        webdb.log_change("flag_suppressions", old["suppression_id"], "lift", user,
                         [{"field": "lift_note", "old": "", "new": "Replaced"}])
    _log("flag_suppressions", row["suppression_id"], "create", user, row,
         ("grant_id", "account_id", "flag_code", "item", "kind", "note", "until"))
    return {"ok": True, "suppression": row, "replaced": [o["suppression_id"] for o in replaced]}


def dontFlag(user, grant_id, code, item="", note="", until=""):
    """Switch one flag off on one grant ("Don't flag"), with the reason. `item` narrows it to one
    document, field or row (the result's `item`); blank covers the whole flag."""
    return _switch_off(user, grant_id, code, item, note, DONT_FLAG, until)


def setNotNeeded(user, grant_id, code, item="", note="", until=""):
    """Mark what a flag asks for as not needed on this grant (a document, a field, a renewal),
    with the reason."""
    return _switch_off(user, grant_id, code, item, note, NOT_NEEDED, until)


def liftSuppression(user, id, note=""):  # noqa: A002 — the RPC's argument name
    """Turn a switch-off back on. The row stays, with who lifted it, when and why."""
    sid = _s(id)
    table = "flag_defaults" if sid.startswith("FD-") else "flag_suppressions"
    pk = _TABLES[table][0]
    (_admin if table == "flag_defaults" else _editor)(user)
    note = _note(note, "turning a flag back on")
    row = webdb.one(table, pk, sid)
    if not row:
        raise UserError(f"No switch-off {sid or '(blank)'}.")
    if _s(row.get("lifted_at")):
        raise UserError(f"{sid} was already turned back on by {row.get('lifted_by')} on "
                        f"{_s(row.get('lifted_at'))[:10]}.")
    ts = webdb.now_iso()
    with webdb._conn() as c:
        _lift(c, table, pk, sid, user, note, ts)
    webdb.log_change(table, sid, "lift", user, [{"field": "lift_note", "old": "", "new": note}])
    if table == "flag_suppressions" and not _s(row.get("grant_id")) and _s(row.get("flag_code")) == "CONCERN":
        import summaries          # "Not a concern" undone: the AI concern shows again everywhere
        summaries.set_concern_dismissal(user, _s(row.get("account_id")))
    return {"ok": True, "id": sid, "lifted_by": user, "lifted_at": ts, "lift_note": note}


def _parse_kind(kind) -> tuple[str, str]:
    """'AF USA' / 'AF India|CSR' / '|Foundation' -> (entity, donor_type), checked against the
    form's own lists (server.ENUMS)."""
    import server
    if isinstance(kind, dict):
        ent, dt = _s(kind.get("entity")), _s(kind.get("donor_type"))
    else:
        ent, _, dt = _s(kind).partition("|")
        ent, dt = ent.strip(), dt.strip()
    if not ent and not dt:
        raise UserError("Name the kind of grant: an entity (AF India, AF USA), a donor type, or both, "
                        "as 'AF USA' or 'AF India|CSR'.")
    ents, types = server.ENUMS["entity"], server.ENUMS["grant_type"]
    if ent and ent not in ents:
        raise UserError(f"Unknown entity {ent!r}: one of {', '.join(ents)}.")
    if dt:
        hit = next((t for t in types if t.lower() == dt.lower()), None)
        if not hit:
            raise UserError(f"Unknown donor type {dt!r}: one of {', '.join(types)}.")
        dt = hit
    return ent, dt


def setFlagDefault(user, kind, code, note="", item="", as_kind=NOT_NEEDED):
    """Admin: switch a flag off for every grant of a kind, e.g. kind "AF USA", code DOC-MOU,
    note "Signed in the US; the MoU lives with AF USA". Reads on the page as
    "Not needed (default for AF USA): ‹note›". Replaces a live default for the same kind, flag
    and item (the old row is lifted, not deleted)."""
    _admin(user)
    note = _note(note, "setting a default")
    if as_kind not in KINDS:
        raise UserError(f"as_kind must be one of {', '.join(KINDS)}.")
    r = _rule(code)
    ent, dt = _parse_kind(kind)
    item = _s(item)
    ensure_tables()
    ts = webdb.now_iso()
    row = {"default_id": webdb.new_id("FD"), "entity": ent, "donor_type": dt, "flag_code": r.code,
           "item": item, "kind": as_kind, "note": note, "set_by": user, "set_at": ts,
           "lifted_by": "", "lifted_at": "", "lift_note": ""}
    replaced = webdb.rows("flag_defaults", "entity=? AND donor_type=? AND flag_code=? AND item=? "
                          "AND IFNULL(lifted_at,'')=''", (ent, dt, r.code, item))
    with webdb._conn() as c:
        for old in replaced:
            _lift(c, "flag_defaults", "default_id", old["default_id"], user, "Replaced", ts)
        cols = ",".join(D_COLS)
        c.execute(f"INSERT INTO flag_defaults ({cols}) VALUES ({','.join('?' * len(D_COLS))})",
                  [row[k] for k in D_COLS])
    for old in replaced:
        webdb.log_change("flag_defaults", old["default_id"], "lift", user,
                         [{"field": "lift_note", "old": "", "new": "Replaced"}])
    _log("flag_defaults", row["default_id"], "create", user, row,
         ("entity", "donor_type", "flag_code", "item", "kind", "note"))
    return {"ok": True, "default": row, "kind_label": kind_label(ent, dt),
            "replaced": [o["default_id"] for o in replaced]}
