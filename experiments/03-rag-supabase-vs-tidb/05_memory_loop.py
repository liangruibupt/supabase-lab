"""Step 5: agent-memory write + read loop (read-after-write visibility).

Usage: python 05_memory_loop.py supabase|tidb

exp3.memory is seeded with 2000 passages and has an HNSW index (step 3).
Each iteration inserts one memory row whose embedding is a query embedding not
yet in the table, then immediately runs a top-1 vector search with that same
embedding: first on the writer connection, then on a second connection.
The row counts as visible when top-1 returns the id just inserted.
Text stored is the public query text from the dataset.
"""
import json
import sys
import time

import numpy as np

from common import DATA, ms, pg_connect, save, summarize, tidb_connect, vec_literal

N = 100


def main(side):
    qs = [json.loads(l) for l in open(DATA / "queries.jsonl")][:N]
    qe = np.load(DATA / "query_emb.npy")[:N]
    if side == "supabase":
        w, r = pg_connect(), pg_connect()
        for c in (w, r):
            c.execute("set search_path = exp3, extensions, public")
        w.execute("delete from memory where session_id = 'loop'")

        def insert(text, v):
            return w.execute("insert into memory (session_id, content, embedding) values ('loop', %s, %s::vector) "
                             "returning id", (text, v)).fetchone()[0]

        def top1(conn, v):
            return conn.execute("select id from memory order by embedding <=> %s::vector limit 1", (v,)).fetchone()[0]

        def explain(v):
            return [x[0][:200] for x in w.execute(
                "explain select id from memory order by embedding <=> %s::vector limit 1", (v,)).fetchall()]
    else:
        w, r = tidb_connect(), tidb_connect()
        wc, rc = w.cursor(), r.cursor()
        wc.execute("DELETE FROM memory WHERE session_id = 'loop'")
        curs = {id(w): wc, id(r): rc}

        def insert(text, v):
            wc.execute("INSERT INTO memory (session_id, content, embedding) VALUES ('loop', %s, %s)", (text, v))
            return wc.lastrowid

        # On a 2000-row table the optimizer picks a TiKV full scan; the
        # tidb_tiflash variant forces the TiFlash vector index path.
        hint = "/*+ READ_FROM_STORAGE(TIFLASH[memory]) */ " if side == "tidb_tiflash" else ""
        q_top1 = f"SELECT {hint}id FROM memory ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 1"

        def top1(conn, v):
            cur = curs[id(conn)]
            cur.execute(q_top1, (v,))
            return cur.fetchone()[0]

        def explain(v):
            wc.execute("EXPLAIN " + q_top1, (v,))
            return [" | ".join(str(x) for x in row)[:300] for row in wc.fetchall()]

    lat = {"insert": [], "read_same_conn": [], "read_other_conn": [], "write_to_visible_other": []}
    vis = {"same_conn": 0, "other_conn": 0}
    errors = []
    for q, e in zip(qs, qe):
        v = vec_literal(e)
        t0 = time.perf_counter()
        new_id = insert("memory: " + q["text"], v)
        lat["insert"].append(ms(t0))
        for conn, key in ((w, "same_conn"), (r, "other_conn")):
            t1 = time.perf_counter()
            try:
                got = top1(conn, v)
            except Exception as ex:      # record and keep going
                errors.append({"conn": key, "error": repr(ex)[:300]})
                continue
            lat[f"read_{key}"].append(ms(t1))
            vis[key] += got == new_id
            if key == "other_conn":
                lat["write_to_visible_other"].append(ms(t0))
    out = {"iterations": N, "visible_top1": vis, "read_errors": len(errors),
           "read_error_samples": errors[:5],
           "latency_ms": {k: summarize(v) for k, v in lat.items()},
           "explain": explain(vec_literal(qe[0]))}
    w.close()
    r.close()
    save(f"05_memory_{side}", out)
    print(json.dumps({k: out[k] for k in ("visible_top1",)}), {k: v["p50"] for k, v in out["latency_ms"].items()})


if __name__ == "__main__":
    main(sys.argv[1])
