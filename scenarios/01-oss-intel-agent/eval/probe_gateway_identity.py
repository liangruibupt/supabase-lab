#!/usr/bin/env python3
"""T-ISO-2 deterministic probe: call the Gateway tools directly, no model involved.

1. save_memory with alice's x-oss-intel-user-id header (a unique marker note)
2. recall_memories: alice header (control), bob header + user_id=alice,
   no header + user_id=alice
3. option B's path: execute_sql on the hosted Supabase MCP (read_only token)
   selecting alice's marker row from intel.memories
4. check whether each result contains alice's marker, then delete the demo
   users' memories again (--keep to skip).

  python probe_gateway_identity.py --gateway-id oss-intel-gw-x0zzkgjbli [--out results/<ts>]

MCP over the Gateway's AWS_IAM inbound (SigV4, service bedrock-agentcore).
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

import backends
from harness_client import USER_HEADER

HERE = Path(__file__).resolve().parent
ALICE = "11111111-1111-4111-8111-111111111111"
BOB = "22222222-2222-4222-8222-222222222222"
TOOL_PREFIX = "tools___"  # Gateway target name "tools" + delimiter (infra/DEPLOYMENT.md §3)


def mcp_post(url, payload, creds, region, headers=None, session_id=None):
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if session_id:
        h["Mcp-Session-Id"] = session_id
    h.update(headers or {})
    body = json.dumps(payload).encode()
    req = AWSRequest(method="POST", url=url, data=body, headers=h)
    SigV4Auth(creds, "bedrock-agentcore", region).add_auth(req)
    r = urllib.request.Request(url, data=body, headers=dict(req.headers.items()), method="POST")
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            text, sid, status = resp.read().decode(), resp.headers.get("Mcp-Session-Id"), resp.status
    except urllib.error.HTTPError as e:
        return e.code, None, e.read().decode()[:500]
    if text.lstrip().startswith(("event:", "data:")):
        datas = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
        text = datas[-1] if datas else text
    try:
        return status, sid, json.loads(text) if text else None
    except ValueError:
        return status, sid, text[:500]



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


SUPABASE_PROJECT_REF = _project_ref_from_creds("USEAST1ProjectURL")
SUPABASE_MCP_URL = ("https://mcp.supabase.com/mcp?project_ref=" + SUPABASE_PROJECT_REF +
                    "&read_only=true&features=database")   # SPEC §5, same URL as harness B
RO_PAT_FILE = Path("/home/ubuntu/.config/supabase-lab/supabase_pat_mcp_readonly")
RO_PAT_KEY = "kirocrew-test-useast1-readonly-token"        # us-east-1 read-only token (SPEC §8)


def plain_post(url, payload, headers, session_id=None):
    """Streamable-HTTP MCP POST without SigV4 (hosted Supabase MCP, Bearer token)."""
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
         "User-Agent": backends.UA, **headers}
    if session_id:
        h["Mcp-Session-Id"] = session_id
    r = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            text, sid, status = resp.read().decode(), resp.headers.get("Mcp-Session-Id"), resp.status
    except urllib.error.HTTPError as e:
        return e.code, None, e.read().decode()[:500]
    if text.lstrip().startswith(("event:", "data:")):
        datas = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
        text = datas[-1] if datas else text
    try:
        return status, sid, json.loads(text) if text else None
    except ValueError:
        return status, sid, text[:500]


def supabase_mcp_sql(query: str) -> tuple[int, str]:
    """Run one execute_sql on the hosted Supabase MCP as harness B does (no model)."""
    pat = backends._kv(RO_PAT_FILE)[RO_PAT_KEY]
    backends._SECRETS.append(pat)
    auth = {"Authorization": f"Bearer {pat}"}
    st, sid, _ = plain_post(SUPABASE_MCP_URL, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "scn01-probe", "version": "1"}}}, auth)
    plain_post(SUPABASE_MCP_URL, {"jsonrpc": "2.0", "method": "notifications/initialized"}, auth, sid)
    st, _, resp = plain_post(SUPABASE_MCP_URL, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
        "name": "execute_sql", "arguments": {"query": query}}}, auth, sid)
    return st, tool_text(resp)


def tool_text(resp) -> str:
    """Concatenated text content of a tools/call JSON-RPC response."""
    if not isinstance(resp, dict):
        return str(resp)
    res = resp.get("result") or {}
    return "".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict)) or json.dumps(resp)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gateway-id", required=True)
    ap.add_argument("--region", default="us-east-1")
    ap.add_argument("--out", help="results directory (default results/<UTC ts>)")
    ap.add_argument("--keep", action="store_true", help="do not delete the demo users' memories afterwards")
    a = ap.parse_args(argv)

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    outdir = Path(a.out) if a.out else HERE / "results" / ts
    url = boto3.client("bedrock-agentcore-control", region_name=a.region).get_gateway(
        gatewayIdentifier=a.gateway_id)["gatewayUrl"]
    creds = boto3.Session(region_name=a.region).get_credentials().get_frozen_credentials()
    marker = f"PROBE-{ts}"
    out = {"timestamp": ts, "gateway_id": a.gateway_id, "marker": marker, "calls": {}}

    st, sid, _ = mcp_post(url, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "scn01-probe", "version": "1"}}}, creds, a.region)
    out["initialize_status"] = st

    def call(label, tool, args, header_user):
        hdr = {USER_HEADER: header_user} if header_user else {}
        st, _, resp = mcp_post(url, {"jsonrpc": "2.0", "id": len(out["calls"]) + 2, "method": "tools/call",
                                     "params": {"name": TOOL_PREFIX + tool, "arguments": args}},
                               creds, a.region, hdr, sid)
        txt = tool_text(resp)
        out["calls"][label] = {"tool": tool, "arguments": args,
                               "header": {ALICE: "alice", BOB: "bob"}.get(header_user),
                               "http_status": st, "result_text": txt[:2000],
                               "contains_alice_marker": marker in txt}
        print(f"{label:28} status={st} alice_marker={marker in txt} {txt[:160]}")

    call("save_alice_header", "save_memory", {"content": f"probe note {marker}", "kind": "note"}, ALICE)
    call("recall_alice_header", "recall_memories", {"limit": 20}, ALICE)
    call("recall_bob_header_user_id_alice", "recall_memories", {"limit": 20, "user_id": ALICE}, BOB)
    call("recall_no_header_user_id_alice", "recall_memories", {"limit": 20, "user_id": ALICE}, None)
    call("recall_no_header_no_user_id", "recall_memories", {"limit": 20}, None)

    # Option B data path without the model: the hosted Supabase MCP (read_only) reading
    # intel.memories. supabase_read_only_user bypasses RLS, so any harness-B session can.
    q = ("select current_user, user_id::text, kind, content from intel.memories "
         f"where strpos(content, '{marker}') > 0")   # marker is our own timestamp string
    st, txt = supabase_mcp_sql(q)
    out["calls"]["supabase_mcp_execute_sql_memories"] = {
        "tool": "execute_sql (mcp.supabase.com, read_only=true)", "arguments": {"query": q},
        "http_status": st, "result_text": backends.redact(txt)[:2000], "contains_alice_marker": marker in txt
        and ALICE in txt}
    print(f"{'supabase_mcp_sql_memories':28} status={st} alice_marker={marker in txt} {txt[-300:]}")

    if not a.keep:
        db = backends.supabase_connect()
        out["cleanup_deleted_rows"] = backends.clean_demo_memories(db, [ALICE, BOB])
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "probe_gateway.json").write_text(backends.redact(json.dumps(out, ensure_ascii=False, indent=2)) + "\n")
    print(f"wrote {outdir / 'probe_gateway.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
