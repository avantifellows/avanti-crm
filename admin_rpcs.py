"""The RPCs only an admin may call, whoever asks and by whichever door.

server._rpc_allowed reads ADMIN_ONLY, so the rule holds for the website (/api/rpc) and for the
Avanti connector, which ends in the same server.run_rpc. The connector's own grid
(agent_permissions) keeps these in its admin groups too; if an admin ticks such a group for
editors, the call is still refused here.

The rule is on the RPC, not inside the function, so a nightly job that calls the function itself
(housekeeping's `engagement` step calls recomputeEngagement()) needs no user.

RPCs with their own admin check (saveTeamMember, setFlagDefault, …) are not listed here.
"""
from __future__ import annotations

ADMIN_ONLY = frozenset({
    "startEmailSearch", "getEmailSearch",     # a live search of every connected inbox (email_search.py)
    "importMailchimp",                        # creates and updates contacts from the whole audience
    "migrateGrantFunnel",                     # one-off relabel of every grant
    "mergeHighConfidenceDuplicates",          # merges accounts and contacts in bulk
    "recomputeEngagement",                    # rescores every account and contact
})
REFUSAL = "Only an admin can do this. Ask an admin to run it for you."
READ_ONLY = "read-only access — ask an FR admin for edit rights"


def refusal(method: str) -> str:
    """What to tell someone whose call was refused."""
    return REFUSAL if method in ADMIN_ONLY else READ_ONLY
