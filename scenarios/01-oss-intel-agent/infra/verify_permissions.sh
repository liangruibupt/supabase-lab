#!/usr/bin/env bash
# Read-only checks the agent runs on the dev box after the user ran
# grant_permissions.sh. Makes no changes. Exit code = number of failed checks.
set -uo pipefail

REGION="${REGION:-us-east-1}"
BOX_ROLE_NAME="${BOX_ROLE_NAME:?set BOX_ROLE_NAME to the instance role name of the machine that runs deploy.py}"
MODEL_PROFILE="${MODEL_PROFILE:-us.anthropic.claude-sonnet-4-6}"
CRED_DIR="${CRED_DIR:-/home/ubuntu/.config/supabase-lab}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCN="$(dirname "$HERE")"
ROLES="oss-intel-harness-role oss-intel-gateway-role oss-intel-lambda-role oss-intel-tidb-mcp-role"
fails=0

ok()   { printf '  OK    %s\n' "$*"; }
bad()  { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
check() {  # check <description> <command...>
  local d="$1"; shift
  if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi
}

echo "[verify] identity"
aws sts get-caller-identity --query Arn --output text

echo "[verify] execution roles"
for r in $ROLES; do
  check "$r exists" aws iam get-role --role-name "$r"
  check "$r has inline policy ${r}-policy" aws iam get-role-policy --role-name "$r" --policy-name "${r}-policy"
done
svc_of() { aws iam get-role --role-name "$1" --query 'Role.AssumeRolePolicyDocument.Statement[0].Principal.Service' --output text 2>/dev/null; }
for r in oss-intel-harness-role oss-intel-gateway-role oss-intel-tidb-mcp-role; do
  [[ "$(svc_of "$r")" == "bedrock-agentcore.amazonaws.com" ]] && ok "$r trust = bedrock-agentcore" || bad "$r trust principal"
done
[[ "$(svc_of oss-intel-lambda-role)" == "lambda.amazonaws.com" ]] && ok "oss-intel-lambda-role trust = lambda" || bad "oss-intel-lambda-role trust principal"
hp="$(aws iam get-role-policy --role-name oss-intel-harness-role --policy-name oss-intel-harness-role-policy --query 'PolicyDocument.Statement[].Sid' --output text 2>/dev/null)"
for sid in InvokeOssIntelGateway OptionBInvokeTidbMcpRuntime OptionBSupabaseMcpApiKey OptionBSupabaseMcpApiKeySecret; do
  [[ " $hp " == *" $sid "* || "$hp" == *"$sid"* ]] && ok "harness policy has $sid" || bad "harness policy missing $sid"
done

echo "[verify] box PassRole grant"
pr="$(aws iam get-role-policy --role-name "$BOX_ROLE_NAME" --policy-name OssIntelPassRole --query 'PolicyDocument.Statement[].Resource' --output text 2>/dev/null)"
for r in $ROLES; do
  [[ "$pr" == *":role/$r"* ]] && ok "box may PassRole $r" || bad "box PassRole missing for $r"
done

echo "[verify] model and service prerequisites"
check "inference profile $MODEL_PROFILE is ACTIVE" bash -c \
  "[[ \$(aws bedrock get-inference-profile --region $REGION --inference-profile-identifier $MODEL_PROFILE --query status --output text) == ACTIVE ]]"
check "titan embed v2 listed" aws bedrock get-foundation-model --region "$REGION" --model-identifier amazon.titan-embed-text-v2:0
check "AgentCore control plane reachable (list-harnesses)" aws bedrock-agentcore-control list-harnesses --region "$REGION" --max-results 1
check "AgentCore control plane reachable (list-gateways)" aws bedrock-agentcore-control list-gateways --region "$REGION" --max-results 1
check "AgentCore control plane reachable (list-agent-runtimes)" aws bedrock-agentcore-control list-agent-runtimes --region "$REGION" --max-results 1
check "AgentCore Identity reachable (list-api-key-credential-providers)" aws bedrock-agentcore-control list-api-key-credential-providers --region "$REGION" --max-results 1
check "ECR reachable (describe-repositories)" aws ecr describe-repositories --region "$REGION" --max-items 1
check "docker daemon reachable (TiDB MCP image build)" docker info

echo "[verify] local inputs for deploy.py (names only, never contents)"
for f in supabase_pat tidb.env tidb_intel_ro.env supabase_intel_roles.env supabase_pat_mcp_readonly; do
  [[ -s "$CRED_DIR/$f" ]] && ok "credential file $f present" || bad "credential file $f missing"
done
grep -q '^kirocrew-test-useast1-readonly-token=' "$CRED_DIR/supabase_pat_mcp_readonly" 2>/dev/null \
  && ok "read-only Supabase MCP token key present" || bad "key kirocrew-test-useast1-readonly-token missing"
for f in tools_a/tool_schemas.json option_b/harness_b.json option_b/system_prompt_b.md \
         option_b/tidb_mcp/runtime_config.json option_b/tidb_mcp/Dockerfile; do
  [[ -s "$SCN/$f" ]] && ok "$f present" || bad "$f missing (sibling task output)"
done
ls "$SCN"/tools_a/dist/*.zip >/dev/null 2>&1 && ok "tools_a Lambda zip built" || bad "no tools_a/dist/*.zip (run tools_a/build.sh)"

echo "[verify] $fails failed check(s)"
exit "$fails"
