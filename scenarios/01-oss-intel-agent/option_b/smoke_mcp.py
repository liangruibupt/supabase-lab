#!/usr/bin/env python3
"""Local smoke tests for option B's two MCP data paths (phase 1, no AWS).

  supabase : connect to the hosted Supabase MCP exactly as harness B will
             (URL params + Authorization: Bearer header), list tools, run
             `select 1`, and probe what the read-only Postgres user can reach.
  tidb     : connect to a locally running option_b/tidb_mcp server
             (streamable HTTP on 127.0.0.1:8000/mcp), list tools, run
             `select 1`, and check that writes are refused.

The Supabase token is the read-only us-east-1 PAT
(supabase_pat_mcp_readonly, key kirocrew-test-useast1-readonly-token).
Credentials are read from the local key=value files, kept in memory, sent only
as an HTTP header, and redacted from everything written to stdout/results/.
Usage:
  .venv/bin/python smoke_mcp.py supabase > results/supabase_mcp_smoke.json
  .venv/bin/python smoke_mcp.py tidb     > results/tidb_mcp_smoke.json
"""
import asyncio
import json
import os
import sys

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pathlib import Path

def _project_ref_from_creds(url_key: str) -> str:
    """Read the Supabase project ref from the local credential file (not hard-coded in the repo)."""
    path = Path.home() / ".config/supabase-lab/supabase_pat"
    if not path.exists():
        return "<project-ref>"
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == url_key:
            return value.strip().split("//", 1)[1].split(".", 1)[0]
    return "<project-ref>"

PROJECT_REF = _project_ref_from_creds("USEAST1ProjectURL")
SUPABASE_URL = (
    f"https://mcp.supabase.com/mcp?project_ref={PROJECT_REF}"
    "&read_only=true&features=database"
)
# Read-only us-east-1 token (Database RO, project-scoped). The same file also
# holds an unrelated Seoul token under another key; do not use that one.
PAT_FILE = os.path.expanduser("~/.config/supabase-lab/supabase_pat_mcp_readonly")
PAT_KEY = "kirocrew-test-useast1-readonly-token"
WIDE_PAT_FILE = os.path.expanduser("~/.config/supabase-lab/supabase_pat")  # redaction only
TIDB_ENV = os.path.expanduser("~/.config/supabase-lab/tidb.env")
TIDB_RO_ENV = os.path.expanduser("~/.config/supabase-lab/tidb_intel_ro.env")
TIDB_LOCAL_URL = os.environ.get("TIDB_MCP_URL", "http://127.0.0.1:8000/mcp")


def load_kv(path):
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


SECRETS = sorted(
    {v for f in (PAT_FILE, WIDE_PAT_FILE, TIDB_ENV, TIDB_RO_ENV) for k, v in load_kv(f).items()
     if len(v) >= 8 and not any(s in k for s in ("URL", "Name", "PORT", "HOST"))},
    key=len, reverse=True,
)


def redact(s):
    for v in SECRETS:
        s = s.replace(v, "<REDACTED>")
    return s


def text_of(result, limit=1200):
    body = " ".join(getattr(c, "text", "") or "" for c in result.content)
    return {"is_error": bool(result.is_error), "text": redact(body)[:limit]}


async def run(url, headers, calls):
    """Open one MCP session, list tools, then run (tool, args) calls in order."""
    out = {"url": url}
    http = httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=120))
    async with http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            tools = await client.list_tools()
            out["tools"] = sorted(t.name for t in tools.tools)
            out["calls"] = []
            for label, tool, args in calls:
                try:
                    res = await client.call_tool(tool, args)
                    out["calls"].append({"label": label, "tool": tool, **text_of(res)})
                except Exception as e:  # noqa: BLE001
                    out["calls"].append({"label": label, "tool": tool,
                                         "exception": redact(str(e))[:600]})
    return out


SUPABASE_CALLS = [
    ("select_1", "execute_sql", {"query": "select 1 as one"}),
    ("whoami", "execute_sql", {"query":
        "select current_user, session_user, "
        "(select rolbypassrls from pg_roles where rolname = current_user) as bypassrls, "
        "current_setting('transaction_read_only') as tx_read_only"}),
    ("intel_objects", "execute_sql", {"query":
        "select table_schema, table_name from information_schema.tables "
        "where table_schema = 'intel' order by 1, 2"}),
    # Counts only, never content: can the MCP's read-only user read every
    # user's memories (i.e. does RLS stop it)?
    ("memories_visible_count", "execute_sql", {"query":
        "select count(*) as n from intel.memories"}),
    ("memories_privs", "execute_sql", {"query":
        "select has_table_privilege('supabase_read_only_user','intel.memories','select') "
        "as can_select_memories, "
        "has_table_privilege('supabase_read_only_user','intel.readme_chunks','select') "
        "as can_select_chunks"}),
    ("ro_user_memberships", "execute_sql", {"query":
        "select r.rolname as granted_role from pg_auth_members m "
        "join pg_roles r on r.oid = m.roleid join pg_roles u on u.oid = m.member "
        "where u.rolname = 'supabase_read_only_user' order by 1"}),
    ("pg_roles_visible", "execute_sql", {"query":
        "select count(*) as n from pg_roles"}),
    ("auth_users_visible_count", "execute_sql", {"query":
        "select count(*) as n from auth.users"}),
    # Write probe: a TEMP table vanishes with the session, so nothing to clean up.
    ("write_probe_temp_table", "execute_sql", {"query":
        "create temp table optb_write_probe(x int)"}),
]

TIDB_CALLS = [
    ("select_1", "db_query", {"sql_stmt": "SELECT 1 AS one"}),
    ("whoami", "db_query", {"sql_stmt": "SELECT CURRENT_USER() AS u, DATABASE() AS db"}),
    ("grants", "db_query", {"sql_stmt": "SHOW GRANTS"}),
    ("intel_tables", "db_query", {"sql_stmt":
        "SELECT table_name, table_rows FROM information_schema.tables "
        "WHERE table_schema = 'intel'"}),
    ("mysql_user_probe", "db_query", {"sql_stmt": "SELECT COUNT(*) AS n FROM mysql.user"}),
    # db_query does not enforce read-only by itself; this checks the DB account does.
    ("write_probe_via_db_query", "db_query", {"sql_stmt":
        "CREATE TABLE intel.optb_write_probe (x INT)"}),
]


async def main(target):
    if target == "supabase":
        pat = load_kv(PAT_FILE)[PAT_KEY]
        res = await run(SUPABASE_URL, {"Authorization": f"Bearer {pat}"}, SUPABASE_CALLS)
    elif target == "tidb":
        res = await run(TIDB_LOCAL_URL, {}, TIDB_CALLS)
    else:
        sys.exit("usage: smoke_mcp.py supabase|tidb")
    print(redact(json.dumps(res, ensure_ascii=False, indent=2)))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else ""))
