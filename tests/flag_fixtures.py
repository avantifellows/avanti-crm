"""Fake grants that, between them, fire every flag rule the CRM had on 21 Dec 2026.

Shared by the flag-engine parity test (tests/test_flag_engine_parity.py) and the one-off
script that captured the expected output from the pre-engine code
(tests/flag_parity_expected.py). Everything here is invented: Example Foundation,
Acme Trust, Sample Corp and Test Donor are not real funders, and the codes are made up.

Three contexts are run over every grant:
  full               every source readable (the shape compliance.health_context() builds)
  minimal            only the reporting index, as the older tests build by hand: no concern,
                     renewal or FR-check sources at all
  budget_unreadable  the full context, but the Budget app could not be read (codes = None)
"""
from __future__ import annotations

import budget_utilisation

TODAY = "2026-09-22"

ACCT_ID = {"Example Foundation": "ACC-EXAMPLE", "Acme Trust": "ACC-ACME",
           "Sample Corp": "ACC-SAMPLE", "Test Donor": "ACC-TESTDONOR"}

_LINES = {
    "EXF-ORG": [("Salaries", 500000), ("Travel", 100000)],
    "ACM-EDU": [("Teachers", 900000), ("Books", 350000)],
    "SMP-STEM": [("Labs", 700000)],
    "TST-ONE": [("Scholarships", 50000)],
    "TST-TWO": [("Coaching", 249500)],
}
_CHECKS = {
    # matches, on today's lines: raises nothing
    "G-OVERDUE": {"verdict": "matches", "lines_fp": budget_utilisation._fp(_LINES["EXF-ORG"]),
                  "note": "", "checked_by": "fr@example.org", "checked_at": "2026-09-01T10:00:00",
                  "committed_total": 600000},
    # a verdict on different lines than today's: changed
    "G-SAMPLE": {"verdict": "matches", "lines_fp": "stale", "note": "",
                 "checked_by": "fr@example.org", "checked_at": "2026-08-15T09:00:00",
                 "committed_total": 650000},
    # differs from the MoU
    "G-TD-1": {"verdict": "differs", "lines_fp": budget_utilisation._fp(_LINES["TST-ONE"]),
               "note": "MoU says Rs 60,000 for scholarships", "checked_by": "fr@example.org",
               "checked_at": "2026-09-10T12:00:00", "committed_total": 50000},
    # no document to check against: raises nothing
    "G-TD-2": {"verdict": "no_document", "lines_fp": budget_utilisation._fp(_LINES["TST-TWO"]),
               "note": "", "checked_by": "fr@example.org", "checked_at": "2026-09-11T12:00:00",
               "committed_total": 249500},
}

BY_GRANT = {
    "G-OVERDUE": [
        {"deadline": "2026-06-30", "report_type": "Quarterly Report 1"},   # overdue, tied: red
        {"deadline": "2026-09-30", "report_type": "Q2"},                   # due in 8d
        {"deadline": "", "report_type": "Undated"},                        # skipped
        {"deadline": "2026-12-31", "report_type": "Annual"},               # far off: nothing
    ],
    "G-SOON": [{"deadline": "2026-10-06", "report_type": ""}],             # exactly 14 days
    "G-LATER": [{"deadline": "2026-10-07T00:00:00", "report_type": "UC"}],  # 15 days: nothing
    "G-PIPE": [{"deadline": "2026-01-31", "report_type": "Quarterly"}],     # not committed: never
}
BY_ACCT = {
    "ACC-ACME": [
        {"deadline": "2026-08-01", "report_type": "UC"},                   # overdue, account-level
        {"deadline": "2026-09-25", "report_type": "Audit"},                # due in 3d, account-level
    ],
}
CONCERN = {
    "ACC-SAMPLE": {"account_id": "ACC-SAMPLE", "level": "red", "about": "",
                   "headline": "Tranche held", "why": "The funder asked for an audit first.",
                   "as_of": "2026-09-01"},
    "ACC-TESTDONOR": {"account_id": "ACC-TESTDONOR", "level": "amber", "about": "G-TD-1",
                      "headline": "Slow replies", "why": "Two emails unanswered.", "as_of": ""},
    "ACC-EXAMPLE": {"account_id": "ACC-EXAMPLE", "level": "amber", "about": "gifts",
                    "headline": "Giving down", "why": "Smaller pledge this year.",
                    "as_of": "2026-09-20"},
}
RENEWED = {"G-RENEWED"}

BUDGET_CODES = {"EXF-ORG", "ACM-EDU", "TST-ONE", "TST-TWO", "SMP-FLEX-NO"}
COMMITTED = {"EXF-ORG": 600400.0, "ACM-EDU": 1250000.0, "TST-ONE": 50000.0, "TST-TWO": 249500.0}

_LINKS = {"mou_link": "https://example.org/mou", "budget_link": "https://example.org/budget"}


def _g(gid, account, status, code, *, funds=0.0, **kw):
    g = {"grant_id": gid, "account": account, "status": status, "grant_code": code,
         "entity": "AF India", "end_date": "2028-03-31", "reporting_frequency": "",
         "no_renewal": "", "archived": "", "grant_flexibility": "Restricted", **_LINKS}
    g.update(kw)
    return g, funds


# (grant, funds available for FY27)
CASES = [
    _g("G-OVERDUE", "Example Foundation", "Signed", "EXF-ORG", funds=600000.0),
    _g("G-SOON", "Example Foundation", "Approved", "EXF-SOON", funds=0.0, entity="AF USA"),
    _g("G-LATER", "Example Foundation", "Signed", "EXF-LATER", funds=0.0, entity="AF USA",
       reporting_frequency="Annual"),
    _g("G-ACME-1", "Acme Trust", "Approved", "ACM-EDU", funds=1000000.0, mou_link=""),
    _g("G-ACME-2", "Acme Trust", "Signed", "USA-ACME", entity="AF USA", mou_link="",
       budget_link="  ", end_date="2026-12-31"),
    _g("G-SAMPLE", "Sample Corp", "Signed", "SMP-STEM", funds=650000.0),
    _g("G-FLEX", "Sample Corp", "Approved", "SMP-FLEX", funds=100000.0,
       grant_flexibility="Flexible"),
    _g("G-TD-1", "Test Donor", "Approved", "TST-ONE", funds=150000.0,
       reporting_frequency="Quarterly"),
    _g("G-TD-2", "Test Donor", "Signed", "TST-TWO", funds=250000.0,
       quarterly_report_date="2026-10-15", annual_report_date="2027-03-31",
       end_date="2026-03-31"),
    _g("G-RENEWED", "Example Foundation", "Signed", "EXF-OLD", funds=0.0, entity="AF USA",
       end_date="2026-10-31"),
    _g("G-NORENEW", "Example Foundation", "Approved", "EXF-END", funds=0.0, entity="AF USA",
       end_date="2026-11-30", no_renewal="1", budget_link=""),
    _g("G-ARCH", "Example Foundation", "Signed", "EXF-ARCH", archived="1", mou_link="",
       budget_link="", end_date="2026-10-01", reporting_frequency="Monthly"),
    ({"grant_id": "G-BARE", "account": "Unknown Org", "status": "Signed"}, 0.0),
    # Not committed: nothing at all, however much is missing.
    *[_g(f"G-{i}", "Example Foundation", s, f"EXF-X{i}", mou_link="", budget_link="",
         end_date="2026-10-01", reporting_frequency="Quarterly")
      for i, s in enumerate(("Sent", "Concept note", "Final stages of approval", "Qualified lead",
                             "Concept note", "Grant Complete / Ended", "Rejected", "On hold",
                             "Deprioritized", ""))],
    _g("G-PIPE", "Acme Trust", "Sent", "ACM-PIPE", mou_link="", budget_link=""),
]


def contexts() -> dict:
    """name -> (health ctx, budget_codes, committed)."""
    full = {"by_grant": BY_GRANT, "by_acct": BY_ACCT, "today": TODAY, "acct_id": ACCT_ID,
            "concern": CONCERN, "renewed": RENEWED,
            "line_checks": {"lines": _LINES, "checks": _CHECKS}}
    minimal = {"by_grant": BY_GRANT, "by_acct": BY_ACCT, "today": TODAY, "acct_id": ACCT_ID}
    return {"full": (full, BUDGET_CODES, COMMITTED),
            "minimal": (minimal, BUDGET_CODES, COMMITTED),
            "budget_unreadable": (full, None, COMMITTED)}
