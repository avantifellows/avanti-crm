"""listContacts reads each big table once.

On the prod e2-micro the full-table reads are the cost of this call (accounts ~0.8 MB and
contacts ~1.8 MB of text per read), and it used to read accounts 8 times and contacts 3 times,
which is what made the first Contacts load after a deploy run past Cloudflare's 100s limit.
The one extra accounts read left is _reporting_items, under the open-tasks helper; contacts
has a second, raw read in webdb.contact_kinds, which must not see the overlaid last_contact_on.
"""
import collections

USER = "asha@example.org"


def test_list_contacts_reads_big_tables_once(crm_full, monkeypatch):
    import server
    import webdb
    calls = collections.Counter()
    orig = webdb.rows

    def counting(table, *a, **k):
        calls[table] += 1
        return orig(table, *a, **k)

    monkeypatch.setattr(webdb, "rows", counting)
    server.listContacts(USER)
    assert calls["accounts"] <= 2, dict(calls)
    assert calls["contacts"] <= 2, dict(calls)
    assert calls["donations"] <= 2, dict(calls)
