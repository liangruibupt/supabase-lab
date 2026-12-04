"""Fetch catalog READMEs, chunk (SPEC §2), embed with Bedrock Titan v2, upsert into
Supabase intel.readme_chunks.

  .venv/bin/python load_readmes.py --limit 20   # sample: 20 repos, round-robin over categories
  .venv/bin/python load_readmes.py              # all catalog repos (phase 2)

Embeddings: amazon.titan-embed-text-v2:0, dimensions=1024, normalize=true.
Token counts come from the model response (inputTextTokenCount). Spend is
capped: the run stops before a call would push estimated cost past --max-usd.
Writes go through the Supavisor session pooler as postgres.
"""
import argparse
import csv
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import boto3
import requests

import common
from transform import CATEGORIES, chunk_text, utc_now_iso

MODEL_ID = "amazon.titan-embed-text-v2:0"
# shortcut: on-demand list price, us-east-1, $0.02 per 1M input tokens
# (https://aws.amazon.com/bedrock/pricing/); update if the price page changes.
USD_PER_1K_TOKENS = 0.00002
CATALOG = common.HERE / "catalog.csv"
RESULTS = common.HERE / "results"


class Budget:
    def __init__(self, max_usd):
        self.max_usd, self.tokens, self.calls = max_usd, 0, 0
        self.lock = threading.Lock()

    @property
    def usd(self):
        return self.tokens / 1000 * USD_PER_1K_TOKENS

    def check(self, est_tokens):
        with self.lock:
            if (self.tokens + est_tokens) / 1000 * USD_PER_1K_TOKENS > self.max_usd:
                raise RuntimeError(f"Bedrock budget ${self.max_usd} would be exceeded")

    def add(self, tokens):
        with self.lock:
            self.tokens += tokens
            self.calls += 1


def embed(client, budget, text):
    budget.check(len(text))  # chars >= tokens for Titan, a safe upper bound
    r = client.invoke_model(modelId=MODEL_ID, body=json.dumps(
        {"inputText": text, "dimensions": 1024, "normalize": True}))
    j = json.loads(r["body"].read())
    budget.add(j["inputTextTokenCount"])
    return j["embedding"]


def round_robin(rows):
    """Order catalog rows so any prefix spreads over categories; pgvector and tidb first."""
    first = [r for r in rows if r["repo_name"] in ("pgvector/pgvector", "pingcap/tidb")]
    rest = [r for r in rows if r not in first]
    buckets = {c: [r for r in rest if r["category"] == c] for c in CATEGORIES}
    out = list(first)
    while any(buckets.values()):
        for c in CATEGORIES:
            if buckets[c]:
                out.append(buckets[c].pop(0))
    return out


def vec(v):
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-usd", type=float, default=1.0)
    a = ap.parse_args()
    with CATALOG.open() as f:
        rows = round_robin(list(csv.DictReader(f)))
    if a.limit:
        rows = rows[: a.limit]
    bedrock = boto3.client("bedrock-runtime", region_name="us-east-1")
    budget = Budget(a.max_usd)
    http = requests.Session()
    conn = common.supabase_connect()
    per_repo, t_all = [], time.perf_counter()
    for row in rows:
        repo, cat = row["repo_name"], row["category"]
        t0 = time.perf_counter()
        url, text = common.fetch_readme(http, repo)
        if not text:
            per_repo.append({"repo_name": repo, "skipped": "no README"})
            print(f"{repo}: no README, skipped")
            continue
        chunks = chunk_text(text)
        tok0 = budget.tokens
        with ThreadPoolExecutor(4) as ex:
            embs = list(ex.map(lambda c: embed(bedrock, budget, c), chunks))
        with conn.transaction(), conn.cursor() as cur:
            for i, (c, e) in enumerate(zip(chunks, embs)):
                cur.execute(
                    "insert into intel.readme_chunks (repo_name, category, chunk_no, content, embedding) "
                    "values (%s, %s, %s, %s, %s::vector) on conflict (repo_name, chunk_no) do update "
                    "set category = excluded.category, content = excluded.content, "
                    "embedding = excluded.embedding", (repo, cat, i, c, vec(e)))
            # Remove chunks left over from a longer earlier README version.
            cur.execute("delete from intel.readme_chunks where repo_name = %s and chunk_no >= %s",
                        (repo, len(chunks)))
        info = {"repo_name": repo, "category": cat, "readme_url": url,
                "readme_chars": len(text), "chunks": len(chunks),
                "tokens": budget.tokens - tok0, "secs": round(time.perf_counter() - t0, 2)}
        per_repo.append(info)
        print(f"{repo}: {len(chunks)} chunks, {info['tokens']} tokens, {info['secs']}s")
    with conn.cursor() as cur:
        cur.execute("select count(*), count(distinct repo_name) from intel.readme_chunks")
        n_chunks, n_repos = cur.fetchone()
    conn.close()
    summary = {"model": MODEL_ID, "repos_requested": len(rows),
               "repos_loaded": sum(1 for r in per_repo if "chunks" in r),
               "chunks_written": sum(r.get("chunks", 0) for r in per_repo),
               "bedrock_calls": budget.calls, "input_tokens": budget.tokens,
               "est_cost_usd": round(budget.usd, 6), "usd_per_1k_tokens": USD_PER_1K_TOKENS,
               "wall_secs": round(time.perf_counter() - t_all, 1),
               "table_chunks": n_chunks, "table_repos": n_repos,
               "finished_at": utc_now_iso(), "per_repo": per_repo}
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / ("readmes_sample.json" if a.limit else "readmes_full.json")
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "per_repo"}))


if __name__ == "__main__":
    main()
