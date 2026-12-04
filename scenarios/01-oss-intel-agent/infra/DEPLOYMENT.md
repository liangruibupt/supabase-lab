# 场景 01 上线记录（模板，阶段 2 填写）

> AC-8：所有上线资源 ARN、IAM 改动、验证结果、逆序删除步骤。值从 `infra/state.json` 抄（该文件 gitignore，不提交）。**不要写任何密钥值。**

- 部署日期（UTC）：
- 部署人 / 会话：
- 账号 / 区域：`747411437379` / `us-east-1`
- 代码版本（commit）：
- 模型：`us.anthropic.claude-sonnet-4-6`（选择理由见 [README §2](README.md#2-模型选择)）

## 1. IAM 改动（用户以管理员身份运行 `grant_permissions.sh`）

| 改动 | ARN / 名称 | 执行人 | 时间 | 核对（`verify_permissions.sh`） |
|---|---|---|---|---|
| 新建/更新角色 + 内联 `oss-intel-harness-role-policy` | `arn:aws:iam::747411437379:role/oss-intel-harness-role` | | | |
| 新建/更新角色 + 内联 `oss-intel-gateway-role-policy` | `arn:aws:iam::747411437379:role/oss-intel-gateway-role` | | | |
| 新建/更新角色 + 内联 `oss-intel-lambda-role-policy` | `arn:aws:iam::747411437379:role/oss-intel-lambda-role` | | | |
| 新建/更新角色 + 内联 `oss-intel-tidb-mcp-role-policy` | `arn:aws:iam::747411437379:role/oss-intel-tidb-mcp-role` | | | |
| 本机实例角色加内联 `OssIntelPassRole`（PassRole 仅上面 4 个角色） | `openclaw-bedrock-OpenClawInstanceRole-4GeeSV4z0qo7` | | | |

`verify_permissions.sh` 输出摘要（失败数）：

## 2. 资源（按部署顺序）

| # | 资源 | 名称 | ARN / ID | 状态 | 备注 |
|---|---|---|---|---|---|
| 1 | Secrets Manager | `oss-intel/tidb-ro` | | | 键：host, port, user, password, database |
| 2 | Secrets Manager | `oss-intel/supabase` | | | 键：host, port(5432), dbname, reader_*, memory_* |
| 3 | Lambda | `oss-intel-tools` | | | python3.12 arm64 512 MB 30 s；zip 名： |
| 4 | CloudWatch 日志组 | `/aws/lambda/oss-intel-tools` | | | Lambda 首次运行时创建 |
| 5 | AgentCore Gateway | `oss-intel-gw` | | | MCP，AWS_IAM 入站；gatewayUrl： |
| 6 | Gateway target | `tools` | | | Lambda target，6 个工具；放行头 `x-oss-intel-user-id` |
| 7 | Harness A | `oss_intel_a` | | | version： |
| 8 | Harness A endpoint | `eval` | | | liveVersion： |
| 9 | ECR 仓库 | `oss-intel-tidb-mcp` | | | 镜像 tag（内容哈希）： |
| 10 | AgentCore Runtime（TiDB MCP） | `oss_intel_tidb_mcp` | | | MCP 协议；version：；MCP URL（`state.json` 的 `tidb_runtime.mcp_url`）： |
| 11 | AgentCore Identity API key provider | `oss-intel-supabase-mcp-ro` | | | 背后密钥 ARN（只记 ARN，不记值）： |
| 12 | Harness B | `oss_intel_b` | | | version： |
| 13 | Harness B endpoint | `eval` | | | liveVersion： |
| 14 | AgentCore Runtime 日志组 | `/aws/bedrock-agentcore/runtimes/...` | | | harness 和 TiDB MCP runtime 自动创建 |

## 3. 验证

| 检查 | 命令 / 方法 | 结果 |
|---|---|---|
| Lambda 直接调用（每个工具一次，含越界输入） | `aws lambda invoke` + client context | |
| Gateway 列出 6 个工具 `tools___*` | MCP `tools/list`（SigV4） | |
| harness A 冒烟（list_categories） | `invoke_harness` | |
| TiDB MCP runtime：SigV4 MCP 客户端直接 `list_tools`，再跑一次 `db_query select 1` | option_b/smoke_mcp.py 或同等脚本 | |
| `GetHarness oss_intel_b` 的 header 只有 `${arn:...}`，没有令牌 | `aws bedrock-agentcore-control get-harness`（只看 Authorization 是否以 `${arn:` 开头） | |
| harness B 冒烟（`select 1` 两边各一次） | `invoke_harness` | |
| harness B 看不到 4 个非记忆工具 | 让 agent 列出可用工具 | |
| 身份透传实测（`x-oss-intel-user-id` 头是否到达 Lambda） | Lambda 日志里的 identity source | |
| 评测运行（eval/run_eval.py） | 结果目录 | |
| 实际花费 | Cost Explorer（按 tag `scenario=01-oss-intel`）+ `metadata.usage` 估算 | |

## 4. 删除（逆序）

1. agent：`.venv/bin/python teardown.py`（看计划），再 `.venv/bin/python teardown.py --yes`。顺序：harness endpoint → harness B、A → TiDB MCP runtime → API key provider → gateway target → gateway → Lambda（含日志组）→ ECR 仓库 → 两个 secret（7 天恢复期）。
2. 被安全规则拦下或失败的命令（teardown.py 会打印），由用户执行，记录在这里：

```text
（粘贴 teardown.py 打印的命令）
```

3. 用户（管理员）撤销 IAM 改动：运行 `teardown.py`（不带 `--yes`）打印的 "admin-only IAM cleanup" 命令。共 9 条：先删本机角色上的内联 `OssIntelPassRole`，再对 4 个 `oss-intel-*` 角色各删内联策略 `<role>-policy` 和角色本身。
4. 数据库对象（不在本目录）：见 `data/sql/*teardown*.sql`。
5. 删除后核对：`aws bedrock-agentcore-control list-harnesses`、`list-gateways`、`list-agent-runtimes`、`list-api-key-credential-providers`；`aws ecr describe-repositories --repository-names oss-intel-tidb-mcp`（应 RepositoryNotFound）；`aws lambda get-function --function-name oss-intel-tools`（应 404）；`aws secretsmanager describe-secret`（应显示 DeletedDate）。
