"""Step 5: serverless-style burst. ~100 short-lived connections opened in
parallel, one query each, then closed.

- In-region (exp4c-probe Edge Function, us-east-1, postgres.js): direct 5432,
  transaction 6543, session 5432.
- Client box (EC2 us-east-1a, psycopg threads): transaction 6543, session 5432.
Latency per connection = connect + `select 1` (close not included).
Each path is run `repeats` times (default 3), 5 s apart.
Usage: python 05_burst.py [count] [repeats]
"""
import sys
import threading
import time

import psycopg

from common import ms, pooler_conninfo, save, summarize
from common import POOLER_HOST
from probe_client import probe


def client_burst(port, n):
    lat, errors = [], {}
    lock = threading.Lock()
    start = threading.Event()

    def worker():
        start.wait()
        t0 = time.perf_counter()
        try:
            with psycopg.connect(**pooler_conninfo(port, POOLER_HOST), autocommit=True,
                                 prepare_threshold=None, connect_timeout=20,
                                 application_name="exp4c-burst") as c:
                c.execute("select 1").fetchall()
                d = ms(t0)
            with lock:
                lat.append(d)
        except psycopg.Error as e:
            m = f"{type(e).__name__}: {str(e).strip().splitlines()[0][:250]}"
            with lock:
                errors[m] = errors.get(m, 0) + 1

    th = [threading.Thread(target=worker) for _ in range(n)]
    [t.start() for t in th]
    t0 = time.perf_counter()
    start.set()
    [t.join() for t in th]
    return {"count": n, "ok": len(lat), "failed": n - len(lat),
            "success_rate": round(len(lat) / n, 3), "latency_ms": summarize(lat),
            "wall_ms": round(ms(t0)), "errors": errors}


def region_burst(target, n):
    d = probe("burst", target=target, count=n)
    if "samples" not in d:
        return {"error": d.get("error"), "http": d.get("_http")}
    return {"count": n, "ok": d["ok"], "failed": d["failed"],
            "success_rate": round(d["ok"] / n, 3), "latency_ms": summarize(d["samples"]),
            "wall_ms": round(d["wall_ms"]), "errors": d["errors"], "edge_region": d["_edge_region"]}


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    repeats = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    out = {"count": n, "repeats": repeats, "runs": {}}
    for rep in range(repeats):
        for key, fn in (("in_region/direct_5432", lambda: region_burst("direct", n)),
                        ("in_region/tx_6543", lambda: region_burst("tx", n)),
                        ("in_region/session_5432", lambda: region_burst("session", n)),
                        ("client/tx_6543", lambda: client_burst(6543, n)),
                        ("client/session_5432", lambda: client_burst(5432, n))):
            r = fn()
            out["runs"].setdefault(key, []).append(r)
            print(rep + 1, key, {k: r.get(k) for k in ("ok", "failed", "latency_ms", "wall_ms", "errors", "error")}, flush=True)
            time.sleep(5)
        save("05_burst", out)


if __name__ == "__main__":
    main()
