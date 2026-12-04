"""Pure config assembly for scenario 01 deploy/teardown (no AWS calls here).

Every request body that deploy.py sends is built by a function in this module
so tests/ can check it without cloud access. API shapes were checked against
botocore 1.44.18 (bedrock-agentcore-control / bedrock-agentcore service models)
and AWS CLI 2.36 `--generate-cli-skeleton`; see infra/README.md for sources.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

REGION = "us-east-1"
DEFAULT_ACCOUNT_ID = "123456789012"  # placeholder for --dry-run; real runs use sts get-caller-identity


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

SCN_DIR = Path(__file__).resolve().parent.parent
INFRA_DIR = SCN_DIR / "infra"
CRED_DIR = Path("/home/ubuntu/.config/supabase-lab")
STATE_PATH = INFRA_DIR / "state.json"

TAGS = {"project": "supabase-lab", "scenario": "01-oss-intel"}

# Role names are created by grant_permissions.sh (the user runs it).
ROLE_HARNESS = "oss-intel-harness-role"
ROLE_GATEWAY = "oss-intel-gateway-role"
ROLE_LAMBDA = "oss-intel-lambda-role"

ROLE_TIDB_MCP = "oss-intel-tidb-mcp-role"
ALL_ROLES = (ROLE_HARNESS, ROLE_GATEWAY, ROLE_LAMBDA, ROLE_TIDB_MCP)

SECRET_TIDB = "oss-intel/tidb-ro"        # SPEC §4
SECRET_SUPABASE = "oss-intel/supabase"   # SPEC §4

LAMBDA_NAME = "oss-intel-tools"          # SPEC §4
LAMBDA_HANDLER = "handler.lambda_handler"
LAMBDA_RUNTIME = "python3.12"
LAMBDA_ARCH = "arm64"
LAMBDA_TIMEOUT = 30
LAMBDA_MEMORY_MB = 512

GATEWAY_NAME = "oss-intel-gw"            # IAM templates match gateway/oss-intel-gw-*
TARGET_NAME = "tools"                    # Gateway tool names become tools___<tool>
GATEWAY_TOOL = "intel"                   # name of the gateway tool entry on the harness
TOOL_DELIMITER = "___"
USER_HEADER = "x-oss-intel-user-id"      # propagated to the Lambda (tools_a/handler.py)
MEMORY_TOOLS = ("save_memory", "recall_memories")

# Option B extras (option_b/README.md §4 "阶段 2 需要 infra 补的东西").
TIDB_MCP_RUNTIME = "oss_intel_tidb_mcp"          # CreateAgentRuntime: [a-zA-Z][a-zA-Z0-9_]{0,47}
ECR_REPO = "oss-intel-tidb-mcp"
API_KEY_PROVIDER = "oss-intel-supabase-mcp-ro"   # CreateApiKeyCredentialProvider: [a-zA-Z0-9\-_]+
SUPABASE_MCP_TOKEN_FILE = "supabase_pat_mcp_readonly"
SUPABASE_MCP_TOKEN_KEY = "kirocrew-test-useast1-readonly-token"

# SPEC §6 names are oss-intel-a / oss-intel-b, but CreateHarness.harnessName
# must match [a-zA-Z][a-zA-Z0-9_]{0,39} (no hyphen). See PR "Spec change request".
SPEC_HARNESS_A = "oss-intel-a"
SPEC_HARNESS_B = "oss-intel-b"


def api_harness_name(spec_name: str) -> str:
    name = spec_name.replace("-", "_")
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,39}", name):
        raise ValueError(f"invalid harness name {name!r}")
    return name


HARNESS_A = api_harness_name(SPEC_HARNESS_A)   # oss_intel_a
HARNESS_B = api_harness_name(SPEC_HARNESS_B)   # oss_intel_b
ENDPOINT_NAME = "eval"

# Sonnet 4.6 via the us cross-Region inference profile. Sonnet 5 / 5.5 reject
# `temperature` ("deprecated for this model", tested 2026-12-04), and SPEC §6
# requires temperature=0, so 4.6 is the newest Sonnet that satisfies the spec.
MODEL_ID = "us.anthropic.claude-sonnet-4-6"
MODEL_MAX_TOKENS = 4096
TEMPERATURE = 0.0
MAX_ITERATIONS = 12        # SPEC §6
TIMEOUT_SECONDS = 120      # SPEC §6
IDLE_SESSION_TIMEOUT = 120  # min 60; shorter idle = less billed microVM memory
MAX_LIFETIME = 900


# ------------------------------------------------------------------ helpers
def role_arn(account_id: str, role: str) -> str:
    return f"arn:aws:iam::{account_id}:role/{role}"


def parse_env_text(text: str) -> dict:
    """key=value lines (comments and blanks ignored, quotes stripped)."""
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith("export "):
            k = k[len("export "):].strip()
        out[k] = v.strip().strip('"').strip("'")
    return out


def _need(env: dict, key: str, source: str) -> str:
    v = env.get(key)
    if not v:
        raise KeyError(f"key {key} missing in {source}")  # names only, never values
    return v


def tidb_secret(tidb_env: dict, ro_env: dict) -> dict:
    """Secret oss-intel/tidb-ro. Keys match tools_a/handler.py tidb_conn()."""
    return {
        "host": _need(tidb_env, "TIDB_MYSQL_HOST", "tidb.env"),
        "port": int(tidb_env.get("TIDB_MYSQL_PORT") or 4000),
        "user": _need(ro_env, "TIDB_INTEL_RO_USER", "tidb_intel_ro.env"),
        "password": _need(ro_env, "TIDB_INTEL_RO_PASSWORD", "tidb_intel_ro.env"),
        "database": "intel",
    }


def pick_pooler(pooler_config) -> dict:
    """Pick the PRIMARY entry from GET /v1/projects/<ref>/config/database/pooler."""
    entries = pooler_config if isinstance(pooler_config, list) else [pooler_config]
    for e in entries:
        if e.get("database_type", "PRIMARY") == "PRIMARY" and e.get("db_host"):
            return e
    raise ValueError("no PRIMARY pooler entry with db_host")


def supabase_secret(roles_env: dict, pooler_entry: dict, project_ref: str = SUPABASE_PROJECT_REF) -> dict:
    """Secret oss-intel/supabase. Keys match tools_a/handler.py pg_conn().

    Supavisor session mode = pooler host on port 5432 (SPEC §4: session mode,
    IPv4). The pooler config reports 6543, which is transaction mode.
    Supavisor user names are <role>.<project_ref>.
    """
    return {
        "host": pooler_entry["db_host"],
        "port": 5432,
        "dbname": pooler_entry.get("db_name") or "postgres",
        "reader_user": f"intel_reader.{project_ref}",
        "reader_password": _need(roles_env, "INTEL_READER_PASSWORD", "supabase_intel_roles.env"),
        "memory_user": f"intel_memory.{project_ref}",
        "memory_password": _need(roles_env, "INTEL_MEMORY_PASSWORD", "supabase_intel_roles.env"),
    }


def secret_request(name: str, value: dict) -> dict:
    return {
        "Name": name,
        "Description": "scenario 01 oss-intel-tools credentials",
        "SecretString": json.dumps(value, separators=(",", ":")),
        "Tags": [{"Key": k, "Value": v} for k, v in TAGS.items()],
    }


# ------------------------------------------------------------------ Lambda
def lambda_create_request(account_id: str, zip_bytes: bytes) -> dict:
    return {
        "FunctionName": LAMBDA_NAME,
        "Runtime": LAMBDA_RUNTIME,
        "Architectures": [LAMBDA_ARCH],
        "Handler": LAMBDA_HANDLER,
        "Role": role_arn(account_id, ROLE_LAMBDA),
        "Code": {"ZipFile": zip_bytes},
        "Timeout": LAMBDA_TIMEOUT,
        "MemorySize": LAMBDA_MEMORY_MB,
        "Description": "Scenario 01 option A tools (6 tools, SPEC §4)",
        "Environment": {"Variables": {"LOG_LEVEL": "INFO"}},
        "Tags": dict(TAGS),
    }


def lambda_config_update_request(account_id: str) -> dict:
    req = lambda_create_request(account_id, b"")
    for k in ("Code", "Tags", "Architectures"):
        req.pop(k)
    return req


# ------------------------------------------------------------------ Gateway
def load_tool_schemas(path: Path) -> list:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    tools = data.get("tools") if isinstance(data, dict) else data
    if not isinstance(tools, list) or not tools:
        raise ValueError(f"{path}: expected a non-empty list of tool definitions")
    for t in tools:
        if not {"name", "description", "inputSchema"} <= set(t):
            raise ValueError(f"{path}: tool missing name/description/inputSchema")
        if t["inputSchema"].get("type") != "object":
            raise ValueError(f"{path}: {t['name']} inputSchema.type must be object")
    names = [t["name"] for t in tools]
    if len(set(names)) != len(names):
        raise ValueError(f"{path}: duplicate tool names")
    return tools


def gateway_create_request(account_id: str) -> dict:
    return {
        "name": GATEWAY_NAME,
        "description": "Scenario 01 option A tools + memory tools for option B",
        "roleArn": role_arn(account_id, ROLE_GATEWAY),
        "protocolType": "MCP",
        # Harness calls the gateway with SigV4 using its execution role
        # (harness tool outboundAuth.awsIam), so inbound auth is AWS_IAM.
        "authorizerType": "AWS_IAM",
        "tags": dict(TAGS),
    }


def gateway_target_request(gateway_id: str, lambda_arn: str, tools: list) -> dict:
    return {
        "gatewayIdentifier": gateway_id,
        "name": TARGET_NAME,
        "description": "oss-intel-tools Lambda",
        "targetConfiguration": {"mcp": {"lambda": {
            "lambdaArn": lambda_arn,
            "toolSchema": {"inlinePayload": copy.deepcopy(tools)},
        }}},
        "credentialProviderConfigurations": [{"credentialProviderType": "GATEWAY_IAM_ROLE"}],
        # Lets a caller-set identity header reach the Lambda if the harness
        # forwards it (phase 2 verifies; else tools fall back to user_id arg).
        "metadataConfiguration": {"allowedRequestHeaders": [USER_HEADER]},
    }


def gateway_target_update_request(gateway_id: str, target_id: str, lambda_arn: str, tools: list) -> dict:
    req = gateway_target_request(gateway_id, lambda_arn, tools)
    req["targetId"] = target_id
    return req


def gateway_tool_selector(gw_tool: str, tool: str) -> str:
    sel = f"@{gw_tool}/{TARGET_NAME}{TOOL_DELIMITER}{tool}"
    if len(sel) > 64:
        raise ValueError(f"allowedTools selector too long: {sel}")
    return sel


# ------------------------------------------------------------------ Harness
def _environment() -> dict:
    return {"agentCoreRuntimeEnvironment": {
        "lifecycleConfiguration": {
            "idleRuntimeSessionTimeout": IDLE_SESSION_TIMEOUT,
            "maxLifetime": MAX_LIFETIME,
        },
        "networkConfiguration": {"networkMode": "PUBLIC"},   # SPEC §6
    }}


def _model() -> dict:
    return {"bedrockModelConfig": {
        "modelId": MODEL_ID,
        "maxTokens": MODEL_MAX_TOKENS,
        "temperature": TEMPERATURE,
    }}


def _gateway_tool(gateway_arn: str, name: str = GATEWAY_TOOL) -> dict:
    return {"type": "agentcore_gateway", "name": name, "config": {"agentCoreGateway": {
        "gatewayArn": gateway_arn, "outboundAuth": {"awsIam": {}}}}}


def _apply_spec_invariants(req: dict, name: str, account_id: str) -> dict:
    req["harnessName"] = name
    req["executionRoleArn"] = role_arn(account_id, ROLE_HARNESS)
    req["environment"] = _environment()
    req["model"] = _model()
    req["memory"] = {"disabled": {}}           # SPEC §6: long-term memory only in Supabase
    req["maxIterations"] = MAX_ITERATIONS
    req["timeoutSeconds"] = TIMEOUT_SECONDS
    req["tags"] = {**req.get("tags", {}), **TAGS, "option": name[-1]}
    return req


def harness_a_request(account_id: str, gateway_arn: str, system_prompt: str) -> dict:
    if not system_prompt.strip():
        raise ValueError("empty system prompt")
    req = {
        "systemPrompt": [{"text": system_prompt}],
        "tools": [_gateway_tool(gateway_arn)],
        # Only the gateway's tools: no shell/file/web built-ins.
        "allowedTools": [f"@{GATEWAY_TOOL}"],
    }
    return _apply_spec_invariants(req, HARNESS_A, account_id)


_PLACEHOLDER = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")


def substitute(obj, values: dict):
    """Replace ${NAME} placeholders in every string; leaves ${arn:...} refs alone."""
    if isinstance(obj, dict):
        return {k: substitute(v, values) for k, v in obj.items()}
    if isinstance(obj, list):
        return [substitute(v, values) for v in obj]
    if isinstance(obj, str):
        return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), obj)
    return obj


def unresolved_placeholders(obj) -> set:
    found = set()
    if isinstance(obj, dict):
        for v in obj.values():
            found |= unresolved_placeholders(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= unresolved_placeholders(v)
    elif isinstance(obj, str):
        found |= set(_PLACEHOLDER.findall(obj))
    return found


CREATE_HARNESS_KEYS = {
    "harnessName", "clientToken", "executionRoleArn", "environment", "environmentArtifact",
    "environmentVariables", "authorizerConfiguration", "model", "systemPrompt", "tools",
    "skills", "allowedTools", "memory", "truncation", "hooks", "maxIterations", "maxTokens",
    "timeoutSeconds", "tags",
}


def prompt_blocks(markdown: str) -> list:
    """The ```text blocks of option_b/system_prompt_b.md: [base (A and B), B-only schema]."""
    blocks = [b.strip() for b in re.findall(r"^```text\n(.*?)^```", markdown, re.S | re.M)]
    if len(blocks) != 2 or not all(blocks):
        raise ValueError(f"system_prompt_b.md: expected 2 non-empty ```text blocks, found {len(blocks)}")
    return blocks


def system_prompts(markdown: str) -> tuple:
    """(prompt A, prompt B). SPEC §5: A uses the shared base, B adds the schema block."""
    base, schema = prompt_blocks(markdown)
    return base, base + "\n\n" + schema


def _check_template(req: dict, keys: set, what: str) -> None:
    left = unresolved_placeholders(req)
    if left:
        raise ValueError(f"unresolved placeholders in {what}: {sorted(left)}")
    unknown = set(req) - keys
    if unknown:
        raise ValueError(f"unknown keys in {what}: {sorted(unknown)}")


def harness_b_request(account_id: str, template: dict, values: dict, system_prompt: str | None = None) -> dict:
    """Fill option_b/harness_b.json and enforce SPEC §5/§6 invariants.

    - placeholders ${NAME} filled from `values`; any left over is an error
      (${arn:...} credential-provider references are left for the harness)
    - same model/limits/memory/network as A
    - the gateway tool may expose ONLY save_memory and recall_memories
    - no '*' or built-in selectors (shell, files) in allowedTools
    - remote MCP headers may only hold ${arn:...} references, never a literal token
    """
    req = substitute(copy.deepcopy(template), values)
    _check_template(req, CREATE_HARNESS_KEYS, "harness_b.json")
    if system_prompt is not None:
        req["systemPrompt"] = [{"text": system_prompt}]
    if not req.get("systemPrompt") or not req["systemPrompt"][0].get("text", "").strip():
        raise ValueError("harness B has no system prompt")
    for t in req.get("tools", []):
        for hk, hv in ((t.get("config") or {}).get("remoteMcp", {}).get("headers") or {}).items():
            if not re.fullmatch(r"\$\{arn:aws:bedrock-agentcore:[^}]+:token-vault/default/apikeycredentialprovider/[^}]+\}", hv):
                raise ValueError(f"tool {t.get('name')}: header {hk} must be a ${{arn:...}} credential reference")

    tools = req.setdefault("tools", [])
    gw_tools = [t for t in tools if t.get("type") == "agentcore_gateway"]
    if not gw_tools:
        tools.append(_gateway_tool(values["GATEWAY_ARN"]))
        gw_tools = [tools[-1]]
    for t in gw_tools:
        t.setdefault("config", {}).setdefault("agentCoreGateway", {})["gatewayArn"] = values["GATEWAY_ARN"]
    gw_names = {t["name"] for t in gw_tools}
    mem_selectors = {gateway_tool_selector(n, m) for n in gw_names for m in MEMORY_TOOLS}

    allowed = list(req.get("allowedTools") or [])
    for sel in allowed:
        if sel == "*" or not sel.startswith("@") or sel.startswith("@builtin") or sel.startswith("@*"):
            raise ValueError(f"harness B allowedTools must not include {sel!r}")
        base = sel[1:].split("/", 1)[0]
        if base in gw_names and sel not in mem_selectors:
            raise ValueError(f"harness B may only use the memory tools on the gateway, not {sel!r}")
    for sel in sorted(mem_selectors):
        if sel not in allowed:
            allowed.append(sel)
    req["allowedTools"] = allowed
    return _apply_spec_invariants(req, HARNESS_B, account_id)


def harness_update_request(create_req: dict, harness_id: str) -> dict:
    """UpdateHarness wraps some optional members in {optionalValue: ...}."""
    req = {k: copy.deepcopy(v) for k, v in create_req.items() if k not in ("harnessName", "tags", "clientToken")}
    req["harnessId"] = harness_id
    for k in ("memory", "authorizerConfiguration", "environmentArtifact"):
        if k in req:
            req[k] = {"optionalValue": req[k]}
    return req


def endpoint_request(harness_id: str, target_version: str | None) -> dict:
    req = {"harnessId": harness_id, "endpointName": ENDPOINT_NAME,
           "description": "scenario 01 eval endpoint", "tags": dict(TAGS)}
    if target_version:
        req["targetVersion"] = str(target_version)
    return req


# ------------------------------------------------------------------ option B: TiDB MCP runtime, Supabase MCP key
CREATE_RUNTIME_KEYS = {
    "agentRuntimeName", "agentRuntimeArtifact", "roleArn", "networkConfiguration", "clientToken",
    "description", "authorizerConfiguration", "requestHeaderConfiguration", "protocolConfiguration",
    "lifecycleConfiguration", "hooksConfiguration", "environmentVariables", "filesystemConfigurations",
    "capacityProviderConfiguration", "cpuConfigurations", "tags", "platformVersion", "allowedPorts",
    "resourceConfigurations", "workloadIdentityTemplateArn",
}


def ecr_image_uri(account_id: str, tag: str) -> str:
    return f"{account_id}.dkr.ecr.{REGION}.amazonaws.com/{ECR_REPO}:{tag}"


def ecr_repo_request() -> dict:
    return {"repositoryName": ECR_REPO, "imageScanningConfiguration": {"scanOnPush": True},
            "tags": [{"Key": k, "Value": v} for k, v in TAGS.items()]}


def tidb_runtime_request(account_id: str, template: dict, image_uri: str) -> dict:
    """Fill option_b/tidb_mcp/runtime_config.json; enforce name, role, MCP, secret id."""
    values = {"TIDB_MCP_IMAGE_URI": image_uri,
              "TIDB_MCP_RUNTIME_ROLE_ARN": role_arn(account_id, ROLE_TIDB_MCP),
              "ACCOUNT_ID": account_id, "REGION": REGION}
    req = substitute(copy.deepcopy(template), values)
    _check_template(req, CREATE_RUNTIME_KEYS, "runtime_config.json")
    req["agentRuntimeName"] = TIDB_MCP_RUNTIME
    req["roleArn"] = role_arn(account_id, ROLE_TIDB_MCP)
    req["agentRuntimeArtifact"] = {"containerConfiguration": {"containerUri": image_uri}}
    req["networkConfiguration"] = {"networkMode": "PUBLIC"}
    req["protocolConfiguration"] = {"serverProtocol": "MCP"}
    env = req.setdefault("environmentVariables", {})
    if env.get("TIDB_SECRET_ID", SECRET_TIDB) != SECRET_TIDB:
        raise ValueError("TiDB MCP must read oss-intel/tidb-ro (its role may read nothing else)")
    env["TIDB_SECRET_ID"] = SECRET_TIDB
    req["lifecycleConfiguration"] = {"idleRuntimeSessionTimeout": IDLE_SESSION_TIMEOUT, "maxLifetime": MAX_LIFETIME}
    req["tags"] = {**req.get("tags", {}), **TAGS, "option": "b"}
    return req


def runtime_update_request(create_req: dict, runtime_id: str) -> dict:
    req = {k: copy.deepcopy(v) for k, v in create_req.items() if k not in ("agentRuntimeName", "tags", "clientToken")}
    req["agentRuntimeId"] = runtime_id
    return req


def runtime_mcp_url(runtime_arn: str, qualifier: str = "DEFAULT") -> str:
    """Remote MCP URL of an AgentCore Runtime (option_b/README.md §4 placeholder table)."""
    from urllib.parse import quote
    return (f"https://bedrock-agentcore.{REGION}.amazonaws.com/runtimes/"
            f"{quote(runtime_arn, safe='')}/invocations?qualifier={qualifier}")


def api_key_provider_request(token: str) -> dict:
    """The whole header value is stored ('Bearer ' + token); the harness header is
    only the ${arn:...} reference (option_b/README.md §3)."""
    token = token.strip()
    if not token or token.lower().startswith("bearer "):
        raise ValueError("expected a bare token")
    return {"name": API_KEY_PROVIDER, "apiKey": "Bearer " + token, "tags": dict(TAGS)}


def api_key_provider_arn(account_id: str) -> str:
    return (f"arn:aws:bedrock-agentcore:{REGION}:{account_id}:token-vault/default/"
            f"apikeycredentialprovider/{API_KEY_PROVIDER}")


# ------------------------------------------------------------------ output safety
_SECRET_KEY = re.compile(r"(password|secret|token$|authorization|api[-_]?key|zipfile)", re.I)


def redact(obj):
    """For --dry-run printing: hide secret-looking values and remote MCP headers."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "headers" and isinstance(v, dict):
                out[k] = {hk: "<redacted>" for hk in v}
            elif _SECRET_KEY.search(str(k)):
                out[k] = "<redacted>"
            else:
                out[k] = redact(v)
        return out
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, bytes):
        return f"<{len(obj)} bytes>"
    return obj


# ------------------------------------------------------------------ state
def load_state(path: Path = STATE_PATH) -> dict:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save_state(state: dict, path: Path = STATE_PATH) -> None:
    p = Path(path)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(p)


TEARDOWN_ORDER = (
    "endpoint_b", "endpoint_a", "harness_b", "harness_a",
    "tidb_runtime", "api_key_provider",
    "gateway_target", "gateway", "lambda", "ecr_repo", "secret_supabase", "secret_tidb",
)


def teardown_cli_commands(state: dict, region: str = REGION) -> list:
    """Exact AWS CLI commands to remove what state.json records, in reverse deploy order."""
    cmds = []
    r = f"--region {region}"
    for key in TEARDOWN_ORDER:
        item = state.get(key)
        if not item:
            continue
        if key.startswith("endpoint_"):
            cmds.append(f"aws bedrock-agentcore-control delete-harness-endpoint {r} "
                        f"--harness-id {item['harnessId']} --endpoint-name {item['endpointName']}")
        elif key.startswith("harness_"):
            cmds.append(f"aws bedrock-agentcore-control delete-harness {r} --harness-id {item['id']}")
        elif key == "tidb_runtime":
            cmds.append(f"aws bedrock-agentcore-control delete-agent-runtime {r} --agent-runtime-id {item['id']}")
        elif key == "api_key_provider":
            cmds.append(f"aws bedrock-agentcore-control delete-api-key-credential-provider {r} --name {item['name']}")
        elif key == "ecr_repo":
            cmds.append(f"aws ecr delete-repository {r} --repository-name {item['name']} --force")
        elif key == "gateway_target":
            cmds.append(f"aws bedrock-agentcore-control delete-gateway-target {r} "
                        f"--gateway-identifier {item['gatewayId']} --target-id {item['id']}")
        elif key == "gateway":
            cmds.append(f"aws bedrock-agentcore-control delete-gateway {r} --gateway-identifier {item['id']}")
        elif key == "lambda":
            cmds.append(f"aws lambda delete-function {r} --function-name {LAMBDA_NAME}")
            cmds.append(f"aws logs delete-log-group {r} --log-group-name /aws/lambda/{LAMBDA_NAME}")
        elif key.startswith("secret_"):
            cmds.append(f"aws secretsmanager delete-secret {r} --secret-id {item['name']} --recovery-window-in-days 7")
    return cmds


def iam_teardown_commands(box_role: str = "openclaw-bedrock-OpenClawInstanceRole-4GeeSV4z0qo7") -> list:
    """Admin-only cleanup of what grant_permissions.sh created."""
    cmds = [f"aws iam delete-role-policy --role-name {box_role} --policy-name OssIntelPassRole"]
    for role in ALL_ROLES:
        cmds.append(f"aws iam delete-role-policy --role-name {role} --policy-name {role}-policy")
        cmds.append(f"aws iam delete-role --role-name {role}")
    return cmds
