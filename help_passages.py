"""Which parts of the help pages the in-app assistant reads to answer a question.

The assistant used to get the first 2,500 characters of its four best pages, so anything further
down did not exist for it: 48 of 73 pages are longer than that (Dec 2026), and it told a user that a
warning on the Bank Recon page wasn't there. `context` instead gives it:
  1. the opening of each page the semantic search picked (what it had before, shorter), and
  2. the passages that best match the question's words, from EVERY page. The semantic search
     embeds only the start of a page, so it can miss the page an answer sits deep inside.

Ranking is BM25 over passages (a paragraph or list, with its heading): no model call, no index to
keep. Pure functions over the `pages` dict of server.getHelp; server.helpChat is the caller.

Worked example
  context(pages, ["bank"], "which receipt type for a widget credit?")
  → ("## Bank Recon (page:bank)\\n<opening>\\n…\\n### Widgets\\nCheck the receipt type…", [bank page])
"""
from __future__ import annotations

import math
import re
from collections import Counter

MAX_CONTEXT = 12000      # characters given to the model, all pages together (was 4 × 2,500)
OPENING = 1000           # of each semantically chosen page
MAX_PASSAGE = 1400
TOP_PAGES = 4
FLOOR = 0.4              # passages scoring under this share of the best one are padding: left out
# What's new is a 170,000-character history: its old entries describe the app as it was, and by
# sheer size it would crowd out the page that says how things work now.
PAGE_WEIGHT = {"whats-new": 0.5}
_STOP = set("a an and are as at be but by can do does for from get how i if in into is it its me my "
            "of on or so that the their them then there they this to was we what when where which "
            "who why will with you your".split())


def words(text: str) -> list[str]:
    """Lower-case words without stop words; a plural matches its singular."""
    out = []
    for w in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if w in _STOP or len(w) < 2:
            continue
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def split(body: str) -> list[tuple[str, str]]:
    """A page as (heading, passage) pairs in page order. Blocks are kept whole and joined while
    they fit; a block that starts with bold text opens a new passage (the pages use it as a
    run-in heading), and a list stays with the paragraph that introduces it."""
    out: list[tuple[str, str]] = []
    heading, cur = "", ""

    def flush():
        nonlocal cur
        text = cur.strip()
        while len(text) > MAX_PASSAGE:              # one huge paragraph: cut at a line or a space
            cut = max(text.rfind("\n", 0, MAX_PASSAGE), text.rfind(" ", 0, MAX_PASSAGE))
            cut = cut if cut > 0 else MAX_PASSAGE
            out.append((heading, text[:cut].strip()))
            text = text[cut:].strip()
        if text:
            out.append((heading, text))
        cur = ""

    for block in re.split(r"\n\s*\n", body or ""):
        block = block.strip("\n")
        m = re.match(r"#{1,6}\s+(.+)", block)
        if m:
            flush()
            heading = m.group(1).strip()
            block = block[m.end():].strip("\n")
        if not block.strip():
            continue
        if cur and (block.startswith("**") or len(cur) + len(block) + 2 > MAX_PASSAGE):
            flush()
        cur = f"{cur}\n\n{block}" if cur else block
    flush()
    return out


def rank(pages: dict, question: str) -> list[tuple[float, str, int, str, str]]:
    """Every passage that shares a word with the question, best first:
    (score, slug, position on the page, heading, text)."""
    q = set(words(question))
    docs = []
    for slug, p in pages.items():
        for i, (heading, text) in enumerate(split(p.get("body") or "")):
            docs.append((slug, i, heading, text, Counter(words(f"{p.get('title')} {heading} {text}"))))
    if not q or not docs:
        return []
    avg = sum(sum(d[4].values()) for d in docs) / len(docs) or 1
    df = {w: sum(1 for d in docs if w in d[4]) for w in q}
    out = []
    for slug, i, heading, text, tf in docs:
        norm = 1.2 * (0.5 + 0.5 * sum(tf.values()) / avg)
        score = sum(math.log(1 + (len(docs) - df[w] + 0.5) / (df[w] + 0.5)) * tf[w] * 2.2 / (tf[w] + norm)
                    for w in q if tf[w])
        if score > 0:
            out.append((score * PAGE_WEIGHT.get(slug, 1.0), slug, i, heading, text))
    return sorted(out, key=lambda r: (-r[0], r[1], r[2]))


def context(pages: dict, slugs: list[str], question: str) -> tuple[str, list[dict]]:
    """(help text for the prompt, the pages it came from). `slugs` is the semantic search's
    order, [] when embeddings are off: then the best-matching passages choose the pages."""
    ranked = rank(pages, question)
    chosen = [s for s in slugs if s in pages][:TOP_PAGES]
    if not chosen:
        chosen = list(dict.fromkeys(r[1] for r in ranked))[:TOP_PAGES]
    parts = {s: split(pages[s].get("body") or "") for s in chosen}
    picked: dict[str, set[int]] = {s: set() for s in chosen}
    size = 0
    for s in chosen:
        opening = 0
        for i, (_h, text) in enumerate(parts[s]):
            if i and opening + len(text) > OPENING:
                break
            picked[s].add(i)
            opening += len(text)
        size += opening
    for score, slug, i, _h, text in ranked:
        if score < FLOOR * ranked[0][0]:
            break
        if i in picked.get(slug, ()) or size + len(text) > MAX_CONTEXT:
            continue
        if slug not in parts:
            parts[slug] = split(pages[slug].get("body") or "")
        picked.setdefault(slug, set()).add(i)
        size += len(text)
    out = []
    for slug, idx in picked.items():
        # The slug is there so the model links to a page that exists; given the title alone it
        # made slugs up.
        lines, last, shown = [f"## {pages[slug].get('title')} (page:{slug})"], -1, ""
        for i in sorted(idx):
            heading, text = parts[slug][i]
            if i > last + 1:
                lines.append("…")
            if heading and heading != shown and heading != pages[slug].get("title"):
                lines.append(f"### {heading}")
            shown = heading
            lines.append(text)
            last = i
        out.append("\n".join(lines))
    return "\n\n".join(out), [pages[s] for s in picked]
