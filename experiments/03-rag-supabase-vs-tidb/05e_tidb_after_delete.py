"""Step 5e: after the 5d DELETE broke the TiFlash vector read on exp3.docs,
check (1) whether full-text search on the same table also fails, (2) whether
forcing TiKV works, (3) whether `ALTER TABLE ... COMPACT TIFLASH REPLICA`
clears the error.
"""
import json
import time

import numpy as np

from common import DATA, ms, redact, save, tidb_connect, vec_literal

VEC = "SELECT {h}id FROM docs ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 10"
FTS = "SELECT id FROM docs WHERE FTS_MATCH_WORD(%s, body) ORDER BY FTS_MATCH_WORD(%s, body) DESC LIMIT 10"


def run(cur, sql, args):
    t0 = time.perf_counter()
    try:
        cur.execute(sql, args)
        return {"ok": True, "n": len(cur.fetchall()), "ms": round(ms(t0), 1)}
    except Exception as e:
        return {"ok": False, "error": redact(repr(e))[:160], "ms": round(ms(t0), 1)}


def main():
    q = json.loads(open(DATA / "queries.jsonl").readline())
    v = vec_literal(np.load(DATA / "query_emb.npy")[0])
    c = tidb_connect()
    cur = c.cursor()
    out = {"vector_default": run(cur, VEC.format(h=""), (v,)),
           "fts": run(cur, FTS, (q["text"], q["text"])),
           "vector_tikv_hint": run(cur, VEC.format(h="/*+ READ_FROM_STORAGE(TIKV[docs]) */ "), (v,))}
    t0 = time.perf_counter()
    try:
        cur.execute("ALTER TABLE docs COMPACT TIFLASH REPLICA")
        out["compact"] = {"ok": True, "s": round(ms(t0) / 1000, 1)}
    except Exception as e:
        out["compact"] = {"ok": False, "error": redact(repr(e))[:200]}
    out["vector_default_after_compact"] = [run(cur, VEC.format(h=""), (v,)) for _ in range(2)]
    out["fts_after_compact"] = run(cur, FTS, (q["text"], q["text"]))
    c.close()
    save("05e_tidb_after_delete", out)
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
