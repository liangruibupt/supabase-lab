"""Step 2: embed corpus and queries with Amazon Bedrock Titan Text Embeddings V2.

1024 dimensions, normalize=true (unit vectors, so cosine = inner product).
Also computes exact brute-force top-10 neighbours per query with numpy (the
ground truth for ANN recall). Records input token counts and estimated cost.
Outputs: data/doc_emb.npy, data/query_emb.npy, data/exact_top10.json,
results/02_embed.json.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor

import boto3
import numpy as np
from botocore.config import Config

from common import DATA, save

MODEL = "amazon.titan-embed-text-v2:0"
DIM = 1024
PRICE_PER_1K = 0.00002   # USD, on-demand, us-east-1 (Bedrock pricing page)
rt = boto3.client("bedrock-runtime", region_name="us-east-1",
                  config=Config(retries={"max_attempts": 10, "mode": "adaptive"},
                                max_pool_connections=16))


def embed(text):
    body = json.dumps({"inputText": text, "dimensions": DIM, "normalize": True})
    r = json.loads(rt.invoke_model(modelId=MODEL, body=body)["body"].read())
    return r["embedding"], r["inputTextTokenCount"]


def run(texts):
    with ThreadPoolExecutor(12) as ex:
        out = list(ex.map(embed, texts))
    return np.array([e for e, _ in out], dtype=np.float32), sum(t for _, t in out)


def main():
    docs = [json.loads(l) for l in open(DATA / "corpus.jsonl")]
    qs = [json.loads(l) for l in open(DATA / "queries.jsonl")]
    t0 = time.time()
    qe, qtok = run([q["text"] for q in qs])
    de, dtok = run([d["text"] for d in docs])
    secs = time.time() - t0
    np.save(DATA / "doc_emb.npy", de)
    np.save(DATA / "query_emb.npy", qe)
    sims = qe @ de.T
    top = np.argsort(-sims, axis=1)[:, :10]
    exact = {q["qid"]: [int(docs[j]["id"]) for j in row] for q, row in zip(qs, top)}
    (DATA / "exact_top10.json").write_text(json.dumps(exact))
    tok = qtok + dtok
    save("02_embed", {
        "model": MODEL, "dimensions": DIM, "normalize": True,
        "n_docs": len(docs), "n_queries": len(qs),
        "tokens": {"docs": dtok, "queries": qtok, "total": tok},
        "est_cost_usd": round(tok / 1000 * PRICE_PER_1K, 4),
        "price_per_1k_tokens_usd": PRICE_PER_1K,
        "wall_s": round(secs, 1), "concurrency": 12,
        "norm_check": [float(np.linalg.norm(de[0])), float(np.linalg.norm(qe[0]))],
    })


if __name__ == "__main__":
    main()
