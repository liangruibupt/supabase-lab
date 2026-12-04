"""Step 6: TiDB Starter cold start after idle gaps.

Usage: python 06_tidb_coldstart.py <tag> <gap_min> [<gap_min> ...]

For each gap: sleep (no TiDB traffic from this experiment during the gap, the
operator schedules this in idle windows), then measure on a fresh connection:
TCP connect, full connect (TCP+TLS+auth), first `SELECT 1`, a second `SELECT 1`,
and, if exp3.docs exists, the first and second vector top-10 query (TiFlash
warm-up). Then a warm control: a second fresh connection right away.
Results append to results/06_coldstart.json.
"""
import json
import socket
import sys
import time
from datetime import datetime, timezone

from common import RESULTS, _T, ms, redact, tidb_connect

OUT = RESULTS / "06_coldstart.json"


def probe(with_vector):
    host, port = _T["TIDB_MYSQL_HOST"], int(_T["TIDB_MYSQL_PORT"])
    r = {}
    t0 = time.perf_counter()
    s = socket.create_connection((host, port), timeout=30)
    r["tcp_ms"] = round(ms(t0), 1)
    s.close()
    t0 = time.perf_counter()
    c = tidb_connect()
    r["connect_ms"] = round(ms(t0), 1)
    cur = c.cursor()
    for k in ("select1_first_ms", "select1_second_ms"):
        t0 = time.perf_counter()
        cur.execute("SELECT 1")
        cur.fetchall()
        r[k] = round(ms(t0), 1)
    if with_vector:
        cur.execute("SELECT CAST(embedding AS CHAR) FROM docs WHERE id = 1")
        row = cur.fetchone()
        if row:
            for k in ("vector_first_ms", "vector_second_ms"):
                t0 = time.perf_counter()
                cur.execute("SELECT id FROM docs ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 10",
                            (row[0],))
                cur.fetchall()
                r[k] = round(ms(t0), 1)
    c.close()
    return r


def has_docs():
    try:
        c = tidb_connect()
        cur = c.cursor()
        cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='exp3' AND table_name='docs'")
        ok = cur.fetchone()[0] == 1
        c.close()
        return ok
    except Exception:
        return False


def main():
    tag = sys.argv[1]
    gaps = [float(x) for x in sys.argv[2:]]
    data = json.loads(OUT.read_text()) if OUT.exists() else []
    with_vector = has_docs()
    for g in gaps:
        start = datetime.now(timezone.utc).isoformat(timespec="seconds")
        print(f"[{start}] idle {g} min", flush=True)
        time.sleep(g * 60)
        rec = {"tag": tag, "gap_min": g, "idle_start_utc": start,
               "probe_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            rec["cold"] = probe(with_vector)
            rec["warm_control"] = probe(with_vector)
        except Exception as e:
            rec["error"] = redact(repr(e))
        print(redact(json.dumps(rec)), flush=True)
        data.append(rec)
        OUT.write_text(redact(json.dumps(data, ensure_ascii=False, indent=2)) + "\n")


if __name__ == "__main__":
    main()
