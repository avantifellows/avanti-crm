"""
One-time OAuth flow to get initial refresh_token for QBO.
Reads ~/qb_prod_token.json (needs client_id, client_secret, realm_id, env).
Writes refresh_token back to the same file.

Usage:
    cd avanti-crm
    python3 qb/oauth_init.py
"""
import json, os, urllib.parse, urllib.request, base64

TOKEN_FILE = os.path.expanduser("~/qb_prod_token.json")

with open(TOKEN_FILE) as f:
    cfg = json.load(f)

client_id     = cfg["client_id"]
client_secret = cfg["client_secret"]
realm_id      = cfg["realm_id"]
env           = cfg.get("env", "production")

REDIRECT_URI  = "https://developer.intuit.com/v2/OAuth2Playground/RedirectUrl"
AUTH_URL      = "https://appcenter.intuit.com/connect/oauth2"
TOKEN_URL     = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
SCOPES        = "com.intuit.quickbooks.accounting"

auth_url = (
    f"{AUTH_URL}?client_id={client_id}"
    f"&redirect_uri={urllib.parse.quote(REDIRECT_URI)}"
    f"&response_type=code"
    f"&scope={urllib.parse.quote(SCOPES)}"
    f"&state=avanti"
)

print(f"""
Open this URL in your browser and authorize the app:

{auth_url}

After authorizing, Intuit will redirect to the OAuth Playground page.
Copy the "code" value from the URL bar (everything after "code=" up to "&").
""")

code = input("Paste the auth code here: ").strip()
if not code:
    raise RuntimeError("No auth code provided")

print("Exchanging code for tokens...")

creds = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
body  = urllib.parse.urlencode({
    "grant_type":   "authorization_code",
    "code":         code,
    "redirect_uri": REDIRECT_URI,
}).encode()

req = urllib.request.Request(TOKEN_URL, data=body, headers={
    "Authorization": f"Basic {creds}",
    "Accept":        "application/json",
    "Content-Type":  "application/x-www-form-urlencoded",
})

with urllib.request.urlopen(req) as r:
    tokens = json.loads(r.read())

print(f"access_token  : {tokens['access_token'][:40]}...")
print(f"refresh_token : {tokens['refresh_token'][:40]}...")

cfg["refresh_token"] = tokens["refresh_token"]
cfg["access_token"]  = tokens["access_token"]

with open(TOKEN_FILE, "w") as f:
    json.dump(cfg, f, indent=2)

print(f"\nToken bundle written to {TOKEN_FILE}")
print("Ready to run qbo_je.py / qbo_push.py / qbo_accountant.py")
