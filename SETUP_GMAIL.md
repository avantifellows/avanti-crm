# Multi-user Gmail setup (Google Workspace domain-wide delegation)

This lets one service account read every Avanti staff inbox without any
per-person OAuth flow. ~15 min, admin-only.

## Step 1 — Create a service account in Google Cloud Console

1. Go to https://console.cloud.google.com/ → select the project that already
   holds the OAuth client you created earlier (project number `<PROJECT_NUMBER>`).
2. Side panel → **IAM & Admin → Service Accounts**.
3. **+ Create service account**.
4. Name: `avanti-crm-bot`. Skip the optional "grant role" step. Click **Done**.
5. Open the newly created account → **Keys** tab → **Add Key → Create new key → JSON**.
6. A JSON file downloads. Move it into the project folder and rename it to
   exactly **`service_account.json`**:

   ```
   mv ~/Downloads/avanti-crm-bot-*.json "<OLD_DROPBOX_FOLDER>/avanti-crm/service_account.json"
   ```

7. On the service-account details page, copy the numeric **Client ID** (looks
   like `12345678901234567890`, *not* the email). You'll paste it in Step 2.

## Step 2 — Grant domain-wide delegation in Google Workspace

This step requires Workspace **super-admin** access (admin.google.com).

1. https://admin.google.com → **Security → Access and data control → API controls**.
2. Scroll to **Domain-wide delegation** → **Manage Domain Wide Delegation**.
3. **Add new** at the top.
4. **Client ID** = the numeric ID from Step 1.7.
5. **OAuth scopes** = paste exactly:

   ```
   https://www.googleapis.com/auth/gmail.readonly
   ```

6. **Authorize**. The new entry appears in the list.

## Step 3 — Verify

```bash
cd "<OLD_DROPBOX_FOLDER>/avanti-crm"
source venv/bin/activate
python gmail_pull.py --user ceo@example.org --days 7
```

You should see `data/gmail_<mailbox>_p01.json` etc. created. If you get a 403
about domain-wide delegation, the most common causes:
- Wrong scope (must be `gmail.readonly`, no trailing slash)
- Wrong client ID (the *numeric* one, not the @-email)
- Workspace requires up to ~10 minutes to propagate

## Step 4 — Run for the whole team

`team_emails.txt` is already populated. With both `service_account.json` and
the team file present, `gmail_pull.py` (no args) loops over all users and
writes per-user files into `data/`.

```bash
python gmail_pull.py            # pulls for everyone in team_emails.txt
```

## What this means

- The service-account key is effectively the same as having every team
  member's mail password. Treat it that way — don't commit, don't share.
- Each pull is read-only (the `gmail.readonly` scope can't send or delete).
- Adding/removing a staff member = edit `team_emails.txt`. No re-auth needed.
- To revoke, delete the row in the Domain-wide delegation table.

## Per-user OAuth tokens, the token store & other sessions

The live auth path is **per-user OAuth** (each staff member grants read-only
access to their *own* inbox), not the service-account delegation above. Two ways
a token gets minted:

- **Web sign-in** at `crm.avantifellows.org` (the nudge → Google consent). The
  server (`server.py` `/auth/callback`) writes the token **only to GCS**:
  `gs://$AVANTI_GCS_BUCKET/tokens/token_<slug>.json`. **It does not write a local
  file.**
- **`authorize_me.py`** locally → writes `token_<slug>.json` in the working dir.

**The pull** (`gmail_pull.py` / `EmailEngine`) finds tokens via
`email_common.discover_user_tokens`, which **first syncs `tokens/<prefix>_*.json`
down from GCS** (`sync_tokens_from_gcs`, fetching only missing/newer files), then
globs local `tokens/` + the project root. So **authorizing once in the browser
works in any session** — the puller pulls your GCS token down before running.

Gotcha this solved: `tokens/` is **gitignored**, and web sign-in writes only to
GCS — so before this, a fresh clone / other machine / git **worktree** (and any
session that authorized in the browser) saw no local token and reported
"not authorized", even though the web UI showed you authed (its check lists GCS).

**To pull email from a local session / worktree**, that shell needs GCS access:

```bash
export AVANTI_GCS_BUCKET=avantifellows-avanti-crm
gcloud auth application-default login      # needs storage.objectViewer on the bucket
python gmail_pull.py --since-last-run      # token is auto-fetched from GCS first
```

Without `AVANTI_GCS_BUCKET` the GCS sync is a **no-op** (local-only dev / staging
is unaffected). On the VM the env is set, so the nightly pull always uses the
current web-authorized tokens.

## Privacy framing for the team

When you announce the CRM bot, give them this paragraph:

> The CRM bot reads donor-related emails across our staff inboxes using a
> Google Workspace service account. Access is read-only and scoped to Gmail.
> Only emails with 3+ people on them are read — your private one-to-one mail is
> never touched. We use this to build a single picture of donor activity
> instead of asking everyone to manually forward updates. Opt-out: tell the CRM owner
> and your address comes out of `team_emails.txt`.
