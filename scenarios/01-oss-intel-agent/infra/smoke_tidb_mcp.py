#!/usr/bin/env python3
"""Phase 2 smoke test: SigV4 MCP client -> TiDB MCP on AgentCore Runtime.

initialize, tools/list, one aggregate db_query, and two calls the read-only
guard and intel_ro must refuse (a write, and mysql.user). Writes
results/smoke_tidb_mcp.json.
"""
import json
import sys
import uuid

import boto3

import config as C
from smoke_gateway import mcp_post


def main():
    state = C.load_state()
    url = state["tidb_runtime"]["mcp_url"]
    creds = boto3.Session(region_name=C.REGION).get_credentials().get_frozen_credentials()
    hdr = {"X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"smoke-tidb-{uuid.uuid4().hex}"}
    out = {"runtime_arn": state["tidb_runtime"]["arn"]}

    st, sid, init = mcp_post(url, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "scn01-smoke", "version": "1"}}}, creds, hdr)
    out["initialize"] = {"status": st, "result": init}
    print("initialize", st, json.dumps(init)[:200])

    st, _, tl = mcp_post(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, creds, hdr, sid)
    names = [t["name"] for t in tl.get("result", {}).get("tools", [])] if isinstance(tl, dict) else tl
    out["tools_list"] = {"status": st, "tools": names}
    print("tools/list", st, names)

    queries = {
        "aggregate": "SELECT type, COUNT(*) AS n FROM intel.gh_events GROUP BY type ORDER BY n DESC",
        "write_refused": "DELETE FROM intel.repo_catalog WHERE repo_name = 'x/y'",
        "mysql_user": "SELECT user FROM mysql.user LIMIT 1",
    }
    for i, (k, q) in enumerate(queries.items(), start=3):
        st, _, r = mcp_post(url, {"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                  "params": {"name": "db_query", "arguments": {"sql_stmt": q}}}, creds, hdr, sid)
        out[k] = {"status": st, "sql": q, "result": r}
        print(k, st, json.dumps(r, ensure_ascii=False)[:300])

    p = C.INFRA_DIR / "results" / "smoke_tidb_mcp.json"
    p.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
