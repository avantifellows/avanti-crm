"""One "pull the latest money" action for Bank Recon: the same steps, in the same order, as
the money chain the VM runs every six hours (vm/cron/chains/money.sh).

  bank      Chase credits via the Stripe bank feed        (server.importStripeFC)
  razorpay  AF India payments via the Razorpay API        (server.importRazorpayAPI)
  stripe    AF USA charges via the Stripe API, including   (server.importStripeAPI)
            bank transfers still clearing (pending gifts)
  fidelity  Fidelity Charitable grant reports from the     (fidelity_email_import.run)
            AF USA mailbox → DAF gifts
  chariot   DAF / workplace gifts held in Chariot           (chariot_api_import.run)
  reconcile relink gifts to their bank deposits + create   (reconcile_only.run)
            an Individual account per gift

Each step runs even if an earlier one failed, and a failure is reported for that step (with a
stack trace in the log), never hidden: one missing key shouldn't stop the bank feed.
"""
from __future__ import annotations

import traceback


def refreshMoneyFeeds(user):
    """Run every money API pull + reconcile, as the money chain does. Admin-only (it reads
    live bank data, like importStripeFC). Returns {step: stats | {"error": msg}}."""
    import server
    if not server._is_admin(user):
        raise PermissionError("Only an admin can pull bank and payment transactions")
    import chariot_api_import
    import fidelity_email_import
    import reconcile_only
    steps = (("bank", lambda: server.importStripeFC(user)),
             ("razorpay", lambda: server.importRazorpayAPI(user)),
             ("stripe", lambda: server.importStripeAPI(user)),
             ("fidelity", fidelity_email_import.run),
             ("chariot", chariot_api_import.run),
             ("reconcile", reconcile_only.run))
    out = {}
    for name, step in steps:
        try:
            out[name] = step() or {}
        except Exception as e:  # noqa: BLE001 — reported per step; the other pulls still run
            print(f"[money refresh] {name} failed: {e}")
            traceback.print_exc()
            out[name] = {"error": f"{type(e).__name__}: {e}"}
    return out
