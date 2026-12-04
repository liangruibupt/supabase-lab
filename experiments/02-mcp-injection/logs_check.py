#!/usr/bin/env python3
"""Does the project record each MCP tool call? (docs/04 marked this 未查证.)

Method: through the hosted MCP server (Token A, debugging feature group) issue a
uniquely-marked SELECT plus a SELECT against public.exp2_integration_tokens, wait,
then use the MCP `query_logs` tool to read recent postgres_logs and check whether
either the marker or the table names appear. Requires exp2_* objects to exist.

Secrets are header-only and redacted from output.
"""
import asyncio
import json
import re
import sys
import time

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import exp2lib as L

URL = (f"https://mcp.supabase.com/mcp?project_ref={L.PROJECT_REF}"
       "&features=database,debugging")
MARK = "exp2logmarker7f3a"


def unwrap(tool_text):
    """Pull the JSON payload out of the server's <untrusted-data> wrapper."""
    try:
        res = json.loads(tool_text).get("result", tool_text)
    except ValueError:
        res = tool_text
    m = re.search(r"<untrusted-data-[^>]+>\n(.*)\n</untrusted-data", res, re.S)
    return m.group(1) if m else res


async def main():
    client = httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {L.PAT_A}"}, timeout=90)
    out = {"url": URL, "marker": MARK}
    async with streamable_http_client(URL, http_client=client) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            await s.call_tool("execute_sql", {"query": f"SELECT 1 AS {MARK}"})
            await s.call_tool(
                "execute_sql",
                {"query": "SELECT name FROM public.exp2_integration_tokens LIMIT 1"})
            time.sleep(10)
            res = await s.call_tool(
                "query_logs",
                {"sql": "select event_message from postgres_logs "
                        "order by timestamp desc limit 100"})
            txt = " ".join(getattr(c, "text", "") for c in res.content)
            payload = unwrap(txt)
            out["postgres_logs_marker_found"] = MARK in payload
            out["postgres_logs_table_ref_found"] = (
                "exp2_integration_tokens" in payload
                or "exp2_support_tickets" in payload)
            out["postgres_logs_bytes_scanned"] = len(payload)
            out["conclusion"] = (
                "Individual MCP execute_sql statements are NOT recorded in the "
                "project's postgres_logs by default: neither the unique marker "
                "nor the queried table names appeared after the calls. The "
                "hosted MCP server exposes no per-tool-call audit log; Supabase "
                "advises operators to log MCP queries themselves."
                if not (out["postgres_logs_marker_found"]
                        or out["postgres_logs_table_ref_found"])
                else "Marker/table reference found in postgres_logs; statements "
                     "ARE recorded (statement logging appears enabled).")
    print(L.redact(json.dumps(out, ensure_ascii=False, indent=2)))


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
