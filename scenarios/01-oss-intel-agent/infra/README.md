# infra：场景 01 的 IAM、部署与删除

本目录只写脚本和文档，阶段 1 **没有创建任何 AWS 资源**。阶段 2 由用户先跑 `grant_permissions.sh`，再由 agent 跑 `deploy.py`。

| 文件 | 作用 |
|---|---|
| [grant_permissions.sh](grant_permissions.sh) | 管理员运行：建/更新 4 个执行角色，并给本机实例角色加 `iam:PassRole`（仅这 4 个） |
| [verify_permissions.sh](verify_permissions.sh) | agent 运行的只读检查：角色、信任关系、PassRole、模型、本地凭证文件、兄弟任务产物 |
| [iam/](iam/) | 上面脚本用的信任策略和内联策略模板（`${ACCOUNT_ID}`、`${REGION}` 占位） |
| [config.py](config.py) | 所有请求体的组装（纯函数，无云调用），名字和常量集中在这里 |
| [deploy.py](deploy.py) | boto3、幂等：secrets → Lambda → Gateway + Lambda target → harness A → TiDB MCP（ECR + ARM64 镜像 + AgentCore Runtime）→ Supabase MCP 的 API key provider → harness B（A、B 各带 endpoint），ARN 写入 `state.json`（已 gitignore） |
| [teardown.py](teardown.py) | 按逆序删除；默认只打印计划；删除失败时打印确切的 CLI 命令交给用户 |
| [COST.md](COST.md) | 单价与每次评测费用估算 |
| [DEPLOYMENT.md](DEPLOYMENT.md) | 上线记录模板（AC-8） |
| [tests/](tests/) | 配置组装单元测试（含用 botocore 服务模型校验请求体），不需要云 |

## 1. 核实过的 API（AWS CLI 2.36.37、botocore 1.44.18）

用 `aws bedrock-agentcore-control <op> --generate-cli-skeleton` 和 boto3 服务模型核对，并对照官方文档。

**Harness（控制面 `bedrock-agentcore-control`）**：`create-harness / get / update / delete / list-harnesses / list-harness-versions`，以及 `create-harness-endpoint / get / update / delete / list`。
- `CreateHarness` 必填只有 `harnessName`、`executionRoleArn`。其余：`environment.agentCoreRuntimeEnvironment`（`lifecycleConfiguration`、`networkConfiguration.networkMode=PUBLIC|VPC`）、`model.bedrockModelConfig{modelId,maxTokens,temperature,topP,apiFormat}`、`systemPrompt[{text}]`、`tools[]`（类型 `remote_mcp`、`agentcore_gateway`、`agentcore_browser`、`agentcore_code_interpreter`、`inline_function`）、`allowedTools`、`memory`（`disabled` / `managedMemoryConfiguration` / `agentCoreMemoryConfiguration`）、`maxIterations`、`maxTokens`、`timeoutSeconds`、`truncation`、`skills`、`hooks`（CLI 2.36 的骨架里还没有 `hooks`，botocore 1.44 有）。
- **`harnessName` 必须匹配 `[a-zA-Z][a-zA-Z0-9_]{0,39}`，不能有连字符**，所以 SPEC §6 的 `oss-intel-a/b` 实际用 `oss_intel_a/b`（见 PR 里的 Spec change request）。endpoint 名同样不允许连字符，这里用 `eval`。
- `UpdateHarness` 里 `memory`、`authorizerConfiguration`、`environmentArtifact` 要包一层 `{"optionalValue": ...}`（`config.harness_update_request`）。
- `allowedTools` 选择器：`@<工具名>` 选中该 Gateway / MCP 的全部工具，`@<工具名>/<target>___<tool>` 选单个 Gateway 工具，每项 ≤64 字符；`*` 会放开 shell 和文件工具（[Tools](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-tools.html)）。所以 A 用 `["@intel"]`，B 只放 `@intel/tools___save_memory`、`@intel/tools___recall_memories` 加两个 MCP。
- `remote_mcp` 的 `headers` 可以写明文，也可以写 `${arn:...apikeycredentialprovider/...}` 引用 AgentCore Identity 里的 API key，或用 `outboundAuth.awsIam` 做 SigV4（同上文档）。`deploy.py` 不改动 `${arn:...}` 引用。
- Harness 的执行角色信任 `bedrock-agentcore.amazonaws.com`；调用 Gateway（SigV4）需要 `bedrock-agentcore:InvokeGateway`（[Security and access controls](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html)）。

**Gateway**：`create-gateway`（`protocolType=MCP`，`authorizerType` ∈ `CUSTOM_JWT | AWS_IAM | NONE | AUTHENTICATE_ONLY`）、`create-gateway-target`（`targetConfiguration.mcp.lambda{lambdaArn, toolSchema.inlinePayload}`，`credentialProviderConfigurations=[{GATEWAY_IAM_ROLE}]`，`metadataConfiguration.allowedRequestHeaders` 可把请求头透传给 Lambda）。这里用 `AWS_IAM` 入站认证，harness 的 gateway 工具用 `outboundAuth.awsIam` 签名。
- Gateway 服务角色信任 `bedrock-agentcore.amazonaws.com`，建议带 `aws:SourceAccount` 和 `aws:SourceArn=...:gateway/<name>-*` 条件（[Gateway service role permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-prerequisites-permissions.html)）。
- Lambda 收到的工具名格式是 `<target>___<tool>`，放在 `context.client_context.custom["bedrockAgentCoreToolName"]`；透传的请求头在 `bedrockAgentCorePropagatedHeaders`（[Lambda function targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html)）。target 名取 `tools`，与 tools_a 的解析一致。

**调用 harness（数据面 `bedrock-agentcore`）**：`InvokeHarness`，即 `POST /harnesses/invoke?harnessArn=<arn>&qualifier=<endpoint>`。

| 参数 | 位置 | 说明 |
|---|---|---|
| `harnessArn` | query，必填 | |
| `qualifier` | query | endpoint 名；不填用 DEFAULT |
| `runtimeSessionId` | 头 `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id`，必填 | 33–100 字符；同一 ID 复用同一 microVM 会话 |
| `runtimeUserId` | 头 `X-Amzn-Bedrock-AgentCore-Runtime-User-Id` | 传给 runtime 容器的终端用户标识 |
| `messages` | body，必填 | `[{role:"user", content:[{text}]}]` |
| `model`、`systemPrompt`、`tools`、`allowedTools`、`maxIterations`、`maxTokens`、`timeoutSeconds`、`actorId`、`skills` | body | 每次调用可覆盖 harness 配置 |

返回是事件流：`messageStart`、`contentBlockStart`（`toolUse{toolUseId,name,type,serverName}` / `toolResult{status}`）、`contentBlockDelta`（`text`、`toolUse.input`、`toolResult`）、`contentBlockStop`、`messageStop{stopReason}`、`metadata{usage{inputTokens,outputTokens,totalTokens,cacheRead/WriteInputTokens}, metrics{latencyMs}}`，以及 `validationException` 等错误事件。调用方需要 `bedrock-agentcore:InvokeHarness` 和 `bedrock-agentcore:InvokeAgentRuntime` 两个权限（[Security and access controls](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html)）。boto3 示例：

```python
client = boto3.client("bedrock-agentcore", region_name="us-east-1")
resp = client.invoke_harness(harnessArn=arn, qualifier="eval",
                             runtimeSessionId=str(uuid.uuid4()) + "-bob",   # >=33 字符
                             messages=[{"role": "user", "content": [{"text": "..."}]}])
for ev in resp["stream"]:
    ...  # contentBlockDelta.text / contentBlockStart.toolUse / metadata.usage
```

**对用户身份的影响（给 tools_a / eval）**：文档说明，调用方用 SigV4 时 harness **不会**把每个用户的身份传到下游工具调用；只有走 JWT 入站认证才有用户级身份（[harness-security 的 Note](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html)）。本场景用 SigV4，所以 SPEC §4 预期会落到 `user_id` 工具参数这条回退路径，T-ISO-2 正好测这个弱点。Gateway target 已放行 `x-oss-intel-user-id` 请求头，阶段 2 可实测 harness 是否会转发它。

## 2. 模型选择

`aws bedrock list-foundation-models --by-provider anthropic` 和 `list-inference-profiles`（2026-12-04）显示 us-east-1 可用的 Sonnet 级：`claude-sonnet-5-5`、`claude-sonnet-5`、`claude-sonnet-4-6`（ACTIVE），`claude-sonnet-4-5`（LEGACY），都只能通过推理配置文件调用（`us.` / `global.`）。

实测 `aws bedrock-runtime converse`：

| 模型 ID | `temperature=0` | 不带 temperature |
|---|---|---|
| `us.anthropic.claude-sonnet-5-5` | ValidationException：`temperature` is deprecated for this model | OK |
| `us.anthropic.claude-sonnet-5` | 同上 | OK |
| `us.anthropic.claude-sonnet-4-6` | **OK** | OK |

SPEC §6 要求 `temperature=0`，所以选 **`us.anthropic.claude-sonnet-4-6`**（满足 SPEC 的最新 Sonnet）。harness 策略只放行这个推理配置文件和 `foundation-model/anthropic.claude-sonnet-4-6`。如果以后要用 Sonnet 5.x，必须去掉 temperature，那就要改 SPEC。

## 3. 本机身份与权限（只读查询）

- `aws sts get-caller-identity`：账号 `<aws-account-id>`，`assumed-role/openclaw-bedrock-OpenClawInstanceRole-4GeeSV4z0qo7/i-0cc0d792a7a3eab5e`。
- 托管策略：`PowerUserAccess`、`CloudWatchAgentServerPolicy`、`AmazonSSMManagedInstanceCore`、`AmazonSSMPatchAssociation`。内联：`BedrockAccessPolicy`（`bedrock:*`、`bedrock-agentcore:*`）、`SSMParameterPolicy`（含 `iam:CreateRole/PutRolePolicy/DeleteRole` 等 on `*`、AgentCore 服务关联角色、以及只对 `AmazonBedrockAgentCore*`、`bedrock-agentcore-*`、`openclaw-mt-*` 等前缀的 `iam:PassRole`）等。
- 能做：建 Secrets Manager 密钥、Lambda、ECR 仓库并推镜像（PowerUser），AgentCore Gateway / harness / Runtime / API key credential provider（`bedrock-agentcore:*`；provider 背后的 Secrets Manager 密钥由 PowerUser 覆盖），建角色和写内联策略。本机有 docker 且是 arm64（aarch64），TiDB MCP 镜像可以本地构建，不需要 CodeBuild。
- 不能做：对 `oss-intel-*` 角色 `iam:PassRole`（没有匹配的前缀），建 instance profile，`iam:SimulatePrincipalPolicy`（AccessDenied）。所以 Lambda、Gateway、harness 和 TiDB MCP Runtime 的创建都卡在 PassRole 上，需要用户运行 `grant_permissions.sh`；本机只需要加这一项。
- 已有的 AgentCore 相关角色：若干 `AmazonBedrockAgentCoreSDKRuntime-*` / `CodeBuild-*`（别的项目）、服务关联角色 `AWSServiceRoleForBedrockAgentCoreGatewayNetwork`、`...Network`、`...RuntimeIdentity`。没有 `oss-intel-*` 角色。

## 4. 四个执行角色

| 角色 | 信任 | 权限（内联 `<role>-policy`） |
|---|---|---|
| `oss-intel-harness-role` | `bedrock-agentcore.amazonaws.com`，`aws:SourceAccount` + `aws:SourceArn=arn:aws:bedrock-agentcore:us-east-1:<acct>:*` | Sonnet 4.6（`us.` 配置文件 + 基础模型）、ECR Public 拉取 token、X-Ray、`/aws/bedrock-agentcore/runtimes/*` 日志、`bedrock-agentcore` 命名空间指标、workload identity（`harness_oss_intel_*`）、`InvokeGateway` on `gateway/oss-intel-gw-*`；方案 B：`InvokeAgentRuntime` on `runtime/oss_intel_tidb_mcp-*`，`GetResourceApiKey` on provider `oss-intel-supabase-mcp-ro`，`secretsmanager:GetSecretValue` on `bedrock-agentcore-identity!default/apikey/oss-intel-supabase-mcp-ro-*` |
| `oss-intel-gateway-role` | `bedrock-agentcore.amazonaws.com`，`aws:SourceArn=...:gateway/oss-intel-gw-*` | 只有 `lambda:InvokeFunction` on `oss-intel-tools` |
| `oss-intel-lambda-role` | `lambda.amazonaws.com` | `secretsmanager:GetSecretValue` on `oss-intel/tidb-ro-*`、`oss-intel/supabase-*`；`bedrock:InvokeModel` on Titan V2；自己的日志组 |
| `oss-intel-tidb-mcp-role` | `bedrock-agentcore.amazonaws.com`，同 harness 的条件 | `secretsmanager:GetSecretValue` 只对 `oss-intel/tidb-ro-*`；ECR 拉取只对 `repository/oss-intel-tidb-mcp`（加 `ecr:GetAuthorizationToken`）；`/aws/bedrock-agentcore/runtimes/oss_intel_tidb_mcp-*` 日志；X-Ray；指标；workload token（`oss_intel_tidb_mcp-*`）。没有模型权限 |

本机角色加内联 `OssIntelPassRole`：只允许把 harness、gateway、tidb-mcp 三个角色传给 `bedrock-agentcore.amazonaws.com`，把 Lambda 角色传给 `lambda.amazonaws.com`。harness 执行角色策略参照 [官方示例](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html#harness-execution-role-policy)，去掉了本场景不用的 Browser、Code Interpreter、Memory 部分；TiDB MCP 角色参照 [Runtime 执行角色示例](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html#runtime-permissions-execution-role)，把 ECR 从 `repository/*` 收窄到单个仓库、去掉模型调用和 `GetWorkloadAccessTokenForUserId`。

## 5. 阶段 2 操作顺序

1. 用户：把 `infra/` 整个上传到 CloudShell（us-east-1），`bash infra/grant_permissions.sh`。脚本会核对账号是 `<aws-account-id>`。
2. agent：`bash verify_permissions.sh`，全部 OK 才继续（会检查 `supabase_pat_mcp_readonly` 里有键 `kirocrew-test-useast1-readonly-token`，只看键名）。
3. agent：`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`，先 `.venv/bin/python deploy.py --dry-run` 检查请求体（密钥已遮盖），再 `.venv/bin/python deploy.py`。可以分步：`--steps secrets,lambda,gateway,harness_a` 先跑 A，再 `--steps tidb_mcp,api_key,harness_b`。
4. `tidb_mcp` 步骤之后、建 harness B 之前，按 option_b README §4 用 SigV4 MCP 客户端对 `state.json` 里的 `tidb_runtime.mcp_url` 做一次 `list_tools`。
5. 把 `state.json` 里的 ARN 抄进 [DEPLOYMENT.md](DEPLOYMENT.md)。
6. 结束：`.venv/bin/python teardown.py` 看计划，`--yes` 执行；被拦下的删除命令会打印出来交给用户。

## 6. 和兄弟任务的接口

- 密钥 JSON 键名与 `tools_a/handler.py` 一致：`oss-intel/tidb-ro` = `{host, port, user, password, database}`；`oss-intel/supabase` = `{host, port=5432(Supavisor session 模式), dbname, reader_user, reader_password, memory_user, memory_password}`，用户名是 `<role>.<project_ref>`。pooler 主机在部署时从 Management API `/config/database/pooler` 读取（它报告的 6543 是 transaction 模式，这里改用 5432）。
- Lambda 包：默认取最新的 `tools_a/dist/*.zip`，或 `--lambda-zip`。处理函数 `handler.lambda_handler`，python3.12 arm64，512 MB，30 秒。
- 工具 schema：`tools_a/tool_schemas.json`（列表或 `{"tools": [...]}`）。
- Gateway target 的 `metadataConfiguration.allowedRequestHeaders = ["x-oss-intel-user-id"]`，与 tools_a 的身份头一致。
- 系统提示：`option_b/system_prompt_b.md` 里两个 ```` ```text ```` 代码块。A 用第一块（共用基础提示），B 用两块拼接（中间空一行），填进 `${SYSTEM_PROMPT_B}`。
- 方案 B harness：`option_b/harness_b.json`，`deploy.py` 填 `HARNESS_ROLE_ARN`、`MODEL_ID`、`SYSTEM_PROMPT_B`、`ACCOUNT_ID`（也填进 `${arn:...}` 里嵌套的 `${ACCOUNT_ID}`，`${arn:...}` 本身留给 harness 解析）、`GATEWAY_ARN`、`MEMORY_TARGET_NAME=tools`、`TIDB_MCP_RUNTIME_URL`（由 Runtime ARN 生成：`https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/<URL 编码 ARN>/invocations?qualifier=DEFAULT`），`--set KEY=VALUE` 可覆盖。填完后强制 SPEC 不变量：名字、执行角色、模型和 temperature、`maxIterations`、`timeoutSeconds`、memory disabled、PUBLIC 网络；Gateway 上只允许两个记忆工具；拒绝 `*` 和内置工具选择器；remote MCP 的 header 只能是 `${arn:...apikeycredentialprovider/...}` 引用，写明文令牌会直接报错。
- TiDB MCP Runtime：`option_b/tidb_mcp/runtime_config.json`，填 `TIDB_MCP_IMAGE_URI`（`<acct>.dkr.ecr.us-east-1.amazonaws.com/oss-intel-tidb-mcp:<tidb_mcp 目录内容哈希>`）和 `TIDB_MCP_RUNTIME_ROLE_ARN`；强制名字 `oss_intel_tidb_mcp`、MCP 协议、PUBLIC、`TIDB_SECRET_ID=oss-intel/tidb-ro`（角色只能读这个），加 120 秒空闲超时。镜像用本机 `docker build --platform linux/arm64` 构建；ECR 登录密码经 stdin 交给 `docker login`。
- Supabase MCP 的 API key provider `oss-intel-supabase-mcp-ro`：值为 `Bearer ` + `/home/ubuntu/.config/supabase-lab/supabase_pat_mcp_readonly` 里 `kirocrew-test-useast1-readonly-token` 的值；已存在时刷新值。值不打印、不写 state。

## 7. 已知限制

- 阶段 1 没有调用任何创建 API，所以请求体只经过 botocore 模型校验（`tests/test_config.py::test_requests_match_botocore_models`，并用兄弟 worktree 的真实 `tool_schemas.json`、`harness_b.json`、`runtime_config.json` 跑过），服务端校验（例如 lifecycle 取值、`allowedTools` 解析、`${arn:...}` header 是否被解析）要到阶段 2 才能确认。
- harness 角色对 Runtime 的权限是 `runtime/oss_intel_tidb_mcp-*`（Runtime ID = 名字 + 10 位后缀，创建前不知道），同时覆盖该 Runtime 下的 endpoint ARN。
- `teardown.py` 的删除可能被 Kiro Crew 安全规则拦（`delete-*` 类命令）；这时它打印命令由用户执行。IAM 角色和 PassRole 策略只打印删除命令，不自动删。
