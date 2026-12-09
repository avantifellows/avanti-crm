#!/usr/bin/env python3
"""
One shard of the description fleet. Processes files whose position in the flat
manifest list satisfies (idx % workers == shard), downloading + Gemini-describing
each. Results are written to a PER-SHARD JSON (_fleet_logs/shard{N}.json) so the
shards never contend for a SQLite write lock. run_fleet.py merges every shard
JSON into file_index.sqlite:file_cache at the end (single writer).

Fully resumable: files that already have a good description in the DB (read-only)
or in this shard's own JSON are skipped.

  ./venv/bin/python reorg/file-dumps/desc_worker.py --workers 10 --shard 3
"""
import os, sys, csv, glob, json, sqlite3, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "reorg"))
import single_donor_dump as G

DB_PATH = os.path.join(HERE, "file_index.sqlite")

def db_known():
    """Read existing good descriptions + mtimes from the DB (read-only)."""
    known = {}
    if os.path.exists(DB_PATH):
        c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30)
        try:
            for fid, desc, mtime in c.execute("SELECT file_id,description,mtime FROM file_cache"):
                known[fid] = {"desc": desc, "mtime": mtime}
        except sqlite3.OperationalError:
            pass
        c.close()
    return known

def all_files():
    out = []
    for path in sorted(glob.glob(os.path.join(REPO, "reorg", "manifests", "ACC-*", "files.csv"))):
        for r in csv.DictReader(open(path)):
            out.append((r["src_id"], r["mime"], r["name"]))
    # de-dup by fid, keep first
    seen = {}
    for fid, mime, name in out:
        seen.setdefault(fid, (fid, mime, name))
    return list(seen.values())

# Retry only transient/reader failures. "(no extractable text)" is a TERMINAL,
# correct outcome (file genuinely has no text) — don't waste calls re-reading it.
RETRY = ("(describe failed", "(could not read")

def is_good(desc):
    return bool(desc) and not desc.startswith(RETRY)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, required=True)
    ap.add_argument("--shard", type=int, required=True)
    a = ap.parse_args()
    files = all_files()
    mine = [x for i, x in enumerate(files) if i % a.workers == a.shard]

    out_path = os.path.join(HERE, "_fleet_logs", f"shard{a.shard}.json")
    result = {}
    if os.path.exists(out_path):
        try: result = json.load(open(out_path))
        except Exception: result = {}
    known = db_known()

    done = skipped = failed = 0
    for fid, mime, name in mine:
        prior = result.get(fid) or known.get(fid)
        if prior and is_good(prior.get("desc")):
            skipped += 1; continue
        mtime = (known.get(fid) or {}).get("mtime")
        if not mtime:
            try:
                mtime = G.svc().files().get(fileId=fid, fields="modifiedTime",
                                            **G.R._W).execute(num_retries=3).get("modifiedTime", "")
            except Exception:
                mtime = ""
        try:
            payload, kind = G.extract_text(fid, mime, name)
            desc = G.describe(payload, kind, name)
        except Exception as e:
            desc = f"(describe failed: {type(e).__name__})"; failed += 1
        result[fid] = {"desc": desc, "mtime": mtime}
        done += 1
        if done % 20 == 0:
            json.dump(result, open(out_path, "w"), ensure_ascii=False)
            print(f"[shard {a.shard}] done={done} skip={skipped} fail={failed} :: {name[:40]}", flush=True)
    json.dump(result, open(out_path, "w"), ensure_ascii=False)
    print(f"[shard {a.shard}] FINISHED done={done} skipped={skipped} failed={failed} of {len(mine)}", flush=True)

if __name__ == "__main__":
    main()
