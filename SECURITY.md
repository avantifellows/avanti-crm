# Security policy

This CRM holds donor and staff data for a live nonprofit, so we take reports seriously and
thank you for making one.

## Reporting a vulnerability

**Please do not open a public issue, discussion or pull request for a security problem.**

Report it privately through GitHub: open the repository's **Security** tab and choose
**Report a vulnerability** (GitHub private vulnerability reporting). Only the maintainers see the
report. Include what you found, how to reproduce it, and what an attacker could do with it.

We aim to acknowledge a report within 3 working days and to tell you within 10 working days what we
will do about it. We will credit you in the fix unless you ask us not to. Please give us a
reasonable time to fix the problem before you disclose it, and do not access, change or keep real
donor or staff data while testing: use your own local instance (`./run_local.sh`) instead.

## Scope

In scope: the code in this repository — the web app (`server.py`, `apps_script/`), its RPCs and
webhooks, authentication and session handling, the nightly pipeline, and the deploy scripts.

Out of scope: social engineering, physical attacks, denial of service by volume, and findings in
third-party services the app calls (Google, Stripe, Razorpay, Discord); report those to the vendor.

## How the app is hardened

- Google OAuth sign-in with the state bound to the browser; an allowlist of team members re-checked
  every minute; no anonymous mode in production (an unset environment is refused).
- A local run without a login serves loopback only and refuses proxied requests.
- Staging has the same sign-in as production on every page, its own session cookie, and cannot write to
  any outside service (`staging.py`). Its one no-login path is a loopback request on the server itself.
- `/api/rpc` accepts JSON only (no cross-site form posts); the agent API needs a bearer token.
- Security headers on every response, including a Content-Security-Policy (`web_security.py`).
- Stripe and Razorpay webhooks verify signatures; Razorpay deliveries are also de-duplicated by
  event id and body hash, and stale events are ignored (`webhook_replay.py`).
- Secrets live in the host's secret store, never in the repo; CI runs a PII and secret scan
  (`scripts/pii_scan.py`, gitleaks) on every pull request.

## Known limitations

- The Content-Security-Policy still allows `'unsafe-inline'` scripts and styles, because the
  single-page app uses inline handlers throughout. Moving them out so the policy can use nonces is
  welcome work.
- The Stripe webhook rejects signatures older than five minutes but does not yet de-duplicate by
  event id; `webhook_replay.py` is written so it can.
