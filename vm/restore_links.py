"""One-off: restore pipeline contacts' account link that the first individuals
import blanked. Fills only BLANK accounts on non C-IND- contacts, from the
pipeline contacts.parquet (contact_id -> account_id -> account name)."""
import os

os.environ["AVANTI_SQLITE_PATH"] = "/data/crm.sqlite"
import pandas as pd

import webdb

df = pd.read_parquet("/opt/avanti-crm/data/tables/contacts.parquet")
id2name = {a["account_id"]: a["account_name"] for a in webdb.rows("accounts")}
cid2aid = {str(r["contact_id"]): str(r.get("account_id") or "") for _, r in df.iterrows()}

n = 0
for c in webdb.rows("contacts"):
    cid = str(c.get("contact_id", ""))
    if cid.startswith("C-IND-"):
        continue
    if str(c.get("account", "")).strip():
        continue
    name = id2name.get(cid2aid.get(cid, ""), "")
    if name:
        webdb.update_fields("contacts", "contact_id", cid, {"account": name})
        n += 1
print("restored account on %d contacts" % n)
