"""Load GH Archive hourly files (SPEC §2 range) into TiDB intel.gh_events.

Streams each https://data.gharchive.org/<YYYY-MM-DD-H>.json.gz, gunzips on the
fly, keeps the 4 SPEC event types (transform.normalize_event), and INSERT
IGNOREs in batches of ~2,000 rows. Finished hours are recorded in a local
progress file, so a re-run skips them (resumable). Stops at the 30,000,000-row cap.

  .venv/bin/python load_gharchive.py                   # full range (phase 2)
  .venv/bin/python load_gharchive.py --sample-hours 6  # N hours spread evenly over the range
  .venv/bin/python load_gharchive.py --workers 4 --max-hours 24   # staged, parallel
"""
import argparse
import gzip
import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import requests

import common
from transform import hour_files, normalize_event, utc_now_iso

# SPEC §2 (2026-12-04 change): 2026-10-13 00:00 .. 2026-10-19 23:00 UTC hourly files,
# i.e. events in [2026-10-13, 2026-10-20).
START = datetime(2026, 10, 13, 0)
END = datetime(2026, 10, 19, 23)
ROW_CAP = 30_000_000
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


def insert_batch(conn, cur, batch, retries=5):
    """INSERT IGNORE one batch; retry transient errors (Starter throttling, resets)."""
    import pymysql
    for i in range(retries):
        try:
            n = cur.executemany(INSERT, batch) or 0
            conn.commit()
            return n
        except pymysql.err.OperationalError as e:
            if i == retries - 1:
                raise
            print(f"  insert retry {i + 1}: {type(e).__name__} {e.args[0] if e.args else ''}", flush=True)
            time.sleep(5 * (i + 1))
            conn.ping(reconnect=True)
    return 0


class Loader:
    """Loads hour files, possibly from several threads; shared cap and progress."""

    def __init__(self, base, cap, prog):
        self.base, self.cap, self.prog = base, cap, prog
        self.lock = threading.Lock()
        self.reserved = prog["inserted_total"]  # rows inserted or claimed by running batches
        self.local = threading.local()

    def conn(self):
        if getattr(self.local, "conn", None) is None:
            self.local.conn = common.tidb_connect("intel", autocommit=False)
            self.local.cur = self.local.conn.cursor()
            self.local.http = requests.Session()
        return self.local.conn, self.local.cur, self.local.http

    def claim(self, n):
        """Reserve up to n rows under the cap; returns how many may be inserted.

        shortcut: reservations count rows sent, not rows INSERT IGNORE kept, so
        duplicates make the cap slightly conservative; exact enough for a 30M cap.
        """
        with self.lock:
            k = max(0, min(n, self.cap - self.reserved))
            self.reserved += k
            return k

    def load_hour(self, name):
        url = self.base + name
        if url in self.prog["done"]:
            return None
        with self.lock:
            full = self.reserved >= self.cap
        if full:
            return {"name": name, "capped": True, "inserted": 0}
        conn, cur, http = self.conn()
        t0 = time.perf_counter()
        seen = kept = inserted = 0
        capped = False
        batch = []

        def flush():
            nonlocal inserted, capped, batch
            k = self.claim(len(batch))
            if k < len(batch):
                capped = True
            if k:
                inserted += insert_batch(conn, cur, batch[:k])
            batch = []

        for ev in iter_events(http, url):
            seen += 1
            row = normalize_event(ev)
            if row is None:
                continue
            kept += 1
            batch.append(row)
            if len(batch) >= BATCH:
                flush()
                if capped:
                    break
        if batch and not capped:
            flush()
        dt = time.perf_counter() - t0
        with self.lock:
            self.prog["inserted_total"] += inserted
            # A capped hour is not marked done: it was only partly read.
            if not capped:
                self.prog["done"][url] = {"seen": seen, "kept": kept, "inserted": inserted,
                                          "secs": round(dt, 1), "at": utc_now_iso()}
            save_progress(self.prog)
        print(f"{name}: seen={seen} kept={kept} inserted={inserted} {dt:.1f}s "
              f"total={self.prog['inserted_total']}", flush=True)
        return {"name": name, "capped": capped, "inserted": inserted}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample-hours", type=int, default=0)
    ap.add_argument("--cap", type=int, default=ROW_CAP)
    ap.add_argument("--workers", type=int, default=1, help="hour files loaded in parallel")
    ap.add_argument("--max-hours", type=int, default=0,
                    help="stop after this many not-yet-done hours (0 = all); for staged runs")
    ap.add_argument("--base-url", default=BASE,
                    help="mirror with the same YYYY-MM-DD-H.json.gz layout (see README)")
    a = ap.parse_args()
    base = a.base_url.rstrip("/") + "/"
    files = hour_files(START, END)
    if a.sample_hours:
        files = pick_sample(files, a.sample_hours)
    prog = load_progress()
    todo = [f for f in files if base + f not in prog["done"]]
    if a.max_hours:
        todo = todo[: a.max_hours]
    print(f"{len(files) - len(todo)} hours already done or deferred, {len(todo)} to load", flush=True)
    loader = Loader(base, a.cap, prog)
    inserted0 = prog["inserted_total"]
    t_all = time.perf_counter()
    with ThreadPoolExecutor(max(1, a.workers)) as ex:
        for r in ex.map(loader.load_hour, todo):
            if r and r["capped"]:
                print(f"row cap {a.cap} reached at {r['name']}", flush=True)
    wall = time.perf_counter() - t_all
    run_inserted = prog["inserted_total"] - inserted0
    conn = common.tidb_connect("intel")
    cur = conn.cursor()
    start, end = START, END + timedelta(hours=1)
    cur.execute("SELECT type, COUNT(*) FROM gh_events WHERE created_at >= %s AND created_at < %s "
                "GROUP BY type ORDER BY type", (start, end))
    by_type = dict(cur.fetchall())
    cur.execute("SELECT DATE_FORMAT(created_at, '%%Y-%%m-%%d') d, COUNT(*) FROM gh_events "
                "WHERE created_at >= %s AND created_at < %s GROUP BY d ORDER BY d", (start, end))
    by_day = dict(cur.fetchall())
    cur.execute("SELECT COUNT(*), MIN(created_at), MAX(created_at) FROM gh_events")
    n, lo, hi = cur.fetchone()
    cur.execute("SELECT COUNT(*) FROM gh_events WHERE created_at < %s OR created_at >= %s", (start, end))
    outside = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM gh_events e JOIN repo_catalog c ON c.repo_name = e.repo_name "
                "WHERE e.created_at >= %s AND e.created_at < %s", (start, end))
    in_catalog = cur.fetchone()[0]
    cur.execute("SELECT data_length, index_length FROM information_schema.tables "
                "WHERE table_schema = 'intel' AND table_name = 'gh_events'")
    dl, il = cur.fetchone()
    conn.close()
    summary = {"window": [str(start), str(end)], "files_requested": len(files),
               "hours_loaded_this_run": len(todo), "hours_done_total": len(prog["done"]),
               "wall_secs": round(wall, 1), "rows_inserted_this_run": run_inserted,
               "rows_per_sec": round(run_inserted / wall, 1) if wall else None,
               "workers": a.workers, "cap": a.cap, "table_rows": n, "rows_outside_window": outside,
               "window_rows_in_catalog": in_catalog, "by_type": by_type, "by_day": by_day,
               "min_created_at": str(lo), "max_created_at": str(hi),
               "tidb_data_length_bytes": dl, "tidb_index_length_bytes": il,
               "progress": prog, "finished_at": utc_now_iso()}
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / ("gharchive_sample.json" if a.sample_hours else "gharchive_full.json")
    out.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "progress"}, default=str))


if __name__ == "__main__":
    main()
