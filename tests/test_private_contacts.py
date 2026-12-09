"""Private per-user address book — the owner-gate is the load-bearing property."""
import private_contacts as pc
import webdb


def _seed():
    pc.replace_for_owner("me@example.org", [
        {"first_name": "Ada", "last_name": "Lovelace", "full_name": "Ada Lovelace",
         "org": "Analytical Engines", "title": "", "emails": "ada@x.example.com", "phones": "555-1",
         "city": "London", "region": "", "country": "", "notes": "", "labels": "friends"},
    ])
    pc.replace_for_owner("other@example.org", [
        {"first_name": "Bob", "last_name": "", "full_name": "Bob Secret",
         "org": "SecretCorp", "title": "", "emails": "bob@y.example.com", "phones": "555-2",
         "city": "", "region": "", "country": "", "notes": "", "labels": ""},
    ])


def test_owner_gate_never_leaks(crm_full):
    _seed()
    # the owner sees their own...
    mine = pc.search("me@example.org", "ada")
    assert mine["total"] == 1 and len(mine["results"]) == 1
    # ...and CANNOT see the other owner's rows by any query
    assert pc.search("me@example.org", "bob")["results"] == []
    assert pc.search("me@example.org", "secretcorp")["results"] == []
    assert pc.search("me@example.org", "555-2")["results"] == []
    # a third user with no private contacts sees nothing at all
    assert pc.search("nobody@example.org", "ada")["total"] == 0


def test_search_matches_across_fields_case_insensitive(crm_full):
    _seed()
    for q in ["ADA", "analytical", "ada@x", "555-1", "friends"]:
        assert pc.search("me@example.org", q)["results"], f"expected a hit for {q!r}"
    # empty query returns the total but no rows (UI shows "N private contacts")
    empty = pc.search("me@example.org", "")
    assert empty["total"] == 1 and empty["results"] == []


def test_reimport_replaces_only_that_owner(crm_full):
    _seed()
    pc.replace_for_owner("me@example.org", [
        {"first_name": "Grace", "last_name": "Hopper", "full_name": "Grace Hopper", "org": "",
         "title": "", "emails": "", "phones": "", "city": "", "region": "", "country": "",
         "notes": "", "labels": ""}])
    assert pc.count_for_owner("me@example.org") == 1               # replaced, not appended
    assert pc.search("me@example.org", "ada")["results"] == []
    assert pc.count_for_owner("other@example.org") == 1           # untouched


def test_not_in_shared_contacts(crm_full):
    _seed()
    # the private table is never surfaced as a normal contact
    assert all(c.get("full_name") != "Ada Lovelace" for c in webdb.rows("contacts"))


def test_search_via_rpc_is_owner_scoped(crm_full):
    import server
    _seed()
    out = server.searchPrivateContacts("me@example.org", "ada")
    assert out["results"] and out["results"][0]["full_name"] == "Ada Lovelace"
    assert server.searchPrivateContacts("other@example.org", "ada")["results"] == []
