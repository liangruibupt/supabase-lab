#!/usr/bin/env bash
# Scenario 01 (OSS intel agent): IAM setup that only an admin can do.
#
# Run this ONCE with admin rights (AWS CloudShell in us-east-1 is simplest):
#   1. upload the whole infra/ directory (this script reads infra/iam/*.json)
#   2. bash infra/grant_permissions.sh
#
# What it does (idempotent; re-running converges to the same state):
#   - creates or updates four execution roles with least-privilege inline
#     policies and service trust policies:
#       oss-intel-harness-role   (trusted by bedrock-agentcore.amazonaws.com)
#       oss-intel-gateway-role   (trusted by bedrock-agentcore.amazonaws.com)
#       oss-intel-lambda-role    (trusted by lambda.amazonaws.com)
#       oss-intel-tidb-mcp-role  (trusted by bedrock-agentcore.amazonaws.com;
#                                 AgentCore Runtime hosting the option B TiDB MCP)
#   - puts inline policy OssIntelPassRole on the dev box's instance role so it
#     can iam:PassRole exactly those four roles (and only to the right service).
# The box already has what else deploy.py needs (PowerUserAccess covers ECR
# and Secrets Manager; its BedrockAccessPolicy allows bedrock-agentcore:*,
# which includes CreateApiKeyCredentialProvider and CreateAgentRuntime), so
# PassRole is the only grant added to it.
# It creates no other resources. Undo: see infra/DEPLOYMENT.md "Teardown".
set -euo pipefail

REGION="${REGION:-us-east-1}"
EXPECTED_ACCOUNT_ID="${EXPECTED_ACCOUNT_ID:?set EXPECTED_ACCOUNT_ID to the 12-digit account you deploy into}"
BOX_ROLE_NAME="${BOX_ROLE_NAME:?set BOX_ROLE_NAME to the instance role name of the machine that runs deploy.py}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IAM_DIR="$HERE/iam"
TAGS='Key=project,Value=supabase-lab Key=scenario,Value=01-oss-intel'

say() { printf '[grant] %s\n' "$*"; }

for f in harness-trust harness-policy gateway-trust gateway-policy lambda-trust lambda-policy \
         tidb-mcp-trust tidb-mcp-policy box-passrole-policy; do
  [[ -f "$IAM_DIR/$f.json" ]] || { say "missing $IAM_DIR/$f.json (upload the whole infra/ directory)"; exit 1; }
done

CALLER_ARN="$(aws sts get-caller-identity --query Arn --output text)"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
say "caller: $CALLER_ARN"
say "account: $ACCOUNT_ID region: $REGION"
if [[ "$ACCOUNT_ID" != "$EXPECTED_ACCOUNT_ID" ]]; then
  say "ERROR: expected account $EXPECTED_ACCOUNT_ID; set EXPECTED_ACCOUNT_ID to override"
  exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

render() {  # render <template-name> -> path of rendered JSON
  local out="$TMP/$1.json"
  sed -e "s/\${ACCOUNT_ID}/$ACCOUNT_ID/g" -e "s/\${REGION}/$REGION/g" "$IAM_DIR/$1.json" > "$out"
  if grep -q '\${' "$out"; then say "ERROR: unrendered placeholder in $1.json"; exit 1; fi
  printf '%s' "$out"
}

ensure_role() {  # ensure_role <role-name> <trust-template> <policy-template> <description>
  local role="$1" trust policy
  trust="$(render "$2")"
  policy="$(render "$3")"
  if aws iam get-role --role-name "$role" >/dev/null 2>&1; then
    say "role $role exists: updating trust policy"
    aws iam update-assume-role-policy --role-name "$role" --policy-document "file://$trust"
  else
    say "creating role $role"
    # shellcheck disable=SC2086
    aws iam create-role --role-name "$role" --description "$4" \
      --assume-role-policy-document "file://$trust" --tags $TAGS >/dev/null
  fi
  say "putting inline policy ${role}-policy on $role"
  aws iam put-role-policy --role-name "$role" --policy-name "${role}-policy" \
    --policy-document "file://$policy"
}

ensure_role oss-intel-harness-role harness-trust harness-policy \
  "Scenario 01 harness execution role (Bedrock Sonnet 4.6, logs, gateway invoke)"
ensure_role oss-intel-gateway-role gateway-trust gateway-policy \
  "Scenario 01 AgentCore Gateway service role (invoke oss-intel-tools)"
ensure_role oss-intel-lambda-role lambda-trust lambda-policy \
  "Scenario 01 oss-intel-tools Lambda role (2 secrets, Titan embed, own logs)"
ensure_role oss-intel-tidb-mcp-role tidb-mcp-trust tidb-mcp-policy \
  "Scenario 01 TiDB MCP AgentCore Runtime role (oss-intel/tidb-ro, own ECR repo, logs)"

say "putting inline policy OssIntelPassRole on box role $BOX_ROLE_NAME"
aws iam get-role --role-name "$BOX_ROLE_NAME" >/dev/null
aws iam put-role-policy --role-name "$BOX_ROLE_NAME" --policy-name OssIntelPassRole \
  --policy-document "file://$(render box-passrole-policy)"

say "verification (read-only):"
for r in oss-intel-harness-role oss-intel-gateway-role oss-intel-lambda-role oss-intel-tidb-mcp-role; do
  printf '  %-26s %s  policies=%s\n' "$r" \
    "$(aws iam get-role --role-name "$r" --query Role.Arn --output text)" \
    "$(aws iam list-role-policies --role-name "$r" --query 'join(`,`,PolicyNames)' --output text)"
done
printf '  %-26s %s\n' "box PassRole policy" \
  "$(aws iam get-role-policy --role-name "$BOX_ROLE_NAME" --policy-name OssIntelPassRole --query PolicyName --output text)"
say "done. The box's instance credentials may take a few minutes to see the new PassRole grant."
