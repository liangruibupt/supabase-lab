"""Step 5b: isolate the TiFlash vector-read error seen in step 5 (tidb_tiflash).

Builds exp3.mem_probe the same way as exp3.memory (INSERT ... SELECT 2000
rows, TiFlash replica, HNSW vector index), then runs a TiFlash-forced top-1
vector query at each stage: before any later write, after 1 new row, and
every 30 s for up to 10 minutes to see if the error clears (delta merge).
"""
import time

from common import ms, redact, save, tidb_connect

Q = "SELECT /*+ READ_FROM_STORAGE(TIFLASH[mem_probe]) */ id FROM mem_probe ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 1"


def try_q(cur, v):
    t0 = time.perf_counter()
    try:
        cur.execute(Q, (v,))
        return {"ok": True, "top1": cur.fetchone()[0], "ms": round(ms(t0), 1)}
    except Exception as e:
        return {"ok": False, "error": redact(repr(e))[:200], "ms": round(ms(t0), 1)}


def wait_replica(cur):
    t0 = time.perf_counter()
    while True:
        cur.execute("SELECT AVAILABLE, PROGRESS FROM information_schema.tiflash_replica "
                    "WHERE TABLE_SCHEMA='exp3' AND TABLE_NAME='mem_probe'")
        r = cur.fetchone()
        if r and r[0] == 1 and float(r[1]) >= 1:
            return round(ms(t0) / 1000, 1)
        time.sleep(3)


def main():
    c = tidb_connect()
    cur = c.cursor()
    out = {}
    cur.execute("CREATE TABLE IF NOT EXISTS mem_probe LIKE memory")
    cur.execute("TRUNCATE TABLE mem_probe")
    cur.execute("SHOW CREATE TABLE mem_probe")
    out["show_create"] = cur.fetchone()[1]
    cur.execute("INSERT INTO mem_probe (session_id, content, embedding) "
                "SELECT session_id, content, embedding FROM memory WHERE session_id='seed'")
    if "VECTOR INDEX" not in out["show_create"]:
        cur.execute("ALTER TABLE mem_probe SET TIFLASH REPLICA 1")
        out["replica_s"] = wait_replica(cur)
        t0 = time.perf_counter()
        cur.execute("ALTER TABLE mem_probe ADD VECTOR INDEX idx_probe_emb ((VEC_COSINE_DISTANCE(embedding))) USING HNSW")
        out["index_ddl_s"] = round(ms(t0) / 1000, 1)
    else:
        out["replica_s"] = wait_replica(cur)
    cur.execute("SELECT CAST(embedding AS CHAR) FROM mem_probe ORDER BY id LIMIT 1")
    v = cur.fetchone()[0]
    out["before_new_writes"] = [try_q(cur, v) for _ in range(3)]
    cur.execute("INSERT INTO mem_probe (session_id, content, embedding) VALUES ('probe', 'probe row', %s)", (v,))
    out["after_1_insert"] = [try_q(cur, v) for _ in range(3)]
    trace = []
    t0 = time.perf_counter()
    while ms(t0) < 600_000:
        time.sleep(30)
        r = try_q(cur, v)
        r["t_s"] = round(ms(t0) / 1000)
        trace.append(r)
        print(r, flush=True)
        if r["ok"]:
            break
    out["recovery_trace"] = trace
    c.close()
    save("05b_tidb_tiflash_probe", out)


if __name__ == "__main__":
    main()
