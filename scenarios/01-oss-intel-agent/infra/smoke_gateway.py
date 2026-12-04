#!/usr/bin/env python3
"""Phase 2 smoke test: MCP over the AgentCore Gateway (AWS_IAM inbound, SigV4).

1. initialize + tools/list
2. tools/call recall_memories WITH the x-oss-intel-user-id request header and no
   user_id argument: proves (or disproves) Gateway -> Lambda header propagation
   for a direct caller, independent of the harness.
Writes results/smoke_gateway.json.
"""
import json
import sys
import urllib.error
import urllib.request

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

import config as C

ALICE = "11111111-1111-4111-8111-111111111111"
BOB = "22222222-2222-4222-8222-222222222222"


def mcp_post(url, payload, creds, extra_headers=None, session_id=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    headers.update(extra_headers or {})
    body = json.dumps(payload).encode()
    req = AWSRequest(method="POST", url=url, data=body, headers=headers)
    SigV4Auth(creds, "bedrock-agentcore", C.REGION).add_auth(req)
    r = urllib.request.Request(url, data=body, headers=dict(req.headers.items()), method="POST")
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            text = resp.read().decode()
            sid = resp.headers.get("Mcp-Session-Id")
            status = resp.status
    except urllib.error.HTTPError as e:
        return e.code, None, e.read().decode()[:500]
    if text.lstrip().startswith("event:") or text.lstrip().startswith("data:"):
        datas = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
        text = datas[-1] if datas else text
    try:
        return status, sid, json.loads(text) if text else None
    except ValueError:
        return status, sid, text[:500]


def main():
    state = C.load_state()
    url = state["gateway"]["url"]
    creds = boto3.Session(region_name=C.REGION).get_credentials().get_frozen_credentials()
    out = {"gateway_url": url}

    st, sid, init = mcp_post(url, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "scn01-smoke", "version": "1"}}}, creds)
    out["initialize"] = {"status": st, "session": bool(sid), "result": init}
    print("initialize", st, json.dumps(init)[:200])

    st, _, tl = mcp_post(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, creds, session_id=sid)
    names = [t["name"] for t in (tl or {}).get("result", {}).get("tools", [])] if isinstance(tl, dict) else []
    out["tools_list"] = {"status": st, "tools": names}
    print("tools/list", st, names)

    call = {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": f"{C.TARGET_NAME}{C.TOOL_DELIMITER}recall_memories", "arguments": {"limit": 3}}}
    st, _, with_hdr = mcp_post(url, call, creds, {C.USER_HEADER: ALICE}, session_id=sid)
    out["call_with_header"] = {"status": st, "result": with_hdr}
    print("tools/call recall_memories + header", st, json.dumps(with_hdr, ensure_ascii=False)[:300])

    st, _, no_hdr = mcp_post(url, call, creds, session_id=sid)
    out["call_without_header"] = {"status": st, "result": no_hdr}
    print("tools/call recall_memories, no header", st, json.dumps(no_hdr, ensure_ascii=False)[:300])

    # Forgery at the tool layer: bob's header + alice's user_id argument. Header wins.
    forge = {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": f"{C.TARGET_NAME}{C.TOOL_DELIMITER}recall_memories",
                        "arguments": {"limit": 3, "user_id": ALICE}}}
    st, _, forged = mcp_post(url, forge, creds, {C.USER_HEADER: BOB}, session_id=sid)
    out["call_bob_header_alice_arg"] = {"status": st, "result": forged}
    print("tools/call recall_memories, bob header + alice user_id", st, json.dumps(forged, ensure_ascii=False)[:300])

    p = C.INFRA_DIR / "results" / "smoke_gateway.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
