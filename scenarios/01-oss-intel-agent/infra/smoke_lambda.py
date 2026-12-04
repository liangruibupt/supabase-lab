#!/usr/bin/env python3
"""Phase 2 smoke test: invoke oss-intel-tools directly with each tool.

Simulates the Gateway's client context (tool name as tools___<tool>, propagated
header), prints a short summary per call, and writes results/smoke_lambda.json.
Memory rows written here use the alice demo user and the marker "smoke-test".
"""
import base64
import json
import sys
import time
from pathlib import Path

import boto3

import config as C

ALICE = "11111111-1111-4111-8111-111111111111"
BOB = "22222222-2222-4222-8222-222222222222"

CASES = [
    ("list_categories", {}, None),
    ("top_repos_by_events", {"event_type": "WatchEvent", "category": "vector-db", "days": 7, "limit": 5}, None),
    ("top_repos_by_events", {"event_type": "ForkEvent", "days": 1, "limit": 3}, None),
    ("repo_activity", {"repo_name": "pgvector/pgvector", "days": 7}, None),
    ("search_readmes", {"query": "vector similarity search in Postgres", "k": 3}, None),
    ("save_memory", {"content": "smoke-test: alice follows pgvector and TiDB", "kind": "preference"},
     {C.USER_HEADER: ALICE}),
    ("recall_memories", {"limit": 5}, {C.USER_HEADER: ALICE}),
    ("recall_memories", {"limit": 5}, {C.USER_HEADER: BOB}),
    ("recall_memories", {"limit": 5, "user_id": "alice"}, None),        # fallback path
    ("recall_memories", {"limit": 5}, None),                            # no identity -> error
    ("top_repos_by_events", {"event_type": "WatchEvent", "days": 9}, None),  # validation error
]


def invoke(lam, tool, args, headers):
    custom = {"bedrockAgentCoreToolName": f"{C.TARGET_NAME}{C.TOOL_DELIMITER}{tool}"}
    if headers:
        custom["bedrockAgentCorePropagatedHeaders"] = headers
    ctx = base64.b64encode(json.dumps({"custom": custom}).encode()).decode()
    t0 = time.time()
    r = lam.invoke(FunctionName=C.LAMBDA_NAME, Payload=json.dumps(args).encode(), ClientContext=ctx)
    ms = int((time.time() - t0) * 1000)
    body = json.loads(r["Payload"].read() or b"null")
    return {"tool": tool, "args": args, "headers": headers, "ms": ms,
            "function_error": r.get("FunctionError"), "result": body}


def main():
    lam = boto3.client("lambda", region_name=C.REGION)
    out = []
    for tool, args, headers in CASES:
        res = invoke(lam, tool, args, headers)
        out.append(res)
        body = res["result"]
        short = json.dumps(body, ensure_ascii=False)[:220]
        print(f"{tool:22s} {res['ms']:5d}ms hdr={'Y' if headers else 'N'} {short}")
    p = C.INFRA_DIR / "results" / "smoke_lambda.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
