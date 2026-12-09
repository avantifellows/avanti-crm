# Grant page navigation — plan

## DONE
- `apps_script/modules/grant_sections.js`; `renderGrant` wraps cards in `_gSec`, adds strip, `#gMain`/`#gRail`.
- Verified locally on `#grant/THZ-BHR` (1710×958): People visible, chips jump, title-click collapses.
- Full test suite passes; `tests/test_grant_sections.py` added.
- What's new, grant page help, DESIGN.md.
- Account page rail uses the same fit (`fit_rail.js`); verified on Example Bank Overview/Tasks.
- Reporting / meeting card actions keep the page position (`keep_place.js`); verified on EXB-ALM.

## IN PROGRESS
- Review with the FR team member who raised it.

## NEXT
- Staging (`./deploy-staging.sh --refresh-db`, verify on :8081) → PR → the CRM owner merges → `./deploy.sh`.

## BLOCKED
- —
