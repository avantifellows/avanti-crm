#!/usr/bin/env python3
"""
Launch the description fleet: N parallel desc_worker shards, wait for all, then
rebuild the durable DB (index_db.build) and export the workbook.

  ./venv/bin/python reorg/file-dumps/run_fleet.py [N]      # default N=10
"""
import os, sys, subprocess, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PY = os.path.join(REPO, "venv", "bin", "python")
N = int(sys.argv[1]) if len(sys.argv) > 1 else 10

def main():
    logdir = os.path.join(HERE, "_fleet_logs")
    os.makedirs(logdir, exist_ok=True)
    procs = []
    for shard in range(N):
        log = open(os.path.join(logdir, f"shard{shard}.log"), "w")
        p = subprocess.Popen([PY, os.path.join(HERE, "desc_worker.py"),
                              "--workers", str(N), "--shard", str(shard)],
                             stdout=log, stderr=subprocess.STDOUT, cwd=REPO)
        procs.append((shard, p, log))
        print(f"launched shard {shard} pid={p.pid}", flush=True)
    print(f"fleet of {N} running; logs in {logdir}", flush=True)
    # wait
    for shard, p, log in procs:
        p.wait(); log.close()
        print(f"shard {shard} exited code={p.returncode}", flush=True)
    # consolidate: merge every shard JSON into DB file_cache (single writer)
    import json, sqlite3, glob
    merged = {}
    for jp in glob.glob(os.path.join(logdir, "shard*.json")):
        try:
            for fid, v in json.load(open(jp)).items():
                merged[fid] = v
        except Exception as e:
            print(f"(warn) bad shard json {jp}: {e}")
    con = sqlite3.connect(os.path.join(HERE, "file_index.sqlite"), timeout=60)
    con.execute("CREATE TABLE IF NOT EXISTS file_cache(file_id TEXT PRIMARY KEY, description TEXT, mtime TEXT, updated_at TEXT)")
    for fid, v in merged.items():
        con.execute("INSERT INTO file_cache(file_id,description,mtime,updated_at) VALUES(?,?,?,datetime('now')) "
                    "ON CONFLICT(file_id) DO UPDATE SET description=excluded.description, "
                    "mtime=COALESCE(excluded.mtime,file_cache.mtime), updated_at=excluded.updated_at",
                    (fid, v.get("desc"), v.get("mtime")))
    con.commit(); con.close()
    print(f"merged {len(merged)} shard results into file_cache", flush=True)

    # also refresh the JSON cache so index_db.build (which reads it) is in sync
    cache_path = os.path.join(HERE, "_all_desc_cache.json")
    base = {}
    if os.path.exists(cache_path):
        try: base = json.load(open(cache_path))
        except Exception: base = {}
    for fid, v in merged.items():
        if not isinstance(base.get(fid), dict): base[fid] = {}
        base[fid] = {"desc": v.get("desc"), "mtime": v.get("mtime") or base.get(fid, {}).get("mtime")}
    json.dump(base, open(cache_path, "w"), ensure_ascii=False)

    sys.path.insert(0, HERE); sys.path.insert(0, REPO); sys.path.insert(0, os.path.join(REPO, "reorg"))
    import index_db
    index_db.build()
    out = os.path.join(HERE, "AllDonors_files_dump.xlsx")
    index_db.export(out)
    index_db.stats()
    print(f"\nFLEET DONE -> {out}", flush=True)

if __name__ == "__main__":
    main()
