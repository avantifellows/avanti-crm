#!/usr/bin/env python3
"""
Incremental Donor Files refresh — pick up NEW Drive files created under a donor
folder and add them to the `donor_files` CRM table, classified the same way the
one-time index was (donor from folder root, FY + section from folder path, grant
matched to the CRM, Gemini one-line description).

Cheap + safe:
- Queries Drive by `modifiedTime > <watermark>` per donor shared-drive (idle runs
  return nothing), not a full re-walk.
- INSERT-ONLY-NEW: a file already in `donor_files` is left untouched, so human
  reclassification (grant/type/sub-type/review/tag) is never clobbered.
- Cost-capped: at most MAX_PER_RUN new files get a Gemini describe per run; the
  watermark only advances past files actually processed, so a bulk upload drains
  over several hourly runs instead of one Gemini spike.

Watermark lives in one `list_options` row (`_dfsync` / `last_run`) — no new table.

Run (prod env is set by vm/cron/lib.sh):
  ./venv/bin/python reorg/file-dumps/refresh_live.py            # do the sync
  ./venv/bin/python reorg/file-dumps/refresh_live.py --dry-run  # classify + print, no DB write
  ./venv/bin/python reorg/file-dumps/refresh_live.py --hours 48 # override the lookback window
"""
import os, sys, argparse, importlib.util, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
for p in (REPO, HERE, os.path.join(REPO, "reorg")):
    if p not in sys.path:
        sys.path.insert(0, p)

import drive_config as dc
import webdb
import single_donor_dump as G                 # extract_text / describe (Drive+Gemini)
import all_donors_dump as A             # match_grant / build_grant_index / ACCOUNT_ALIAS / classify_subtype
import seed_donor_files as S            # classify_type (section→vocab) / file_type_of
import donor_file_classify as DFC       # description fallback + UC override (same rules as the re-pass)
_spec = importlib.util.spec_from_file_location("reorg", os.path.join(REPO, "reorg", "reorg.py"))
R = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(R)

MAX_PER_RUN = 200                       # describe cap per run (throttle bulk uploads)
SYNC_LIST, SYNC_KEY = "_dfsync", "last_run"


def _now_iso():
    return datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%S")


# ---------- watermark (one list_options row) ----------
def get_watermark(default_hours):
    for r in webdb.rows("list_options", "list_name=? AND value=?", (SYNC_LIST, SYNC_KEY)):
        if r.get("label"):
            return r["label"]
    return (datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=default_hours)).strftime("%Y-%m-%dT%H:%M:%S")

def set_watermark(iso):
    # one row keyed (list_name, value) = ('_dfsync','last_run'); label holds the timestamp.
    with webdb._conn() as c:
        c.execute("INSERT INTO list_options(list_name,value,label,is_system,active,updated_by,updated_at) "
                  "VALUES(?,?,?,'1','',?,?) ON CONFLICT(list_name,value) DO UPDATE SET "
                  "label=excluded.label, updated_at=excluded.updated_at",
                  (SYNC_LIST, SYNC_KEY, iso, "live-sync", _now_iso()))


# ---------- Drive helpers ----------
_svc = None
def svc():
    global _svc
    if _svc is None:
        _svc = R.drive()
    return _svc

_folder = {}     # id -> (name, parent_id)
def _meta(fid):
    if fid not in _folder:
        try:
            m = svc().files().get(fileId=fid, fields="name,parents", **R._W).execute(num_retries=4)
            _folder[fid] = (m.get("name", ""), (m.get("parents") or [None])[0])
        except Exception:
            _folder[fid] = (None, None)
    return _folder[fid]

_ROOT_IDS = dc.root_to_account()   # root folder id -> ACC id (incl. an account's extra roots)

def resolve_donor(parents):
    """Walk up from the file's parent to a donor-root folder. Returns
    (acc_id_raw, path_parts_below_root) or (None, None) if not under a donor."""
    if not parents:
        return None, None
    chain = []                      # folder names from file's parent up
    cur = parents[0]; seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        if cur in _ROOT_IDS:
            return _ROOT_IDS[cur], list(reversed(chain))
        name, parent = _meta(cur)
        if not name:
            break
        chain.append(name); cur = parent
    return None, None

def _drive_ids():
    """The shared-drive id(s) the donor roots live in — all donors sit in the one FR
    shared drive, so sample the first handful of roots (cheap) rather than resolving
    all 123 every run."""
    ids = set()
    for rid in list(dc.donor_roots().values())[:8]:
        try:
            did = svc().files().get(fileId=rid, fields="driveId", **R._W).execute(num_retries=3).get("driveId")
            if did:
                ids.add(did)
        except Exception:
            pass
    return sorted(ids)

def _changed_files(since_iso):
    """Files modified since `since_iso` across the donor shared-drive(s), oldest first."""
    out = []
    q = (f"modifiedTime > '{since_iso}' and trashed=false and "
         "mimeType != 'application/vnd.google-apps.folder'")
    for did in _drive_ids():
        page = None
        while True:
            resp = svc().files().list(
                q=q, corpora="drive", driveId=did,
                includeItemsFromAllDrives=True, supportsAllDrives=True,
                orderBy="modifiedTime", pageSize=1000, pageToken=page,
                fields="nextPageToken, files(id,name,mimeType,parents,modifiedTime,createdTime)"
            ).execute(num_retries=4)
            out += resp.get("files", [])
            page = resp.get("nextPageToken")
            if not page:
                break
    out.sort(key=lambda f: f.get("modifiedTime", ""))
    return out


# ---------- classify one live file ----------
import re as _re
def _valid_fy(fy):
    m = _re.match(r"FY (20\d{2})-(\d{2})$", (fy or "").strip())
    return bool(m) and (int(m.group(1)) % 100 + 1) % 100 == int(m.group(2))

def _clean_fy(fy, name, mtime):
    """year_label can emit a malformed range (e.g. 'FY 2025-20'); fall back to the
    filename pattern, then the Drive modified date, matching the one-time index."""
    fy = (fy or "").strip()
    if _valid_fy(fy):
        return fy
    return G.fy_from_name(name) or G.fy_from_iso(mtime) or ""


def _crm():
    accts = {a["account_id"]: a for a in webdb.rows("accounts")}
    by_acct = {}
    for g in webdb.rows("grants"):
        by_acct.setdefault(g.get("account") or "", []).append(g)
    return accts, by_acct

def classify_live_file(f, accts, by_acct):
    raw_acc, parts = resolve_donor(f.get("parents"))
    if not raw_acc:
        return None
    acc_id = A.ACCOUNT_ALIAS.get(raw_acc, raw_acc)
    acct = accts.get(acc_id, {})
    donor = acct.get("account_name") or acc_id.replace("ACC-", "")
    raw_name = accts.get(raw_acc, {}).get("account_name") or raw_acc.replace("ACC-", "")
    rel = "/" + "/".join(parts + [f["name"]]) if parts else "/" + f["name"]
    entity = ""
    grants = by_acct.get(donor, [])
    if grants:
        entity = grants[0].get("entity") or ""
    # Still called, but ONLY for the sub-type hint below — its type verdict and confidence are
    # deliberately discarded now that the model is the classifier.
    section = R.classify_section(f["name"], rel)[0]
    fy = _clean_fy(R.year_label(f["name"], rel, entity, f.get("createdTime", "")),
                   f["name"], f.get("modifiedTime", ""))
    active_by_fy, all_gids = A.build_grant_index(grants)
    grant, gsrc = A.match_grant("", fy, active_by_fy, all_gids)
    payload, kind = G.extract_text(f["id"], f["mimeType"], f["name"])
    desc = G.describe(payload, kind, f["name"])
    # NO TYPE AT INSERT TIME (agreed 2026-08-04). The model is the single classifier now, and
    # donor_file_llm_type reads this file within the hour. A keyword guess here would be a
    # confident-looking placeholder that the review queue cannot distinguish from a real verdict —
    # and those guesses are exactly what filed laptop invoices as agreements. A blank type with
    # "Unreviewed" is honest: it says nobody has decided yet.
    crm_type, conf, class_note = "", "", "awaiting the model read"
    return {
        "file_id": f["id"], "donor": donor, "acc_id": acc_id, "name": f["name"],
        "mime": f["mimeType"], "file_type": S.file_type_of(f["mimeType"]),
        "grant_id": grant, "grant_source": gsrc, "type_section": crm_type,
        "confidence": conf, "class_note": class_note,
        "sub_type": A.classify_subtype(f["name"], desc, section), "fy": fy,
        "fy_source": "live-folder", "description": desc,
        "drive_url": f"https://drive.google.com/file/d/{f['id']}/view",
        "orig_path": "/" + raw_name + rel, "review_status": "", "tag": "", "notes": "",
        "updated_by": "live-sync", "updated_at": _now_iso(),
    }


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--hours", type=int, default=720, help="first-run lookback window")
    a = ap.parse_args()

    webdb.ensure_schema()
    since = get_watermark(a.hours)
    print(f"[df-sync] watermark: {since}  drives: {_drive_ids()}", flush=True)
    changed = _changed_files(since)
    have = {r["file_id"] for r in webdb.rows("donor_files")}
    fresh = [f for f in changed if f["id"] not in have]
    print(f"[df-sync] changed={len(changed)} new={len(fresh)} (cap {MAX_PER_RUN})", flush=True)

    accts, by_acct = _crm()
    added = 0; last_ok = since; skipped_not_donor = 0
    for f in fresh[:MAX_PER_RUN]:
        row = classify_live_file(f, accts, by_acct)
        if row is None:
            skipped_not_donor += 1
            last_ok = f.get("modifiedTime", last_ok)   # not ours, but mark seen
            continue
        if a.dry_run:
            print(f"  [dry] {row['donor']} | {row['grant_id']} | {row['type_section']} | {row['fy']} | {row['name'][:50]}", flush=True)
        else:
            webdb.insert("donor_files", row)
            webdb.log("donor_files", row["file_id"], "live-sync", row["donor"], "live-sync")
        added += 1
        last_ok = f.get("modifiedTime", last_ok)

    capped = len(fresh) > MAX_PER_RUN
    if capped:
        print(f"[df-sync] capped: {len(fresh)-MAX_PER_RUN} new files deferred to next run", flush=True)

    if not a.dry_run:
        # advance watermark only past what we processed (so a capped batch resumes next run)
        set_watermark(last_ok if capped else _now_iso())
        if added:
            webdb.export_donor_files_to_parquet(push=True)   # keep the durable snapshot current
    print(f"[df-sync] done: added={added} skipped_not_donor={skipped_not_donor} dry_run={a.dry_run}", flush=True)


if __name__ == "__main__":
    main()
