"""Avanti CRM — per-user Gmail authorization.

Each staff member runs this once on their own laptop. It:
  1. Opens your browser
  2. You sign in with your @avantifellows.org account
  3. Saves a token file (token_<your-email>.json)
  4. Prints next steps for sharing the token with the CRM admin

You are granting read-only access to your Gmail (no send, no delete, no
contacts, no calendar). You can revoke any time at
https://myaccount.google.com/permissions.

Prereqs: Python 3.9+, `pip install google-auth-oauthlib google-api-python-client`.
"""

import os
import sys

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from constants import secret_path

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def main():
    if not os.path.exists(secret_path("credentials.json")):
        sys.exit(
            "ERROR: credentials.json not found in current directory.\n"
            "Ask the CRM admin for the file (or follow SETUP_GMAIL.md to create one).\n"
        )

    print("Opening browser for sign-in...\n")
    flow = InstalledAppFlow.from_client_secrets_file(secret_path("credentials.json"), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")

    service = build("gmail", "v1", credentials=creds)
    profile = service.users().getProfile(userId="me").execute()
    email = profile["emailAddress"]
    slug = email.split("@")[0].lower().replace(".", "_")
    out_path = f"token_{slug}.json"

    with open(out_path, "w") as f:
        f.write(creds.to_json())

    print()
    print("=" * 60)
    print(f"  ✓ Authorized as: {email}")
    print(f"  ✓ Saved token to: {out_path}")
    print("=" * 60)
    print()
    print("Next steps:")
    print(f"  1. Send {out_path} to the CRM admin (Slack DM or a shared Drive)")
    print(f"  2. The admin uploads it to the bot's secure storage")
    print()
    print("To revoke at any time:")
    print("  https://myaccount.google.com/permissions")
    print("  → find 'Avanti CRM' → Remove access")


if __name__ == "__main__":
    main()
