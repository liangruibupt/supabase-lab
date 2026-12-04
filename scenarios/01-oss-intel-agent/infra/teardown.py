#!/usr/bin/env python3
"""Remove what deploy.py created, in reverse order, using infra/state.json.

  .venv/bin/python teardown.py            # print the plan (exact CLI commands), delete nothing
  .venv/bin/python teardown.py --yes      # try the deletes with boto3

Order: harness endpoints -> harness B, A -> TiDB MCP runtime -> Supabase MCP
API key provider -> gateway target -> gateway -> Lambda -> ECR repo (with its
images) -> secrets (7-day recovery window). Any delete that fails (for example
because a Kiro Crew safety rule blocks it, or AccessDenied) is listed at the
end as the exact AWS CLI command for the user to run. IAM roles and the box
PassRole policy were created by the admin and are only printed, never deleted.
"""
from __future__ import annotations

import argparse
import sys
import time

import config as C


def log(msg):
    print(f"[teardown] {msg}", flush=True)


def gone(fn, not_found, timeout=600):
    """Poll fn() until it raises not_found (resource deleted)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            fn()
        except not_found:
            return True
        time.sleep(10)
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="actually delete (default: print plan only)")
    args = ap.parse_args(argv)
    state = C.load_state()
    cmds = C.teardown_cli_commands(state)
    if not cmds:
        log(f"nothing recorded in {C.STATE_PATH}")
    if not args.yes:
        log("plan (reverse deploy order):")
        for c in cmds:
            print("  " + c)
        log("admin-only IAM cleanup (after the above):")
        for c in C.iam_teardown_commands():
            print("  " + c)
        return 0

    import boto3
    s = boto3.Session(region_name=C.REGION)
    ac = s.client("bedrock-agentcore-control")
    lam = s.client("lambda")
    sm = s.client("secretsmanager")
    logs = s.client("logs")
    nf_ac = ac.exceptions.ResourceNotFoundException
    failed = []

    def attempt(key, cmd_prefix, fn, wait=None):
        try:
            fn()
            if wait and not wait():
                raise TimeoutError("still present after 10 min")
            log(f"deleted {key}")
            state.pop(key, None)
            C.save_state(state)
        except Exception as e:  # noqa: BLE001 - report every failure, keep going
            log(f"FAILED {key}: {type(e).__name__}")
            failed.extend(c for c in cmds if c.startswith(cmd_prefix) and _mentions(c, state.get(key)))

    for key in ("endpoint_b", "endpoint_a"):
        ep = state.get(key)
        if ep:
            attempt(key, "aws bedrock-agentcore-control delete-harness-endpoint",
                    lambda ep=ep: ac.delete_harness_endpoint(harnessId=ep["harnessId"], endpointName=ep["endpointName"]),
                    lambda ep=ep: gone(lambda: ac.get_harness_endpoint(harnessId=ep["harnessId"],
                                                                       endpointName=ep["endpointName"]), nf_ac))
    for key in ("harness_b", "harness_a"):
        h = state.get(key)
        if h:
            attempt(key, "aws bedrock-agentcore-control delete-harness --",
                    lambda h=h: ac.delete_harness(harnessId=h["id"]),
                    lambda h=h: gone(lambda: ac.get_harness(harnessId=h["id"]), nf_ac))
    rt = state.get("tidb_runtime")
    if rt:
        attempt("tidb_runtime", "aws bedrock-agentcore-control delete-agent-runtime",
                lambda: ac.delete_agent_runtime(agentRuntimeId=rt["id"]),
                lambda: gone(lambda: ac.get_agent_runtime(agentRuntimeId=rt["id"]), nf_ac))
    kp = state.get("api_key_provider")
    if kp:
        attempt("api_key_provider", "aws bedrock-agentcore-control delete-api-key-credential-provider",
                lambda: ac.delete_api_key_credential_provider(name=kp["name"]))
    t = state.get("gateway_target")
    if t:
        attempt("gateway_target", "aws bedrock-agentcore-control delete-gateway-target",
                lambda: ac.delete_gateway_target(gatewayIdentifier=t["gatewayId"], targetId=t["id"]),
                lambda: gone(lambda: ac.get_gateway_target(gatewayIdentifier=t["gatewayId"], targetId=t["id"]), nf_ac))
    g = state.get("gateway")
    if g:
        attempt("gateway", "aws bedrock-agentcore-control delete-gateway --",
                lambda: ac.delete_gateway(gatewayIdentifier=g["id"]),
                lambda: gone(lambda: ac.get_gateway(gatewayIdentifier=g["id"]), nf_ac))
    if state.get("lambda"):
        def drop_lambda():
            lam.delete_function(FunctionName=C.LAMBDA_NAME)
            try:
                logs.delete_log_group(logGroupName=f"/aws/lambda/{C.LAMBDA_NAME}")
            except logs.exceptions.ResourceNotFoundException:
                pass
        attempt("lambda", "aws ", drop_lambda)
    repo = state.get("ecr_repo")
    if repo:
        attempt("ecr_repo", "aws ecr delete-repository",
                lambda: s.client("ecr").delete_repository(repositoryName=repo["name"], force=True))
    for key in ("secret_supabase", "secret_tidb"):
        sec = state.get(key)
        if sec:
            attempt(key, "aws secretsmanager delete-secret",
                    lambda sec=sec: sm.delete_secret(SecretId=sec["name"], RecoveryWindowInDays=7))

    if failed:
        log("some deletes failed; run these yourself (in this order):")
        for c in failed:
            print("  " + c)
    log("admin-only IAM cleanup (grant_permissions.sh created these):")
    for c in C.iam_teardown_commands():
        print("  " + c)
    return 1 if failed else 0


def _mentions(cmd: str, item) -> bool:
    if not item:
        return False
    if "lambda" in cmd or "logs" in cmd:
        return C.LAMBDA_NAME in cmd
    return any(str(v) in cmd for v in item.values() if isinstance(v, str))


if __name__ == "__main__":
    sys.exit(main())
