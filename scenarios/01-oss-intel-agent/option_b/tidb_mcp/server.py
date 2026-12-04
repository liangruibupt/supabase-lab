#!/usr/bin/env python3
"""Read-only TiDB MCP server for harness B, built on PingCAP's official server.

Reuses the FastMCP app from `pytidb[mcp]` (pytidb.ext.mcp.server): its
connection lifespan (TIDB_HOST/PORT/USERNAME/PASSWORD/DATABASE env vars, TLS
auto-enabled for TiDB Cloud hosts), instructions and read tools. Changes:

1. Removes the tools that write or change identity: db_execute,
   db_create_user, db_remove_user, and switch_database (it takes a
   username/password argument, so the agent could switch credentials).
2. Replaces db_query with a guarded version: one statement, leading keyword
   in an allowlist, a server-side MAX_EXECUTION_TIME, and a row cap. This is a
   guardrail; the security boundary is the DB account (intel_ro: SELECT ON
   intel.* only, SPEC section 3.1).
3. Serves stateless streamable HTTP on 0.0.0.0:8000/mcp plus GET /ping, the
   contract AgentCore Runtime expects for serverProtocol=MCP.

pytidb 0.0.14 imports mcp.server.fastmcp, which MCP Python SDK 2.x removed,
so this server pins mcp<2 (see requirements.txt).
"""
import os
import re

from mcp.server.fastmcp import Context
from mcp.server.transport_security import TransportSecuritySettings
from pytidb.ext.mcp.server import log, mcp
from sqlalchemy import text
from starlette.requests import Request
from starlette.responses import JSONResponse

MAX_ROWS = int(os.environ.get("TIDB_MCP_MAX_ROWS", "200"))
MAX_EXECUTION_MS = int(os.environ.get("TIDB_MCP_MAX_EXECUTION_MS", "15000"))
READ_KEYWORDS = ("select", "with", "show", "describe", "desc", "explain")
_LEADING_COMMENT = re.compile(r"^\s*(--[^\n]*\n|/\*.*?\*/|\s)*", re.S)

for name in ("db_execute", "db_create_user", "db_remove_user", "switch_database",
             "db_query"):
    mcp.remove_tool(name)


def check_read_only(sql_stmt: str) -> str:
    """Return the statement without a trailing ';' or raise ValueError."""
    stmt = sql_stmt.strip().rstrip(";").strip()
    if not stmt:
        raise ValueError("empty statement")
    if ";" in stmt:
        # shortcut: also rejects ';' inside string literals; fine for analytics SQL.
        raise ValueError("only one statement per call")
    body = _LEADING_COMMENT.sub("", stmt, count=1)
    first = body.split(None, 1)[0].lower() if body else ""
    if first not in READ_KEYWORDS:
        raise ValueError(f"read-only server: statements must start with one of {READ_KEYWORDS}")
    return stmt


@mcp.tool(
    description=f"""
    Run ONE read-only SQL statement on TiDB (SELECT / WITH / SHOW / DESCRIBE / EXPLAIN).
    - Tables live in database `intel`; reference them as intel.<table>.
    - At most {MAX_ROWS} rows are returned; aggregate in SQL and use LIMIT.
    - Each statement is stopped after {MAX_EXECUTION_MS} ms.
    """
)
def db_query(ctx: Context, sql_stmt: str) -> dict:
    stmt = check_read_only(sql_stmt)
    tidb = ctx.request_context.lifespan_context.tidb
    with tidb.tidb_client.db_engine.connect() as conn:
        conn.execute(text(f"SET SESSION max_execution_time = {MAX_EXECUTION_MS}"))
        result = conn.execute(text(stmt))
        if not result.returns_rows:
            return {"rows": [], "truncated": False}
        cols = list(result.keys())
        rows = result.fetchmany(MAX_ROWS + 1)
    truncated = len(rows) > MAX_ROWS
    data = [{c: (v if isinstance(v, (int, float, str, type(None))) else str(v))
             for c, v in zip(cols, r)} for r in rows[:MAX_ROWS]]
    return {"rows": data, "truncated": truncated}


@mcp.custom_route("/ping", methods=["GET"])
async def ping(request: Request) -> JSONResponse:
    return JSONResponse({"status": "Healthy"})


def load_secret_into_env():
    """On AgentCore Runtime, read intel_ro from Secrets Manager (not env vars).

    TIDB_SECRET_ID names a JSON secret with keys host, port, user, password,
    database -- the same `oss-intel/tidb-ro` secret tools_a's Lambda reads.
    """
    secret_id = os.environ.get("TIDB_SECRET_ID")
    if not secret_id:
        return
    import json

    import boto3
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
    raw = boto3.client("secretsmanager", region_name=region).get_secret_value(
        SecretId=secret_id)["SecretString"]
    s = {k.lower(): str(v) for k, v in json.loads(raw).items()}
    os.environ.update({
        "TIDB_HOST": s["host"], "TIDB_PORT": s.get("port", "4000"),
        "TIDB_USERNAME": s["user"], "TIDB_PASSWORD": s["password"],
        "TIDB_DATABASE": s.get("database", "intel"),
    })


def main():
    load_secret_into_env()
    mcp.settings.host = os.environ.get("TIDB_MCP_HOST", "0.0.0.0")
    mcp.settings.port = int(os.environ.get("TIDB_MCP_PORT", "8000"))
    mcp.settings.stateless_http = True
    # FastMCP enables DNS-rebinding protection for a localhost default host and
    # would reject the Host header AgentCore Runtime forwards. Inbound auth is
    # done by Runtime (SigV4), so turn it off unless running on loopback.
    if mcp.settings.host not in ("127.0.0.1", "localhost"):
        mcp.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=False)
    log.info("starting read-only tidb mcp server on %s:%s/mcp",
             mcp.settings.host, mcp.settings.port)
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
