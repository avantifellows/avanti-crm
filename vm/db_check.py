"""One-off: print live DB state + migration sanity. Run on the VM:
  AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python vm/db_check.py"""
import sqlite3

DB = "/data/crm.sqlite"
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row

tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
print("tables:", tabs)
print("--- counts ---")
for t in tabs:
    try:
        n = c.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        print("  %s: %d" % (t, n))
    except Exception as e:  # noqa: BLE001
        print("  %s: ERR %s" % (t, e))

acc = [r[1] for r in c.execute("PRAGMA table_info(accounts)")]
cl = [r[1] for r in c.execute("PRAGMA table_info(changelog)")]
print("--- migration checks ---")
print("  accounts.discord_channel present:", "discord_channel" in acc)
print("  changelog has field/old/new:", {"field", "old", "new"}.issubset(cl))

print("--- recent changelog (5) ---")
for r in c.execute('SELECT ts,"user",table_name,row_id,action,field FROM changelog ORDER BY ts DESC LIMIT 5'):
    print("  ", dict(r))
print("--- open tasks ---")
for r in c.execute("SELECT task_id,title,assignee,status FROM tasks WHERE LOWER(IFNULL(status,'')) NOT IN ('done','cancelled')"):
    print("  ", dict(r))
print("--- integrity_check ---")
print("  ", c.execute("PRAGMA integrity_check").fetchone()[0])
