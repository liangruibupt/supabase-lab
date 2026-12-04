"""Step 7: cost signals for this workload.

TiDB Starter: per-statement Request Units from @@tidb_last_query_info
(ru_consumption) for each statement shape used in the experiment, 20 samples
each, plus a statement-count tally to estimate the experiment's total RU.
Supabase Free: no per-query billing; record database and schema size against
the Free plan's 500 MB database limit.
"""
import json
import statistics

import numpy as np

from common import DATA, pg_connect, redact, save, tidb_connect, vec_literal

N = 20


def last_ru(cur):
    cur.execute("SELECT @@tidb_last_query_info")
    info = json.loads(cur.fetchone()[0])
    return info.get("ru_consumption")


def main():
    qs = [json.loads(l) for l in open(DATA / "queries.jsonl")][:N]
    qe = np.load(DATA / "query_emb.npy")[:N]
    docs = [json.loads(l) for l in open(DATA / "corpus.jsonl")][:200]
    demb = np.load(DATA / "doc_emb.npy")[:200]
    c = tidb_connect()
    cur = c.cursor()
    shapes = {}

    def measure(name, sql, args_list):
        vals, raw = [], None
        for a in args_list:
            cur.execute(sql, a)
            cur.fetchall()
            try:
                vals.append(float(last_ru(cur)))
            except Exception as e:
                raw = redact(repr(e))[:200]
        shapes[name] = {"n": len(vals), "ru_mean": round(statistics.mean(vals), 3) if vals else None,
                        "ru_max": round(max(vals), 3) if vals else None, "error": raw}

    measure("vector_top10", "SELECT id FROM docs ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 10",
            [(vec_literal(e),) for e in qe])
    measure("fts_top10", "SELECT id FROM docs WHERE FTS_MATCH_WORD(%s, body) ORDER BY FTS_MATCH_WORD(%s, body) DESC LIMIT 10",
            [(q["text"], q["text"]) for q in qs])
    measure("vector_top50", "SELECT id FROM docs ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 50",
            [(vec_literal(e),) for e in qe])
    measure("memory_insert", "INSERT INTO memory (session_id, content, embedding) VALUES ('cost', %s, %s)",
            [(q["text"], vec_literal(e)) for q, e in zip(qs, qe)])
    # 200-row batch insert, same shape as step 3 (into a scratch table)
    cur.execute("CREATE TABLE IF NOT EXISTS ru_probe LIKE docs")
    rows = [(d["id"], d["text"], vec_literal(e)) for d, e in zip(docs, demb)]
    sql = "INSERT INTO ru_probe (id, body, embedding) VALUES " + ",".join(["(%s,%s,%s)"] * len(rows))
    cur.execute("TRUNCATE TABLE ru_probe")
    cur.execute(sql, [x for r in rows for x in r])
    shapes["batch_insert_200_rows"] = {"n": 1, "ru": float(last_ru(cur))}
    c.close()

    # Rough tally of statements the measured steps ran against TiDB
    # step 4: each method = 200 warm-up + 200 measured queries; step 5: 3 runs
    # x 100 iterations x 2 top-1 reads (counted as vector_top10); fts top-50
    # in the hybrids is counted as fts_top10 (approximation).
    tally = {"vector_top10": 400 + 600, "fts_top10": 2 * 400 + 2 * 400,
             "vector_top50": 2 * 400, "memory_insert": 3 * 100,
             "batch_insert_200_rows": 10000 // 200}
    est = 0.0
    for k, n in tally.items():
        s = shapes.get(k, {})
        per = s.get("ru_mean", s.get("ru"))
        if per is not None:
            est += per * n
    p = pg_connect()
    size = {"database": p.execute("select pg_size_pretty(pg_database_size(current_database()))").fetchone()[0],
            "schema_exp3": p.execute(
                "select pg_size_pretty(sum(pg_total_relation_size(c.oid))) from pg_class c "
                "join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'exp3' and c.relkind = 'r'"
            ).fetchone()[0]}
    p.close()
    save("07_cost", {"tidb_ru_per_statement": shapes, "tidb_statement_tally": tally,
                     "tidb_est_total_ru_measured_steps": round(est, 1),
                     "supabase_sizes": size})


if __name__ == "__main__":
    main()
