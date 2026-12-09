"""Print runtime secrets as TAB-separated KEY<TAB>VALUE lines for run.sh to
export. Fetched from Secret Manager via the VM's attached service account (ADC,
metadata server) — no key files, and nothing written to disk."""
import sys

from google.cloud import secretmanager

PROJECT = "avantifellows"
# secret name -> env var
WANT = {
    "avanti-web-oauth-client": "WEB_OAUTH_CLIENT_JSON",
    "avanti-web-session-secret": "AVANTI_SESSION_SECRET",
    "avanti-discord-bot-token": "DISCORD_BOT_TOKEN",
    "avanti-probe-secret": "AVANTI_ADMIN_TOKEN",  # gates /admin/refresh (pipeline → web)
    # Shared bearer token gating /api/budget/grants (budget tool ← CRM grant
    # feed, budget_feed.py). The budget app holds the same value in its
    # .env.production. Optional: without it the feed fails closed in prod.
    "avanti-budget-api-token": "AVANTI_BUDGET_API_TOKEN",
    # The BUDGET APP's own API key, for reading budget → CRM (budget_api.py: the per-line
    # projection and the annual cost-centre budgets, both live since 2026-09-08). This is
    # the same key that reads /api/v1/donor-centres. It is NOT the token above: that one
    # gates OUR outbound feed and the budget app does not accept it for reads, so there is
    # deliberately no fallback between them. Optional: without it both feeds fall back to
    # the hand-exported CSVs in data/sources/. NOTE: grant the VM SA secretAccessor PER
    # SECRET (a project-level grant silently fails and looks exactly like a bad key — see
    # the internal BUDGET-APP-INTEGRATION doc, not in this repo).
    "avanti-budget-read-token": "AVANTI_BUDGET_READ_TOKEN",
    # Connector bridge (agent_rpc.py, /api/agent/rpc): the bearer token the Avanti MCP connector
    # sends; its env file on this VM holds the same value. Optional: without it the bridge refuses
    # every call in prod. WHO may act is the Team page's "Can edit from Claude", not this secret.
    "avanti-agent-token": "AVANTI_AGENT_TOKEN",
    "avanti-anthropic-api-key": "ANTHROPIC_API_KEY",  # best-effort
    # Comma-separated external Gmail addresses allowed to sign in alongside the
    # avantifellows.org domain. Update with `gcloud secrets versions add
    # avanti-allowed-emails --data-file=-` (one line, comma-separated).
    "avanti-allowed-emails": "AVANTI_ALLOWED_EMAILS",
    # Service-account JSON for ad-hoc Google Sheets / Drive reads from VM
    # scripts (e.g. chase_clue.py mining the legacy donations sheet, daily
    # Drive backup uploader). Same SA as the Cloud Run pipeline.
    "avanti-service-account-json": "GOOGLE_SERVICE_ACCOUNT_JSON",
    # Razorpay REST API credentials for razorpay_api_import.py (pulls
    # captured payments → donations table). IP-restrict in the Razorpay
    # dashboard to the VM's external IP.
    "avanti-razorpay-key-id":     "RAZORPAY_KEY_ID",
    "avanti-razorpay-key-secret": "RAZORPAY_KEY_SECRET",
    # Mailchimp Marketing API key (mailchimp_api.py — audience read + tag push).
    # Datacenter is the '…-usXX' suffix of the key itself. Optional: without it
    # the mailing-list sync/pull is skipped. Grant the VM SA secretAccessor
    # PER-SECRET (see memory secret-manager-per-secret-iam), then ./deploy.sh.
    "avanti-mailchimp-api-key":   "MAILCHIMP_API_KEY",
    # Per-chain healthchecks.io dead-man ping URLs (read by vm/cron/guard.sh — see
    # vm/cron/README.md). OPTIONAL: with none set the cron dead-man ping is a no-op, so the
    # chains still run. To enable: create each secret + grant the VM SA secretAccessor
    # PER-SECRET (see memory secret-manager-per-secret-iam), then ./deploy.sh.
    "avanti-money-healthcheck-url":    "MONEY_HEALTHCHECK_URL",
    "avanti-checks-healthcheck-url":   "CHECKS_HEALTHCHECK_URL",
    "avanti-pipeline-healthcheck-url": "PIPELINE_HEALTHCHECK_URL",
    # Signing secret of the Stripe webhook endpoint for /give/webhook (giving.py). OPTIONAL:
    # without it the endpoint answers 503 and giving-page gifts arrive with the money chain's
    # stripe_pull instead of within seconds.
    "avanti-stripe-webhook-secret": "STRIPE_WEBHOOK_SECRET",
    # Same, for the Razorpay webhook behind /give/india/webhook (giving_india.py). OPTIONAL:
    # without it India page gifts arrive with the money chain's razorpay_pull.
    "avanti-razorpay-webhook-secret": "RAZORPAY_WEBHOOK_SECRET",
    # SANDBOX keys for testing the giving pages on staging. Only vm/run_staging.sh uses them:
    # it swaps them in for the live keys above (the giving pages refuse a live key off prod).
    # OPTIONAL: without them staging's giving pages say they need a test key.
    "avanti-stripe-test-key":              "STRIPE_TEST_API_KEY",
    "avanti-stripe-test-publishable-key":  "STRIPE_TEST_PUBLISHABLE_KEY",
    "avanti-stripe-test-webhook-secret":   "STRIPE_TEST_WEBHOOK_SECRET",
    "avanti-razorpay-test-key-id":         "RAZORPAY_TEST_KEY_ID",
    "avanti-razorpay-test-key-secret":     "RAZORPAY_TEST_KEY_SECRET",
    "avanti-razorpay-test-webhook-secret": "RAZORPAY_TEST_WEBHOOK_SECRET",
}
OPTIONAL = {"avanti-anthropic-api-key", "avanti-budget-api-token",
            "avanti-budget-read-token", "avanti-allowed-emails",
            "avanti-agent-token",
            "avanti-service-account-json",
            "avanti-razorpay-key-id", "avanti-razorpay-key-secret",
            "avanti-mailchimp-api-key",
            "avanti-money-healthcheck-url", "avanti-checks-healthcheck-url",
            "avanti-pipeline-healthcheck-url", "avanti-stripe-webhook-secret",
            "avanti-razorpay-webhook-secret",
            "avanti-stripe-test-key", "avanti-stripe-test-webhook-secret",
            "avanti-stripe-test-publishable-key",
            "avanti-razorpay-test-key-id", "avanti-razorpay-test-key-secret",
            "avanti-razorpay-test-webhook-secret"}

c = secretmanager.SecretManagerServiceClient()
for secret, env in WANT.items():
    try:
        name = f"projects/{PROJECT}/secrets/{secret}/versions/latest"
        val = c.access_secret_version(name=name).payload.data.decode()
    except Exception as e:  # noqa: BLE001
        if secret in OPTIONAL:
            continue
        sys.exit(f"[vm_secrets] required secret {secret} failed: {e}")
    # values are single-line; strip any stray newline/tab so the TSV stays clean
    val = val.replace("\n", "").replace("\r", "").replace("\t", " ")
    print(f"{env}\t{val}")
