"""Contact segments — every live contact in exactly one of six audience buckets (Dec 2026).

WHY. The newsletter goes to Mailchimp audiences split the same six ways, and the split used to
be rebuilt by hand in a sheet each time. The Contacts list now shows the same split as a
column and a filter, computed here at read time, so the CRM, the sheet build and the
Mailchimp tags agree. ONE rule, in `segment_for`; nothing is stored.

THE SIX (first match wins):

  1. Existing India Donors / 2. Existing US Donors
     The contact gave: a donations row that counts as giving (account_gifts.counts — it
     applies NON_DONATION_TAGS and leaves pending money out) on one of their accounts (the
     names in `contacts.account`, their `account_people` tags, a giving vehicle they are
     behind) or with their own contact_id. The entity is that of their MOST RECENT gift;
     every entity they gave to is returned too. Platform accounts (GiveIndia, Give Freely…),
     AF USA itself and the anonymous pools are not anyone's giving, so they are left out of
     the account test. Also a donor: on the `Donors India` / `Donors USA` list, and
     `Donors Europe` / `Donors Global` count as India unless the contact's side is AF USA.
  5. Collaborators
     `contacts.collaborator = "1"` or on the `Collaborators` list.
  3. Existing India Prospects / 4. Existing US Prospects
     On a `Prospects India` / `Prospects USA` list (`Prospects Europe` / `Global` → India
     unless the contact's side is AF USA), or one of their accounts is in the funnel —
     Committed, Pipeline or Cultivation by server._account_stage — without having given.
  6. Untagged — everyone else.

Avanti's own people and shared mailboxes are not an audience: an avantifellows.org address,
a team-table address or a role mailbox (email_common.non_person_email) gets "Staff/Group".

Lists are read live from `contact_lists` on every call (tombstones, source='removed', are
not membership), so a Mailchimp tag pushed into the CRM moves a contact at once.
"""
from __future__ import annotations

import account_gifts
import email_common
import giving_vehicle

INDIA, USA = "AF India", "AF USA"
DONOR = {INDIA: "Existing India Donors", USA: "Existing US Donors"}
PROSPECT = {INDIA: "Existing India Prospects", USA: "Existing US Prospects"}
COLLABORATORS, UNTAGGED, STAFF = "Collaborators", "Untagged", "Staff/Group"
SEGMENTS = (DONOR[INDIA], DONOR[USA], PROSPECT[INDIA], PROSPECT[USA], COLLABORATORS, UNTAGGED)

# Derived account stages (server._account_stage) that make a non-giver a prospect.
FUNNEL_STAGES = frozenset({"Committed", "Pipeline", "Cultivation"})
STAFF_DOMAINS = ("avantifellows.org",)
COLLAB_LIST = "Collaborators"
_REGION_LISTS = {  # list name → entity; None = Europe/Global, decided by the contact's side
    "Donors India": INDIA, "Donors USA": USA, "Donors Europe": None, "Donors Global": None,
    "Prospects India": INDIA, "Prospects USA": USA, "Prospects Europe": None, "Prospects Global": None,
}


def excluded_account(acct: dict) -> bool:
    """Accounts whose money is nobody's own giving: platforms, AF USA, the anonymous pools."""
    aid = acct.get("account_id") or ""
    return ((acct.get("type") or "") == "Platform" or aid == "ACC-AFUSA"
            or aid.startswith("ACC-ANON"))


def active_lists(contact_lists: list) -> dict:
    """{contact_id: [list_name, …]} — live membership only (tombstones dropped)."""
    out: dict = {}
    for r in contact_lists:
        if (r.get("source") or "") == "removed":
            continue
        out.setdefault(r.get("contact_id") or "", []).append(r.get("list_name") or "")
    return out


# --- the funnel stage, shared with the Accounts list --------------------------------------
def stage_inputs(grants: list, target_gifts: list) -> tuple[dict, dict]:
    """(account name → its live grants, account_id → highest open ask 'asked'|'open') — the
    inputs server._account_stage takes, built once per request."""
    by_name: dict = {}
    for g in grants:
        if str(g.get("archived") or "").strip():
            continue
        by_name.setdefault(g.get("account") or "", []).append(g)
    ind_ask: dict = {}
    for tg in target_gifts:
        aid, st = tg.get("account_id"), (tg.get("status") or "")
        if st == "asked":
            ind_ask[aid] = "asked"
        elif st == "open" and ind_ask.get(aid) != "asked":
            ind_ask.setdefault(aid, "open")
    return by_name, ind_ask


def stage_for(acct: dict, grants: list, giving: dict, ind_ask: str = "") -> str:
    """server._account_stage for one account, fed from its _giving_maps row: RECEIVED cash in
    the current window, and anything given before it as the Lapsed signal."""
    import server
    cur = giving.get("received_usd", 0) or 0
    prev = max(0.0, (giving.get("total_giving_usd", 0) or 0) - cur)
    return server._account_stage(acct, grants, cur, prev, ind_ask=ind_ask)


# --- the rule -----------------------------------------------------------------------------
def _pick(entities: set, side: str) -> str:
    """One entity from a set of list regions: the only one, else the contact's side, else India."""
    if len(entities) == 1:
        return next(iter(entities))
    return side if side in entities else INDIA


def segment_for(*, staff: bool, gifts: list, lists: list, collaborator: bool,
                funnel_sides: list, side: str) -> dict:
    """The one rule. Inputs are per-contact facts:
      gifts         [(date, entity), …] counting gifts on their accounts or in their name
      lists         live list names
      collaborator  contacts.collaborator == "1"
      funnel_sides  the side (entity or "") of each of their accounts at a FUNNEL_STAGES stage
      side          the contact's side across their accounts: AF USA, AF India or ""
    Returns {"segment", "entities" (every entity given to), "why" (one line for a tooltip)}."""
    if staff:
        return {"segment": STAFF, "entities": [], "why": "Avanti address or shared mailbox"}
    gave = sorted({e for _, e in gifts if e})
    if gifts:
        dated = [g for g in gifts if g[1] in DONOR]   # a blank or unknown entity can't pick a side
        latest = max(dated)[1] if dated else INDIA
        why = "gave to " + " and ".join(gave or [INDIA])
        if len(gave) > 1:
            why += f"; latest gift {latest}"
        return {"segment": DONOR[latest], "entities": gave, "why": why}
    on = [n for n in lists if n in _REGION_LISTS]
    side_or_india = side if side == USA else INDIA
    donor_lists = [n for n in on if n.startswith("Donors ")]
    if donor_lists:
        ent = _pick({_REGION_LISTS[n] or side_or_india for n in donor_lists}, side)
        return {"segment": DONOR[ent], "entities": [], "why": "list: " + ", ".join(sorted(donor_lists))}
    if collaborator or COLLAB_LIST in lists:
        return {"segment": COLLABORATORS, "entities": [],
                "why": "collaborator" if collaborator else "list: " + COLLAB_LIST}
    prospect_lists = [n for n in on if n.startswith("Prospects ")]
    if prospect_lists:
        ent = _pick({_REGION_LISTS[n] or side_or_india for n in prospect_lists}, side)
        return {"segment": PROSPECT[ent], "entities": [], "why": "list: " + ", ".join(sorted(prospect_lists))}
    if funnel_sides:
        ent = _pick({s if s == USA else INDIA for s in funnel_sides}, side)
        return {"segment": PROSPECT[ent], "entities": [], "why": "account in the funnel, not yet given"}
    return {"segment": UNTAGGED, "entities": [], "why": ""}


def _side(entities) -> str:
    """AF USA when only AF USA appears, AF India when India does, else ''."""
    s = {e for e in entities if e in (INDIA, USA)}
    return USA if s == {USA} else (INDIA if INDIA in s else "")


def compute(*, contacts: list, accounts: list, donations: list, contact_lists: list,
            account_people: list, team: list, grants: list, target_gifts: list,
            giving_maps: dict) -> dict:
    """{contact_id: segment_for(...)} for every contact. Rows are passed in (each table read
    once by the caller); giving_maps is server._giving_maps(accounts, donations)."""
    by_id = {a["account_id"]: a for a in accounts}
    name2id = {a.get("account_name") or "": a["account_id"] for a in accounts}
    keep = {aid for aid, a in by_id.items() if not excluded_account(a)}

    acct_gifts: dict = {}     # account_id → [(date, entity)]
    cid_gifts: dict = {}      # contact_id → [(date, entity)] given in their own name
    for d in donations:
        if not account_gifts.counts(d):
            continue
        g = (str(d.get("date") or "")[:10], (d.get("entity") or "").strip())
        if d["account_id"] in keep:
            acct_gifts.setdefault(d["account_id"], []).append(g)
        if d.get("contact_id"):
            cid_gifts.setdefault(d["contact_id"], []).append(g)

    by_name, ind_ask = stage_inputs(grants, target_gifts)
    tg_ents: dict = {}
    for t in target_gifts:
        tg_ents.setdefault(t.get("account_id") or "", []).append((t.get("entity") or "").strip())
    acct_side: dict = {}
    funnel: dict = {}
    for aid in keep:
        a = by_id[aid]
        name = a.get("account_name") or ""
        ag = by_name.get(name, [])
        ents = ([e for _, e in sorted(acct_gifts.get(aid, []))[-1:]]
                or [(g.get("entity") or "").strip() for g in ag]
                or tg_ents.get(aid, []))
        acct_side[aid] = _side(ents)
        if not str(a.get("archived") or "").strip() and \
                stage_for(a, ag, giving_maps.get(aid, {}), ind_ask.get(aid, "")) in FUNNEL_STAGES:
            funnel[aid] = acct_side[aid]

    people: dict = {}
    for r in account_people:
        people.setdefault(r.get("contact_id") or "", set()).add(r.get("account_id") or "")
    behind = giving_vehicle.people_map(accounts)
    lists = active_lists(contact_lists)
    team_emails = set()
    for t in team:
        for e in [t.get("email")] + str(t.get("other_emails") or "").split(","):
            if (e or "").strip():
                team_emails.add(e.strip().lower())

    out = {}
    for c in contacts:
        cid = c["contact_id"]
        names = [s.strip() for s in str(c.get("account") or "").split(",") if s.strip()]
        names += behind.get(cid, [])
        aids = {name2id.get(n) for n in names} | people.get(cid, set())
        aids = {a for a in aids if a in keep}
        email = (c.get("primary_email") or "").strip().lower()
        staff = bool(email) and (email in team_emails
                                 or email.rpartition("@")[2] in STAFF_DOMAINS
                                 or email_common.non_person_email(email) == "role")
        gifts = list(cid_gifts.get(cid, []))
        for a in aids:
            gifts += acct_gifts.get(a, [])
        out[cid] = segment_for(
            staff=staff, gifts=gifts, lists=lists.get(cid, []),
            collaborator=str(c.get("collaborator") or "") == "1",
            funnel_sides=[funnel[a] for a in aids if a in funnel],
            side=_side(acct_side.get(a, "") for a in aids))
    return out
