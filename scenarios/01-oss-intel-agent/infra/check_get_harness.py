#!/usr/bin/env python3
"""Phase 2 check: does GetHarness echo remote_mcp header values?

Expected: harness B's Supabase MCP Authorization header shows only the
${arn:...apikeycredentialprovider/...} reference. Also checks that no value of
the read-only token appears anywhere in the GetHarness / GetApiKeyCredentialProvider
responses. Prints and stores header values only when they are ${arn:...} refs.
"""
import json
import re
import sys

import boto3

import config as C

REF = re.compile(r"^\$\{arn:aws:bedrock-agentcore:[^}]+:token-vault/default/apikeycredentialprovider/[^}]+\}$")


def main():
    state = C.load_state()
    token = C.parse_env_text((C.CRED_DIR / C.SUPABASE_MCP_TOKEN_FILE).read_text(encoding="utf-8"))[
        C.SUPABASE_MCP_TOKEN_KEY].strip()
    ac = boto3.client("bedrock-agentcore-control", region_name=C.REGION)
    out = {}
    for which in ("a", "b"):
        h = ac.get_harness(harnessId=state[f"harness_{which}"]["id"])["harness"]
        raw = json.dumps(h, default=str)
        headers = {}
        for t in h.get("tools", []):
            for k, v in ((t.get("config") or {}).get("remoteMcp", {}).get("headers") or {}).items():
                headers[f"{t['name']}.{k}"] = v if REF.match(v) else "<NOT A REFERENCE: value withheld>"
        out[which] = {"harness": h["harnessName"], "status": h.get("status"),
                      "remote_mcp_headers": headers, "token_in_response": token in raw}
    p = ac.get_api_key_credential_provider(name=C.API_KEY_PROVIDER)
    out["api_key_provider"] = {"keys": sorted(k for k in p if k != "ResponseMetadata"),
                               "token_in_response": token in json.dumps(p, default=str)}
    print(json.dumps(out, indent=2))
    (C.INFRA_DIR / "results" / "check_get_harness.json").write_text(json.dumps(out, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
