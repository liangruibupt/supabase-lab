"""Load GH Archive hourly files (SPEC §2 range) into TiDB intel.gh_events.

Streams each https://data.gharchive.org/<YYYY-MM-DD-H>.json.gz, gunzips on the
fly, keeps the 4 SPEC event types (transform.normalize_event), and INSERT
IGNOREs in batches of ~2,000 rows. Finished hours are recorded in a local
progress file, so a re-run skips them (resumable). Stops at the 8,000,000-row cap.

  .venv/bin/python load_gharchive.py                   # full range (phase 2)
  .venv/bin/python load_gharchive.py --sample-hours 6  # N hours spread evenly over the range
"""
import argparse
import gzip
import io
import json
import time
from datetime import datetime

import requests

import common
from transform import hour_files, normalize_event, utc_now_iso

START = datetime(2026, 11, 20, 0)
END = datetime(2026, 11, 26, 23)
ROW_CAP = 8_000_000
BATCH = 2_000
BASE = "https://data.gharchive.org/"
PROGRESS = common.HERE / ".progress_gharchive.json"
RESULTS = common.HERE / "results"
INSERT = ("INSERT IGNORE INTO gh_events (id, type, action, created_at, repo_id, repo_name, "
          "actor_login) VALUES (%s,%s,%s,%s,%s,%s,%s)")


def pick_sample(files, n):
    """n files spread evenly over the range, always including the last hour."""
    if n >= len(files):
        return files
    if n == 1:
        return [files[-1]]
    step = (len(files) - 1) / (n - 1)
    return [files[round(i * step)] for i in range(n)]


def iter_events(session, url):
    with session.get(url, stream=True, timeout=120,
                     headers={"User-Agent": common.UA}) as r:
        r.raise_for_status()
        r.raw.decode_content = False
        with gzip.GzipFile(fileobj=r.raw) as gz:
            for line in io.TextIOWrapper(gz, encoding="utf-8", errors="replace"):
                if line.strip():
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue


def load_progress():
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text())
    return {"done": {}, "inserted_total": 0}


def save_progress(p):
    tmp = PROGRESS.with_suffix(".tmp")
    tmp.write_text(json.dumps(p, indent=1))
    tmp.replace(PROGRESS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample-hours", type=int, default=0)
    ap.add_argument("--cap", type=int, default=ROW_CAP)
    ap.add_argument("--base-url", default=BASE,
                    help="mirror with the same YYYY-MM-DD-H.json.gz layout (see README)")
    a = ap.parse_args()
    base = a.base_url.rstrip("/") + "/"
    files = hour_files(START, END)
    if a.sample_hours:
        files = pick_sample(files, a.sample_hours)
    prog = load_progress()
    conn = common.tidb_connect("intel", autocommit=False)
    cur = conn.cursor()
    s = requests.Session()
    t_all = time.perf_counter()
    for name in files:
        url = base + name
        if url in prog["done"]:
            print(f"skip {url} (done)")
            continue
        remaining = a.cap - prog["inserted_total"]
        if remaining <= 0:
            print(f"row cap {a.cap} reached, stopping")
            break
        t0 = time.perf_counter()
        seen = kept = inserted = 0
        batch = []
        for ev in iter_events(s, url):
            seen += 1
            row = normalize_event(ev)
            if row is None:
                continue
            kept += 1
            batch.append(row)
            if len(batch) >= BATCH or len(batch) >= remaining - inserted:
                batch = batch[: remaining - inserted]
                inserted += cur.executemany(INSERT, batch) or 0
                conn.commit()
                batch = []
                if inserted >= remaining:
                    break
        if batch:
            inserted += cur.executemany(INSERT, batch) or 0
            conn.commit()
        dt = time.perf_counter() - t0
        capped = inserted >= remaining
        prog["inserted_total"] += inserted
        # A capped hour is not marked done: it was only partly read.
        if not capped:
            prog["done"][url] = {"seen": seen, "kept": kept, "inserted": inserted,
                                  "secs": round(dt, 1), "at": utc_now_iso()}
        save_progress(prog)
        print(f"{name}: seen={seen} kept={kept} inserted={inserted} {dt:.1f}s "
              f"total={prog['inserted_total']}")
        if capped:
            print(f"row cap {a.cap} reached in {name}, stopping")
            break
    cur.execute("SELECT type, COUNT(*) FROM gh_events GROUP BY type ORDER BY type")
    by_type = dict(cur.fetchall())
    cur.execute("SELECT COUNT(*), MIN(created_at), MAX(created_at), COUNT(DISTINCT repo_name) FROM gh_events")
    n, lo, hi, repos = cur.fetchone()
    conn.close()
    summary = {"files": files, "wall_secs": round(time.perf_counter() - t_all, 1),
               "table_rows": n, "by_type": by_type, "min_created_at": str(lo),
               "max_created_at": str(hi), "distinct_repos": repos,
               "progress": prog, "finished_at": utc_now_iso()}
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / ("gharchive_sample.json" if a.sample_hours else "gharchive_full.json")
    out.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(json.dumps({k: summary[k] for k in ("table_rows", "by_type", "distinct_repos",
                                               "min_created_at", "max_created_at", "wall_secs")},
                     default=str))


if __name__ == "__main__":
    main()
