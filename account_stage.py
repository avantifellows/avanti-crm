"""An account's funnel stage, worked out from its gifts, its grants and, for a person, the ask on
their account (person_stage.py). Moved out of server.py, which re-exports it as _account_stage."""
from __future__ import annotations

from datetime import date

import corpus
import grant_funnel
import person_stage


def account_stage(acc, grants, gave="", today=None, ask=""):
    """Derived funnel position for ONE account — never stored, computed at read time
    so it can't go stale (the internal STAGE-MODEL-PLAN doc, §2.2). Precedence, highest wins:
      Committed > Pipeline > Cultivation > Renewals > Lapsed > Deprioritized / Not now > Contact.
    `Deprioritized` = we decided not to pursue this funder (a grant with status
    "Deprioritized"); it outranks Contact so DIV/Dharma/Elevate-type "we passed" funders
    are visible and filterable, not silently dropped back to Contact. Distinct from a
    Rejected grant (they declined us), which carries no dedicated account state.
    `grants` = the account's grant rows. A committed grant counts as current until its end_date is
    past, so a missing date never reads as Lapsed. `gave` = donor_renewal.standing, what an Individual's gifts say:
    Committed (gave this year), Renewals (last year, not yet this year) or Lapsed (before that,
    or Not renewing). A live ask outranks the last two: they are being worked. `Corpus donor`
    (corpus.py) replaces those two for whoever gave an endowment; its interest is no commitment.
    `ask` = person_stage.position: the stage of a person asked with no grant (Pipeline, Cultivation),
    or Not now when we decided to leave them for the time being."""
    today = today or date.today().isoformat()
    is_ind = (acc.get("type") or "") == "Individual"

    def _st(g):
        return (g.get("status") or "").strip().lower()

    def _ended(g):
        e = str(g.get("end_date") or "")[:10]
        return bool(e) and e < today
    f = grant_funnel.funnel()
    active = [g for g in grants if not str(g.get("archived") or "").strip() and not corpus.is_interest(g)]
    approved = [g for g in active if _st(g) in f["committed"]]
    pipeline = [g for g in active if _st(g) in f["pipeline"]]
    cultivation = [g for g in active if _st(g) in f["cultivation"]]
    committed_now = [g for g in approved if not _ended(g)]   # blank end_date = still current
    if committed_now or (gave == "Committed" and (is_ind or corpus.is_donor(acc.get("account_id")))):
        return "Committed"
    if pipeline or ask == "Pipeline":                            # live proposal
        return "Pipeline"
    if cultivation or ask == "Cultivation":                         # early ask = being worked
        return "Cultivation"
    if is_ind or gave == corpus.STAGE:
        if gave:
            return gave
    elif approved:                          # org had committed grant(s), all now ended
        return "Lapsed"
    # An 'out'-with-label status (e.g. Deprioritized = "we passed") surfaces as its own
    # chip, above Contact — visible + filterable. The label comes from the list mapping.
    out = [g for g in active if _st(g) in f["out_labels"]]
    if out:
        return f["out_labels"][_st(out[0])]
    if ask == person_stage.NOT_NOW:
        return ask
    return "Contact"   # stored posture retired — pre-ask chase is a 'Qualified lead' ask now
