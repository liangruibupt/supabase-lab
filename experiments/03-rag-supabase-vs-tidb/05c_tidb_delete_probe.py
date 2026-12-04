"""Step 5c: does a DELETE on a vector-indexed table break TiFlash vector reads?

Uses exp3.mem_probe from step 5b (healthy after 5b). Runs the TiFlash-forced
top-1 query, then INSERT 100 rows + DELETE them (what step 5 did between
runs), then queries again, then every 30 s up to 10 minutes.
"""
import time

from common import ms, save, tidb_connect
from importlib import import_module

probe = import_module("05b_tidb_tiflash_probe")


def main():
    c = tidb_connect()
    cur = c.cursor()
    cur.execute("SELECT CAST(embedding AS CHAR) FROM mem_probe WHERE session_id='seed' ORDER BY id LIMIT 100")
    vs = [r[0] for r in cur.fetchall()]
    out = {"before": [probe.try_q(cur, vs[5]) for _ in range(2)]}
    for v in vs:
        cur.execute("INSERT INTO mem_probe (session_id, content, embedding) VALUES ('loop', 'probe', %s)", (v,))
    out["after_100_inserts"] = [probe.try_q(cur, vs[5]) for _ in range(2)]
    cur.execute("DELETE FROM mem_probe WHERE session_id = 'loop'")
    out["after_delete"] = [probe.try_q(cur, vs[5]) for _ in range(2)]
    trace = []
    t0 = time.perf_counter()
    while ms(t0) < 600_000 and not out["after_delete"][-1]["ok"]:
        time.sleep(30)
        r = probe.try_q(cur, vs[5])
        r["t_s"] = round(ms(t0) / 1000)
        trace.append(r)
        print(r, flush=True)
        if r["ok"]:
            break
    out["recovery_trace"] = trace
    c.close()
    save("05c_tidb_delete_probe", out)


if __name__ == "__main__":
    main()
