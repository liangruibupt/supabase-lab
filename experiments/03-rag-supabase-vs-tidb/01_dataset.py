"""Step 1: build the corpus sample from mteb/T2Retrieval (Apache-2.0).

Picks N_QUERIES queries with relevance labels, keeps every passage they label
relevant (the mteb qrels are already binarised: every row has score 1),
then fills up with random distractor passages to N_DOCS. Passages are
deduplicated by exact text and truncated to MAX_CHARS characters.
Output: data/corpus.jsonl, data/queries.jsonl, data/qrels.json (gitignored),
results/01_dataset.json (stats only).
"""
import json
import random

import pyarrow.parquet as pq

from common import DATA, save

N_QUERIES = 200
N_DOCS = 10000
MAX_CHARS = 1000
SEED = 42
SRC = "https://huggingface.co/datasets/mteb/T2Retrieval"


def main():
    rnd = random.Random(SEED)
    corpus = pq.read_table(DATA / "t2_corpus_dev-00000-of-00001.parquet").to_pydict()
    queries = pq.read_table(DATA / "t2_queries_dev-00000-of-00001.parquet").to_pydict()
    qrels = pq.read_table(DATA / "t2_data_dev-00000-of-00001.parquet").to_pydict()
    text_of = {i: ((t or "") + "\n" + x if t else x) for i, t, x in
               zip(corpus["_id"], corpus["title"], corpus["text"])}
    qtext = dict(zip(queries["_id"], queries["text"]))
    rel = {}
    for q, d, s in zip(qrels["query-id"], qrels["corpus-id"], qrels["score"]):
        if s >= 1 and d in text_of:
            rel.setdefault(q, {})[d] = int(s)
    # Keep queries with 1..10 labelled passages so the sample stays small and
    # recall@10 is reachable.
    cand = sorted(q for q, ds in rel.items() if 1 <= len(ds) <= 10 and q in qtext)
    rnd.shuffle(cand)
    picked = cand[:N_QUERIES]
    keep = set()
    for q in picked:
        keep.update(rel[q])
    pool = [d for d in corpus["_id"] if d not in keep]
    rnd.shuffle(pool)
    seen_text, docs = {}, []
    remap = {}
    for d in list(sorted(keep)) + pool:
        if len(docs) >= N_DOCS and d not in keep:
            break
        t = text_of[d].strip()[:MAX_CHARS]
        if not t:
            continue
        if t in seen_text:          # dedup: map duplicate ids onto the first one
            remap[d] = seen_text[t]
            continue
        seen_text[t] = d
        docs.append({"id": len(docs) + 1, "src_id": d, "text": t})
    src2id = {x["src_id"]: x["id"] for x in docs}
    for d, first in remap.items():
        src2id[d] = src2id[first]
    qrels_out, qs = {}, []
    for i, q in enumerate(picked, 1):
        qs.append({"qid": i, "src_id": q, "text": qtext[q]})
        qrels_out[i] = {}
        for d, s in rel[q].items():
            if d in src2id:
                qrels_out[i][src2id[d]] = max(s, qrels_out[i].get(src2id[d], 0))
    with open(DATA / "corpus.jsonl", "w") as f:
        for x in docs:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with open(DATA / "queries.jsonl", "w") as f:
        for x in qs:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    (DATA / "qrels.json").write_text(json.dumps(qrels_out))
    lens = sorted(len(x["text"]) for x in docs)
    nrel = [len(v) for v in qrels_out.values()]
    save("01_dataset", {
        "source": SRC, "license": "apache-2.0 (dataset card); upstream T2Ranking",
        "seed": SEED, "n_docs": len(docs), "n_queries": len(qs),
        "n_relevant_docs": len(keep), "duplicates_removed": len(remap),
        "max_chars": MAX_CHARS,
        "doc_chars": {"min": lens[0], "p50": lens[len(lens) // 2], "max": lens[-1],
                      "total": sum(lens)},
        "relevant_per_query": {"min": min(nrel), "mean": round(sum(nrel) / len(nrel), 2),
                               "max": max(nrel)},
        "relevance_scale": "binary (mteb qrels: all rows score=1)",
        "query_examples": [x["text"] for x in qs[:5]],
    })


if __name__ == "__main__":
    main()
