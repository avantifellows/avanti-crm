"""Public Privacy Policy + Terms of Use pages, per legal entity.

Two entities → four pages, served (login-gate-exempt) at:
    /privacy/usa    /terms/usa      — Avanti Fellows USA (US 501(c)(3))
    /privacy/india  /terms/india    — Avanti Fellows (Indian charitable trust)
plus an index at /legal (and /privacy, /terms → the index).

Stable public URLs are needed for Stripe Financial Connections (which requires a
published privacy policy — use /privacy/usa, the AF USA Stripe account) and are
good practice for an org that processes donor + financial data.

NOT LEGAL ADVICE. Have counsel review before relying on these. The facts that
can't be inferred live in ENTITIES below — fill them in (one place). Anything
still in [brackets] is an unconfirmed placeholder.
"""

EFFECTIVE = "January 1, 2026"

# ── Fill these in, then redeploy. Everything [bracketed] is a TODO. ──────────
ENTITIES = {
    "usa": {
        "name": "Avanti Fellows USA",
        "short": "Avanti Fellows USA",
        "kind": "a United States 501(c)(3) nonprofit organization",
        "reg": "EIN 27-3567586",
        "address": "38350 Fremont Blvd #203, Fremont, CA 94536, United States",
        "contact_email": "contact@avantifellowsusa.org",
        # Principal office is in California; state of incorporation not published — confirm.
        "jurisdiction": "the State of California, United States",
        "dp_law": "applicable United States privacy laws",
        "tax_note": "United States tax-deductible donation receipts",
        "financial_connections": True,   # AF USA connects its own Chase via Stripe FC
        "processors": ("Stripe (payments and bank connections)",
                       "donation platforms such as Donorbox, Benevity, and donor-advised-fund providers",
                       "Google (email, calendar, contacts, cloud hosting, and AI processing)",
                       "Intuit QuickBooks (accounting)"),
    },
    "india": {
        "name": "Avanti Fellows",
        "short": "Avanti Fellows",
        "kind": "a charitable trust registered in India",
        "reg": "PAN AACTA7882Q; registered under Sections 12A and 80G of the Income-tax Act, 1961; FCRA-registered",
        "address": "-2/73, Second Floor, Safdarjung Enclave, New Delhi – 110029, India",
        "contact_email": "contact@avantifellows.org",
        "jurisdiction": "India, subject to the courts at New Delhi",
        "dp_law": "the Digital Personal Data Protection Act, 2023 and other applicable Indian law",
        "tax_note": "Indian tax receipts (e.g. 80G), where applicable",
        "financial_connections": False,  # India uses Razorpay/UPI/bank rails, not Stripe FC
        "processors": ("Razorpay and other payment gateways",
                       "Google (email, calendar, contacts, cloud hosting, and AI processing)",
                       "our accounting and banking providers"),
    },
}

_STYLE = """
:root{color-scheme:light dark}
*{box-sizing:border-box}
body{margin:0;font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
     color:#1f2933;background:#fff}
@media(prefers-color-scheme:dark){body{color:#e6e8eb;background:#0f1115}}
.wrap{max-width:760px;margin:0 auto;padding:48px 22px 80px}
.brand{font-weight:700;color:#0f766e;letter-spacing:.02em;font-size:14px;text-transform:uppercase}
@media(prefers-color-scheme:dark){.brand{color:#5eead4}}
h1{font-size:30px;line-height:1.2;margin:.3em 0 .1em}
.eff{color:#6b7280;font-size:14px;margin-bottom:2em}
h2{font-size:19px;margin:1.8em 0 .4em}
h3{font-size:16px;margin:1.2em 0 .3em}
p,li{margin:.5em 0}
ul{padding-left:1.3em}
a{color:#0f766e}
@media(prefers-color-scheme:dark){a{color:#5eead4}}
.note{background:#f3f4f6;border-left:3px solid #0f766e;padding:12px 16px;border-radius:6px;font-size:14px;margin:1.4em 0}
@media(prefers-color-scheme:dark){.note{background:#1a1d23}}
.foot{margin-top:3em;padding-top:1.4em;border-top:1px solid #e5e7eb;color:#6b7280;font-size:13px}
@media(prefers-color-scheme:dark){.foot{border-color:#2a2f37}}
.nav a{margin-right:1em;font-size:14px}
.card{display:block;border:1px solid #e5e7eb;border-radius:10px;padding:16px 18px;margin:12px 0;text-decoration:none;color:inherit}
.card:hover{border-color:#0f766e}
@media(prefers-color-scheme:dark){.card{border-color:#2a2f37}}
"""


def _valid(entity: str) -> bool:
    return entity in ENTITIES


def _wrap(title: str, ek: str, body_html: str) -> str:
    e = ENTITIES[ek]
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="index,follow">
<title>{title} · {e['short']}</title><style>{_STYLE}</style></head>
<body><div class="wrap">
<div class="brand">{e['short']}</div>
<h1>{title}</h1>
<div class="eff">Effective {EFFECTIVE}</div>
{body_html}
<div class="foot"><div class="nav">
<a href="/privacy/{ek}">Privacy Policy</a><a href="/terms/{ek}">Terms of Use</a><a href="/legal">All policies</a>
</div>{e['name']} · {e['reg']} · {e['address']} · <a href="mailto:{e['contact_email']}">{e['contact_email']}</a></div>
</div></body></html>"""


def privacy_html(ek: str) -> str:
    e = ENTITIES[ek]
    procs = "".join(f"<li>{p}</li>" for p in e["processors"])
    if e["financial_connections"]:
        fin = (f"<li><b>Bank &amp; financial-account information</b> — we use "
               f"<b>Stripe Financial Connections</b> to let {e['short']} securely connect "
               f"<em>its own</em> bank account(s) so bank transactions (e.g. deposits) flow into our "
               f"finance records automatically. Where a connection is authorized, we may receive "
               f"account and transaction details (amounts, dates, descriptions) from the financial "
               f"institution via Stripe. Stripe's handling of this data is also governed by "
               f"<a href=\"https://stripe.com/privacy\" rel=\"noopener\">Stripe's Privacy Policy</a>.</li>")
    else:
        fin = ("<li><b>Payment &amp; bank information</b> — when you donate by card, UPI, netbanking, "
               "cheque, or bank transfer, our payment gateways and bank share the transaction details "
               "needed to record and acknowledge your gift.</li>")
    body = f"""
<p>{e['name']} ("{e['short']}", "we", "us"), {e['kind']} ({e['reg']}), runs education programs and,
as a nonprofit, accepts and stewards donations. This policy explains what personal
information we collect, how we use and share it, and the choices you have. It applies
to our supporters, donors, partners, and contacts whose information we process —
including through our internal fundraising and finance system (this application).</p>

<h2>1. Information we collect</h2>
<h3>Information you give us</h3>
<ul>
<li><b>Contact &amp; relationship data</b> — name, email, phone, organization, title, and notes about our interactions with you.</li>
<li><b>Donation data</b> — amount, date, method, and related correspondence when you give, pledge, or grant.</li>
</ul>
<h3>Information from third parties</h3>
<ul>
<li><b>Payment processors</b> — when you donate, our processors share transaction details so we can record and acknowledge your gift and issue {e['tax_note']}.</li>
{fin}
</ul>
<h3>Information collected automatically</h3>
<ul>
<li><b>Usage &amp; device data</b> for authorized staff who log into this application (sign-in identity, basic logs) to operate and secure the system.</li>
</ul>

<h2>2. How we use information</h2>
<ul>
<li>Record, acknowledge, and issue receipts for donations, and comply with tax and accounting requirements.</li>
<li>Manage relationships with donors, partners, and contacts, and communicate about our work.</li>
<li>Reconcile finances, prevent errors and fraud, and maintain accurate books.</li>
<li>Operate, secure, and improve our systems.</li>
</ul>

<h2>3. How we share information</h2>
<p>We do <b>not</b> sell your personal information. We share it only:</p>
<ul>
<li><b>With service providers</b> who process data on our behalf under appropriate safeguards — for example {"; ".join(e["processors"])}.</li>
<li><b>For legal reasons</b> — to comply with law, respond to lawful requests, or protect the rights, safety, and property of {e['short']}, our community, or others.</li>
<li><b>In organizational changes</b> — e.g. a merger or restructuring, consistent with this policy.</li>
</ul>

<h2>4. Data retention</h2>
<p>We keep personal and donation information for as long as needed to run our programs,
maintain donor and financial records, and meet legal, tax, and audit obligations, after
which we delete or de-identify it.</p>

<h2>5. Security</h2>
<p>We use technical and organizational measures to protect personal information, including
access controls and encryption in transit, and store data with reputable cloud providers.
No system is perfectly secure, but we work to protect your information and limit access to
those who need it.</p>

<h2>6. Your rights</h2>
<p>You may ask us to access, correct, or delete your personal information, or to stop
contacting you, by writing to <a href="mailto:{e['contact_email']}">{e['contact_email']}</a>.
You may have additional rights under {e['dp_law']}; we will honor those rights as required.</p>

<h2>7. International transfers</h2>
<p>{e['short']} works with Avanti Fellows' programs across India and the United States, and
our service providers may process data in other countries. Where information is transferred
across borders, we take steps to protect it consistent with this policy and applicable law.</p>

<h2>8. Children</h2>
<p>This application is an internal tool for authorized staff and is not directed to children.
Our work with students is governed by our program safeguards, including our
<a href="https://cdn.prod.website-files.com/685d2cfb8c6f37becd630099/68d4265821c95a7f4ced0061_AF%2B_%2BChild%2BProtection%2BPolicy%2B-%2B2024.pdf" rel="noopener">Child Protection Policy</a>.</p>

<h2>9. Changes</h2>
<p>We may update this policy from time to time. Material changes will be reflected by a new
effective date above.</p>

<h2>10. Contact us</h2>
<p>Questions about this policy or your information: <a href="mailto:{e['contact_email']}">{e['contact_email']}</a>,
or {e['name']}, {e['address']}.</p>

<div class="note">This policy is provided for transparency and to meet our service providers'
requirements. It is not legal advice; {e['short']} may revise it as our practices or the law change.</div>
"""
    return _wrap("Privacy Policy", ek, body)


def terms_html(ek: str) -> str:
    e = ENTITIES[ek]
    body = f"""
<p>These Terms of Use ("Terms") govern access to and use of this application and its related
pages operated by {e['name']} ("{e['short']}"), {e['kind']} ({e['reg']}). By accessing the
application you agree to these Terms.</p>

<h2>1. Authorized use only</h2>
<p>This application is a private, internal system for {e['short']}'s authorized staff and
representatives. Access requires valid credentials granted by {e['short']}. Do not attempt to
access, use, or interfere with the application without authorization. You are responsible for
the confidentiality of your credentials and for activity under your account.</p>

<h2>2. Acceptable use</h2>
<ul>
<li>Use the application only for {e['short']}'s legitimate purposes.</li>
<li>Do not misuse, disrupt, reverse-engineer, or attempt to gain unauthorized access to the application or its data.</li>
<li>Handle the personal and financial information in the system responsibly and in line with our <a href="/privacy/{ek}">Privacy Policy</a> and internal policies.</li>
</ul>

<h2>3. Intellectual property</h2>
<p>The application, its content, and its software are owned by {e['short']} or its licensors and
are protected by applicable laws. No rights are granted except the limited right to use the
application as authorized.</p>

<h2>4. Third-party services</h2>
<p>The application integrates third-party services (for example, Stripe, Google, and Intuit
QuickBooks). Your use of those services through the application may also be subject to their
terms and policies.</p>

<h2>5. Disclaimers</h2>
<p>The application is provided "as is" and "as available," without warranties of any kind,
express or implied, including fitness for a particular purpose, accuracy, or non-infringement,
to the fullest extent permitted by law.</p>

<h2>6. Limitation of liability</h2>
<p>To the fullest extent permitted by law, {e['short']} will not be liable for any indirect,
incidental, special, consequential, or punitive damages, or any loss of data, arising from or
related to use of the application.</p>

<h2>7. Termination</h2>
<p>We may suspend or revoke access at any time, including for violation of these Terms or for
security reasons.</p>

<h2>8. Governing law</h2>
<p>These Terms are governed by the laws of {e['jurisdiction']}, without regard to conflict-of-laws rules.</p>

<h2>9. Changes</h2>
<p>We may update these Terms from time to time; the effective date above reflects the latest
version. Continued use after changes constitutes acceptance.</p>

<h2>10. Contact</h2>
<p>{e['name']}, {e['address']} · <a href="mailto:{e['contact_email']}">{e['contact_email']}</a>.</p>

<div class="note">These Terms are not legal advice and may be revised. Consult counsel for your
specific circumstances.</div>
"""
    return _wrap("Terms of Use", ek, body)


def index_html() -> str:
    cards = ""
    for ek, e in ENTITIES.items():
        cards += (f'<a class="card" href="/privacy/{ek}"><b>{e["short"]}</b> — Privacy Policy</a>'
                  f'<a class="card" href="/terms/{ek}"><b>{e["short"]}</b> — Terms of Use</a>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Legal · Avanti Fellows</title><style>{_STYLE}</style></head>
<body><div class="wrap"><div class="brand">Avanti Fellows</div>
<h1>Policies</h1><div class="eff">Effective {EFFECTIVE}</div>{cards}</div></body></html>"""
