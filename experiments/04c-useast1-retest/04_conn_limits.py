"""Step 4: connection limits. Ramps concurrent connections step by step and
stops a mode at the first step that shows errors.

- direct 5432: from the exp4c-probe Edge Function (IPv6-only host), each
  connection runs pg_sleep(hold) so it holds a backend.
- Supavisor transaction 6543 and session 5432: from the client box with
  psycopg threads. Each client connects, runs `select 1`, then stays open
  (idle) for the hold time, which is what counts against the client limit.
While a step holds, pg_stat_activity is sampled through the Management API.

Usage: python 04_conn_limits.py [direct|tx|session ...]
"""
import json
import sys
import threading
import time

import psycopg

from common import RESULTS, ms, pooler_conninfo, save, sql, summarize
from common import POOLER_HOST
from probe_client import probe

STEPS = {
    "direct": [10, 20, 30, 40, 45, 50, 55, 60],
    "session": [5, 10, 14, 15, 16, 20],
    "tx": [25, 50, 100, 150, 190, 200, 210, 250],
}
HOLD_S = 4
ACTIVITY_SQL = ("select coalesce(usename,'(bg)') as usename, "
                "coalesce(nullif(application_name,''),'-') as app, count(*) "
                "from pg_stat_activity group by 1,2 order by 3 desc")


def activity():
    try:
        rows = sql(ACTIVITY_SQL)
        return {"total": sum(r["count"] for r in rows), "rows": rows}
    except RuntimeError as e:
        return {"error": str(e)[:300]}


def sample_during(fn, delay):
    """Run fn() while sampling pg_stat_activity `delay` seconds in."""
    snap = {}
    def s():
        time.sleep(delay)
        snap["activity"] = activity()
    t = threading.Thread(target=s)
    t.start()
    res = fn()
    t.join()
    res["activity_during"] = snap.get("activity")
    return res


def pooler_step(port, n, hold=HOLD_S):
    lat, errors, conns = [], {}, []
    lock = threading.Lock()
    release = threading.Event()

    def worker():
        t0 = time.perf_counter()
        try:
            c = psycopg.connect(**pooler_conninfo(port, POOLER_HOST), autocommit=True,
                                prepare_threshold=None, connect_timeout=20,
                                application_name="exp4c-ramp")
            c.execute("select 1").fetchall()
            with lock:
                lat.append(ms(t0))
                conns.append(c)
            release.wait(60)
            c.close()
        except psycopg.Error as e:
            msg = f"{type(e).__name__}: {str(e).strip()[:300]}"
            with lock:
                errors[msg] = errors.get(msg, 0) + 1

    def run():
        t0 = time.perf_counter()
        th = [threading.Thread(target=worker) for _ in range(n)]
        [t.start() for t in th]
        deadline = time.time() + 25
        while len(lat) + sum(errors.values()) < n and time.time() < deadline:
            time.sleep(0.1)
        open_at_peak = len(conns)
        time.sleep(hold)
        release.set()
        [t.join() for t in th]
        return {"count": n, "ok": len(lat), "failed": n - len(lat), "open_at_peak": open_at_peak,
                "errors": errors, "connect_ms": summarize(lat), "wall_ms": round(ms(t0))}
    return sample_during(run, delay=3)


def direct_step(n, hold=HOLD_S):
    def run():
        d = probe("ramp", target="direct", count=n, hold_ms=hold * 1000)
        d["connect_plus_hold_ms"] = summarize(d.pop("samples", []))
        return d
    return sample_during(run, delay=2.5)


def main():
    modes = sys.argv[1:] or ["direct", "session", "tx"]
    out = {"hold_s": HOLD_S, "baseline_activity": activity(),
           "db_limits": sql("select name, setting from pg_settings where name in "
                            "('max_connections','superuser_reserved_connections','reserved_connections')"),
           "role": sql("select rolname, rolsuper, rolconnlimit from pg_roles where rolname in ('postgres','supabase_admin')"),
           "modes": {}}
    prev = RESULTS / "04_conn_limits.json"
    if prev.exists():  # keep modes from earlier runs when re-running one mode
        out["modes"] = json.loads(prev.read_text()).get("modes", {})
    for mode in modes:
        steps = []
        for n in STEPS[mode]:
            r = direct_step(n) if mode == "direct" else pooler_step(6543 if mode == "tx" else 5432, n)
            r.pop("samples", None)
            act = (r.get("activity_during") or {}).get("total")
            print(f"{mode} n={n}: ok={r.get('ok')} failed={r.get('failed')} "
                  f"pg_stat_activity={act} errors={r.get('errors') or r.get('error')}", flush=True)
            steps.append(r)
            if r.get("failed") or r.get("error"):
                break
            time.sleep(3)
        out["modes"][mode] = steps
        save("04_conn_limits", out)
        time.sleep(5)
    out["after_activity"] = activity()
    save("04_conn_limits", out)


if __name__ == "__main__":
    main()
