"""Load GH Archive-format hourly files (SPEC §2 range) into TiDB intel.gh_events.

Default source is the OpenDigger GH Archive-compatible archive
(https://gharchive.open-digger.net/<YYYY-MM-DD-H>.json.gz, SPEC §2 since
2026-12-04); `--base-url https://data.gharchive.org/` still loads GH Archive.

Each hour file (~500 MB compressed, ~2.4 GB raw) is streamed and gunzipped on
the fly, never stored. Lines are pre-filtered by type before json.loads, the 4
SPEC event types are kept (transform.normalize_event) and INSERT IGNOREd in
batches of ~2,000 rows. For OpenDigger each hour is checked against its
.manifest.json (event_count, compressed size, per-segment sha256).

Parallelism: `--workers` processes download/parse one hour each; each process
has `--insert-threads` TiDB connections. Finished hours go to a local progress
file, so a re-run skips them (resumable). Stops near the 30,000,000-row cap.

  .venv/bin/python load_gharchive.py --workers 4                 # full range
  .venv/bin/python load_gharchive.py --sample-hours 2            # quick run
  .venv/bin/python load_gharchive.py --days 2026-10-17,2026-10-18,2026-10-19
  .venv/bin/python load_gharchive.py --base-url https://data.gharchive.org/
"""
import argparse
import gzip
import json
import multiprocessing as mp
import threading
import time
from concurrent.futures import (FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor,
                                as_completed, wait)
from datetime import datetime, timedelta

import requests

import common
from transform import ManifestCheck, hour_files, maybe_wanted, normalize_event, utc_now_iso

# SPEC §2: 2026-10-13 00:00 .. 2026-10-19 23:00 UTC hourly files,
# i.e. events in [2026-10-13, 2026-10-20).
START = datetime(2026, 10, 13, 0)
END = datetime(2026, 10, 19, 23)
ROW_CAP = 30_000_000
BATCH = 2_000
BASE = "https://gharchive.open-digger.net/"
GHARCHIVE = "https://data.gharchive.org/"
PROGRESS = common.HERE / ".progress_gharchive.json"
RESULTS = common.HERE / "results"
INSERT = ("INSERT IGNORE INTO gh_events (id, type, action, created_at, repo_id, repo_name, "
          "actor_login) VALUES (%s,%s,%s,%s,%s,%s,%s)")
HOUR_ATTEMPTS = 3


def pick_sample(files, n):
    """n files spread evenly over the range, always including the last hour."""
    if n >= len(files):
        return files
    if n == 1:
        return [files[-1]]
    step = (len(files) - 1) / (n - 1)
    return [files[round(i * step)] for i in range(n)]


def load_progress():
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text())
    return {"done": {}, "inserted_total": 0}


def save_progress(p):
    tmp = PROGRESS.with_suffix(".tmp")
    tmp.write_text(json.dumps(p, indent=1))
    tmp.replace(PROGRESS)


def insert_batch(conn, cur, batch, retries=6):
    """INSERT IGNORE one batch; retry transient errors (Starter throttling, resets).

    Returns (rows inserted, retries used)."""
    import pymysql
    for i in range(retries):
        try:
            n = cur.executemany(INSERT, batch) or 0
            conn.commit()
            return n, i
        except (pymysql.err.OperationalError, pymysql.err.InterfaceError) as e:
            if i == retries - 1:
                raise
            print(f"  insert retry {i + 1}: {type(e).__name__} {e.args[0] if e.args else ''}",
                  flush=True)
            time.sleep(5 * (i + 1))
            try:
                conn.ping(reconnect=True)
            except Exception:  # noqa: BLE001 - next attempt reports it
                pass
    return 0, retries


# ---- worker process state ---------------------------------------------------
_inserted = None      # mp.Value: rows inserted so far (all processes), for the cap
_cap = ROW_CAP
_pool = None          # per-process ThreadPoolExecutor of insert threads
_tl = threading.local()


def _init_worker(inserted, cap, insert_threads):
    global _inserted, _cap, _pool
    _inserted, _cap = inserted, cap
    _pool = ThreadPoolExecutor(insert_threads)


def _insert(batch):
    if getattr(_tl, "conn", None) is None:
        _tl.conn = common.tidb_connect("intel", autocommit=False)
        _tl.cur = _tl.conn.cursor()
    # shortcut: the cap is checked before each batch against rows already
    # inserted, so parallel batches may overshoot by up to workers*threads*BATCH
    # rows (< 0.1% of a 30M cap); exact enough here.
    if _inserted.value >= _cap:
        return 0, 0, True
    n, r = insert_batch(_tl.conn, _tl.cur, batch)
    with _inserted.get_lock():
        _inserted.value += n
    return n, r, False


def _fetch_manifest(http, base, name):
    url = base + name.replace(".json.gz", ".manifest.json")
    r = http.get(url, timeout=60, headers={"User-Agent": common.UA})
    r.raise_for_status()
    return r.json()


def _stream_hour(http, base, name, verify):
    """One pass over an hour file. Returns stats; raises on network errors."""
    manifest = _fetch_manifest(http, base, name) if verify else None
    check = ManifestCheck(manifest) if manifest else None
    t0 = time.perf_counter()
    seen = kept = inserted = retries = 0
    capped = False
    batch, futs = [], []
    max_inflight = 2 * _pool._max_workers

    def drain(block_until):
        nonlocal futs, inserted, retries, capped
        while len(futs) > block_until:
            done, _ = wait(futs, return_when=FIRST_COMPLETED)
            for f in done:
                n, r, c = f.result()
                inserted += n
                retries += r
                capped = capped or c
            futs = [f for f in futs if not f.done()]

    with http.get(base + name, stream=True, timeout=120,
                  headers={"User-Agent": common.UA}) as r:
        r.raise_for_status()
        r.raw.decode_content = False
        counted = _CountingReader(r.raw)
        with gzip.GzipFile(fileobj=counted) as gz:
            for line in gz:
                if check:
                    check.feed(line)
                if not line.strip():
                    continue
                seen += 1
                if not maybe_wanted(line):
                    continue
                try:
                    row = normalize_event(json.loads(line))
                except ValueError:
                    continue
                if row is None:
                    continue
                kept += 1
                batch.append(row)
                if len(batch) >= BATCH:
                    futs.append(_pool.submit(_insert, batch))
                    batch = []
                    drain(max_inflight)
                    if capped:
                        break
        if batch and not capped:
            futs.append(_pool.submit(_insert, batch))
        drain(0)
        dt = time.perf_counter() - t0
        out = {"seen": seen, "kept": kept, "inserted": inserted, "insert_retries": retries,
               "compressed_bytes": counted.n, "secs": round(dt, 1),
               "mb_per_sec": round(counted.n / dt / 1e6, 2) if dt else None, "capped": capped}
        if check and not capped:
            out["manifest"] = check.result(counted.n)
        return out


class _CountingReader:
    def __init__(self, raw):
        self.raw, self.n = raw, 0

    def read(self, size=-1):
        b = self.raw.read(size)
        self.n += len(b)
        return b

    def readinto(self, buf):  # pragma: no cover - GzipFile uses read()
        n = self.raw.readinto(buf)
        self.n += n or 0
        return n


def load_hour(base, name, verify):
    if _inserted.value >= _cap:
        return name, {"capped": True, "inserted": 0}
    http = getattr(_tl, "http", None) or requests.Session()
    _tl.http = http
    errors = []
    for attempt in range(1, HOUR_ATTEMPTS + 1):
        try:
            res = _stream_hour(http, base, name, verify)
            res["attempts"] = attempt
            if errors:
                res["errors"] = errors
            return name, res
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                # The archive has no file for this hour (OpenDigger: 2026-10-16-22,
                # -23 and 2026-10-17-0 are absent); record it as a gap, do not retry.
                return name, {"missing": True, "inserted": 0, "errors": [str(e)[:200]]}
            errors.append(f"attempt {attempt}: HTTPError: {str(e)[:200]}")
            print(f"{name}: {errors[-1]}", flush=True)
            time.sleep(10 * attempt)
        except (requests.RequestException, OSError, EOFError) as e:
            # Re-reading the hour is safe: INSERT IGNORE skips rows already loaded.
            errors.append(f"attempt {attempt}: {type(e).__name__}: {common.redact(str(e))[:200]}")
            print(f"{name}: {errors[-1]}", flush=True)
            time.sleep(10 * attempt)
            http = _tl.http = requests.Session()
    return name, {"failed": True, "errors": errors, "inserted": 0}


def table_summary(start, end):
    conn = common.tidb_connect("intel")
    cur = conn.cursor()
    cur.execute("SELECT type, COUNT(*) FROM gh_events WHERE created_at >= %s AND created_at < %s "
                "GROUP BY type ORDER BY type", (start, end))
    by_type = dict(cur.fetchall())
    cur.execute("SELECT DATE_FORMAT(created_at, '%%Y-%%m-%%d') d, type, COUNT(*) FROM gh_events "
                "WHERE created_at >= %s AND created_at < %s GROUP BY d, type ORDER BY d, type",
                (start, end))
    by_day_type = {}
    for d, t, n in cur.fetchall():
        by_day_type.setdefault(d, {})[t] = n
    cur.execute("SELECT COUNT(*), MIN(created_at), MAX(created_at) FROM gh_events")
    n, lo, hi = cur.fetchone()
    cur.execute("SELECT COUNT(*) FROM gh_events WHERE created_at < %s OR created_at >= %s",
                (start, end))
    outside = cur.fetchone()[0]
    cur.execute("SELECT e.type, COUNT(*) FROM gh_events e JOIN repo_catalog c "
                "ON c.repo_name = e.repo_name WHERE e.created_at >= %s AND e.created_at < %s "
                "GROUP BY e.type ORDER BY e.type", (start, end))
    in_catalog = dict(cur.fetchall())
    cur.execute("SELECT data_length, index_length FROM information_schema.tables "
                "WHERE table_schema = 'intel' AND table_name = 'gh_events'")
    dl, il = cur.fetchone()
    conn.close()
    return {"table_rows": n, "rows_outside_window": outside, "by_type": by_type,
            "by_day_type": by_day_type, "window_rows_in_catalog_by_type": in_catalog,
            "min_created_at": str(lo), "max_created_at": str(hi),
            "tidb_data_length_bytes": dl, "tidb_index_length_bytes": il}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample-hours", type=int, default=0)
    ap.add_argument("--days", default="", help="comma-separated YYYY-MM-DD subset of the window")
    ap.add_argument("--cap", type=int, default=ROW_CAP)
    ap.add_argument("--workers", type=int, default=4, help="hour files downloaded in parallel")
    ap.add_argument("--insert-threads", type=int, default=3, help="TiDB connections per worker")
    ap.add_argument("--max-hours", type=int, default=0,
                    help="stop after this many not-yet-done hours (0 = all); for staged runs")
    ap.add_argument("--base-url", default=BASE,
                    help=f"archive with the YYYY-MM-DD-H.json.gz layout; GH Archive is {GHARCHIVE}")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip the .manifest.json check (GH Archive has no manifests)")
    ap.add_argument("--out", default="", help="results file name (default by mode)")
    a = ap.parse_args()
    base = a.base_url.rstrip("/") + "/"
    verify = not a.no_verify and "open-digger" in base
    files = hour_files(START, END)
    if a.days:
        days = set(a.days.split(","))
        files = [f for f in files if f[:10] in days]
    if a.sample_hours:
        files = pick_sample(files, a.sample_hours)
    prog = load_progress()
    todo = [f for f in files if base + f not in prog["done"]
            and base + f not in prog.get("missing", {})]
    if a.max_hours:
        todo = todo[: a.max_hours]
    print(f"{len(files) - len(todo)} hours already done or deferred, {len(todo)} to load, "
          f"workers={a.workers} insert_threads={a.insert_threads} verify={verify}", flush=True)
    inserted0 = prog["inserted_total"]
    shared = mp.get_context("spawn").Value("q", inserted0)
    t_all = time.perf_counter()
    bytes_run = 0
    failed, capped_at = [], None
    with ProcessPoolExecutor(max(1, a.workers), mp_context=mp.get_context("spawn"),
                             initializer=_init_worker,
                             initargs=(shared, a.cap, a.insert_threads)) as ex:
        futs = [ex.submit(load_hour, base, f, verify) for f in todo]
        for fut in as_completed(futs):
            name, r = fut.result()
            prog["inserted_total"] += r.get("inserted", 0)
            bytes_run += r.get("compressed_bytes", 0)
            if r.get("missing"):
                prog.setdefault("missing", {})[base + name] = r["errors"][0]
            elif r.get("failed"):
                failed.append(name)
            elif r.get("capped"):
                capped_at = capped_at or name  # partly read: not marked done
            else:
                prog["done"][base + name] = {**r, "at": utc_now_iso()}
            save_progress(prog)
            el = time.perf_counter() - t_all
            m = r.get("manifest") or {}
            print(f"{name}: seen={r.get('seen')} kept={r.get('kept')} inserted={r.get('inserted')} "
                  f"{r.get('secs')}s {r.get('mb_per_sec')}MB/s manifest_ok={m.get('ok')} "
                  f"retries={r.get('insert_retries')} | total={prog['inserted_total']} "
                  f"{(prog['inserted_total'] - inserted0) / el:.0f} rows/s "
                  f"{bytes_run / el / 1e6:.1f} MB/s", flush=True)
    wall = time.perf_counter() - t_all
    run_inserted = prog["inserted_total"] - inserted0
    start, end = START, END + timedelta(hours=1)
    mism = {k.rsplit("/", 1)[1]: v["manifest"] for k, v in prog["done"].items()
            if k.startswith(base) and v.get("manifest") and not v["manifest"]["ok"]}
    summary = {"source": base, "window": [str(start), str(end)], "files_requested": len(files),
               "hours_loaded_this_run": len(todo), "hours_done_total": len(prog["done"]),
               "failed_hours": failed, "capped_at": capped_at,
               "missing_hours": sorted(k.rsplit("/", 1)[1] for k in prog.get("missing", {})
                                       if k.startswith(base)),
               "wall_secs": round(wall, 1), "rows_inserted_this_run": run_inserted,
               "rows_per_sec": round(run_inserted / wall, 1) if wall else None,
               "compressed_mb_per_sec": round(bytes_run / wall / 1e6, 2) if wall else None,
               "compressed_bytes_this_run": bytes_run,
               "workers": a.workers, "insert_threads": a.insert_threads, "cap": a.cap,
               "manifest_mismatches": mism, **table_summary(start, end),
               "progress": prog, "finished_at": utc_now_iso()}
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / (a.out or ("gharchive_sample.json" if a.sample_hours else
                               "gharchive_full.json"))
    out.write_text(json.dumps(summary, indent=1, default=str) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "progress"}, default=str))


if __name__ == "__main__":
    main()
