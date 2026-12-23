#!/usr/bin/env python3
"""Block PII, donor data and secrets from entering this repo.

This repo is public. Real people's names, emails, phone numbers, ID numbers,
bank details, server IPs and data files must never be committed — they live in
the CRM database or in GCS. This scanner is the gate: the pre-commit hook runs
it on staged changes, CI runs it on every commit of a PR and on the whole tree.

    python scripts/pii_scan.py                  # whole tracked tree
    python scripts/pii_scan.py --staged         # what `git commit` is about to record
    python scripts/pii_scan.py --range A..B     # every commit in a range (CI)
    python scripts/pii_scan.py --refresh-names  # rebuild the local donor-name list

Worked example. A test fixture gains the line
    _add_contact(name="<a real donor>", email="<their gmail address>", phone="<their mobile>")
The scanner prints
    tests/test_x.py:12: email: pr***@gmail.com
    tests/test_x.py:12: phone-in: 982***567
    tests/test_x.py:12: name: Pr***an           (only if that donor is a CRM contact)
and exits 1, so the commit stops. The fix is fake data, never an allowlist entry:
    _add_contact(name="Test Donor", email="donor@example.com", phone="90000 00001")

Rules (each finding names its rule):
  secret      API keys, tokens, private keys, webhook URLs.
  email       any address whose domain is not a reserved example domain
              (example.com/.org/.net/.in, *.example, *.test, *.invalid, localhost)
              and is not listed under [email] in .pii-scan-allow. Under tests/ the
              domain rule is off — fixtures need lifelike domains (the code reads
              them) — and a real address is caught by the name rule instead, whose
              list also holds every address in the CRM.
  phone-in    Indian mobile numbers. 90000 xxxxx is the placeholder range and passes.
  phone-us    North-American numbers. The 555 exchange is the placeholder and passes.
  pan         Indian PAN (5 letters, 4 digits, 1 letter; 4th letter = holder type).
  aadhaar     12-digit Aadhaar numbers that pass the Verhoeff checksum.
  ifsc        Indian bank branch codes (4 letters, a zero, 6 letters or digits).
  bank-acct   9–18 digit numbers written next to "account"/"a/c"/"acct" (including
              `X_ACCT = "…"`), or after a wire memo's BEN:/ or ORG:. Placeholders pass:
              12345678901, 98765432109, 00000000000000001.
  ipv4        public IPv4 addresses (private, loopback and RFC 5737 doc ranges pass).
  name        a full name or email address of a real CRM contact, account or team
              member, or an id that spells one. Needs the local name
              list (--refresh-names, built from a CRM snapshot, kept OUTSIDE the repo
              at ~/.config/avanti-crm/pii_names.txt). Absent → this rule is skipped
              with a warning; CI never has the list.
  file        a data file (.csv .tsv .json .pdf .xlsx .xls .sqlite .db .parquet)
              outside [path] in .pii-scan-allow, or any file over 1 MB.

.pii-scan-allow holds the few vetted exceptions (role mailboxes of institutions,
the reserved test PAN, config JSON). Adding to it needs the same review as code;
it is never a way to commit a real person's data.

No third-party dependencies — runs on a bare Python 3.9+.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOW_FILE = ROOT / ".pii-scan-allow"
STAFF_PREFIX = "staff-first:"   # name-list lines holding a staff first name
NAMES_FILE = Path(os.environ.get("PII_NAMES_FILE",
                                 Path.home() / ".config/avanti-crm/pii_names.txt"))
MAX_BYTES = 1_000_000
DATA_EXT = {".csv", ".tsv", ".json", ".pdf", ".xlsx", ".xls", ".sqlite", ".db", ".parquet"}
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".gz", ".zip",
              ".woff", ".woff2", ".ttf", ".sqlite", ".db", ".parquet", ".xlsx", ".xls"}

SECRET_RES = [re.compile(p) for p in (
    r"AKIA[0-9A-Z]{16}",
    r"AIza[0-9A-Za-z_-]{35}",
    r"sk-ant-[A-Za-z0-9_-]{20,}",
    r"sk-[A-Za-z0-9]{32,}",
    r"[sr]k_live_[0-9a-zA-Z]{20,}",
    r"whsec_[0-9a-zA-Z]{20,}",
    r"rzp_live_[0-9A-Za-z]{10,}",
    r"xox[abpr]-[0-9A-Za-z-]{10,}",
    r"gh[pousr]_[0-9A-Za-z]{36}",
    r"github_pat_[0-9A-Za-z_]{40,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\"private_key_id\":\s*\"[0-9a-f]{20,}\"",
    r"[MN][A-Za-z0-9_-]{23}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}",   # Discord bot token
    r"1//0[0-9A-Za-z_-]{30,}",                                         # Google refresh token
    r"ya29\.[0-9A-Za-z_-]{20,}",
    r"GOCSPX-[0-9A-Za-z_-]{20,}",
    r"https://discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]+",
    r"https://hooks\.slack\.com/services/[A-Za-z0-9/]+",
)]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
OK_EMAIL_DOMAIN = re.compile(
    r"(?:^|\.)(?:example\.(?:com|org|net|in)|example|test|invalid|localhost)$", re.I)
PHONE_IN_RE = re.compile(r"(?<![\w.])(?:\+?91[\s-]?)?([6-9]\d{4})[\s-]?(\d{5})(?![\w.])")
PHONE_US_RE = re.compile(r"(?<![\w.])(?:\+?1[\s.-]?)?\(?([2-9]\d{2})\)?[\s.-]([2-9]\d{2})[\s.-](\d{4})(?![\w.])")
PAN_RE = re.compile(r"\b[A-Z]{3}[PCHFATBLJG][A-Z]\d{4}[A-Z]\b")
AADHAAR_RE = re.compile(r"(?<![\w.])[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?![\w.])")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
# "account no: 123…", "A/C 123…", and an assignment such as `BEN_ACCT = "123…"` (the `_`
# before the keyword and the `= "` after it are what the first version of this rule missed).
BANK_ACCT_RE = re.compile(
    r"(?i)(?:\b|_)(?:a/c|acct|account)(?:\s*(?:no|number|#))?\.?[\"']?\s*[:#=-]?\s*[\"']?(\d{9,18})\b")
# Wire-memo notation: beneficiary "BEN:/123…" and originator "ORG: 123…" account numbers.
WIRE_ACCT_RE = re.compile(r"(?i)\b(?:BEN|ORG)\s*:\s*/?\s*(\d{9,18})\b")


_ASCENDING = "1234567890" * 2


def _fake_acct(digits: str) -> bool:
    """The placeholder account numbers fixtures use: a run of ascending or descending
    digits (12345678901), or at most two distinct digits (00000000000000001)."""
    return len(set(digits)) <= 2 or digits in _ASCENDING or digits in _ASCENDING[::-1]


IPV4_RE = re.compile(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3})(?![\w.])")


def _verhoeff_ok(num: str) -> bool:
    d = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],
         [3,4,0,1,2,8,9,5,6,7],[4,0,1,2,3,9,5,6,7,8],[5,9,8,7,6,0,4,3,2,1],
         [6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],[8,7,6,5,9,3,2,1,0,4],
         [9,8,7,6,5,4,3,2,1,0]]
    p = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],
         [8,9,1,6,0,4,3,5,2,7],[9,4,5,3,1,2,6,8,7,0],[4,2,8,6,5,7,3,9,0,1],
         [2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = d[c][p[i % 8][int(ch)]]
    return c == 0


def _public_ip(ip: str) -> bool:
    o = [int(x) for x in ip.split(".")]
    if any(x > 255 for x in o):
        return False
    a, b, c, _ = o
    return not (a in (0, 10, 127) or a >= 224 or (a == 169 and b == 254)
                or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168)
                or (a, b, c) in ((192, 0, 2), (198, 51, 100), (203, 0, 113)))


def load_allow() -> dict[str, set[str]]:
    allow: dict[str, set[str]] = {}
    section = None
    if ALLOW_FILE.exists():
        for raw in ALLOW_FILE.read_text().splitlines():
            line = raw.split("  #")[0].strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1]
                continue
            allow.setdefault(section or "", set()).add(line.lower() if section != "path" else line)
    return allow


def _toks(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


class NameMatcher:
    """Find known full names in a line by token n-grams ("Acme Trust" → "acme trust").
    A set lookup per n-gram keeps 5,000 names fast; a regex alternation was minutes."""

    def __init__(self, names: set[str], allowed: set[str] = frozenset(),
                 staff_first: set[str] = frozenset()):
        self.names = names
        self.first = {n.split(" ")[0] for n in names}
        self.maxlen = max((len(n.split(" ")) for n in names), default=1)
        # Staff first names on their own ("asked by <first name>" in a comment): a first
        # name alone does not identify a donor, but on a small team it identifies a colleague.
        self.staff_first = staff_first
        # Vetted public phrases ([name] in .pii-scan-allow), longest first. Their tokens are
        # blanked before matching, so a funder's name inside a longer public name (a DAF
        # sponsor called "<Bank> Philanthropy Fund") passes while the bare funder name still
        # flags everywhere else.
        self.allowed = sorted((a.split(" ") for a in allowed if " " in a), key=len, reverse=True)

    def _strip_allowed(self, t: list[str]) -> list[str]:
        for a in self.allowed:
            k, i = len(a), 0
            while i + k <= len(t):
                if t[i:i + k] == a:
                    t[i:i + k] = [""] * k
                    i += k
                else:
                    i += 1
        return t

    def finditer(self, line: str):
        t = self._strip_allowed(_toks(line))
        for i, tok in enumerate(t):
            if tok not in self.first and tok not in self.staff_first:
                continue
            for k in range(min(self.maxlen, len(t) - i), 1, -1):
                cand = " ".join(t[i:i + k])
                if cand in self.names:
                    yield cand
                    break
            else:
                if tok in self.staff_first:
                    yield tok


def load_names(allow: dict[str, set[str]]) -> NameMatcher | None:
    if not NAMES_FILE.exists():
        return None
    # Allowlisted role mailboxes are in the CRM too (as team/contact addresses); skip them.
    skip = {" ".join(_toks(n)) for n in allow.get("name", set()) | allow.get("email", set())}
    lines = NAMES_FILE.read_text().splitlines()
    first = {ln[len(STAFF_PREFIX):].strip().lower() for ln in lines if ln.startswith(STAFF_PREFIX)}
    names = {" ".join(_toks(n)) for n in lines if not n.startswith(STAFF_PREFIX)}
    names = {n for n in names if " " in n and n not in skip}
    first -= skip
    return NameMatcher(names, skip, first) if names or first else None


def mask(s: str) -> str:
    s = s.strip()
    return s if len(s) <= 5 else f"{s[:2]}***{s[-3:]}"


def scan_text(text: str, allow: dict[str, set[str]], names_re: "NameMatcher | None",
              fixture: bool = False):
    """Yield (line_no, rule, matched_text) for every finding in `text`. `fixture` (a file
    under tests/) turns the email domain rule off; real addresses still hit the name rule."""
    ok_email = allow.get("email", set())
    ok_lit = allow.get("literal", set())
    for n, line in enumerate(text.splitlines(), 1):
        if len(line) > 5000:          # minified/blob line: secrets only
            for r in SECRET_RES:
                for m in r.finditer(line):
                    yield n, "secret", m.group(0)
            continue
        for r in SECRET_RES:
            for m in r.finditer(line):
                yield n, "secret", m.group(0)
        for m in ([] if fixture else EMAIL_RE.finditer(line)):
            addr, dom = m.group(0).lower(), m.group(1).lower()
            if not OK_EMAIL_DOMAIN.search(dom) and addr not in ok_email and f"*@{dom}" not in ok_email:
                yield n, "email", m.group(0)
        for m in PHONE_IN_RE.finditer(line):
            if m.group(1) != "90000" and m.group(0).strip().lower() not in ok_lit:
                yield n, "phone-in", m.group(0)
        for m in PHONE_US_RE.finditer(line):
            if m.group(2) != "555" and m.group(0).strip().lower() not in ok_lit:
                yield n, "phone-us", m.group(0)
        for m in PAN_RE.finditer(line):
            if m.group(0).lower() not in ok_lit:
                yield n, "pan", m.group(0)
        for m in AADHAAR_RE.finditer(line):
            digits = re.sub(r"\D", "", m.group(0))
            if _verhoeff_ok(digits) and m.group(0).lower() not in ok_lit:
                yield n, "aadhaar", m.group(0)
        for m in IFSC_RE.finditer(line):
            if m.group(0).lower() not in ok_lit:
                yield n, "ifsc", m.group(0)
        for rx in (BANK_ACCT_RE, WIRE_ACCT_RE):
            for m in rx.finditer(line):
                if not _fake_acct(m.group(1)) and m.group(1) not in ok_lit:
                    yield n, "bank-acct", m.group(1)
        for m in IPV4_RE.finditer(line):
            if _public_ip(m.group(1)) and m.group(1) not in ok_lit:
                yield n, "ipv4", m.group(1)
        if names_re:
            for hit in names_re.finditer(line):
                yield n, "name", hit


def file_rule(path: str, size: int, allow: dict[str, set[str]]):
    ok_paths = allow.get("path", set())
    if any(fnmatch.fnmatch(path, g) for g in ok_paths):
        return None
    if Path(path).suffix.lower() in DATA_EXT:
        return f"data file ({Path(path).suffix}) — data lives in the CRM DB or GCS"
    if size > MAX_BYTES:
        return f"{size:,} bytes > 1 MB"
    return None


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True,
                          capture_output=True, text=True, errors="replace").stdout


def scan_tree(allow, names_re):
    for path in git("ls-files", "-z").split("\0"):
        if not path or not (ROOT / path).is_file():
            continue
        p = ROOT / path
        why = file_rule(path, p.stat().st_size, allow)
        if why:
            yield path, 0, "file", why
        if p.suffix.lower() in BINARY_EXT:
            continue
        for n, rule, hit in scan_text(p.read_text(errors="replace"), allow, _names_for(path, names_re), _fixture(path)):
            yield path, n, rule, hit


def _fixture(path: str) -> bool:
    return path.startswith("tests/")


def _names_for(path: str, names_re):
    """The allowlist names public organisations that share words with CRM records (a DAF
    sponsor's longer name contains a funder's shorter one), so it is exempt from the name
    rule only. Every other rule still applies to it, and every line needs a reason."""
    return None if path == ALLOW_FILE.name else names_re


def scan_diff(diff: str, allow, names_re, label=""):
    """Scan only the added lines of a unified diff (staged changes or a commit range)."""
    path, line_no, commit = None, 0, label
    for raw in diff.splitlines():
        if raw.startswith("commit ") and len(raw) == 47:
            commit = raw[7:15]
        elif raw.startswith("+++ "):
            path = None if raw[4:] == "/dev/null" else raw[6:]
        elif raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            line_no = int(m.group(1)) - 1 if m else 0
        elif path and raw.startswith("+"):
            line_no += 1
            if Path(path).suffix.lower() in BINARY_EXT:
                continue
            for _, rule, hit in scan_text(raw[1:], allow, _names_for(path, names_re), _fixture(path)):
                yield f"{commit + ':' if commit else ''}{path}", line_no, rule, hit
        elif path and not raw.startswith("-"):
            line_no += 1


def scan_files_changed(name_status: str, allow, sizes: dict[str, int]):
    for line in name_status.splitlines():
        parts = line.split("\t")
        if len(parts) < 2 or parts[0].startswith("D"):
            continue
        path = parts[-1]
        why = file_rule(path, sizes.get(path, 0), allow)
        if why:
            yield path, 0, "file", why


def staged_sizes() -> dict[str, int]:
    out = {}
    for line in git("ls-files", "-s").splitlines():
        meta, path = line.split("\t", 1)
        sha = meta.split()[1]
        out[path] = int(git("cat-file", "-s", sha).strip() or 0)
    return out


def range_sizes(rng: str) -> dict[str, int]:
    out = {}
    tip = rng.split("..")[-1] or "HEAD"
    for line in git("ls-tree", "-r", "-l", tip).splitlines():
        meta, path = line.split("\t", 1)
        size = meta.split()[3]
        out[path] = int(size) if size.isdigit() else 0
    return out


def refresh_names(db_path: Path) -> int:
    """Add the names, name-like ids and email addresses the CRM holds to NAMES_FILE
    (outside the repo). The list only grows; delete the file to start over."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    names = set()
    for (n,) in con.execute("SELECT full_name FROM contacts UNION SELECT account_name FROM accounts UNION SELECT legal_name FROM accounts"):
        n = re.sub(r"\s+", " ", (n or "")).strip()
        toks = n.split(" ")
        # A full name: two or more words, each at least 2 letters — single words
        # ("Google", "Anonymous") would flag ordinary code.
        if len(toks) >= 2 and all(len(re.sub(r"\W", "", t)) >= 2 for t in toks) and len(n) >= 7:
            names.add(n)
    # Record ids that spell a donor's name (ACC-ACMETRUST, C-EVT-JANEDOEACME, grant
    # codes like XYZ-FY2526). Random hex ids (ACC-0946d0ff) carry no name and are skipped.
    for (i,) in con.execute("SELECT account_id FROM accounts UNION SELECT contact_id FROM contacts "
                            "UNION SELECT grant_id FROM grants"):
        i = (i or "").strip()
        if len(i) >= 6 and not re.fullmatch(r"[A-Z]+-[0-9a-f]{8}", i):
            names.add(i)
    # Every address the CRM holds. Tokenised like a name ("asha.rao@example.org" → asha
    # rao example org), so a fixture that pastes a real address is caught wherever it sits.
    for q in ("SELECT primary_email, other_emails FROM contacts",
              "SELECT email, other_emails FROM team"):
        try:
            rows = con.execute(q).fetchall()
        except sqlite3.OperationalError:
            continue
        for row in rows:
            for cell in row:
                names.update(m.group(0).lower() for m in EMAIL_RE.finditer(cell or ""))
    # Staff first names, matched as single words (see NameMatcher.staff_first).
    try:
        for (n,) in con.execute("SELECT name FROM team"):
            t = _toks(n or "")
            if t and len(t[0]) >= 3 and t[0].isalpha():
                names.add(STAFF_PREFIX + t[0])
    except sqlite3.OperationalError:
        pass
    # Union with the existing list: a record merged away or deleted since the last refresh
    # still names a real person, and its name may still sit in old fixtures or docs.
    if NAMES_FILE.exists():
        names.update(n for n in NAMES_FILE.read_text().splitlines() if n.strip())
    NAMES_FILE.parent.mkdir(parents=True, exist_ok=True)
    NAMES_FILE.write_text("\n".join(sorted(names)) + "\n")
    os.chmod(NAMES_FILE, 0o600)
    return len(names)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--staged", action="store_true", help="scan staged changes (pre-commit)")
    g.add_argument("--range", help="scan every commit in A..B (CI)")
    g.add_argument("--refresh-names", nargs="?", const=str(ROOT / "data/local/crm.sqlite"),
                   metavar="SQLITE", help="rebuild the local name list from a CRM snapshot")
    ap.add_argument("--summary", action="store_true", help="print counts per rule only")
    ap.add_argument("--no-names", action="store_true", help="skip the name rule")
    args = ap.parse_args()

    if args.refresh_names:
        n = refresh_names(Path(args.refresh_names))
        print(f"wrote {n} names to {NAMES_FILE}")
        return 0

    allow = load_allow()
    names_re = None if args.no_names else load_names(allow)
    if names_re is None and not args.no_names:
        print("pii_scan: no local name list — name rule skipped "
              "(run --refresh-names against a CRM snapshot).", file=sys.stderr)

    if args.staged:
        findings = list(scan_diff(git("diff", "--cached", "-U0", "--no-color"), allow, names_re))
        findings += scan_files_changed(git("diff", "--cached", "--name-status"), allow, staged_sizes())
    elif args.range:
        findings = list(scan_diff(git("log", "-p", "-U0", "--no-color", "--format=commit %H",
                                      args.range), allow, names_re))
        findings += scan_files_changed(git("diff", "--name-status", args.range), allow,
                                       range_sizes(args.range))
    else:
        findings = list(scan_tree(allow, names_re))

    if args.summary:
        counts: dict[str, int] = {}
        for f in findings:
            counts[f[2]] = counts.get(f[2], 0) + 1
        for rule, c in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"{c:6d}  {rule}")
    else:
        for path, n, rule, hit in findings:
            shown = hit if rule == "file" else mask(hit)
            print(f"{path}:{n}: {rule}: {shown}")
    if findings:
        print(f"\npii_scan: {len(findings)} finding(s). Replace real data with fake data "
              "(see CLAUDE.md 'PUBLIC REPO: NO PII, EVER'); do not bypass.", file=sys.stderr)
        return 1
    print("pii_scan: clean.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
