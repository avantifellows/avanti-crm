"""Duplicate donor FILES — detection, and marking via the existing file-level tags.

The CRM itself holds no duplicate rows (one row per immutable Drive `file_id`); the
duplication is in Drive, where the same document was filed several times. This module
finds those Drive duplicates and records the disposition **in the CRM only** — it never
mutates Drive. Marking writes the two fields the Donor Files view already edits inline:

    review_status = "Duplicate — delete"  (the copies)  /  "Keep (canonical)" (the keeper)
    tag           = "dup-of:<keeper file_id>"

so the existing Review filter hides marked copies from the Needs-review queue.

Tiers, and why the distinction matters (rules agreed with the CRM owner on 2026-07-30 against
one insurer-donor's set, which is the reference case):

  exact-path      same donor, byte-identical `orig_path` — the same filename twice in the
                  same folder. Drive allows it, humans never mean it. → mark the copies.
  numeric-suffix  names identical after stripping a trailing " (n)". → mark the suffixed
                  ones. Deliberately folder-independent: the suffix is a download
                  artifact, not a version.
  copy-marked     "Copy of X" living beside "X" IN THE SAME FOLDER. → mark the copy.
                  A "Copy of" in a *different* folder is only flagged for review — e.g.
                  `Copy of AF036 2023-24.pdf` is an 80G receipt filed under a second
                  grant year, which may well be deliberate.
  format-pair     same stem, different extension (.docx + .pdf) — a draft and its signed
                  PDF. NEVER a duplicate; deleting either loses something. If the pair is
                  split across folders we emit a *move* suggestion (co-locate them) for a
                  human to action; this module does not move anything.
  same-name       same name in a different year or project folder. NEVER auto-marked —
                  the false positives are real documents. One donor has
                  `Grant request letter_Scholarship project.docx` in Year 4, 5 AND 6 (three
                  years' letters) and `NGO Name_CSR Project Proposal_FY2025_26_Acme Ins.pptx`
                  under both `Maharashtra - Coaching` and `Nagaland - Coaching` (two
                  different proposals). These get a grant/FY tag suggestion instead.

Images are excluded from the document queue entirely (they are 1,445 of 6,695 rows
table-wide, mostly student photos duplicated across school-visit subfolders) and reported
separately by `photo_report`.
"""

from __future__ import annotations

import collections
import re

import webdb

STATUS_DUP = "Duplicate — delete"
STATUS_KEEP = "Keep (canonical)"
TAG_PREFIX = "dup-of:"

# Placeholders the classifier writes when it cannot resolve a grant — treated as "no grant"
# when ranking which row in a group is the best-tagged keeper.
_NO_GRANT = {"", "?NEEDS-GRANT?", "?NO-GRANT-IN-CRM?", "(donor-level)"}

_EXT_RE = re.compile(
    r"\.(pdf|docx?|xlsx?|pptx?|ppt|jpe?g|png|gif|heic|csv|txt|zip|mp4|mov|mp3)$", re.I)
_NUM_SUFFIX_RE = re.compile(r"\s*\((\d+)\)(?=(\.[A-Za-z0-9]+)?$)")
_COPY_PREFIX_RE = re.compile(r"^copy of\s+", re.I)
_COPY_SUFFIX_RE = re.compile(r"\s*-\s*copy\s*$", re.I)
# OS/editor droppings that should never have been indexed at all.
_JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini", "Icon\r", ""}


def _ext(name: str) -> str:
    m = _EXT_RE.search(name or "")
    return m.group(1).lower() if m else ""


def _folder(path: str) -> str:
    return (path or "").rsplit("/", 1)[0]


def _strip_ext(name: str) -> str:
    return _EXT_RE.sub("", (name or "").strip())


def _strip_copy_markers(stem: str) -> str:
    s = _NUM_SUFFIX_RE.sub("", stem)
    s = _COPY_PREFIX_RE.sub("", s)
    return _COPY_SUFFIX_RE.sub("", s).strip()


def group_key(name: str) -> str:
    """Conservative grouping key: extension, "Copy of" prefix, " (n)" suffix and case
    removed — nothing else. Punctuation is deliberately NOT normalized away here (unlike
    the search normalizer), because two files whose names differ by punctuation are not
    reliably the same document."""
    return _strip_copy_markers(_strip_ext(name)).lower()


def is_image(row: dict) -> bool:
    return (row.get("mime") or "").startswith("image/") or _ext(row.get("name") or "") in (
        "jpg", "jpeg", "png", "gif", "heic")


def is_junk(row: dict) -> bool:
    name = (row.get("name") or "").strip()
    return name in _JUNK_NAMES or name.startswith("~$")


def _is_copy_named(name: str) -> bool:
    return bool(_COPY_PREFIX_RE.match(name or "") or _COPY_SUFFIX_RE.search(name or "")
                or _NUM_SUFFIX_RE.search(_strip_ext(name or "")))


def _keeper_rank(row: dict) -> tuple:
    """Sort key — lowest wins the keeper slot. An already-marked copy is never promoted to
    keeper (else a re-run after someone reclassifies a row could crown a "Duplicate — delete"
    row and point live files at it). Then richest CRM tagging (a real grant, an FY, a type),
    then a name that isn't marked as a copy, then the shallowest path, then file_id so the
    choice is deterministic across runs."""
    grant = (row.get("grant_id") or "").strip()
    return (
        1 if (row.get("review_status") or "").strip() == STATUS_DUP else 0,
        0 if grant not in _NO_GRANT else 1,
        0 if (row.get("fy") or "").strip() else 1,
        0 if (row.get("type_section") or "").strip() else 1,
        1 if _is_copy_named(row.get("name") or "") else 0,
        (row.get("orig_path") or "").count("/"),
        row.get("file_id") or "",
    )


def _inheritable(keeper: dict, members: list[dict]) -> dict:
    """Metadata the keeper should absorb from its copies before they are marked (D9): fill
    only what the keeper is MISSING, never overwrite a value it already has. Without this,
    marking can bury the only row that carried the right grant — e.g. in one donor's pair
    `Copy of ACME CSR Grant Agreement_Scholarships_1 Nov 2021` the copy is ?NEEDS-GRANT?
    while the original is ACM-SCH, and elsewhere the two rows disagree on FY."""
    out: dict = {}
    for field, blanks in (("grant_id", _NO_GRANT), ("fy", {""}),
                          ("type_section", {""}), ("sub_type", {""})):
        cur = (keeper.get(field) or "").strip()
        if cur not in blanks:
            continue
        for m in members:
            if m is keeper:
                continue
            val = (m.get(field) or "").strip()
            if val not in blanks:
                out[field] = val
                break
    return out


def _classify(keeper: dict, other: dict, members: list[dict]) -> tuple[str, str]:
    """(action, tier) for one non-keeper row. action ∈ {delete, review, keep}."""
    k_name, o_name = (keeper.get("name") or ""), (other.get("name") or "")
    same_folder = _folder(keeper.get("orig_path") or "") == _folder(other.get("orig_path") or "")

    # D3 — identical path as ANY other member of the group.
    o_path = other.get("orig_path") or ""
    if o_path and sum(1 for m in members if (m.get("orig_path") or "") == o_path) > 1:
        return "delete", "exact-path"

    # D1 — different extension: a draft/signed pair, never a duplicate.
    if _ext(o_name) != _ext(k_name):
        return ("keep", "format-pair-split") if not same_folder else ("keep", "format-pair")

    # D5 — identical name once a trailing " (n)" is stripped; folder-independent.
    if _NUM_SUFFIX_RE.sub("", o_name).strip().lower() == _NUM_SUFFIX_RE.sub("", k_name).strip().lower() \
            and o_name.strip().lower() != k_name.strip().lower():
        return "delete", "numeric-suffix"

    # D4 — an explicit "Copy of" beside its original, same folder only.
    if _is_copy_named(o_name) and not _is_copy_named(k_name):
        return ("delete", "copy-marked") if same_folder else ("review", "copy-marked-other-folder")

    # D2 — same name, different year/project folder. Never auto-marked.
    return "review", "same-name"


def groups(donor: str | None = None, rows: list[dict] | None = None) -> list[dict]:
    """Duplicate-candidate groups over the document rows (images and OS junk excluded).

    Each group: {key, tier, keeper, inherit, members:[{row, action, tier}]}, where `tier`
    on the group is the most severe tier among its members."""
    rows = rows if rows is not None else webdb.rows("donor_files")
    if donor:
        rows = [r for r in rows if (r.get("donor") or "") == donor]
    docs = [r for r in rows if not is_image(r) and not is_junk(r)]

    buckets: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in docs:
        buckets[((r.get("donor") or ""), group_key(r.get("name") or ""))].append(r)

    severity = ["exact-path", "numeric-suffix", "copy-marked", "copy-marked-other-folder",
                "same-name", "format-pair-split", "format-pair"]
    out = []
    for (donor_name, key), members in buckets.items():
        if len(members) < 2 or not key:
            continue
        keeper = sorted(members, key=_keeper_rank)[0]
        classified = []
        for m in members:
            if m is keeper:
                classified.append({"row": m, "action": "keeper", "tier": "keeper"})
                continue
            action, tier = _classify(keeper, m, members)
            classified.append({"row": m, "action": action, "tier": tier})
        tiers = [c["tier"] for c in classified if c["tier"] != "keeper"]
        group_tier = min(tiers, key=lambda t: severity.index(t)) if tiers else "keeper"
        deletions = [c for c in classified if c["action"] == "delete"]
        out.append({
            "donor": donor_name, "key": key, "tier": group_tier, "keeper": keeper,
            "inherit": _inheritable(keeper, [c["row"] for c in deletions]) if deletions else {},
            "members": classified,
        })
    out.sort(key=lambda g: (g["donor"], severity.index(g["tier"]), g["key"]))
    return out


def per_file(donor: str | None = None, rows: list[dict] | None = None) -> dict:
    """file_id → {dup_tier, dup_group, dup_role} for the Donor Files view."""
    out = {}
    for g in groups(donor, rows):
        for c in g["members"]:
            out[c["row"]["file_id"]] = {"dup_tier": c["tier"], "dup_group": g["key"],
                                        "dup_role": c["action"]}
    return out


def mark(user: str, donor: str, apply: bool = False) -> dict:
    """Mark this donor's duplicate copies in the CRM. Dry-run by default.

    Only `delete`-action rows are touched; `review` rows are reported and left alone. The
    keeper absorbs any metadata it was missing (see `_inheritable`) BEFORE its copies are
    marked, and picks up STATUS_KEEP only if it had no review status of its own. Idempotent:
    a row already marked STATUS_DUP is skipped."""
    if not donor:
        raise ValueError("donor is required — this is deliberately per-donor, not table-wide")
    planned: list[dict] = []
    review: list[dict] = []
    for g in groups(donor):
        keeper = g["keeper"]
        dels = [c for c in g["members"] if c["action"] == "delete"
                and (c["row"].get("review_status") or "") != STATUS_DUP]
        review += [{"tier": c["tier"], "name": c["row"].get("name"),
                    "file_id": c["row"]["file_id"], "path": c["row"].get("orig_path"),
                    "keeper_id": keeper["file_id"]}
                   for c in g["members"] if c["action"] == "review"]
        if not dels:
            continue
        planned.append({
            "key": g["key"], "tier": g["tier"],
            "keeper": {"file_id": keeper["file_id"], "name": keeper.get("name"),
                       "path": keeper.get("orig_path"), "inherit": g["inherit"]},
            "copies": [{"file_id": c["row"]["file_id"], "name": c["row"].get("name"),
                        "path": c["row"].get("orig_path"), "tier": c["tier"]} for c in dels],
        })

    marked = inherited = 0
    if apply:
        for p in planned:
            k_id = p["keeper"]["file_id"]
            if p["keeper"]["inherit"]:
                webdb.update_fields("donor_files", "file_id", k_id, p["keeper"]["inherit"])
                webdb.log("donor_files", k_id, "dup-merge",
                          "inherited " + ", ".join(f"{k}={v}" for k, v in
                                                   p["keeper"]["inherit"].items()), user)
                inherited += 1
            keeper_row = webdb.one("donor_files", "file_id", k_id) or {}
            if (keeper_row.get("review_status") or "").strip() in ("", "Unreviewed"):
                webdb.update_fields("donor_files", "file_id", k_id,
                                    {"review_status": STATUS_KEEP})
            for cp in p["copies"]:
                webdb.update_fields("donor_files", "file_id", cp["file_id"],
                                    {"review_status": STATUS_DUP, "tag": TAG_PREFIX + k_id})
                webdb.log("donor_files", cp["file_id"], "dup-mark",
                          f"{STATUS_DUP} ({cp['tier']}) → keeper {k_id}", user)
                marked += 1
        webdb.export_donor_files_to_parquet(push=True)   # keep the durable snapshot current

    return {"donor": donor, "applied": bool(apply), "groups": len(planned),
            "would_mark" if not apply else "marked": marked if apply else
            sum(len(p["copies"]) for p in planned),
            "keepers_enriched": inherited if apply else
            sum(1 for p in planned if p["keeper"]["inherit"]),
            "plan": planned, "needs_human_review": review}


def photo_report(donor: str | None = None) -> dict:
    """Image duplicates, reported separately (D6). The agreed end state is all photos in one
    folder organised by FY — that is a Drive move, so this only surfaces the groups and the
    FY we would file each under. Nothing is marked or moved here."""
    rows = webdb.rows("donor_files")
    if donor:
        rows = [r for r in rows if (r.get("donor") or "") == donor]
    imgs = [r for r in rows if is_image(r)]
    buckets: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in imgs:
        buckets[((r.get("donor") or ""), group_key(r.get("name") or ""))].append(r)
    dups = {k: v for k, v in buckets.items() if len(v) > 1}
    return {
        "images": len(imgs),
        "dup_groups": len(dups),
        "dup_files": sum(len(v) for v in dups.values()),
        "redundant": sum(len(v) - 1 for v in dups.values()),
        "by_fy": dict(collections.Counter((r.get("fy") or "(no FY)") for r in imgs)),
    }


def junk_rows(rows: list[dict] | None = None) -> list[dict]:
    """OS droppings that should never have been indexed (.DS_Store et al)."""
    rows = rows if rows is not None else webdb.rows("donor_files")
    return [r for r in rows if is_junk(r)]


if __name__ == "__main__":   # dry-run report: python donor_file_dupes.py "<donor>"
    import json
    import sys
    if len(sys.argv) < 2:
        sys.exit('usage: python donor_file_dupes.py "<donor account name>"')
    who = sys.argv[1]
    res = mark("cli", who, apply=False)
    print(json.dumps({k: v for k, v in res.items() if k != "plan"}, indent=2, default=str))
    for p in res["plan"]:
        print(f"\n[{p['tier']}] keep {p['keeper']['file_id']}  {p['keeper']['name']}")
        if p["keeper"]["inherit"]:
            print(f"        inherit {p['keeper']['inherit']}")
        for cp in p["copies"]:
            print(f"   mark {cp['file_id']}  {cp['name']}  ({cp['tier']})")
