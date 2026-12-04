"""Step 4: vector, keyword (Chinese) and hybrid search on both sides.

Usage: python 04_search.py supabase|tidb

Every method runs over all queries twice: a warm-up pass (not timed) and a
measured pass (one query at a time, one connection, from this box).
Metrics per method:
  ann_recall@10  overlap with exact brute-force top-10 (numpy), vector only
  recall@10      labelled relevant docs found in top-10 / labelled relevant
  mrr@10         reciprocal rank of the first labelled relevant doc
  zero_hit       queries that returned no rows
Hybrid = reciprocal rank fusion (k=60) of vector top-50 and keyword top-50,
fused client-side; its latency is the two queries run back to back.
"""
import json
import statistics
import sys
import time

import jieba
import numpy as np

from common import DATA, ms, pg_connect, redact, save, summarize, tidb_connect, vec_literal

jieba.setLogLevel(60)
K = 10
CAND = 50
RRF_K = 60


def load():
    qs = [json.loads(l) for l in open(DATA / "queries.jsonl")]
    qe = np.load(DATA / "query_emb.npy")
    qrels = {int(k): {int(d) for d in v} for k, v in json.loads((DATA / "qrels.json").read_text()).items()}
    exact = {int(k): v for k, v in json.loads((DATA / "exact_top10.json").read_text()).items()}
    for q, e in zip(qs, qe):
        q["vec"] = vec_literal(e)
        # Client-side segmentation for engines that need tokens: jieba search
        # mode, drop 1-char tokens and punctuation.
        q["terms"] = sorted({t for t in jieba.cut_for_search(q["text"]) if len(t) >= 2 and t.isalnum()})
    return qs, qrels, exact


def rrf(*lists):
    score = {}
    for lst in lists:
        for r, d in enumerate(lst):
            score[d] = score.get(d, 0) + 1 / (RRF_K + r + 1)
    return [d for d, _ in sorted(score.items(), key=lambda x: -x[1])][:K]


def metrics(results, qrels, exact, is_vector):
    rec, mrr, ann, zero = [], [], [], 0
    for qid, ids in results.items():
        ids = ids[:K]
        rel = qrels[qid]
        zero += not ids
        rec.append(len(set(ids) & rel) / len(rel))
        rr = 0.0
        for i, d in enumerate(ids):
            if d in rel:
                rr = 1 / (i + 1)
                break
        mrr.append(rr)
        if is_vector:
            ann.append(len(set(ids) & set(exact[qid])) / K)
    out = {"recall@10": round(statistics.mean(rec), 4), "mrr@10": round(statistics.mean(mrr), 4),
           "zero_hit_queries": zero}
    if is_vector:
        out["ann_recall@10"] = round(statistics.mean(ann), 4)
    return out


def run_methods(methods, qs, qrels, exact):
    out = {}
    for name, (fn, is_vector) in methods.items():
        try:
            for q in qs:                       # warm-up
                fn(q)
            lat, res = [], {}
            for q in qs:
                t0 = time.perf_counter()
                res[q["qid"]] = fn(q)
                lat.append(ms(t0))
            out[name] = {**metrics(res, qrels, exact, is_vector), "latency_ms": summarize(lat)}
        except Exception as e:
            out[name] = {"error": redact(repr(e))[:500]}
        print(name, json.dumps(out[name], ensure_ascii=False), flush=True)
    return out


def supabase(qs, qrels, exact):
    c = pg_connect()
    c.execute("set search_path = exp3, extensions, public")

    def q1(sql, *args):
        return [r[0] for r in c.execute(sql, args).fetchall()]

    state = {"ef": None}
    # Set once per connection (outside the timed path, except when it changes).
    c.execute("set pg_trgm.word_similarity_threshold = 0.3")

    def vec(ef, limit=K):
        def f(q):
            if state["ef"] != ef:
                c.execute(f"set hnsw.ef_search = {ef}")
                state["ef"] = ef
            return q1("select id from docs order by embedding <=> %s::vector limit %s", q["vec"], limit)
        return f

    def kw_simple(q, limit=K):
        return q1("select id from docs where to_tsvector('simple', body) @@ plainto_tsquery('simple', %s) "
                  "order by ts_rank(to_tsvector('simple', body), plainto_tsquery('simple', %s)) desc limit %s",
                  q["text"], q["text"], limit)

    def kw_trgm(q, limit=K):
        return q1("select id from docs where %s <%% body order by word_similarity(%s, body) desc limit %s",
                  q["text"], q["text"], limit)

    def kw_pgroonga_similar(q, limit=K):
        return q1("select id from docs where body &@* %s order by pgroonga_score(tableoid, ctid) desc limit %s",
                  q["text"], limit)

    def kw_pgroonga_terms(q, limit=K):
        if not q["terms"]:
            return []
        query = " OR ".join(q["terms"])
        return q1("select id from docs where body &@~ %s order by pgroonga_score(tableoid, ctid) desc limit %s",
                  query, limit)

    def kw_pgroonga_terms_tfidf(q, limit=K):
        # PGroonga's default score is plain term frequency; scorer_tf_idf is
        # the closest built-in to BM25.
        if not q["terms"]:
            return []
        return q1("select id from docs where body &@~ pgroonga_condition(%s, scorers => "
                  "ARRAY['scorer_tf_idf($index)']) order by pgroonga_score(tableoid, ctid) desc limit %s",
                  " OR ".join(q["terms"]), limit)

    def hybrid(kw):
        def f(q):
            return rrf(vec(100, CAND)(q), kw(q, CAND))
        return f

    methods = {
        "vector_hnsw_ef40": (vec(40), True),
        "vector_hnsw_ef100": (vec(100), True),
        "kw_simple_tsvector": (kw_simple, False),
        "kw_pg_trgm_wordsim0.3": (kw_trgm, False),
        "kw_pgroonga_similar_raw": (kw_pgroonga_similar, False),
        "kw_pgroonga_jieba_or": (kw_pgroonga_terms, False),
        "kw_pgroonga_jieba_or_tfidf": (kw_pgroonga_terms_tfidf, False),
        "hybrid_rrf_vec+pgroonga_similar": (hybrid(kw_pgroonga_similar), False),
        "hybrid_rrf_vec+pgroonga_jieba_or": (hybrid(kw_pgroonga_terms), False),
        "hybrid_rrf_vec+pgroonga_jieba_tfidf": (hybrid(kw_pgroonga_terms_tfidf), False),
    }
    out = run_methods(methods, qs, qrels, exact)
    c.execute("set hnsw.ef_search = 40")
    out["explain_vector"] = [r[0][:200] for r in c.execute(
        "explain select id from docs order by embedding <=> %s::vector limit 10", (qs[0]["vec"],)).fetchall()]
    out["explain_pgroonga"] = [r[0] for r in c.execute(
        "explain select id from docs where body &@* %s order by pgroonga_score(tableoid, ctid) desc limit 10",
        (qs[0]["text"],)).fetchall()]
    c.close()
    return out


def tidb(qs, qrels, exact):
    c = tidb_connect()
    cur = c.cursor()

    def q1(sql, *args):
        cur.execute(sql, args)
        return [r[0] for r in cur.fetchall()]

    def vec(q, limit=K):
        return q1("SELECT id FROM docs ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT %s", q["vec"], limit)

    def kw_fts_raw(q, limit=K):
        return q1("SELECT id FROM docs WHERE FTS_MATCH_WORD(%s, body) "
                  "ORDER BY FTS_MATCH_WORD(%s, body) DESC LIMIT %s", q["text"], q["text"], limit)

    def kw_fts_jieba(q, limit=K):
        t = " ".join(q["terms"]) or q["text"]
        return q1("SELECT id FROM docs WHERE FTS_MATCH_WORD(%s, body) "
                  "ORDER BY FTS_MATCH_WORD(%s, body) DESC LIMIT %s", t, t, limit)

    def hybrid(kw):
        def f(q):
            return rrf(vec(q, CAND), kw(q, CAND))
        return f

    methods = {
        "vector_hnsw": (vec, True),
        "kw_fts_multilingual_raw": (kw_fts_raw, False),
        "kw_fts_multilingual_jieba": (kw_fts_jieba, False),
        "hybrid_rrf_vec+fts_raw": (hybrid(kw_fts_raw), False),
        "hybrid_rrf_vec+fts_jieba": (hybrid(kw_fts_jieba), False),
    }
    out = run_methods(methods, qs, qrels, exact)
    for name, sql, arg in [
        ("explain_analyze_vector", "EXPLAIN ANALYZE SELECT id FROM docs ORDER BY VEC_COSINE_DISTANCE(embedding, %s) LIMIT 10", (qs[0]["vec"],)),
        ("explain_analyze_fts", "EXPLAIN ANALYZE SELECT id FROM docs WHERE FTS_MATCH_WORD(%s, body) "
                                "ORDER BY FTS_MATCH_WORD(%s, body) DESC LIMIT 10", (qs[0]["text"], qs[0]["text"])),
    ]:
        try:
            cur.execute(sql, arg)
            out[name] = [" | ".join(str(x) for x in r)[:600] for r in cur.fetchall()]
        except Exception as e:
            out[name] = redact(repr(e))
    c.close()
    return out


if __name__ == "__main__":
    side = sys.argv[1]
    qs, qrels, exact = load()
    res = {"supabase": supabase, "tidb": tidb}[side](qs, qrels, exact)
    res["n_queries"] = len(qs)
    save(f"04_search_{side}", res)
