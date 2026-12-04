#!/usr/bin/env python3
"""Deploy scenario 01 (phase 2). Idempotent: re-running reuses what exists.

Steps, in order (each records ids/ARNs in infra/state.json, gitignored):
  secrets   -> oss-intel/tidb-ro, oss-intel/supabase (Secrets Manager)
  lambda    -> oss-intel-tools (python3.12 arm64, zip from tools_a/build.sh)
  gateway   -> oss-intel-gw (MCP, AWS_IAM inbound) + Lambda target "tools"
  harness_a -> oss_intel_a (+ endpoint "eval"); prompt = base block of option_b/system_prompt_b.md
  tidb_mcp  -> ECR repo oss-intel-tidb-mcp, ARM64 image of option_b/tidb_mcp (tag = content
               hash), AgentCore Runtime oss_intel_tidb_mcp (MCP protocol)
  api_key   -> AgentCore Identity API key provider oss-intel-supabase-mcp-ro
               (value "Bearer <read-only Supabase token>")
  harness_b -> oss_intel_b (+ endpoint "eval") from option_b/harness_b.json

Usage:
  .venv/bin/python deploy.py --dry-run              # print redacted requests, no AWS writes
  .venv/bin/python deploy.py                        # all steps
  .venv/bin/python deploy.py --steps gateway,harness_a --update

Secrets are read from local files, sent only to Secrets Manager / AgentCore
Identity / docker login (stdin), and never printed. Prerequisite: the user ran
grant_permissions.sh.
"""
from __future__ import annotations

import argparse
import base64
import glob
import hashlib
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import config as C

STEPS = ("secrets", "lambda", "gateway", "harness_a", "tidb_mcp", "api_key", "harness_b")


def log(msg: str) -> None:
    print(f"[deploy] {msg}", flush=True)


def read_env(name: str) -> dict:
    return C.parse_env_text((C.CRED_DIR / name).read_text(encoding="utf-8"))


def wait_for(get, ok=("READY", "ACTIVE"), bad=("FAILED", "CREATE_FAILED", "UPDATE_FAILED",
                                               "UPDATE_UNSUCCESSFUL", "DELETE_FAILED"),
             what="resource", timeout=900, every=10):
    t0 = time.time()
    while True:
        status, detail = get()
        if status in ok:
            return detail
        if status in bad:
            raise RuntimeError(f"{what} reached {status}: {detail.get('failureReason') or detail.get('statusReasons')}")
        if time.time() - t0 > timeout:
            raise TimeoutError(f"{what} still {status} after {timeout}s")
        log(f"waiting for {what}: {status}")
        time.sleep(every)


class Deployer:
    def __init__(self, args):
        self.args = args
        self.dry = args.dry_run
        self.state = C.load_state()
        if self.dry:
            self.account_id = args.account_id or C.DEFAULT_ACCOUNT_ID
            self.session = None
        else:
            import boto3
            self.session = boto3.Session(region_name=C.REGION)
            self.account_id = self.session.client("sts").get_caller_identity()["Account"]
        self.state["account_id"] = self.account_id
        self.state["region"] = C.REGION

    def client(self, name):
        return self.session.client(name, region_name=C.REGION)

    def save(self):
        if not self.dry:
            C.save_state(self.state)

    def show(self, title, req):
        log(f"{title}:\n{json.dumps(C.redact(req), indent=2, ensure_ascii=False, default=str)}")

    # -------------------------------------------------------------- secrets
    def step_secrets(self):
        tidb = C.tidb_secret(read_env("tidb.env"), read_env("tidb_intel_ro.env"))
        roles = read_env("supabase_intel_roles.env")
        if self.dry:
            pooler = {"db_host": "<pooler-host>", "db_name": "postgres", "database_type": "PRIMARY"}
        else:
            pooler = C.pick_pooler(self.fetch_pooler())
        supa = C.supabase_secret(roles, pooler)
        for key, name, value in (("secret_tidb", C.SECRET_TIDB, tidb), ("secret_supabase", C.SECRET_SUPABASE, supa)):
            req = C.secret_request(name, value)
            if self.dry:
                self.show(f"secret {name} (keys: {sorted(value)})", req)
                continue
            sm = self.client("secretsmanager")
            try:
                arn = sm.describe_secret(SecretId=name)["ARN"]
                sm.put_secret_value(SecretId=name, SecretString=req["SecretString"])
                log(f"secret {name}: exists, new version stored")
            except sm.exceptions.ResourceNotFoundException:
                arn = sm.create_secret(**req)["ARN"]
                log(f"secret {name}: created")
            self.state[key] = {"name": name, "arn": arn}
            self.save()

    def fetch_pooler(self):
        pat = C.parse_env_text((C.CRED_DIR / "supabase_pat").read_text(encoding="utf-8"))
        token = pat["kirocrew-test-useast1-token"]
        req = urllib.request.Request(
            f"https://api.supabase.com/v1/projects/{C.SUPABASE_PROJECT_REF}/config/database/pooler",
            headers={"Authorization": f"Bearer {token}", "User-Agent": "supabase-lab-scn01-infra/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)

    # -------------------------------------------------------------- lambda
    def lambda_zip(self) -> Path:
        if self.args.lambda_zip:
            return Path(self.args.lambda_zip)
        found = sorted(glob.glob(str(C.SCN_DIR / "tools_a" / "dist" / "*.zip")))
        if not found:
            raise FileNotFoundError("no tools_a/dist/*.zip: run tools_a/build.sh or pass --lambda-zip")
        return Path(found[-1])

    def step_lambda(self):
        path = self.lambda_zip() if not self.dry else None
        zip_bytes = path.read_bytes() if path else b""
        req = C.lambda_create_request(self.account_id, zip_bytes)
        if self.dry:
            self.show("lambda create_function", req)
            return
        lam = self.client("lambda")
        try:
            lam.get_function(FunctionName=C.LAMBDA_NAME)
            log(f"lambda {C.LAMBDA_NAME}: exists, updating code from {path.name}")
            lam.update_function_code(FunctionName=C.LAMBDA_NAME, ZipFile=zip_bytes, Architectures=[C.LAMBDA_ARCH])
            lam.get_waiter("function_updated_v2").wait(FunctionName=C.LAMBDA_NAME)
            lam.update_function_configuration(**C.lambda_config_update_request(self.account_id))
            lam.get_waiter("function_updated_v2").wait(FunctionName=C.LAMBDA_NAME)
        except lam.exceptions.ResourceNotFoundException:
            for attempt in range(6):  # a fresh role can take a few seconds to be assumable
                try:
                    lam.create_function(**req)
                    break
                except lam.exceptions.InvalidParameterValueException as e:
                    if "assumed" not in str(e) or attempt == 5:
                        raise
                    log("lambda role not assumable yet, retrying in 10s")
                    time.sleep(10)
            lam.get_waiter("function_active_v2").wait(FunctionName=C.LAMBDA_NAME)
            log(f"lambda {C.LAMBDA_NAME}: created")
        arn = lam.get_function(FunctionName=C.LAMBDA_NAME)["Configuration"]["FunctionArn"]
        self.state["lambda"] = {"name": C.LAMBDA_NAME, "arn": arn, "zip": path.name}
        self.save()

    # -------------------------------------------------------------- gateway
    def step_gateway(self):
        tools = C.load_tool_schemas(C.SCN_DIR / "tools_a" / "tool_schemas.json")
        gw_req = C.gateway_create_request(self.account_id)
        lambda_arn = (self.state.get("lambda") or {}).get("arn") or \
            f"arn:aws:lambda:{C.REGION}:{self.account_id}:function:{C.LAMBDA_NAME}"
        if self.dry:
            self.show("gateway create_gateway", gw_req)
            self.show("gateway create_gateway_target", C.gateway_target_request("<gateway-id>", lambda_arn, tools))
            return
        ac = self.client("bedrock-agentcore-control")
        gw = next((g for g in self.paginate(ac.list_gateways, "items") if g["name"] == C.GATEWAY_NAME), None)
        if gw:
            gw_id = gw["gatewayId"]
            log(f"gateway {C.GATEWAY_NAME}: exists ({gw_id})")
        else:
            gw_id = ac.create_gateway(**gw_req)["gatewayId"]
            log(f"gateway {C.GATEWAY_NAME}: created ({gw_id})")
        g = wait_for(lambda: (lambda d: (d["status"], d))(ac.get_gateway(gatewayIdentifier=gw_id)), what="gateway")
        self.state["gateway"] = {"id": gw_id, "arn": g["gatewayArn"], "url": g.get("gatewayUrl")}
        self.save()

        tg = next((t for t in self.paginate(ac.list_gateway_targets, "items", gatewayIdentifier=gw_id)
                   if t["name"] == C.TARGET_NAME), None)
        if tg and self.args.update:
            ac.update_gateway_target(**C.gateway_target_update_request(gw_id, tg["targetId"], lambda_arn, tools))
            log("gateway target: updated tool schemas")
        elif tg:
            log("gateway target: exists (pass --update to push new tool schemas)")
        else:
            tg = ac.create_gateway_target(**C.gateway_target_request(gw_id, lambda_arn, tools))
            log("gateway target: created")
        t_id = tg["targetId"]
        wait_for(lambda: (lambda d: (d["status"], d))(ac.get_gateway_target(gatewayIdentifier=gw_id, targetId=t_id)),
                 what="gateway target")
        self.state["gateway_target"] = {"id": t_id, "gatewayId": gw_id, "name": C.TARGET_NAME,
                                        "tools": [t["name"] for t in tools]}
        self.save()

    @staticmethod
    def paginate(fn, key, **kw):
        token = None
        while True:
            resp = fn(**kw, **({"nextToken": token} if token else {}))
            yield from resp.get(key, [])
            token = resp.get("nextToken")
            if not token:
                return

    # -------------------------------------------------------------- harnesses
    def gateway_arn(self):
        if self.dry and "gateway" not in self.state:
            return f"arn:aws:bedrock-agentcore:{C.REGION}:{self.account_id}:gateway/{C.GATEWAY_NAME}-xxxxxxxxxx"
        if "gateway" not in self.state:
            raise RuntimeError("run the gateway step first")
        return self.state["gateway"]["arn"]

    def prompts(self):
        md = (C.SCN_DIR / "option_b" / "system_prompt_b.md").read_text(encoding="utf-8")
        return C.system_prompts(md)

    def step_harness_a(self):
        prompt_a, _ = self.prompts()
        self.deploy_harness("harness_a", "endpoint_a", C.harness_a_request(self.account_id, self.gateway_arn(), prompt_a))

    # -------------------------------------------------------------- option B: TiDB MCP on AgentCore Runtime
    def image_tag(self, ctx: Path) -> str:
        h = hashlib.sha256()
        for p in sorted(ctx.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and "tests" not in p.parts:
                h.update(p.relative_to(ctx).as_posix().encode())
                h.update(p.read_bytes())
        return h.hexdigest()[:12]

    def step_tidb_mcp(self):
        ctx = C.SCN_DIR / "option_b" / "tidb_mcp"
        template = json.loads((ctx / "runtime_config.json").read_text(encoding="utf-8"))
        tag = self.image_tag(ctx)
        uri = C.ecr_image_uri(self.account_id, tag)
        req = C.tidb_runtime_request(self.account_id, template, uri)
        if self.dry:
            self.show("ecr create_repository", C.ecr_repo_request())
            log(f"docker build --platform linux/arm64 -t {uri} {ctx} && docker push {uri}")
            self.show("tidb_mcp create_agent_runtime", req)
            return
        ecr = self.client("ecr")
        try:
            ecr.create_repository(**C.ecr_repo_request())
            log(f"ecr repo {C.ECR_REPO}: created")
        except ecr.exceptions.RepositoryAlreadyExistsException:
            log(f"ecr repo {C.ECR_REPO}: exists")
        self.state["ecr_repo"] = {"name": C.ECR_REPO}
        self.save()
        have = self._image_exists(ecr, tag)   # tag = content hash of tidb_mcp/
        if not have:
            self.build_and_push(ecr, ctx, uri)
        self.state["ecr_repo"]["image"] = uri
        self.save()

        ac = self.client("bedrock-agentcore-control")
        rt = next((r for r in self.paginate(ac.list_agent_runtimes, "agentRuntimes")
                   if r["agentRuntimeName"] == C.TIDB_MCP_RUNTIME), None)
        if rt and (self.args.update or not have):
            ac.update_agent_runtime(**C.runtime_update_request(req, rt["agentRuntimeId"]))
            log(f"runtime {C.TIDB_MCP_RUNTIME}: updated to {tag}")
        elif rt:
            log(f"runtime {C.TIDB_MCP_RUNTIME}: exists")
        else:
            rt = ac.create_agent_runtime(**req)
            log(f"runtime {C.TIDB_MCP_RUNTIME}: created ({rt['agentRuntimeId']})")
        rid = rt["agentRuntimeId"]
        d = wait_for(lambda: (lambda x: (x["status"], x))(ac.get_agent_runtime(agentRuntimeId=rid)),
                     what="TiDB MCP runtime")
        arn = d["agentRuntimeArn"]
        self.state["tidb_runtime"] = {"id": rid, "arn": arn, "version": d.get("agentRuntimeVersion"),
                                      "image": uri, "mcp_url": C.runtime_mcp_url(arn)}
        self.save()

    @staticmethod
    def _image_exists(ecr, tag):
        try:
            ecr.describe_images(repositoryName=C.ECR_REPO, imageIds=[{"imageTag": tag}])
            return True
        except ecr.exceptions.ImageNotFoundException:
            return False

    def build_and_push(self, ecr, ctx: Path, uri: str):
        auth = ecr.get_authorization_token()["authorizationData"][0]
        user, password = base64.b64decode(auth["authorizationToken"]).decode().split(":", 1)
        registry = auth["proxyEndpoint"]
        # password goes to docker via stdin only, never argv or logs
        subprocess.run(["docker", "login", "--username", user, "--password-stdin", registry],
                       input=password.encode(), check=True, stdout=subprocess.DEVNULL)
        log(f"docker build {uri}")
        subprocess.run(["docker", "build", "--platform", "linux/arm64", "-t", uri, str(ctx)], check=True)
        subprocess.run(["docker", "push", uri], check=True)

    def step_api_key(self):
        env = C.parse_env_text((C.CRED_DIR / C.SUPABASE_MCP_TOKEN_FILE).read_text(encoding="utf-8"))
        req = C.api_key_provider_request(env[C.SUPABASE_MCP_TOKEN_KEY])
        if self.dry:
            self.show("create_api_key_credential_provider", req)
            return
        ac = self.client("bedrock-agentcore-control")
        try:
            ac.get_api_key_credential_provider(name=C.API_KEY_PROVIDER)
            ac.update_api_key_credential_provider(name=req["name"], apiKey=req["apiKey"])
            log(f"api key provider {C.API_KEY_PROVIDER}: exists, value refreshed")
            out = ac.get_api_key_credential_provider(name=C.API_KEY_PROVIDER)
        except ac.exceptions.ResourceNotFoundException:
            out = ac.create_api_key_credential_provider(**req)
            log(f"api key provider {C.API_KEY_PROVIDER}: created")
        self.state["api_key_provider"] = {"name": C.API_KEY_PROVIDER, "arn": out["credentialProviderArn"],
                                          "secretArn": (out.get("apiKeySecretArn") or {}).get("secretArn")}
        self.save()

    def placeholder_values(self, prompt_b: str) -> dict:
        rt = self.state.get("tidb_runtime") or {}
        if not rt and not self.dry:
            raise RuntimeError("run the tidb_mcp step first")
        values = {
            "ACCOUNT_ID": self.account_id, "REGION": C.REGION, "MODEL_ID": C.MODEL_ID,
            "GATEWAY_ARN": self.gateway_arn(),
            "MEMORY_TARGET_NAME": C.TARGET_NAME,
            "SUPABASE_PROJECT_REF": C.SUPABASE_PROJECT_REF,
            "HARNESS_ROLE_ARN": C.role_arn(self.account_id, C.ROLE_HARNESS),
            "SYSTEM_PROMPT_B": prompt_b,
            "TIDB_MCP_RUNTIME_URL": rt.get("mcp_url") or C.runtime_mcp_url(
                f"arn:aws:bedrock-agentcore:{C.REGION}:{self.account_id}:runtime/{C.TIDB_MCP_RUNTIME}-xxxxxxxxxx"),
        }
        for kv in self.args.set or []:
            k, v = kv.split("=", 1)
            values[k] = v
        return values

    def step_harness_b(self):
        template = json.loads((C.SCN_DIR / "option_b" / "harness_b.json").read_text(encoding="utf-8"))
        _, prompt_b = self.prompts()
        req = C.harness_b_request(self.account_id, template, self.placeholder_values(prompt_b))
        self.deploy_harness("harness_b", "endpoint_b", req)

    def deploy_harness(self, key, ep_key, req):
        name = req["harnessName"]
        if self.dry:
            self.show(f"{key} create_harness", req)
            self.show(f"{ep_key} create_harness_endpoint", C.endpoint_request("<harness-id>", "<version>"))
            return
        ac = self.client("bedrock-agentcore-control")
        h = next((x for x in self.paginate(ac.list_harnesses, "harnesses") if x["harnessName"] == name), None)
        if h and self.args.update:
            ac.update_harness(**C.harness_update_request(req, h["harnessId"]))
            log(f"harness {name}: updated")
        elif h:
            log(f"harness {name}: exists (pass --update to push config)")
        else:
            h = ac.create_harness(**req)["harness"]
            log(f"harness {name}: created ({h['harnessId']})")
        hid = h["harnessId"]
        d = wait_for(lambda: (lambda x: (x["status"], x))(ac.get_harness(harnessId=hid)["harness"]), what=f"harness {name}")
        self.state[key] = {"id": hid, "name": name, "arn": d["arn"], "version": d.get("harnessVersion"),
                           "model": C.MODEL_ID}
        self.save()

        eps = list(self.paginate(ac.list_harness_endpoints, "endpoints", harnessId=hid))
        ep = next((e for e in eps if e.get("endpointName") == C.ENDPOINT_NAME), None)
        if ep and self.args.update and d.get("harnessVersion"):
            ac.update_harness_endpoint(harnessId=hid, endpointName=C.ENDPOINT_NAME, targetVersion=str(d["harnessVersion"]))
        elif not ep:
            ac.create_harness_endpoint(**C.endpoint_request(hid, d.get("harnessVersion")))
            log(f"endpoint {name}/{C.ENDPOINT_NAME}: created")
        e = wait_for(lambda: (lambda x: (x["status"], x))(
            ac.get_harness_endpoint(harnessId=hid, endpointName=C.ENDPOINT_NAME)["endpoint"]), what="harness endpoint")
        self.state[ep_key] = {"harnessId": hid, "endpointName": C.ENDPOINT_NAME, "arn": e["arn"],
                              "liveVersion": e.get("liveVersion")}
        self.save()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--steps", default=",".join(STEPS), help=f"comma list from {STEPS}")
    ap.add_argument("--dry-run", action="store_true", help="assemble and print redacted requests only")
    ap.add_argument("--update", action="store_true", help="push new config to existing target/harnesses")
    ap.add_argument("--lambda-zip", help="path to the Lambda zip (default: newest tools_a/dist/*.zip)")
    ap.add_argument("--account-id", help="account id for --dry-run (default: placeholder 123456789012 from config.py)")
    ap.add_argument("--set", action="append", metavar="KEY=VALUE",
                    help="override a non-secret harness_b.json placeholder (e.g. TIDB_MCP_RUNTIME_URL)")
    args = ap.parse_args(argv)
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    bad = [s for s in steps if s not in STEPS]
    if bad:
        ap.error(f"unknown steps {bad}")
    d = Deployer(args)
    for s in STEPS:
        if s in steps:
            log(f"== step {s}")
            try:
                getattr(d, f"step_{s}")()
            except FileNotFoundError as e:
                if not args.dry_run:
                    raise
                log(f"skipped in dry run, input missing: {e.filename or e}")
    if not args.dry_run:
        log(f"state written to {C.STATE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
