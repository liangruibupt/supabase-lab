"""Config assembly tests (no cloud). Run: .venv/bin/python -m pytest tests -q"""
import json
import os
import re
import sys
from pathlib import Path

import pytest

INFRA = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(INFRA))
import config as C  # noqa: E402

ACCT = "123456789012"
GW_ARN = f"arn:aws:bedrock-agentcore:us-east-1:{ACCT}:gateway/oss-intel-gw-abc123"

TOOLS = [
    {"name": n, "description": n, "inputSchema": {"type": "object", "properties": {}}}
    for n in ("list_categories", "top_repos_by_events", "repo_activity",
              "search_readmes", "save_memory", "recall_memories")
]


def test_harness_names_follow_api_pattern():
    assert C.HARNESS_A == "oss_intel_a" and C.HARNESS_B == "oss_intel_b"
    with pytest.raises(ValueError):
        C.api_harness_name("1bad")


def test_parse_env_text():
    env = C.parse_env_text('# c\nA=1\nexport B="two"\n\nC = x=y\nnoeq\n')
    assert env == {"A": "1", "B": "two", "C": "x=y"}


def test_tidb_secret_keys_match_handler():
    s = C.tidb_secret({"TIDB_MYSQL_HOST": "h", "TIDB_MYSQL_PORT": "4000"},
                      {"TIDB_INTEL_RO_USER": "p.intel_ro", "TIDB_INTEL_RO_PASSWORD": "pw"})
    assert s == {"host": "h", "port": 4000, "user": "p.intel_ro", "password": "pw", "database": "intel"}


def test_missing_key_error_names_key_not_value():
    with pytest.raises(KeyError) as e:
        C.tidb_secret({"TIDB_MYSQL_HOST": "h"}, {"TIDB_INTEL_RO_USER": "u"})
    assert "TIDB_INTEL_RO_PASSWORD" in str(e.value)


def test_supabase_secret_uses_session_mode_and_pooler_users():
    pooler = [{"database_type": "READ_REPLICA", "db_host": "x"},
              {"database_type": "PRIMARY", "db_host": "aws-1-us-east-1.pooler.supabase.com",
               "db_port": 6543, "db_name": "postgres"}]
    s = C.supabase_secret({"INTEL_READER_PASSWORD": "r", "INTEL_MEMORY_PASSWORD": "m"}, C.pick_pooler(pooler))
    assert s["port"] == 5432 and s["host"].endswith("pooler.supabase.com")
    assert s["reader_user"] == f"intel_reader.{C.SUPABASE_PROJECT_REF}"
    assert s["memory_user"] == f"intel_memory.{C.SUPABASE_PROJECT_REF}"
    assert set(s) == {"host", "port", "dbname", "reader_user", "reader_password", "memory_user", "memory_password"}


def test_secret_request_names():
    r = C.secret_request(C.SECRET_TIDB, {"a": 1})
    assert r["Name"] == "oss-intel/tidb-ro" and json.loads(r["SecretString"]) == {"a": 1}
    assert C.SECRET_SUPABASE == "oss-intel/supabase"


def test_lambda_request():
    r = C.lambda_create_request(ACCT, b"zip")
    assert r["FunctionName"] == "oss-intel-tools" and r["Runtime"] == "python3.12"
    assert r["Architectures"] == ["arm64"] and r["Role"].endswith(":role/oss-intel-lambda-role")
    u = C.lambda_config_update_request(ACCT)
    assert "Code" not in u and "Tags" not in u and u["Handler"] == C.LAMBDA_HANDLER


def test_load_tool_schemas(tmp_path):
    p = tmp_path / "t.json"
    p.write_text(json.dumps(TOOLS))
    assert len(C.load_tool_schemas(p)) == 6
    p.write_text(json.dumps({"tools": TOOLS}))
    assert len(C.load_tool_schemas(p)) == 6
    p.write_text(json.dumps(TOOLS + [TOOLS[0]]))
    with pytest.raises(ValueError):
        C.load_tool_schemas(p)


def test_real_tool_schemas_if_present():
    import os
    p = Path(os.environ.get("OSS_INTEL_TOOL_SCHEMAS", C.SCN_DIR / "tools_a" / "tool_schemas.json"))
    if not p.exists():
        pytest.skip("tools_a/tool_schemas.json not on this branch yet (task 2)")
    tools = C.load_tool_schemas(p)
    assert {t["name"] for t in tools} == {t["name"] for t in TOOLS}
    _validate("bedrock-agentcore-control", "CreateGatewayTarget", C.gateway_target_request("gw-1", "arn:x", tools))
    for m in C.MEMORY_TOOLS:
        C.gateway_tool_selector(C.GATEWAY_TOOL, m)


def test_gateway_and_target():
    g = C.gateway_create_request(ACCT)
    assert g["authorizerType"] == "AWS_IAM" and g["protocolType"] == "MCP"
    assert g["roleArn"].endswith(":role/oss-intel-gateway-role")
    assert re.fullmatch(r"([0-9a-zA-Z][-]?){1,48}", g["name"])
    t = C.gateway_target_request("gw-1", "arn:lambda", TOOLS)
    lam = t["targetConfiguration"]["mcp"]["lambda"]
    assert lam["lambdaArn"] == "arn:lambda" and len(lam["toolSchema"]["inlinePayload"]) == 6
    assert t["credentialProviderConfigurations"] == [{"credentialProviderType": "GATEWAY_IAM_ROLE"}]
    assert C.gateway_target_update_request("gw-1", "t-1", "arn:lambda", TOOLS)["targetId"] == "t-1"


def _check_spec_invariants(h):
    assert h["executionRoleArn"] == f"arn:aws:iam::{ACCT}:role/oss-intel-harness-role"
    m = h["model"]["bedrockModelConfig"]
    assert m["modelId"] == "us.anthropic.claude-sonnet-4-6" and m["temperature"] == 0.0
    assert h["maxIterations"] == 12 and h["timeoutSeconds"] == 120
    assert h["memory"] == {"disabled": {}}
    env = h["environment"]["agentCoreRuntimeEnvironment"]
    assert env["networkConfiguration"]["networkMode"] == "PUBLIC"
    lc = env["lifecycleConfiguration"]
    assert 60 <= lc["idleRuntimeSessionTimeout"] <= lc["maxLifetime"] <= 28800
    assert re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,39}", h["harnessName"])
    assert set(h) <= C.CREATE_HARNESS_KEYS
    for sel in h["allowedTools"]:
        assert 1 <= len(sel) <= 64 and sel != "*"


def test_harness_a():
    h = C.harness_a_request(ACCT, GW_ARN, "prompt")
    _check_spec_invariants(h)
    assert h["harnessName"] == "oss_intel_a"
    assert h["tools"][0]["config"]["agentCoreGateway"] == {"gatewayArn": GW_ARN, "outboundAuth": {"awsIam": {}}}
    assert h["allowedTools"] == ["@intel"]
    with pytest.raises(ValueError):
        C.harness_a_request(ACCT, GW_ARN, "  ")


KEY_REF = ("${arn:aws:bedrock-agentcore:us-east-1:${ACCOUNT_ID}:token-vault/default/"
           "apikeycredentialprovider/oss-intel-supabase-mcp-ro}")
# Same shape as option_b/harness_b.json (tool names, placeholders, nested ${ACCOUNT_ID} in ${arn:...}).
B_TEMPLATE = {
    "harnessName": "whatever",
    "executionRoleArn": "${HARNESS_ROLE_ARN}",
    "model": {"bedrockModelConfig": {"modelId": "${MODEL_ID}", "temperature": 0.7}},
    "systemPrompt": [{"text": "${SYSTEM_PROMPT_B}"}],
    "tools": [
        {"type": "remote_mcp", "name": "supabase", "config": {"remoteMcp": {
            "url": "https://mcp.supabase.com/mcp?project_ref=${SUPABASE_PROJECT_REF}&read_only=true&features=database",
            "headers": {"Authorization": KEY_REF}}}},
        {"type": "remote_mcp", "name": "tidb", "config": {"remoteMcp": {
            "url": "${TIDB_MCP_RUNTIME_URL}",
            "outboundAuth": {"awsIam": {"service": "bedrock-agentcore", "region": "us-east-1"}}}}},
        {"type": "agentcore_gateway", "name": "gw", "config": {"agentCoreGateway": {
            "gatewayArn": "${GATEWAY_ARN}", "outboundAuth": {"awsIam": {}}}}},
    ],
    "allowedTools": ["@supabase/execute_sql", "@supabase/list_tables", "@tidb/db_query", "@tidb/show_tables",
                     "@gw/${MEMORY_TARGET_NAME}___save_memory", "@gw/${MEMORY_TARGET_NAME}___recall_memories"],
    "memory": {"managedMemoryConfiguration": {}},
}
RT_ARN = f"arn:aws:bedrock-agentcore:us-east-1:{ACCT}:runtime/oss_intel_tidb_mcp-abcdefghij"
B_VALUES = {"HARNESS_ROLE_ARN": "r", "MODEL_ID": "m", "SYSTEM_PROMPT_B": "prompt b", "ACCOUNT_ID": ACCT,
            "TIDB_MCP_RUNTIME_URL": C.runtime_mcp_url(RT_ARN), "GATEWAY_ARN": GW_ARN,
            "MEMORY_TARGET_NAME": C.TARGET_NAME, "SUPABASE_PROJECT_REF": "testref"}


def test_harness_b_fills_and_enforces():
    h = C.harness_b_request(ACCT, B_TEMPLATE, B_VALUES)
    _check_spec_invariants(h)
    assert h["harnessName"] == "oss_intel_b"
    assert h["systemPrompt"] == [{"text": "prompt b"}]
    # nested ${ACCOUNT_ID} filled, the ${arn:...} reference itself left for the harness
    assert h["tools"][0]["config"]["remoteMcp"]["headers"]["Authorization"] == (
        f"${{arn:aws:bedrock-agentcore:us-east-1:{ACCT}:token-vault/default/apikeycredentialprovider/"
        "oss-intel-supabase-mcp-ro}")
    assert C.api_key_provider_arn(ACCT) in h["tools"][0]["config"]["remoteMcp"]["headers"]["Authorization"]
    assert h["tools"][1]["config"]["remoteMcp"]["url"].startswith(
        "https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/arn%3Aaws%3Abedrock-agentcore%3A")
    assert h["tools"][1]["config"]["remoteMcp"]["url"].endswith("/invocations?qualifier=DEFAULT")
    assert h["tools"][2]["config"]["agentCoreGateway"]["gatewayArn"] == GW_ARN
    assert h["allowedTools"][-2:] == ["@gw/tools___save_memory", "@gw/tools___recall_memories"]
    assert len(h["allowedTools"]) == 6
    assert B_TEMPLATE["model"]["bedrockModelConfig"]["temperature"] == 0.7  # template not mutated


def test_harness_b_rejects_literal_token_header():
    t = json.loads(json.dumps(B_TEMPLATE))
    t["tools"][0]["config"]["remoteMcp"]["headers"]["Authorization"] = "Bearer sbp_literal"
    with pytest.raises(ValueError, match="credential reference"):
        C.harness_b_request(ACCT, t, B_VALUES)


def test_harness_b_adds_gateway_when_template_has_none():
    t = {k: v for k, v in B_TEMPLATE.items() if k != "tools"}
    t["tools"] = [B_TEMPLATE["tools"][0]]
    t["allowedTools"] = ["@supabase/execute_sql"]
    h = C.harness_b_request(ACCT, t, B_VALUES)
    assert any(x["type"] == "agentcore_gateway" for x in h["tools"])
    assert "@intel/tools___save_memory" in h["allowedTools"]


@pytest.mark.parametrize("bad", ["*", "shell", "@builtin", "@gw", "@gw/tools___top_repos_by_events", "@*/x"])
def test_harness_b_rejects_wide_tool_access(bad):
    t = dict(B_TEMPLATE, allowedTools=["@supabase/execute_sql", bad])
    with pytest.raises(ValueError):
        C.harness_b_request(ACCT, t, B_VALUES)


def test_harness_b_unresolved_placeholder():
    v = {k: x for k, x in B_VALUES.items() if k != "TIDB_MCP_RUNTIME_URL"}
    with pytest.raises(ValueError, match="TIDB_MCP_RUNTIME_URL"):
        C.harness_b_request(ACCT, B_TEMPLATE, v)


def test_harness_b_unknown_key():
    with pytest.raises(ValueError, match="bogus"):
        C.harness_b_request(ACCT, dict(B_TEMPLATE, bogus=1), B_VALUES)


PROMPT_MD = "# t\n\n```text\nBASE\n```\n\n## 2\n\n```text\nSCHEMA\n```\n"


def test_system_prompts_split():
    a, b = C.system_prompts(PROMPT_MD)
    assert a == "BASE" and b == "BASE\n\nSCHEMA"
    with pytest.raises(ValueError):
        C.system_prompts("```text\nonly one\n```\n")


RT_TEMPLATE = {
    "agentRuntimeName": "oss_intel_tidb_mcp", "description": "d",
    "agentRuntimeArtifact": {"containerConfiguration": {"containerUri": "${TIDB_MCP_IMAGE_URI}"}},
    "roleArn": "${TIDB_MCP_RUNTIME_ROLE_ARN}", "networkConfiguration": {"networkMode": "PUBLIC"},
    "protocolConfiguration": {"serverProtocol": "MCP"},
    "environmentVariables": {"TIDB_SECRET_ID": "oss-intel/tidb-ro", "TIDB_MCP_MAX_ROWS": "200"},
}


def test_tidb_runtime_request():
    uri = C.ecr_image_uri(ACCT, "abc123")
    assert uri == f"{ACCT}.dkr.ecr.us-east-1.amazonaws.com/oss-intel-tidb-mcp:abc123"
    r = C.tidb_runtime_request(ACCT, RT_TEMPLATE, uri)
    assert r["agentRuntimeName"] == "oss_intel_tidb_mcp"
    assert re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", r["agentRuntimeName"])
    assert r["roleArn"] == f"arn:aws:iam::{ACCT}:role/oss-intel-tidb-mcp-role"
    assert r["agentRuntimeArtifact"]["containerConfiguration"]["containerUri"] == uri
    assert r["environmentVariables"]["TIDB_SECRET_ID"] == "oss-intel/tidb-ro"
    assert r["protocolConfiguration"] == {"serverProtocol": "MCP"}
    with pytest.raises(ValueError):
        C.tidb_runtime_request(ACCT, dict(RT_TEMPLATE, environmentVariables={"TIDB_SECRET_ID": "other"}), uri)
    u = C.runtime_update_request(r, "oss_intel_tidb_mcp-abcdefghij")
    assert "agentRuntimeName" not in u and u["agentRuntimeId"].startswith("oss_intel_tidb_mcp-")


def test_api_key_provider_request():
    r = C.api_key_provider_request(" sbp_x \n")
    assert r == {"name": "oss-intel-supabase-mcp-ro", "apiKey": "Bearer sbp_x", "tags": C.TAGS}
    assert re.fullmatch(r"[a-zA-Z0-9\-_]+", r["name"])
    for bad in ("", "Bearer sbp_x"):
        with pytest.raises(ValueError):
            C.api_key_provider_request(bad)
    assert "sbp_x" not in json.dumps(C.redact(r))


OPTION_B = Path(os.environ.get("OSS_INTEL_OPTION_B_DIR", C.SCN_DIR / "option_b"))


def test_real_option_b_files_if_present():
    if not (OPTION_B / "harness_b.json").exists():
        pytest.skip("option_b/ not on this branch yet (task 3); set OSS_INTEL_OPTION_B_DIR")
    a, b = C.system_prompts((OPTION_B / "system_prompt_b.md").read_text())
    vals = dict(B_VALUES, SYSTEM_PROMPT_B=b)
    h = C.harness_b_request(ACCT, json.loads((OPTION_B / "harness_b.json").read_text()), vals)
    _check_spec_invariants(h)
    _validate("bedrock-agentcore-control", "CreateHarness", h)
    _validate("bedrock-agentcore-control", "CreateHarness", C.harness_a_request(ACCT, GW_ARN, a))
    rt = C.tidb_runtime_request(ACCT, json.loads((OPTION_B / "tidb_mcp" / "runtime_config.json").read_text()),
                                C.ecr_image_uri(ACCT, "t"))
    _validate("bedrock-agentcore-control", "CreateAgentRuntime", rt)


def test_update_request_wraps_optional_values():
    h = C.harness_a_request(ACCT, GW_ARN, "p")
    u = C.harness_update_request(h, "hid")
    assert u["harnessId"] == "hid" and "harnessName" not in u and "tags" not in u
    assert u["memory"] == {"optionalValue": {"disabled": {}}}
    assert u["model"] == h["model"]


def test_endpoint_request():
    e = C.endpoint_request("hid", 3)
    assert e["endpointName"] == "eval" and e["targetVersion"] == "3"
    assert re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,47}", e["endpointName"])
    assert "targetVersion" not in C.endpoint_request("hid", None)


def test_redact_hides_secrets():
    r = C.redact({"SecretString": "x", "Code": {"ZipFile": b"abc"},
                  "tools": [{"config": {"remoteMcp": {"url": "u", "headers": {"Authorization": "Bearer t"}}}}],
                  "password": "p", "name": "keep"})
    s = json.dumps(r)
    assert "Bearer t" not in s and '"p"' not in s and '"x"' not in s and "keep" in s


def test_state_roundtrip(tmp_path):
    p = tmp_path / "state.json"
    assert C.load_state(p) == {}
    C.save_state({"a": {"id": "1"}}, p)
    assert C.load_state(p) == {"a": {"id": "1"}}


def test_teardown_commands_reverse_order():
    state = {
        "secret_tidb": {"name": "oss-intel/tidb-ro"}, "secret_supabase": {"name": "oss-intel/supabase"},
        "lambda": {"arn": "x"}, "gateway": {"id": "gw-1"}, "gateway_target": {"id": "t-1", "gatewayId": "gw-1"},
        "harness_a": {"id": "ha"}, "harness_b": {"id": "hb"},
        "endpoint_a": {"harnessId": "ha", "endpointName": "eval"},
        "endpoint_b": {"harnessId": "hb", "endpointName": "eval"},
        "tidb_runtime": {"id": "oss_intel_tidb_mcp-abcdefghij"}, "api_key_provider": {"name": C.API_KEY_PROVIDER},
        "ecr_repo": {"name": C.ECR_REPO},
    }
    cmds = C.teardown_cli_commands(state)
    order = [c.split()[2] for c in cmds]
    assert order == ["delete-harness-endpoint", "delete-harness-endpoint", "delete-harness", "delete-harness",
                     "delete-agent-runtime", "delete-api-key-credential-provider",
                     "delete-gateway-target", "delete-gateway", "delete-function", "delete-log-group",
                     "delete-repository", "delete-secret", "delete-secret"]
    assert all("--region us-east-1" in c for c in cmds)
    iam = C.iam_teardown_commands()
    assert iam[0].endswith("--policy-name OssIntelPassRole") and len(iam) == 9


# ---------------------------------------------------------------- IAM templates
IAM = INFRA / "iam"


def _render(name):
    text = (IAM / f"{name}.json").read_text()
    out = text.replace("${ACCOUNT_ID}", ACCT).replace("${REGION}", "us-east-1")
    assert "${" not in out
    return json.loads(out)


@pytest.mark.parametrize("name", [p.stem for p in IAM.glob("*.json")])
def test_iam_templates_render(name):
    doc = _render(name)
    assert doc["Version"] == "2012-10-17" and doc["Statement"]


def test_trust_policies():
    for name, svc in (("harness-trust", "bedrock-agentcore.amazonaws.com"),
                      ("gateway-trust", "bedrock-agentcore.amazonaws.com"),
                      ("lambda-trust", "lambda.amazonaws.com"),
                      ("tidb-mcp-trust", "bedrock-agentcore.amazonaws.com")):
        st = _render(name)["Statement"]
        assert len(st) == 1 and st[0]["Principal"] == {"Service": svc}
        assert st[0]["Condition"]["StringEquals"]["aws:SourceAccount"] == ACCT


def _actions(doc):
    for s in doc["Statement"]:
        a = s["Action"]
        yield from ([a] if isinstance(a, str) else a)


def test_no_wildcard_actions_and_scoped_resources():
    for p in IAM.glob("*-policy.json"):
        doc = _render(p.stem)
        assert not any(a == "*" or a.endswith(":*") for a in _actions(doc)), p.name
        for s in doc["Statement"]:
            res = s["Resource"] if isinstance(s["Resource"], list) else [s["Resource"]]
            if "*" in res:  # only actions that AWS documents as resource-less
                acts = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
                assert set(acts) <= {
                    "ecr-public:GetAuthorizationToken", "ecr:GetAuthorizationToken", "sts:GetServiceBearerToken", "xray:PutTraceSegments",
                    "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets",
                    "logs:PutResourcePolicy", "cloudwatch:PutMetricData"}, (p.name, acts)


def test_lambda_policy_scope():
    doc = _render("lambda-policy")
    res = json.dumps(doc)
    assert "secret:oss-intel/tidb-ro-*" in res and "secret:oss-intel/supabase-*" in res
    assert "amazon.titan-embed-text-v2:0" in res
    assert set(_actions(doc)) == {"secretsmanager:GetSecretValue", "bedrock:InvokeModel",
                                  "logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"}


def test_gateway_policy_only_invokes_tools_lambda():
    doc = _render("gateway-policy")
    assert set(_actions(doc)) == {"lambda:InvokeFunction"}
    assert all(":function:oss-intel-tools" in r for r in doc["Statement"][0]["Resource"])


def test_harness_policy_model_matches_config():
    doc = _render("harness-policy")
    res = json.dumps(doc)
    assert f"inference-profile/{C.MODEL_ID}" in res
    assert "foundation-model/anthropic.claude-sonnet-4-6" in res
    assert f"gateway/{C.GATEWAY_NAME}-*" in res
    assert "bedrock-agentcore:InvokeAgentRuntimeCommand" not in res
    by_sid = {s["Sid"]: s for s in doc["Statement"]}
    assert by_sid["OptionBInvokeTidbMcpRuntime"]["Resource"] == [
        f"arn:aws:bedrock-agentcore:us-east-1:{ACCT}:runtime/{C.TIDB_MCP_RUNTIME}-*"]
    assert by_sid["OptionBSupabaseMcpApiKey"]["Resource"] == C.api_key_provider_arn(ACCT)
    assert by_sid["OptionBSupabaseMcpApiKeySecret"]["Resource"].endswith(
        f"secret:bedrock-agentcore-identity!default/apikey/{C.API_KEY_PROVIDER}-*")


def test_tidb_mcp_role_scope():
    doc = _render("tidb-mcp-policy")
    by_sid = {s["Sid"]: s for s in doc["Statement"]}
    assert by_sid["ReadTidbRoSecretOnly"]["Resource"].endswith("secret:oss-intel/tidb-ro-*")
    assert by_sid["ECRImageAccess"]["Resource"].endswith(f"repository/{C.ECR_REPO}")
    secrets = [s for s in doc["Statement"] if "secretsmanager" in json.dumps(s["Action"])]
    assert len(secrets) == 1
    assert "bedrock:" not in json.dumps(doc)  # the MCP server calls no model
    assert _render("tidb-mcp-trust")["Statement"][0]["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}


def test_box_passrole_exactly_four_roles():
    doc = _render("box-passrole-policy")
    roles = set()
    for s in doc["Statement"]:
        assert s["Action"] == "iam:PassRole" and "iam:PassedToService" in s["Condition"]["StringEquals"]
        roles |= set(s["Resource"] if isinstance(s["Resource"], list) else [s["Resource"]])
    assert roles == {f"arn:aws:iam::{ACCT}:role/{r}" for r in C.ALL_ROLES}


def test_scripts_are_strict_and_executable():
    import os
    for name in ("grant_permissions.sh", "verify_permissions.sh"):
        p = INFRA / name
        assert os.access(p, os.X_OK), name
    assert "set -euo pipefail" in (INFRA / "grant_permissions.sh").read_text()


# ---------------------------------------------------------------- botocore shape validation
def _validate(service, op, params):
    botocore = pytest.importorskip("botocore")
    import botocore.session
    from botocore.validate import ParamValidator
    model = botocore.session.get_session().get_service_model(service)
    report = ParamValidator().validate(params, model.operation_model(op).input_shape)
    assert not report.has_errors(), report.generate_report()


def test_requests_match_botocore_models():
    _validate("bedrock-agentcore-control", "CreateGateway", C.gateway_create_request(ACCT))
    _validate("bedrock-agentcore-control", "CreateGatewayTarget", C.gateway_target_request("gw-1", "arn:x", TOOLS))
    _validate("bedrock-agentcore-control", "UpdateGatewayTarget",
              C.gateway_target_update_request("gw-1", "t-1", "arn:x", TOOLS))
    ha = C.harness_a_request(ACCT, GW_ARN, "p")
    _validate("bedrock-agentcore-control", "CreateHarness", ha)
    _validate("bedrock-agentcore-control", "UpdateHarness", C.harness_update_request(ha, "hid"))
    _validate("bedrock-agentcore-control", "CreateHarness", C.harness_b_request(ACCT, B_TEMPLATE, B_VALUES))
    rt = C.tidb_runtime_request(ACCT, RT_TEMPLATE, C.ecr_image_uri(ACCT, "t"))
    _validate("bedrock-agentcore-control", "CreateAgentRuntime", rt)
    _validate("bedrock-agentcore-control", "UpdateAgentRuntime", C.runtime_update_request(rt, "oss_intel_tidb_mcp-abcdefghij"))
    _validate("bedrock-agentcore-control", "CreateApiKeyCredentialProvider", C.api_key_provider_request("tok"))
    _validate("ecr", "CreateRepository", C.ecr_repo_request())
    _validate("bedrock-agentcore-control", "CreateHarnessEndpoint", C.endpoint_request("hid", "1"))
    _validate("lambda", "CreateFunction", C.lambda_create_request(ACCT, b"zip"))
    _validate("lambda", "UpdateFunctionConfiguration", C.lambda_config_update_request(ACCT))
    _validate("secretsmanager", "CreateSecret", C.secret_request(C.SECRET_TIDB, {"a": 1}))
