"""Step 5d: on exp3.docs (10k rows, optimizer picks TiFlash + vector index by
default, no hint), does deleting one row break the default vector query?
Runs last because it modifies docs. Deletes one distractor passage (not in any
qrels), queries, then retries every 30 s for up to 5 minutes.
"""
import json
import time

import numpy as np

from common import DATA, ms, redact, save, tidb_connect, vec_literal

Q = "SELECT id FROM docs ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 10"


def try_q(cur, v):
    t0 = time.perf_counter()
    try:
        cur.execute(Q, (v,))
        return {"ok": True, "n": len(cur.fetchall()), "ms": round(ms(t0), 1)}
    except Exception as e:
        return {"ok": False, "error": redact(repr(e))[:200], "ms": round(ms(t0), 1)}


def main():
    qrels = json.loads((DATA / "qrels.json").read_text())
    relevant = {int(d) for v in qrels.values() for d in v}
    victim = max(i for i in range(1, 10001) if i not in relevant)
    v = vec_literal(np.load(DATA / "query_emb.npy")[0])
    c = tidb_connect()
    cur = c.cursor()
    cur.execute("EXPLAIN " + Q, (v,))
    out = {"victim_id": victim, "plan": [" | ".join(str(x) for x in r)[:200] for r in cur.fetchall()],
           "before": [try_q(cur, v) for _ in range(2)]}
    cur.execute("DELETE FROM docs WHERE id = %s", (victim,))
    out["after_delete"] = [try_q(cur, v) for _ in range(2)]
    trace = []
    t0 = time.perf_counter()
    while ms(t0) < 300_000 and not out["after_delete"][-1]["ok"]:
        time.sleep(30)
        r = try_q(cur, v)
        r["t_s"] = round(ms(t0) / 1000)
        trace.append(r)
        if r["ok"]:
            break
    out["recovery_trace"] = trace
    c.close()
    save("05d_tidb_docs_delete", out)
    print(json.dumps({k: out[k] for k in ("before", "after_delete")}))


if __name__ == "__main__":
    main()
