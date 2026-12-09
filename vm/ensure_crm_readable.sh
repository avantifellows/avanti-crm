#!/usr/bin/env bash
# Make the CRM database readable by the MCP connector's service account, idempotently.
#
# WHY THIS EXISTS. `/data/crm.sqlite` is written by this app as `akshay` at mode 0600.
# The Avanti Data Assistant connector (avantifellows/data-assistant, `mcp-server`) runs
# as an unprivileged `mcp` account and opens the SAME file read-only to serve crm_query.
# On 2026-09-18 that connector moved off `akshay` onto `mcp` for good reasons, and every
# CRM tool broke instantly with "unable to open database file" -- the file was there and
# simply not readable. Nothing detected it: the connector's /healthz answers from the
# BigQuery side, so it reported healthy while every CRM question failed.
#
# Read access is all that is needed, and only because the app holds the database open:
# a mode=ro SQLite reader attaches to the EXISTING -shm, and needs no write. With no
# -shm to attach to it must create one and fails with "attempt to write a readonly
# database" -- so this grant does not, and must not, hand the connector write access.
#
# WHY IT RUNS ON EVERY START rather than once by hand. SQLite copies the database file's
# mode to the -wal/-shm it recreates, and the setgid bit below hands them the group, so
# the common case is self-sustaining (verified on the host). What is NOT self-sustaining
# is the database file itself being recreated -- a Litestream restore, a rebuild -- which
# lands at 0600 again and silently cuts the connector off. This runs as ExecStartPost so
# that any restart repairs it.
#
# IT MUST NEVER FAIL THE UNIT. As an ExecStartPost a non-zero exit marks avanti-crm
# failed, which stops the CRM for the whole team and trips deploy.sh's rollback -- an
# absurd outcome for a connector's read permission. So every step is best-effort and the
# script always exits 0; what it CANNOT do it says loudly to the journal instead. The
# connector is the backstop: since data-assistant#313 it logs at ERROR and withholds the
# CRM tools rather than serving tools that fail on every call.
set -uo pipefail

DB=${AVANTI_SQLITE_PATH:-/data/crm.sqlite}
GROUP=crmread
DIR=$(dirname "$DB")

warn() { echo "ensure_crm_readable: WARNING $*" >&2; }

getent group "$GROUP" >/dev/null || groupadd --system "$GROUP" \
    || { warn "cannot create group $GROUP; the connector's CRM tools will stay dark"; exit 0; }

# The connector's account, if this host runs it. Guarded because the CRM VM is not the
# only place this app runs, and a host without the connector should not fail to boot
# over a missing user. data-assistant's harden_service_user.sh asserts the membership
# from its side; this is the half that belongs to whoever owns the file.
if id mcp >/dev/null 2>&1 && ! id -nG mcp | tr ' ' '\n' | grep -qx "$GROUP"; then
    if usermod -aG "$GROUP" mcp; then
        echo "ensure_crm_readable: added mcp to $GROUP (restart the connector to pick it up)"
    else
        warn "cannot add mcp to $GROUP"
    fi
fi

# setgid on the directory so the -wal/-shm SQLite recreates inherit the group instead of
# reverting to the writer's primary group.
if [ -d "$DIR" ]; then
    chgrp "$GROUP" "$DIR" || true
    chmod g+s "$DIR" || true
fi

for f in "$DB" "$DB-wal" "$DB-shm"; do
    [ -e "$f" ] || continue
    before=$(stat -c '%G %a' "$f")
    chgrp "$GROUP" "$f" || warn "chgrp failed on $f"
    chmod 0640 "$f"     || warn "chmod failed on $f"
    after=$(stat -c '%G %a' "$f")
    [ "$before" = "$after" ] || echo "ensure_crm_readable: $f $before -> $after"
done

# Best-effort by contract: never fail the unit over a permission repair.
exit 0
