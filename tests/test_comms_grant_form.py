"""Item 5: the comms-engagement form shows its grant link, can clear it, and a no-op save
doesn't write a phantom changelog row."""
import server
import webdb


def _mk_engagement():
    r = server.saveRecord("u", {"table": "CommsEngagements", "values": {
        "account": "Example Foundation", "title": "Q3 report", "grant": "FY27",
        "status": "Confirmed"}})
    return r["id"]


def _grant_field(eid):
    cfg = server.getFormConfig("u", "CommsEngagements", eid)
    return next(f for f in cfg["fields"] if f["name"] == "grant")["value"]


def test_grant_prefills_on_the_form(crm_full):
    eid = _mk_engagement()
    assert webdb.one("comms_engagements", "engagement_id", eid)["grant_id"] == "GR-1"
    assert _grant_field(eid) == "FY27"          # was always "" before the fix


def test_grant_can_be_cleared(crm_full):
    eid = _mk_engagement()
    server.saveRecord("u", {"table": "CommsEngagements", "rowNum": eid, "values": {
        "account": "Example Foundation", "title": "Q3 report", "grant": "",
        "status": "Confirmed"}})
    assert webdb.one("comms_engagements", "engagement_id", eid)["grant_id"] == ""
    assert _grant_field(eid) == ""


def test_noop_save_writes_no_changelog(crm_full):
    eid = _mk_engagement()
    vals = {"account": "Example Foundation", "title": "Q3 report", "grant": "FY27",
            "status": "Confirmed"}
    def _n():
        return len([c for c in webdb.rows("changelog")
                    if c.get("row_id") == eid and c.get("action") == "edit"])
    server.saveRecord("u", {"table": "CommsEngagements", "rowNum": eid, "values": dict(vals)})
    before = _n()
    server.saveRecord("u", {"table": "CommsEngagements", "rowNum": eid, "values": dict(vals)})
    assert _n() == before        # nothing real changed → no phantom row from updated_at
