"""Step 3: create objects, bulk-load the same corpus + embeddings, build indexes.

Usage: python 03_ingest.py supabase|tidb

Supabase (pooler, session mode): multi-row INSERT in batches of 200, then
TRUNCATE + COPY (the idiomatic Postgres bulk path), then HNSW, pg_trgm GIN and
PGroonga index builds.
TiDB (Starter endpoint): the same multi-row INSERT batches, then TiFlash
replica, HNSW vector index and MULTILINGUAL full-text index, polling until
each is usable.
Both sides also get exp3.memory seeded with the first 2000 docs (step 5 uses it).
"""
import json
import sys
import time

import numpy as np

from common import DATA, HERE, ms, pg_connect, redact, save, tidb_connect, vec_literal

BATCH = 200
N_MEMORY_SEED = 2000


def load_data():
    docs = [json.loads(l) for l in open(DATA / "corpus.jsonl")]
    emb = np.load(DATA / "doc_emb.npy")
    return [(d["id"], d["text"], vec_literal(e)) for d, e in zip(docs, emb)]


def statements(path):
    text = "\n".join(l for l in path.read_text().splitlines() if not l.strip().startswith("--"))
    return [s.strip() for s in text.split(";") if s.strip()]


def batched_insert(cur, sql_head, row_tpl, rows):
    t0 = time.perf_counter()
    for i in range(0, len(rows), BATCH):
        chunk = rows[i:i + BATCH]
        cur.execute(sql_head + ",".join([row_tpl] * len(chunk)),
                    [x for r in chunk for x in r])
    secs = ms(t0) / 1000
    return {"rows": len(rows), "batch": BATCH, "seconds": round(secs, 2),
            "rows_per_s": round(len(rows) / secs, 1)}


def supabase(rows):
    out = {}
    c = pg_connect()
    notices = []
    c.add_notice_handler(lambda d: notices.append(d.message_primary))
    for s in statements(HERE / "sql" / "supabase_setup.sql"):
        c.execute(s)
    c.execute("truncate exp3.docs")
    out["insert"] = batched_insert(c.cursor(), "insert into exp3.docs (id, body, embedding) values ",
                                   "(%s,%s,%s::extensions.vector)", rows)
    c.execute("truncate exp3.docs")
    t0 = time.perf_counter()
    with c.cursor().copy("copy exp3.docs (id, body, embedding) from stdin") as cp:
        for r in rows:
            cp.write_row(r)
    secs = ms(t0) / 1000
    out["copy"] = {"rows": len(rows), "seconds": round(secs, 2), "rows_per_s": round(len(rows) / secs, 1)}
    c.execute("analyze exp3.docs")
    out["settings"] = dict(c.execute(
        "select name, setting||coalesce(unit,'') from pg_settings where name in "
        "('maintenance_work_mem','max_parallel_maintenance_workers')").fetchall())
    idx = {
        "hnsw": "create index docs_emb_hnsw on exp3.docs using hnsw (embedding extensions.vector_cosine_ops)",
        "trgm_gin": "create index docs_body_trgm on exp3.docs using gin (body extensions.gin_trgm_ops)",
        "pgroonga": "create index docs_body_pgroonga on exp3.docs using pgroonga (body)",
    }
    out["index_build_s"] = {}
    for k, q in idx.items():
        c.execute(f"drop index if exists exp3.{q.split()[2]}")
        notices.clear()
        t0 = time.perf_counter()
        c.execute(q)
        out["index_build_s"][k] = {"seconds": round(ms(t0) / 1000, 2), "notices": list(notices)}
    out["sizes"] = dict(c.execute(
        "select c.relname, pg_size_pretty(pg_relation_size(c.oid)) from pg_class c "
        "join pg_namespace n on n.oid=c.relnamespace where n.nspname='exp3' and c.relkind in ('r','i','t')"
    ).fetchall())
    out["table_total_size"] = c.execute("select pg_size_pretty(pg_total_relation_size('exp3.docs'))").fetchone()[0]
    # memory table for step 5
    c.execute("truncate exp3.memory")
    c.execute("insert into exp3.memory (session_id, content, embedding) "
              "select 'seed', body, embedding from exp3.docs where id <= %s", (N_MEMORY_SEED,))
    c.execute("create index if not exists memory_emb_hnsw on exp3.memory using hnsw (embedding extensions.vector_cosine_ops)")
    c.close()
    save("03_ingest_supabase", out)


def tidb_wait(cur, sql, done, timeout_s=3600, every=5):
    t0 = time.perf_counter()
    trace = []
    while True:
        cur.execute(sql)
        rows = cur.fetchall()
        el = round(ms(t0) / 1000, 1)
        if not trace or trace[-1][1] != repr(rows):
            trace.append((el, repr(rows)))
        if done(rows):
            return el, trace
        if el > timeout_s:
            return None, trace
        time.sleep(every)


def tidb(rows):
    out = {}
    c = tidb_connect(db=None)
    cur = c.cursor()
    for s in statements(HERE / "sql" / "tidb_setup.sql"):
        cur.execute(s)
    cur.execute("TRUNCATE TABLE docs")
    out["insert"] = batched_insert(cur, "INSERT INTO docs (id, body, embedding) VALUES ", "(%s,%s,%s)", rows)
    cur.execute("ANALYZE TABLE docs")
    # TiFlash replica
    t0 = time.perf_counter()
    cur.execute("ALTER TABLE docs SET TIFLASH REPLICA 1")
    out["tiflash_alter_s"] = round(ms(t0) / 1000, 2)
    el, trace = tidb_wait(cur, "SELECT AVAILABLE, PROGRESS FROM information_schema.tiflash_replica "
                               "WHERE TABLE_SCHEMA='exp3' AND TABLE_NAME='docs'",
                          lambda r: bool(r) and r[0][0] == 1 and float(r[0][1]) >= 1)
    out["tiflash_available_s"] = el
    out["tiflash_trace"] = trace[-10:]
    # Vector index
    t0 = time.perf_counter()
    try:
        cur.execute("ALTER TABLE docs ADD VECTOR INDEX idx_docs_emb ((VEC_COSINE_DISTANCE(embedding))) USING HNSW")
        out["vector_index_ddl_s"] = round(ms(t0) / 1000, 2)
    except Exception as e:
        out["vector_index_error"] = redact(repr(e))
    el, trace = tidb_wait(cur, "SELECT INDEX_NAME, ROWS_STABLE_INDEXED, ROWS_STABLE_NOT_INDEXED, "
                               "ROWS_DELTA_INDEXED, ROWS_DELTA_NOT_INDEXED, ERROR_MESSAGE "
                               "FROM information_schema.tiflash_indexes WHERE TIDB_DATABASE='exp3' "
                               "AND TIDB_TABLE='docs'",
                          lambda r: bool(r) and all(int(x[2] or 0) == 0 and int(x[4] or 0) == 0 for x in r))
    out["vector_index_ready_s_after_ddl"] = el
    out["vector_index_trace"] = trace[-10:]
    # Full-text index (MULTILINGUAL parser handles CJK)
    t0 = time.perf_counter()
    try:
        cur.execute("ALTER TABLE docs ADD FULLTEXT INDEX ft_docs_body (body) WITH PARSER MULTILINGUAL")
        out["fulltext_index_ddl_s"] = round(ms(t0) / 1000, 2)
    except Exception as e:
        out["fulltext_index_error"] = redact(repr(e))
    el, trace = tidb_wait(cur, "SELECT INDEX_NAME, ROWS_STABLE_INDEXED, ROWS_STABLE_NOT_INDEXED, "
                               "ROWS_DELTA_INDEXED, ROWS_DELTA_NOT_INDEXED, ERROR_MESSAGE "
                               "FROM information_schema.tiflash_indexes WHERE TIDB_DATABASE='exp3' "
                               "AND TIDB_TABLE='docs'",
                          lambda r: bool(r) and len(r) >= 2 and all(int(x[2] or 0) == 0 and int(x[4] or 0) == 0 for x in r))
    out["fulltext_index_ready_s_after_ddl"] = el
    out["fulltext_index_trace"] = trace[-10:]
    cur.execute("SHOW CREATE TABLE docs")
    out["show_create"] = cur.fetchone()[1]
    cur.execute("SELECT DATA_LENGTH, INDEX_LENGTH FROM information_schema.tables "
                "WHERE TABLE_SCHEMA='exp3' AND TABLE_NAME='docs'")
    out["table_size_bytes"] = cur.fetchone()
    # memory table for step 5
    cur.execute("TRUNCATE TABLE memory")
    cur.execute("INSERT INTO memory (session_id, content, embedding) "
                "SELECT 'seed', body, embedding FROM docs WHERE id <= %s", (N_MEMORY_SEED,))
    cur.execute("ALTER TABLE memory SET TIFLASH REPLICA 1")
    el, _ = tidb_wait(cur, "SELECT AVAILABLE, PROGRESS FROM information_schema.tiflash_replica "
                           "WHERE TABLE_SCHEMA='exp3' AND TABLE_NAME='memory'",
                      lambda r: bool(r) and r[0][0] == 1 and float(r[0][1]) >= 1)
    out["memory_tiflash_available_s"] = el
    try:
        cur.execute("ALTER TABLE memory ADD VECTOR INDEX idx_mem_emb ((VEC_COSINE_DISTANCE(embedding))) USING HNSW")
    except Exception as e:
        out["memory_vector_index_error"] = redact(repr(e))
    c.close()
    save("03_ingest_tidb", out)


if __name__ == "__main__":
    side = sys.argv[1]
    rows = load_data()
    {"supabase": supabase, "tidb": tidb}[side](rows)
