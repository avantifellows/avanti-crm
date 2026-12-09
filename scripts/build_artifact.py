#!/usr/bin/env python3
"""Render a repo Markdown doc to a styled, theme-aware HTML page for publishing as an
Artifact. The Markdown stays source of truth: edit the .md, re-run this, republish the
SAME file path so the artifact URL (and its comment threads) survive.

  python3 scripts/build_artifact.py docs/SOME-DOC.md /tmp/out.html --title "Some Doc"

Design lives here, not in hand-patched markup (global rule 11).
"""
from __future__ import annotations

import argparse
import re
import sys

import markdown

CSS = """
:root{
  --ink:#161E27; --paper:#FBFAF6; --surface:#FFFFFF; --rule:#DAD3C6;
  --muted:#5A6572; --red:#A33A2C; --teal:#1E6B67; --wash:#F3EFE6;
}
@media (prefers-color-scheme: dark){ :root:not([data-theme="light"]){
  --ink:#E9E5DC; --paper:#12171D; --surface:#171D25; --rule:#2E3742;
  --muted:#9AA5B1; --red:#E08B7C; --teal:#63BDB5; --wash:#1B222B;
}}
:root[data-theme="dark"]{
  --ink:#E9E5DC; --paper:#12171D; --surface:#171D25; --rule:#2E3742;
  --muted:#9AA5B1; --red:#E08B7C; --teal:#63BDB5; --wash:#1B222B;
}
*{box-sizing:border-box}
body{
  background:var(--paper); color:var(--ink); margin:0;
  font-family:"Source Sans 3","Helvetica Neue",Arial,sans-serif;
  font-size:17px; line-height:1.62; -webkit-font-smoothing:antialiased;
  font-variant-numeric:tabular-nums;
}
.wrap{max-width:70ch;margin:0 auto;padding:4.5rem 1.5rem 7rem;display:flex;flex-direction:column;gap:1.35rem}
h1,h2,h3{font-family:Spectral,Georgia,serif;font-weight:600;text-wrap:balance;margin:0;line-height:1.22}
h1{font-size:2.45rem;letter-spacing:-.015em;margin-bottom:.2rem}
h2{font-size:1.5rem;margin-top:2.4rem;padding-top:1.3rem;border-top:1px solid var(--rule)}
h3{font-size:1.13rem;margin-top:1.5rem;color:var(--muted);
   font-family:"Source Sans 3",sans-serif;font-weight:600;
   text-transform:uppercase;letter-spacing:.07em;font-size:.82rem}
p,ul,ol{margin:0}
ul,ol{padding-left:1.15rem;display:flex;flex-direction:column;gap:.45rem}
li{padding-left:.2rem}
a{color:var(--teal);text-underline-offset:2px}
strong{font-weight:650}
code{font-family:"JetBrains Mono",ui-monospace,Menlo,monospace;font-size:.86em;
     background:var(--wash);padding:.12em .38em;border-radius:3px}
pre{background:var(--wash);border:1px solid var(--rule);border-radius:6px;
    padding:1rem 1.15rem;overflow-x:auto;margin:.3rem 0}
pre code{background:none;padding:0;font-size:.85rem;line-height:1.7}
.tw{overflow-x:auto;border:1px solid var(--rule);border-radius:6px;background:var(--surface)}
table{border-collapse:collapse;width:100%;font-size:.9rem}
th,td{padding:.55rem .8rem;text-align:left;border-bottom:1px solid var(--rule);vertical-align:top}
th{background:var(--wash);font-weight:650;font-size:.76rem;text-transform:uppercase;
   letter-spacing:.06em;color:var(--muted);white-space:nowrap}
tr:last-child td{border-bottom:none}
td[align="right"],th[align="right"]{text-align:right;font-variant-numeric:tabular-nums}
blockquote{margin:0;padding:.15rem 0 .15rem 1.15rem;border-left:3px solid var(--red);color:var(--muted)}
hr{border:none;border-top:1px solid var(--rule);margin:1.2rem 0}
.eyebrow{font-size:.74rem;text-transform:uppercase;letter-spacing:.14em;
         color:var(--red);font-weight:650;margin-bottom:.1rem}
:focus-visible{outline:2px solid var(--teal);outline-offset:2px}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
@media (max-width:640px){body{font-size:16px}.wrap{padding:2.75rem 1.15rem 4rem}h1{font-size:1.95rem}}
"""

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
         '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
         'family=Spectral:wght@500;600&family=Source+Sans+3:wght@400;600;650&'
         'family=JetBrains+Mono:wght@400&display=swap">')


def build(md_path: str, out_path: str, title: str | None, eyebrow: str | None) -> None:
    src = open(md_path, encoding="utf-8").read()
    html = markdown.markdown(src, extensions=["tables", "fenced_code", "attr_list", "sane_lists"])
    html = re.sub(r"<table>", '<div class="tw"><table>', html)
    html = re.sub(r"</table>", "</table></div>", html)

    if title is None:                       # first H1 wins
        m = re.search(r"^#\s+(.+)$", src, re.M)
        title = m.group(1).strip() if m else md_path.rsplit("/", 1)[-1]

    eb = f'<div class="eyebrow">{eyebrow}</div>' if eyebrow else ""
    out = (f"<title>{title}</title>{FONTS}<style>{CSS}</style>"
           f'<div class="wrap">{eb}{html}</div>')
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(out)
    print(f"{md_path} → {out_path}  ({len(out):,} bytes, title: {title!r})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("md"); ap.add_argument("out")
    ap.add_argument("--title"); ap.add_argument("--eyebrow")
    a = ap.parse_args()
    build(a.md, a.out, a.title, a.eyebrow)
