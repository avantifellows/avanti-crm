"""Stripe Financial Connections — bank-account link (Phase 1).

Goal (see the internal RESUME-2026-07-08 doc, not in this repo): pull AF USA Chase transactions automatically
into Bank Recon instead of manual Chase CSV uploads. This module owns the *linking*
step — creating an FC Session an admin drives in the browser to connect AF's own
Chase account, then storing the resulting `fca_…` account id for the nightly pull
(Phase 3, stripe_fc_import.py — not built yet).

Auth: reuses the existing AF USA Stripe secret key (Secret Manager
`avanti-crm-stripe`, loaded by stripe_api_import._load_key). The publishable key
(pk_live_…, safe to expose in the browser) drives Stripe.js on the link page.

Storage (webdb.app_config — NOT credentials, just identifiers):
  stripe_fc_customer  → cus_…  (a Stripe Customer standing in for "Avanti Fellows USA")
  stripe_fc_accounts  → JSON list of linked {id, institution, last4, category}
The credential (sk_live_…) never leaves Secret Manager.

Flow:
  1. start_session(user)   → creates/reuses the customer, opens an FC Session with
                             permissions [transactions, balances], returns the
                             session client_secret + publishable key.
  2. (browser) Stripe.js   stripe.collectFinancialConnectionsAccounts({clientSecret})
                             → user picks their bank, logs in, returns fca_ accounts.
  3. save_accounts(user,…) → records the linked accounts in app_config.
"""
from __future__ import annotations

import json
import os

import requests

import webdb

STRIPE_API = "https://api.stripe.com/v1"

# Publishable key is public by design (ships in the browser). Env override wins so
# staging/test can point at a test-mode key; the live default is the AF USA account.
_PUBLISHABLE_DEFAULT = (
    "pk_live_51MrE7kIHidhlTtcBbgaK3jGuOysyjgkVVeyeABgc4nwWleVfKNWjtlIGKafmxAOL2mZ"
    "lgEBuZrnK9WwMKXugDZ7n00BIJ6uq7o"
)

CUSTOMER_KEY = "stripe_fc_customer"
ACCOUNTS_KEY = "stripe_fc_accounts"
LAST_PULL_KEY = "stripe_fc_last_pull"       # ISO ts of the last successful transaction pull
RECONSENT_KEY = "stripe_fc_needs_reconsent"  # "1" when a linked account has lost consent
REFRESH_OK_KEY = "stripe_fc_refresh_ok"      # JSON {fca_id: ISO ts of its last succeeded refresh}


def publishable_key() -> str:
    return os.environ.get("STRIPE_PUBLISHABLE_KEY") or _PUBLISHABLE_DEFAULT


def _auth():
    # Stripe uses HTTP Basic with the secret key as the username.
    import stripe_api_import
    return (stripe_api_import._load_key(), "")


def _post(path: str, data: dict) -> dict:
    """POST to the Stripe API (form-encoded). Raises loudly on a non-2xx so a
    failed link surfaces as a real error, never a silent success."""
    r = requests.post(f"{STRIPE_API}/{path}", auth=_auth(), data=data, timeout=30)
    if not r.ok:
        raise RuntimeError(f"Stripe API {r.status_code}: {r.text[:300]}")
    return r.json()


def _get(path: str) -> dict:
    r = requests.get(f"{STRIPE_API}/{path}", auth=_auth(), timeout=30)
    if not r.ok:
        raise RuntimeError(f"Stripe API {r.status_code}: {r.text[:300]}")
    return r.json()


def account_status() -> dict:
    """Live consent/health of each linked account, for the admin page. A Stripe FC
    account whose `status` isn't 'active' (inactive / disconnected) has lost consent
    and must be re-linked — Chase expires it ~every 90 days. Returns
    {accounts:[…], needs_reconsent:bool, last_pull:iso|None}."""
    accts = []
    need = False
    for a in linked_accounts():
        aid = a.get("id")
        if not aid:
            continue
        try:
            acct = _get(f"financial_connections/accounts/{aid}")
            status = (acct.get("status") or "unknown").lower()
            reconsent = status != "active"
            # Transaction-refresh health is separate from consent: an account can stay
            # 'active' while Chase quietly fails every refresh, so no new transactions
            # arrive (the 2026-07-29 incident). Surface it as `refresh_status` for the
            # nightly connector_health probe — but DON'T fold it into needs_reconsent, so
            # a one-off transient refresh blip can't spam the nav banner / relink nudge.
            refresh_status = ((acct.get("transaction_refresh") or {}).get("status") or "").lower()
            accts.append({
                "id": aid,
                "institution": acct.get("institution_name") or a.get("institution") or "Bank",
                "last4": acct.get("last4") or a.get("last4") or "",
                "status": status,
                "refresh_status": refresh_status,
                "needs_reconsent": reconsent,
            })
            need = need or reconsent
        except Exception as e:  # noqa: BLE001 — surface as needs-attention, don't hide
            accts.append({"id": aid, "institution": a.get("institution") or "Bank",
                          "last4": a.get("last4") or "", "status": "error",
                          "needs_reconsent": True, "error": str(e)[:200]})
            need = True
    # Persist the flag (cheap read for webBootstrap → nav badge + Bank Recon banner),
    # so a lapsed feed is visible during normal work, not only on this page.
    webdb.config_set(RECONSENT_KEY, "1" if need else "", "system")
    return {"accounts": accts, "needs_reconsent": need,
            "last_pull": webdb.config_get(LAST_PULL_KEY)}


def last_refresh_ok() -> dict:
    """{fca_id: ISO ts} of each account's last succeeded transaction refresh. Stripe's own
    `transaction_refresh` holds only the LATEST attempt, so one failed retry hides that the
    run before it succeeded; this keeps the success so the health probe can tell a blip
    from a feed that has stopped."""
    try:
        return json.loads(webdb.config_get(REFRESH_OK_KEY) or "{}")
    except (ValueError, TypeError):
        return {}


def record_refresh_ok(acct_id: str) -> None:
    ok = last_refresh_ok()
    ok[acct_id] = webdb.now_iso()
    webdb.config_set(REFRESH_OK_KEY, json.dumps(ok), "system")


def needs_reconsent() -> bool:
    """Cheap stored-flag read (no Stripe call) — set by account_status()/the nightly
    pull. Used by webBootstrap to surface the reconnect nudge."""
    return webdb.config_get(RECONSENT_KEY) == "1"


def _ensure_customer(user: str) -> str:
    """Return the Stripe Customer id representing AF USA, creating it once."""
    cid = webdb.config_get(CUSTOMER_KEY)
    if cid:
        return cid
    cust = _post("customers", {
        "name": "Avanti Fellows USA",
        "email": "contact@avantifellowsusa.org",
        "description": "AF USA — Financial Connections bank feed",
    })
    cid = cust["id"]
    webdb.config_set(CUSTOMER_KEY, cid, user)
    return cid


def start_session(user: str) -> dict:
    """Create an FC Session for the browser to complete. Returns the session
    client_secret (consumed by Stripe.js) + the publishable key. Admin-gated by
    the caller (server.stripeFcStart)."""
    customer = _ensure_customer(user)
    # requests encodes a list value as repeated keys:
    # permissions[]=transactions&permissions[]=balances — exactly what Stripe wants.
    sess = _post("financial_connections/sessions", {
        "account_holder[type]": "customer",
        "account_holder[customer]": customer,
        "permissions[]": ["transactions", "balances"],
        "prefetch[]": ["transactions"],
    })
    return {"client_secret": sess["client_secret"],
            "publishable_key": publishable_key()}


def save_accounts(user: str, accounts: list[dict]) -> dict:
    """Record the accounts the user linked (from Stripe.js). Each incoming item is
    a Stripe FinancialConnectionsAccount; we keep the id + display fields."""
    kept = []
    for a in accounts or []:
        aid = a.get("id") if isinstance(a, dict) else a
        if not aid:
            continue
        kept.append({
            "id": aid,
            "institution": (a.get("institution_name") if isinstance(a, dict) else "") or "",
            "last4": (a.get("last4") if isinstance(a, dict) else "") or "",
            "category": (a.get("category") if isinstance(a, dict) else "") or "",
        })
    if not kept:
        raise ValueError("no accounts to save")
    webdb.config_set(ACCOUNTS_KEY, json.dumps(kept), user)
    return {"linked": len(kept), "accounts": kept}


def linked_accounts() -> list[dict]:
    raw = webdb.config_get(ACCOUNTS_KEY)
    if not raw:
        return []
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return []


def link_page_html() -> str:
    """Standalone admin page (served at /admin/stripe-fc). Not the SPA — it talks
    to /api/rpc directly (the session cookie carries auth; the stripeFc* RPCs are
    admin-gated server-side). Loads Stripe.js to open the bank-link modal. Live
    account/consent status is fetched client-side (stripeFcStatus) so the page
    renders instantly and one slow Stripe call can't block it."""
    return _LINK_HTML


_LINK_HTML = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Link a bank account · Avanti CRM</title>
<script src="https://js.stripe.com/v3/"></script>
<style>
body{font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;max-width:620px;
margin:9vh auto;padding:0 24px;color:#202124}
h1{font-size:24px}p{color:#444;line-height:1.5}
button{background:#635bff;color:#fff;border:0;padding:13px 26px;border-radius:8px;
font-weight:600;font-size:15px;cursor:pointer}button:disabled{opacity:.5;cursor:default}
button:hover:not(:disabled){background:#4b45c6}
.note{background:#f5f6f8;border-radius:8px;padding:14px 18px;font-size:13px;margin:18px 0}
.note ul{margin:8px 0 0 18px}code{font-size:11px;color:#666}
#msg{margin-top:18px;font-size:14px;white-space:pre-wrap}
.ok{color:#137333}.err{color:#c5221f}
.banner{border-radius:8px;padding:12px 16px;font-size:14px;margin:16px 0;font-weight:600}
.banner.warn{background:#fce8e6;color:#c5221f}
.banner.good{background:#e6f4ea;color:#137333;font-weight:500}
.acct{display:flex;justify-content:space-between;align-items:center;gap:12px;
padding:8px 0;border-top:1px solid #eee;font-size:14px}
.pill{font-size:11px;font-weight:700;padding:2px 8px;border-radius:10px}
.pill.active{background:#e6f4ea;color:#137333}.pill.bad{background:#fce8e6;color:#c5221f}
.sub{color:#777;font-size:12px;margin-top:2px}
</style></head><body>
<h1>Link AF USA's bank account</h1>
<p>Connects AF USA's Chase account to Stripe Financial Connections so nightly
transactions flow into Bank Recon automatically. You'll log in to your bank inside
Stripe's secure window — the CRM never sees your bank credentials.</p>
<div id="status" class="note">Checking bank link…</div>
<button id="go">Link a bank account</button>
<button id="pull" style="background:#137333;margin-left:8px">Pull transactions now</button>
<div id="msg"></div>
<script>
const msg = document.getElementById('msg'), btn = document.getElementById('go');
const pullBtn = document.getElementById('pull');
function say(t, cls){ msg.textContent = t; msg.className = cls || ''; }
async function rpc(method, args){
  const r = await fetch('/api/rpc', {method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({method, args: args || []})});
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || ('HTTP '+r.status));
  return j.result;
}
btn.onclick = async () => {
  btn.disabled = true; say('Opening secure bank link…');
  try {
    const {client_secret, publishable_key} = await rpc('stripeFcStart');
    const stripe = Stripe(publishable_key);
    const res = await stripe.collectFinancialConnectionsAccounts({clientSecret: client_secret});
    if (res.error){ say('Stripe: ' + res.error.message, 'err'); btn.disabled = false; return; }
    const accts = (res.financialConnectionsSession &&
                   res.financialConnectionsSession.accounts) || [];
    if (!accts.length){ say('No account linked (window closed).', 'err'); btn.disabled = false; return; }
    const saved = await rpc('stripeFcSave', [accts]);
    say('Linked ' + saved.linked + ' account(s). Nightly transaction pull will pick them up.', 'ok');
    btn.disabled = false; loadStatus();
  } catch (e) {
    say('Failed: ' + e.message, 'err'); btn.disabled = false;
  }
};
pullBtn.onclick = async () => {
  pullBtn.disabled = true; say('Pulling bank transactions…');
  try {
    const r = await rpc('importStripeFC');
    if (r.error){ say(r.error, 'err'); pullBtn.disabled = false; return; }
    say('Pulled: ' + r.inserted + ' new, ' + r.skipped_existing + ' already had, ' +
        r.skipped_cross_source + ' already from CSV (of ' + r.fetched + ' fetched). ' +
        'New gift credits are untagged in Bank Recon.', 'ok');
  } catch (e) {
    say('Failed: ' + e.message, 'err'); pullBtn.disabled = false;
  }
};
function esc(s){ return String(s==null?'':s).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }
async function loadStatus(){
  const box = document.getElementById('status');
  box.className = 'note'; box.textContent = 'Checking bank link…';
  try {
    const s = await rpc('stripeFcStatus');
    if (!s.accounts.length){
      box.innerHTML = '<b>No bank account linked yet.</b> Click below to connect AF USA\\'s Chase account.';
      return;
    }
    let html = '';
    if (s.needs_reconsent)
      html += '<div class="banner warn">⚠ Bank consent has lapsed — click ' +
              '<b>Link a bank account</b> below to reconnect (Chase expires it ~every 90 days).</div>';
    else
      html += '<div class="banner good">✓ Bank connected — transactions sync nightly.</div>';
    html += '<div><b>Linked account(s):</b></div>';
    for (const a of s.accounts){
      const bad = a.needs_reconsent;
      html += '<div class="acct"><div>' + esc(a.institution) + ' ····' + esc(a.last4 || '?') +
        '<div class="sub">' + esc(a.id) + (a.error ? ' — ' + esc(a.error) : '') + '</div></div>' +
        '<span class="pill ' + (bad ? 'bad' : 'active') + '">' + esc(a.status) + '</span></div>';
    }
    html += '<div class="sub" style="margin-top:10px">Last synced: ' +
            (s.last_pull ? esc(s.last_pull) : 'never') + '</div>';
    box.innerHTML = html;
  } catch (e) {
    box.className = 'note'; box.textContent = 'Could not load status: ' + e.message;
  }
}
loadStatus();
</script></body></html>"""
