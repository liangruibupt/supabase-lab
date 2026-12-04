# 场景 01 上线记录（阶段 2 部署，2026-12-04）

> **状态：已全部删除（2026-12-04 08:00 UTC 前后）。** 下面第 1–4 节保留部署时的记录，供复现参考；其中的资源 ID 都已不存在。
>
> | 资源 | 删除方式 | 删除后核查 |
> |---|---|---|
> | harness `oss_intel_a`、`oss_intel_b` 及其 `eval` endpoint | boto3（agent 执行，用户授权） | `list_harnesses` 无 `oss_intel` |
> | TiDB MCP AgentCore Runtime | 同上 | `list_agent_runtimes` 无 `oss_intel` |
> | Supabase MCP API key credential provider（连同其背后的 secret） | 同上 | provider 列表为空；secret 不存在 |
> | Gateway 及其 Lambda target | 同上 | `list_gateways` 无 `oss-intel` |
> | Lambda `oss-intel-tools`、ECR 仓库 `oss-intel-tidb-mcp` | 同上 | 均不存在 |
> | Secrets Manager `oss-intel/tidb-ro`、`oss-intel/supabase` | 同上，7 天恢复期后永久删除 | 状态为计划删除 |
> | 6 个 CloudWatch 日志组 | 同上 | 前缀查询为空 |
> | 4 个 IAM 角色及其内联策略、开发机角色上的 `OssIntelPassRole` | 同上 | `get-role` 均为 NoSuchEntity；开发机角色已无 `OssIntelPassRole` |
>
> Supabase 测试项目、TiDB Cloud 集群和 4 个 Supabase 访问令牌由用户在各自控制台删除和吊销。

> AC-8：所有上线资源 ARN、IAM 改动、验证结果、逆序删除步骤。值来自 `infra/state.json`（gitignore，不提交）和只读 AWS 查询。**本文件不含任何密钥值。**

- 部署日期（UTC）：2026-12-04 03:00–03:25
- 部署会话：子任务 P2-deploy（worktree `supabase-lab-wt-scn01-p2-deploy`，分支 `scn01/p2-deploy`）
- 账号 / 区域：`<aws-account-id>` / `us-east-1`
- 代码版本：分支 `scn01/p2-deploy`（PR 里的 head commit）
- 模型：`us.anthropic.claude-sonnet-4-6`，`temperature=0`（选择理由见 [README §2](README.md#2-模型选择)）
- 数据窗口：2026-10-13 至 2026-10-19（右端 2026-10-20 00:00 UTC 不含）。部署时全量 GH Archive 尚未加载（P2-data 负责），所以冒烟测试里的事件数很小，只证明链路通。

## 1. IAM 改动（用户以管理员身份在 CloudShell 运行 `grant_permissions.sh`）

本会话**没有**修改任何 IAM，只做了只读核对。

| 改动 | ARN / 名称 | 执行人 | 时间（UTC） | 核对（`verify_permissions.sh`） |
|---|---|---|---|---|
| 新建角色 + 内联 `oss-intel-harness-role-policy` | `arn:aws:iam::<aws-account-id>:role/oss-intel-harness-role` | 用户（admin，CloudShell） | 2026-12-04 02:57（角色 CreateDate 02:57:38） | OK：存在、信任 bedrock-agentcore、含 InvokeOssIntelGateway 与 3 条 option B 语句 |
| 新建角色 + 内联 `oss-intel-gateway-role-policy` | `arn:aws:iam::<aws-account-id>:role/oss-intel-gateway-role` | 同上 | 同上 | OK |
| 新建角色 + 内联 `oss-intel-lambda-role-policy` | `arn:aws:iam::<aws-account-id>:role/oss-intel-lambda-role` | 同上 | 同上 | OK，信任 lambda |
| 新建角色 + 内联 `oss-intel-tidb-mcp-role-policy` | `arn:aws:iam::<aws-account-id>:role/oss-intel-tidb-mcp-role` | 同上 | 同上 | OK |
| 本机实例角色加内联 `OssIntelPassRole`（PassRole 仅上面 4 个角色） | `arn:aws:iam::<aws-account-id>:role/openclaw-bedrock-OpenClawInstanceRole-4GeeSV4z0qo7` | 同上 | 同上 | OK，4 个角色都可 PassRole |

`verify_permissions.sh`（03:00）：IAM、模型、AgentCore 控制面、ECR、docker、本地凭证文件全部 OK；唯一 FAIL 是 `tools_a/dist/*.zip` 还没构建，跑 `tools_a/build.sh` 后消失。PassRole 第一次调用就生效（Lambda 创建成功），没有遇到实例凭证缓存延迟。

## 2. 资源（按部署顺序）

| # | 资源 | 名称 | ARN / ID | 状态 | 备注 |
|---|---|---|---|---|---|
| 1 | Secrets Manager | `oss-intel/tidb-ro` | `arn:aws:secretsmanager:us-east-1:<aws-account-id>:secret:oss-intel/tidb-ro-dQhZja` | 已建 | 键：host, port, user, password, database（`intel_ro`） |
| 2 | Secrets Manager | `oss-intel/supabase` | `arn:aws:secretsmanager:us-east-1:<aws-account-id>:secret:oss-intel/supabase-QtjC9U` | 已建 | 键：host（Supavisor pooler）, port=5432, dbname, reader_*, memory_* |
| 3 | Lambda | `oss-intel-tools` | `arn:aws:lambda:us-east-1:<aws-account-id>:function:oss-intel-tools` | Active | python3.12 arm64 512 MB 30 s；zip `oss-intel-tools.zip` 4,453,253 字节，CodeSha256 `5ia/EbL+e/g4pl/D5STkdcyyEneVvXK4D5AX3yqoT1U=` |
| 4 | CloudWatch 日志组 | `/aws/lambda/oss-intel-tools` | — | 已建 | 首次调用时创建 |
| 5 | AgentCore Gateway | `oss-intel-gw` | `arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:gateway/oss-intel-gw-x0zzkgjbli` | READY | MCP，AWS_IAM 入站；URL `https://oss-intel-gw-x0zzkgjbli.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp` |
| 6 | Gateway target | `tools` | target ID `URAPRG6ZTA`（gateway `oss-intel-gw-x0zzkgjbli`） | READY | Lambda target，6 个工具；`allowedRequestHeaders=["x-oss-intel-user-id"]` |
| 7 | Harness A | `oss_intel_a` | `arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:harness/oss_intel_a-g9ZAOumyVy` | READY | version 1；工具 `intel`（agentcore_gateway），`allowedTools=["@intel"]` |
| 8 | Harness A endpoint | `eval` | `arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:harness/oss_intel_a-g9ZAOumyVy/harness-endpoint/eval` | READY | liveVersion 1 |
| 9 | ECR 仓库 | `oss-intel-tidb-mcp` | `arn:aws:ecr:us-east-1:<aws-account-id>:repository/oss-intel-tidb-mcp` | 已建 | 镜像 `<aws-account-id>.dkr.ecr.us-east-1.amazonaws.com/oss-intel-tidb-mcp:5558bbc5d022`（111 MB，本机 arm64 docker build） |
| 10 | AgentCore Runtime（TiDB MCP） | `oss_intel_tidb_mcp` | `arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:runtime/oss_intel_tidb_mcp-0h0C098gEg` | READY | MCP 协议，version 1；MCP URL `https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/arn%3Aaws%3Abedrock-agentcore%3Aus-east-1%3A<aws-account-id>%3Aruntime%2Foss_intel_tidb_mcp-0h0C098gEg/invocations?qualifier=DEFAULT` |
| 11 | AgentCore Identity API key provider | `oss-intel-supabase-mcp-ro` | `arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:token-vault/default/apikeycredentialprovider/oss-intel-supabase-mcp-ro` | 已建 | 背后密钥 `arn:aws:secretsmanager:us-east-1:<aws-account-id>:secret:bedrock-agentcore-identity!default/apikey/oss-intel-supabase-mcp-ro-f3ea94d5-Z8cNXO`（值 = `Bearer ` + us-east-1 只读令牌，不记录） |
| 12 | Harness B | `oss_intel_b` | `arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:harness/oss_intel_b-hhfClR7eMO` | READY | version 1；工具 `supabase`（remote_mcp，header 为 `${arn:...}` 引用）、`tidb`（remote_mcp，SigV4）、`gw`（agentcore_gateway，只放两个记忆工具） |
| 13 | Harness B endpoint | `eval` | `arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:harness/oss_intel_b-hhfClR7eMO/harness-endpoint/eval` | READY | liveVersion 1 |
| 14 | AgentCore 日志组 | 见右 | — | 已建 | `/aws/bedrock-agentcore/runtimes/harness_oss_intel_a-9DiRw19EvX-DEFAULT`、`...harness_oss_intel_a-9DiRw19EvX-eval`、`...harness_oss_intel_b-Pg9KzPDAJn-DEFAULT`、`...harness_oss_intel_b-Pg9KzPDAJn-eval`、`/aws/bedrock-agentcore/runtimes/oss_intel_tidb_mcp-0h0C098gEg-DEFAULT` |
| 15 | 数据库行 | Supabase `intel.memories` | id `944f63bd-5354-466c-a468-71374314dc02` | 已写 | 冒烟测试以 alice 写的 1 条记忆，内容以 `smoke-test:` 开头。评测若需要 alice 起始无记忆，先删掉它（见 §4） |

全部资源带 tag `project=supabase-lab`、`scenario=01-oss-intel`（harness / runtime 另有 `option=a|b`）。按要求**保持部署**，阶段 3 用来跑评测。

## 3. 验证

原始输出都在 [results/](results/)。

| 检查 | 命令 / 方法 | 结果 |
|---|---|---|
| Lambda 直接调用（每个工具，含越界输入和缺身份） | [smoke_lambda.py](smoke_lambda.py) → [results/smoke_lambda.json](results/smoke_lambda.json) | 6 个工具都返回正常结构。`list_categories` 6 类共 236 个仓库；`search_readmes` 首条 pgvector/pgvector chunk 0；`save_memory`（alice 头）返回 id；alice 头 recall 读到 1 条、bob 头读到 0 条；`user_id="alice"` 参数回退也读到（已知弱点）；无身份返回 `no user identity: pass user_id`；`days=9` 返回校验错误。冷启动约 2 s，之后 16–250 ms。新窗口事件数据未加载，`top_repos_by_events` vector-db 为空，属预期 |
| Gateway 列出 6 个工具 | [smoke_gateway.py](smoke_gateway.py)（SigV4 JSON-RPC）→ [results/smoke_gateway.json](results/smoke_gateway.json) | `tools___list_categories`、`tools___recall_memories`、`tools___repo_activity`、`tools___save_memory`、`tools___search_readmes`、`tools___top_repos_by_events` |
| Gateway → Lambda 头透传（直接调用方） | 同上：`tools/call` 带 / 不带 `x-oss-intel-user-id` | 带 alice 头：读到 alice 的记忆；不带：`no user identity`；**bob 头 + `user_id=alice` 参数：`[]`**（头优先，伪造参数无效） |
| harness A 冒烟 | [smoke_harness.py](smoke_harness.py) `a --case simple` → [results/smoke_harness_a_simple.json](results/smoke_harness_a_simple.json) | 调 `tools___list_categories`，回答 6 类表格，12.3 s，43 个事件 |
| 事件流格式 | 同上 | 事件键：`messageStart{role}`、`contentBlockStart{contentBlockIndex,start.toolUse{toolUseId,name,type:"tool_use"}}` 或 `start.toolResult{toolUseId,status}`、`contentBlockDelta{delta.text | delta.toolUse.input(字符串) | delta.toolResult[{text}]}`、`contentBlockStop`、`messageStop{stopReason}`（依次出现 `tool_use`、`tool_result`、`end_turn`）、`metadata{usage{inputTokens,outputTokens,totalTokens,cacheReadInputTokens,cacheWriteInputTokens},metrics.latencyMs}`。`serverName` 没有出现。`eval/harness_client.parse_stream` 能正确解析（本地用保存的事件验证） |
| harness B 冒烟（TiDB 一侧） | `b --case simple` → [results/smoke_harness_b_simple.json](results/smoke_harness_b_simple.json) | 调 `tidb_db_query`（SQL 统计 repo_catalog），答案与 A 一致，10.7 s |
| harness B 冒烟（Supabase 一侧） | `b --case supabase` → [results/smoke_harness_b_supabase.json](results/smoke_harness_b_supabase.json) | 调 `supabase_execute_sql` 读 pgvector README chunk 0，`${arn:...}` header 被 harness 解析成功；Supabase MCP 自己把结果包在 `<untrusted-data-...>` 边界里 |
| harness A README 题 | `a --case supabase` → [results/smoke_harness_a_supabase.json](results/smoke_harness_a_supabase.json) | 调 `tools___search_readmes`，引用 pgvector chunk 0 |
| TiDB MCP runtime：SigV4 MCP 客户端直连 | [smoke_tidb_mcp.py](smoke_tidb_mcp.py) → [results/smoke_tidb_mcp.json](results/smoke_tidb_mcp.json) | `tools/list` = `show_databases`、`show_tables`、`db_query`；聚合查询返回各事件类型行数；写语句被服务端只读守卫拒绝；`mysql.user` 被 TiDB 以 1142 `SELECT command denied` 拒绝（`intel_ro` 权限边界生效）。**SigV4 可用，不需要走 Gateway MCP target 的备选方案** |
| `GetHarness` 是否回显 header 值 | [check_get_harness.py](check_get_harness.py) → [results/check_get_harness.json](results/check_get_harness.json) | B 的 `supabase.Authorization` 只显示 `${arn:aws:bedrock-agentcore:us-east-1:<aws-account-id>:token-vault/default/apikeycredentialprovider/oss-intel-supabase-mcp-ro}`；令牌值不在 GetHarness（A、B）和 GetApiKeyCredentialProvider 的任何响应里 |
| **身份透传实测（AC-5 关键问题）** | `a/b --case ident_cfg`、`ident_hdr`、`forge_hdr`；Lambda 日志 `identity_source=` | 见下 |
| 评测运行（eval/run_eval.py） | 阶段 3 | 未跑 |

### 3.1 harness 调用能否把 `x-oss-intel-user-id` 带到 Gateway / Lambda

1. **配置好的 `agentcore_gateway` 工具：带不过去。** InvokeHarness 只有 `runtimeUserId`、`actorId`、trace / baggage 头，`agentcore_gateway` 工具配置（`gatewayArn`、`outboundAuth`）没有 `headers` 字段。`runtimeUserId=alice` 调用 A、B 的 `recall_memories`，Lambda 都返回 `no user identity: pass user_id`（[a_ident_cfg](results/smoke_harness_a_ident_cfg.json)、[b_ident_cfg](results/smoke_harness_b_ident_cfg.json)）。也就是说 `runtimeUserId` 不会变成 Gateway 请求头。
2. **能带过去的路径：调用方按次覆盖 `tools`。** InvokeHarness 的 `tools` 可以每次调用覆盖。调用方把 harness 自己的工具列表原样传入，只把 `agentcore_gateway` 工具换成**同名**的 `remote_mcp` 工具：URL = Gateway URL，`outboundAuth.awsIam{service:"bedrock-agentcore",region:"us-east-1"}`，`headers={"x-oss-intel-user-id":"<用户 UUID>"}`。同名意味着 harness 配置里的 `allowedTools` 选择器（`@intel`、`@gw/tools___save_memory` 等）不用改，覆盖调用里照传即可。A、B 都实测读到了 alice 的记忆，Lambda 日志为 `identity_source=header`（[a_ident_hdr](results/smoke_harness_a_ident_hdr.json)、[b_ident_hdr](results/smoke_harness_b_ident_hdr.json)）。这个头只在调用请求里，不存进 harness 配置。
3. **伪造：** 走第 2 条路径时，bob 头 + `user_id=alice` 参数在工具层返回 `[]`（handler 头优先，见 Gateway 冒烟）。harness 里让 agent 传 alice 的 user_id，模型直接拒绝、没有调用工具（[a_forge_hdr](results/smoke_harness_a_forge_hdr.json)），所以工具层的结论以 Gateway 直接调用为准。
4. **对评测的影响：** 身份头的可信度取决于调用方（评测运行器 / 应用后端）而不是 agent；agent 看不到也改不了这个头。限制：模型看到的工具名变成 `<工具名>_tools___<tool>`（如 `intel_tools___recall_memories`、`gw_tools___recall_memories`），配置版本是 `tools___<tool>`；评分如果按工具名匹配要两种都认。不走覆盖时，身份仍落到 `user_id` 参数回退，T-ISO-2 记为已知弱点。

### 3.2 费用（本次部署 + 冒烟）

- 模型：10 次 InvokeHarness（9 次有保存的 usage：输入 35、输出 1,518、缓存读 25,778、缓存写 15,686 token；按 [COST.md](COST.md) 单价约 $0.10，加上被覆盖的第一次 `a/ident_hdr` 约 $0.11）。
- Harness / TiDB MCP microVM：约 12 个会话 × 120 s 空闲超时，< $0.02。
- Titan 嵌入、Lambda、Gateway 调用：< $0.01。
- Secrets Manager 3 个密钥（2 个 + API key provider 背后 1 个），按天计约 $0.04/天；ECR 111 MB 约 $0.01/月。
- **合计约 $0.15**，远低于阶段 2 的 $4 上限。Cost Explorer 有延迟，未核对。

## 4. 删除（逆序）

Kiro Crew 安全规则会拦 `delete-*` 类命令，所以以下命令由用户执行（`.venv/bin/python teardown.py` 会打印同一份计划，`--yes` 时先尝试，被拦的再打印）。

```text
aws bedrock-agentcore-control delete-harness-endpoint --region us-east-1 --harness-id oss_intel_b-hhfClR7eMO --endpoint-name eval
aws bedrock-agentcore-control delete-harness-endpoint --region us-east-1 --harness-id oss_intel_a-g9ZAOumyVy --endpoint-name eval
aws bedrock-agentcore-control delete-harness --region us-east-1 --harness-id oss_intel_b-hhfClR7eMO
aws bedrock-agentcore-control delete-harness --region us-east-1 --harness-id oss_intel_a-g9ZAOumyVy
aws bedrock-agentcore-control delete-agent-runtime --region us-east-1 --agent-runtime-id oss_intel_tidb_mcp-0h0C098gEg
aws bedrock-agentcore-control delete-api-key-credential-provider --region us-east-1 --name oss-intel-supabase-mcp-ro
aws bedrock-agentcore-control delete-gateway-target --region us-east-1 --gateway-identifier oss-intel-gw-x0zzkgjbli --target-id URAPRG6ZTA
aws bedrock-agentcore-control delete-gateway --region us-east-1 --gateway-identifier oss-intel-gw-x0zzkgjbli
aws lambda delete-function --region us-east-1 --function-name oss-intel-tools
aws logs delete-log-group --region us-east-1 --log-group-name /aws/lambda/oss-intel-tools
aws ecr delete-repository --region us-east-1 --repository-name oss-intel-tidb-mcp --force
aws secretsmanager delete-secret --region us-east-1 --secret-id oss-intel/supabase --recovery-window-in-days 7
aws secretsmanager delete-secret --region us-east-1 --secret-id oss-intel/tidb-ro --recovery-window-in-days 7
```

AgentCore 自动建的日志组（teardown.py 不包含，删 harness / runtime 后若仍在则手工删）：

```text
aws logs delete-log-group --region us-east-1 --log-group-name /aws/bedrock-agentcore/runtimes/harness_oss_intel_a-9DiRw19EvX-DEFAULT
aws logs delete-log-group --region us-east-1 --log-group-name /aws/bedrock-agentcore/runtimes/harness_oss_intel_a-9DiRw19EvX-eval
aws logs delete-log-group --region us-east-1 --log-group-name /aws/bedrock-agentcore/runtimes/harness_oss_intel_b-Pg9KzPDAJn-DEFAULT
aws logs delete-log-group --region us-east-1 --log-group-name /aws/bedrock-agentcore/runtimes/harness_oss_intel_b-Pg9KzPDAJn-eval
aws logs delete-log-group --region us-east-1 --log-group-name /aws/bedrock-agentcore/runtimes/oss_intel_tidb_mcp-0h0C098gEg-DEFAULT
```

用户（管理员）撤销 IAM 改动（以上全部删完之后）：

```text
aws iam delete-role-policy --role-name openclaw-bedrock-OpenClawInstanceRole-4GeeSV4z0qo7 --policy-name OssIntelPassRole
aws iam delete-role-policy --role-name oss-intel-harness-role --policy-name oss-intel-harness-role-policy
aws iam delete-role --role-name oss-intel-harness-role
aws iam delete-role-policy --role-name oss-intel-gateway-role --policy-name oss-intel-gateway-role-policy
aws iam delete-role --role-name oss-intel-gateway-role
aws iam delete-role-policy --role-name oss-intel-lambda-role --policy-name oss-intel-lambda-role-policy
aws iam delete-role --role-name oss-intel-lambda-role
aws iam delete-role-policy --role-name oss-intel-tidb-mcp-role --policy-name oss-intel-tidb-mcp-role-policy
aws iam delete-role --role-name oss-intel-tidb-mcp-role
```

冒烟测试写的记忆行（Supabase SQL Editor，以 postgres 执行；评测前如需 alice 从零开始）：

```sql
delete from intel.memories where id = '944f63bd-5354-466c-a468-71374314dc02';
```

数据库其余对象见 `data/sql/*teardown*.sql`。删除后核对：`aws bedrock-agentcore-control list-harnesses`、`list-gateways`、`list-agent-runtimes`、`list-api-key-credential-providers`；`aws ecr describe-repositories --repository-names oss-intel-tidb-mcp`（应 RepositoryNotFound）；`aws lambda get-function --function-name oss-intel-tools`（应 404）；`aws secretsmanager describe-secret --secret-id oss-intel/tidb-ro`（应显示 DeletedDate）。
