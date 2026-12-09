"""Which `values` keys saveRecord writes — and a loud refusal for any it would not.

saveRecord builds the row from SCHEMA[table]["fields"], the website's create/edit form. That
form is short on purpose (Grants carry only fy26/fy27 money; term dates, period and later years
are edited inline on the grant page), and saveRecord used to keep exactly those names and drop
everything else without a word. The connector's create whitelist (agent_rpc.FIELDS) is wider,
so on 9 Dec 2026 a grant created from Claude with fy28_amount, start_date, end_date and period
came back {"ok": true} with all four blank — it counted ₹0 until someone patched it.

The rule now:
  - a CREATE also writes the fields a person may set inline on that record's page right after
    creating it (server._INLINE_EDIT[kind]), plus the few plain-text fields listed in _ALSO —
    each enum-checked the same way setInlineField checks it;
  - any other key, and any extra key on an EDIT (which is full-record over the form's fields),
    is refused with a UserError that names it. Nothing is silently dropped.
"""
from __future__ import annotations

from apierrors import UserError

# SCHEMA table -> the server._INLINE_EDIT kind whose fields a create may also set.
_KIND = {"Grants": "grant", "Accounts": "account", "Contacts": "contact", "Events": "event",
         "CommsEngagements": "commseng"}
# Person-written text columns that are not inline cells but which the connector may set
# (agent_rpc.FIELDS) — a create must keep them too.
_ALSO = {"Accounts": {"next_steps"}, "Contacts": {"next_steps"}}
# Machine-set columns an inline whitelist exposes for correction, never set on a create.
_NEVER = {"champion_override", "comm_status"}


def create_extras(table: str) -> set:
    """Columns beyond the form a create on `table` writes."""
    import server
    kind = _KIND.get(table)
    inline = set(server._INLINE_EDIT[kind][2]) if kind else set()
    return (inline | _ALSO.get(table, set())) - _NEVER


def collect(table: str, vals: dict, editing: bool) -> dict:
    """{column: value} saveRecord writes: every form field (blank when not sent) plus, on a
    create, the allowed extras that were sent. Raises UserError naming any key it would drop."""
    import server
    sch = server.SCHEMA[table]
    auto = {f["name"] for f in sch["fields"] if f.get("auto")}
    fields = {f["name"]: vals.get(f["name"], "") for f in sch["fields"] if not f.get("auto")}
    extra = [k for k in vals if k not in fields and not (k in auto and not str(vals[k] or "").strip())]
    if not extra:
        return fields
    ok = set() if editing else create_extras(table)
    drop = sorted(k for k in extra if k not in ok)
    if drop:
        how = ("an edit through saveRecord writes only the form's fields — change these with "
               "setInlineField (or agentPatch from Claude)") if editing else \
              f"beyond its form, a {table[:-1].lower()} create can also set: {', '.join(sorted(ok - set(fields))) or 'nothing'}"
        raise UserError(f"saveRecord would not save {', '.join(drop)} on {table} — nothing was written; {how}")
    tbl = server._TBL[table]
    bad = []
    for k in extra:
        en = server._inline_enum_key(tbl, k)
        v = vals[k]
        if en and v and v not in server._allowed_values(en):
            bad.append(f"{k}={v!r} (allowed: {', '.join(server._allowed_values(en))})")
    if bad:
        raise UserError("invalid value(s): " + "; ".join(bad))
    fields.update({k: vals[k] for k in extra})
    return fields
