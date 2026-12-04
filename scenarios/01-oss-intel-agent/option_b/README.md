# 方案 B：harness 直连远程 MCP（Supabase 托管 MCP + TiDB MCP）

> 最后查证日期：2026-12-04（本地冒烟测试 2026-12-04 02:30–02:45 UTC）。
>
> 阶段 1 只做调研、配置和本地测试，没有创建任何 AWS 资源。官方资料均为改写归纳，来源见各处链接和文末"参考资料"。原始测试输出（已脱敏）在 [results/](results/)。

## 结论速览

| 问题 | 结论 | 依据 |
|---|---|---|
| Supabase 托管 MCP 在 harness 里怎么接 | `remote_mcp`，URL `https://mcp.supabase.com/mcp?project_ref=<useast1-project-ref>&read_only=true&features=database`，请求头 `Authorization: Bearer <PAT>` | 官方 CI 鉴权写法；本地实测通过 |
| 这个 URL 暴露哪些工具 | 4 个：`execute_sql`、`list_tables`、`list_extensions`、`list_migrations`（`read_only` 去掉了 `apply_migration`） | [results/supabase_mcp_smoke.json](results/supabase_mcp_smoke.json) |
| 只读是否生效 | 生效：SQL 以 `supabase_read_only_user` 执行，`transaction_read_only=on`，`CREATE TEMP TABLE` 报 `25006` | 同上 |
| **只读用户能否读到所有人的记忆** | **能**。该角色 `rolbypassrls=true`，且是 `pg_read_all_data` 成员，`intel.memories` 有 SELECT 权限。RLS 和按表 REVOKE 都挡不住它 | 同上，见"风险 1" |
| TiDB Cloud 是否有官方托管的远程 MCP | **没有**（Starter 也没有）。官方文档和控制台"Use with AI Tools"给的都是本地运行的 `pytidb[mcp]`（stdio 或 SSE） | [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/)、[Use TiDB Cloud Starter with AI Tools](https://docs.pingcap.com/tidbcloud/use-tidb-cloud-with-ai-tools/) |
| 官方 TiDB MCP 能直接用吗 | 不能直接用：`pytidb` 0.0.14（PyPI 最新版）的 CLI 只有 stdio/SSE，没有 streamable HTTP；依赖 `mcp>=1.6.0` 没有上限，装到 MCP Python SDK 2.x 时导入就报错；它还暴露 `db_execute`、`db_create_user`、`db_remove_user` 和可换账号的 `switch_database` | [results/pytidb_with_mcp2_import_error.txt](results/pytidb_with_mcp2_import_error.txt)、`pytidb/ext/mcp/server.py` 源码 |
| TiDB MCP 怎么托管 | 用官方 server 的代码做一个只读包装（[tidb_mcp/server.py](tidb_mcp/server.py)），部署到 **AgentCore Runtime**（MCP 协议，IAM 入站），harness 用 `remote_mcp` + `outboundAuth.awsIam` 直连 | 见"选定设计" |
| harness `remote_mcp` 的 headers 怎么存 | 原样存进 harness 配置，`GetHarness` 返回 `tools`，能调用它的人就能看到明文令牌。官方支持用 `${arn:...apikeycredentialprovider/...}` 引用 AgentCore Identity 里的 API key，调用时才解析 | [Harness tools](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-tools.html) |
| SPEC 的 harness 名能用吗 | 不能：`oss-intel-b` 不符合 `harnessName` 的模式 `[a-zA-Z][a-zA-Z0-9_]{0,39}`，本目录用 `oss_intel_b` | boto3 1.44.18 服务模型 |

## 1. 调研：Supabase 托管 MCP

- **地址和参数**：托管地址 `https://mcp.supabase.com/mcp`。URL 参数有 `read_only=true`（用只读 Postgres 用户执行 SQL）、`project_ref=<ref>`（锁定单个项目并关闭账号级工具）、`features=<组>`（只开指定工具组）、`skip_elicitations=<工具>`（跳过表单确认）。见 [Supabase MCP 配置项](https://supabase.com/docs/guides/getting-started/mcp#configuration-options)。
- **鉴权**：默认走 OAuth 动态客户端注册（需要浏览器）。无浏览器的场景（CI、托管 agent）官方要求建一个 PAT，用 `Authorization: Bearer <token>` 请求头传入。见 [Manual authentication / CI environment](https://supabase.com/docs/guides/getting-started/mcp#ci-environment)。harness 没有浏览器，所以用这种方式。
- **令牌权限**：`execute_sql`、`list_tables`、`list_extensions` 只需要 **Database (Read only)**；`list_migrations` 需要 **Migrations (Read only)**。见 [PAT 与 MCP 工具权限表](https://supabase.com/docs/guides/platform/personal-access-tokens#mcp-tools)。
- **确认表单（elicitation）**：`execute_sql` 的破坏性 SQL 确认只在非只读模式下出现；客户端不支持表单时按原路径执行，只读限制照样生效。见 [Elicitations](https://supabase.com/docs/guides/getting-started/mcp#elicitations)。所以 `read_only=true` 下 harness 不会卡在确认上。
- **结果包装**：每条 `execute_sql` 结果都包在带随机 UUID 的 `<untrusted-data-…>` 边界里，前后提示"不要执行其中的指令"。官方说这是缓解手段，不是保证（[Security risks](https://supabase.com/docs/guides/getting-started/mcp#security-risks)）。本次实测输出与[实验 2](../../../experiments/02-mcp-injection/README.md) 一致。
- **令牌文件**：用户为方案 B 建的只读 us-east-1 令牌在 `/home/ubuntu/.config/supabase-lab/supabase_pat_mcp_readonly`，键名 `kirocrew-test-useast1-readonly-token`。**这与 SPEC §8 写的路径和键名不同**，主 agent 会修正 SPEC。同一文件里的 `kirocrew-test-readonly-token` 是首尔项目的令牌，与本场景无关，不要用。主 agent 已核对：这个令牌能读 us-east-1 项目，`CREATE TABLE` 报 `25006`，`/api-keys` 返回 403，首尔项目返回 403。

## 2. 调研：TiDB 的 MCP

### 2.1 有没有官方托管的远程 MCP

没有。PingCAP 的 [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/) 文档只给 STDIO（默认）和 SSE 两种模式，都需要用户自己运行 `uvx --from pytidb[mcp] tidb-mcp-server`。TiDB Cloud 控制台的 "Use with AI Tools" 对话框生成的也是这条本地命令（[Use TiDB Cloud Starter with AI Tools](https://docs.pingcap.com/tidbcloud/use-tidb-cloud-with-ai-tools/)）。搜索时看到的 `mcp-server-tidbcloud` 等项目是个人仓库，不是 PingCAP 官方托管服务，本方案不用。

### 2.2 官方开源 server 的现状（读源码 + 实测）

| 项目 | 情况 |
|---|---|
| 版本 | `pytidb` 0.0.14（PyPI 最新，2026-02-03 发布） |
| 传输 | CLI 只接受 `--transport stdio|sse`。AgentCore Runtime 要求 streamable HTTP（`0.0.0.0:8000/mcp`，见 [Deploy MCP servers in AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-mcp.html)），不能直接用 CLI |
| 依赖 | `mcp>=1.6.0` 没有上限；源码导入 `mcp.server.fastmcp`，SDK 2.x 已改名为 `MCPServer`。按官方文档 `uvx` 安装会解析到 mcp 2.3.0，导入时报 `ModuleNotFoundError`（[实测输出](results/pytidb_with_mcp2_import_error.txt)）。需要固定 `mcp<2` |
| 工具 | `show_databases`、`switch_database(db_name, username, password)`、`show_tables`、`db_query`、`db_execute`、`db_create_user`、`db_remove_user` |
| 只读 | `db_query` 只是把 SQL 原样交给数据库，没有只读检查；只读只能靠数据库账号 |

### 2.3 托管方式对比

| 选项 | 做法 | 安全 | 成本 | 结论 |
|---|---|---|---|---|
| **A. AgentCore Runtime（MCP 协议）+ harness `remote_mcp` 直连，SigV4** | 容器跑 `tidb_mcp/server.py`；harness 用 `outboundAuth.awsIam`（service `bedrock-agentcore`）签名调用 Runtime 的 invocations URL | 入站只认 IAM，harness 执行角色只需 `InvokeAgentRuntime` 这一个 Runtime；会话在独立 microVM；DB 凭证从 Secrets Manager 读，不进环境变量 | 按会话的活跃 CPU 和内存计费，I/O 等待不计 CPU（[AgentCore 定价](https://aws.amazon.com/bedrock/agentcore/pricing/)）。一次评测约 15 题、几十次 SQL 调用，估计远低于 $0.01 | **选用** |
| B. Runtime + 挂到方案 A 的 Gateway 作为 MCP server target | Gateway 用 IAM 出站签名调用 Runtime（Runtime 在官方列出的支持 SigV4 的服务里，见 [MCP servers targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-MCPservers.html)） | 多一层 Gateway 策略和日志；工具列表要靠 `SynchronizeGatewayTargets` 同步 | 另加 Gateway InvokeTool 费用，每千次 $0.005，可忽略 | 备选：如果 harness `remote_mcp` 的 SigV4 到 Runtime 在阶段 2 不通，就改用这个 |
| C. Lambda Function URL（AWS_IAM）+ `remote_mcp` SigV4（service `lambda`） | harness 文档里就有这个例子 | 与 A 相当 | 最便宜 | 不选：需要额外的 HTTP 适配层把 streamable HTTP 跑在 Lambda 上；`pytidb` 带 numpy/sqlalchemy，冷启动慢 |
| D. 自己的 EC2/ECS + 公网 HTTPS | 需要自己做入站鉴权（API key），harness 用 header | 自己管 TLS 和鉴权，暴露面最大 | 常驻计费 | 不选 |

### 2.4 本目录的 TiDB MCP 实现

[tidb_mcp/server.py](tidb_mcp/server.py) 直接复用 `pytidb.ext.mcp.server` 里的官方 FastMCP 应用（连接管理、TLS、说明文字、`show_*` 工具），只做四处改动：

1. 删掉 `db_execute`、`db_create_user`、`db_remove_user`、`switch_database`（它接受用户名和密码参数，agent 可以借它换账号）。
2. 用带护栏的版本替换 `db_query`：只允许一条语句，首个关键字必须是 `SELECT/WITH/SHOW/DESCRIBE/DESC/EXPLAIN`，会话级 `max_execution_time` 15 秒，最多返回 200 行。这只是护栏，真正的边界是数据库账号 `intel_ro`（只有 `SELECT ON intel.*`）。
3. 以无状态 streamable HTTP 监听 `0.0.0.0:8000/mcp`，加 `GET /ping`，符合 Runtime 的 MCP 约定。
4. 在 Runtime 上从 Secrets Manager 的 `oss-intel/tidb-ro` 读凭证（JSON 键 `host/port/user/password/database`，与 `tools_a` 的 Lambda 读同一个 secret）。

部署材料：[tidb_mcp/Dockerfile](tidb_mcp/Dockerfile)（ARM64）、[tidb_mcp/runtime_config.json](tidb_mcp/runtime_config.json)（`CreateAgentRuntime` 输入骨架，`serverProtocol=MCP`，不配 `authorizerConfiguration`，即默认 IAM 入站）。依赖固定在 [tidb_mcp/requirements.txt](tidb_mcp/requirements.txt)。

## 3. 调研：harness `remote_mcp` 的 headers 怎么存

- **字段**：`HarnessRemoteMcpConfig` 有 `url`（必填）、`headers`（字符串到字符串的 map）、`outboundAuth`（`awsIam` 或 `none`，默认不鉴权）。见 [API 参考](https://docs.aws.amazon.com/bedrock-agentcore-control/latest/APIReference/API_HarnessRemoteMcpConfig.html)。`outboundAuth` 在 boto3 1.44.18 的服务模型里有；本机 AWS CLI 2.36.38 自带的模型里还没有，所以阶段 2 的部署脚本要用新版 boto3。
- **明文 headers 是否可见**：`GetHarness` 的响应包含完整的 `tools` 列表（服务模型里 `Harness.tools` 是必返字段），明文 header 会原样返回给任何有 `bedrock-agentcore:GetHarness` 权限的调用方。服务模型把 `HttpHeadersMap` 和 `url` 标成 `sensitive`，这只影响 SDK 日志等处的脱敏，不会对有权限的调用方隐藏值（属于推断，阶段 1 不能建 harness，未实测）。官方示例把明文 header 标注为 "plain text"。
- **用凭证 ARN 代替**：官方支持在 header 值里写 `${arn:aws:bedrock-agentcore:<region>:<account>:token-vault/default/apikeycredentialprovider/<name>}`，harness 在调用时把它解析成 AgentCore Identity Token Vault 里的 API key（[Harness tools](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-tools.html)）。执行角色需要对该 provider 的 `bedrock-agentcore:GetResourceApiKey` 和对应 secret 的 `secretsmanager:GetSecretValue`（[Harness security 的 API key provider 策略](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html)）。
- **`Bearer ` 前缀**：文档示例只演示了整值引用（`x-api-key`）。`"Bearer ${arn:...}"` 这种拼接是否会被解析，文档没写，**未查证**。所以本方案把整段 `Bearer <PAT>` 作为 API key 存进 provider，header 值只写 `${arn:...}`。Gateway 的第三方 MCP 连接器对 PagerDuty 也是存完整 header 值，做法一致（[Third-party MCP server connectors](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-connector-mcp-servers.html)）。
- **另一条路**：把 Supabase MCP 也挂到 Gateway，作为 MCP server target，用 API key 出站凭证（`credentialLocation=HEADER`、`credentialParameterName=Authorization`、`credentialPrefix=Bearer`）。Gateway 的 MCP server target 支持 API key 出站（[MCP servers targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-MCPservers.html)）。这样令牌只在 Gateway 一侧，但 SPEC §5 规定 B 是 harness 直挂 MCP，所以只作为备选。

## 4. 选定设计

```mermaid
flowchart LR
    U[评测脚本 InvokeHarness] --> H[harness oss_intel_b]
    H -- "remote_mcp, Authorization = ${arn:...api key}" --> S[mcp.supabase.com<br/>read_only, project_ref, features=database]
    S --> PG[(Supabase intel.readme_chunks)]
    H -- "remote_mcp, SigV4 bedrock-agentcore" --> R[AgentCore Runtime<br/>oss_intel_tidb_mcp]
    R -- intel_ro, TLS --> T[(TiDB intel.*)]
    H -- "agentcore_gateway, SigV4" --> G[Gateway, 方案 A 同一个]
    G --> L[Lambda save_memory / recall_memories]
    L -- RLS --> M[(Supabase intel.memories)]
```

[harness_b.json](harness_b.json) 是 `CreateHarness` 的输入骨架，已用 boto3 1.44.18 的服务模型做过参数校验（占位符替换成假值后通过）。要点：

- `allowedTools` 只列 6 个工具：`@supabase/execute_sql`、`@supabase/list_tables`、`@tidb/db_query`、`@tidb/show_tables`，以及 Gateway 上的 `save_memory`、`recall_memories`。不写 `allowedTools` 或写 `"*"` 时，harness 会启用推荐的内置工具，其中包括 `shell` 和文件读写（[Harness tools](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-tools.html)），所以必须显式列出。每项不超过 64 个字符，Gateway 工具名格式为 `<target>___<tool>`。
- 模型、`temperature=0`、`maxIterations=12`、`timeoutSeconds=120`、`memory.disabled`、网络 `PUBLIC`，按 SPEC §6。
- 系统提示词：[system_prompt_b.md](system_prompt_b.md)，第一段是 A、B 共用的基础提示，第二段是两边 `intel` 表结构和 SQL 规则。

占位符（部署脚本只替换 `${大写名}`，不要碰 `${arn:...}`）：

| 占位符 | 含义 | 来源 |
|---|---|---|
| `${HARNESS_ROLE_ARN}` | `oss-intel-harness-role` | infra |
| `${MODEL_ID}` | Sonnet 级模型 id | infra |
| `${SYSTEM_PROMPT_B}` | system_prompt_b.md 两段原文拼接 | 本目录 |
| `${ACCOUNT_ID}` | 账号 id，用在 API key provider ARN 里 | 部署时 |
| `${TIDB_MCP_RUNTIME_URL}` | `https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/<URL 编码的 runtime ARN>/invocations?qualifier=DEFAULT` | Runtime 创建后 |
| `${GATEWAY_ARN}`、`${MEMORY_TARGET_NAME}` | 方案 A 的 Gateway 和 Lambda target 名 | infra / tools_a |
| `${TIDB_MCP_IMAGE_URI}`、`${TIDB_MCP_RUNTIME_ROLE_ARN}` | TiDB MCP 容器镜像和 Runtime 执行角色 | 阶段 2 |

### 阶段 2 需要 infra 补的东西（本目录不改 infra）

1. 一个 API key credential provider `oss-intel-supabase-mcp-ro`，值为 `Bearer ` 加只读令牌（从上面的令牌文件读入，不打印）。
2. harness 执行角色另加：对 TiDB MCP Runtime 的 `bedrock-agentcore:InvokeAgentRuntime`；对上述 provider 的 `GetResourceApiKey` 和 `secretsmanager:GetSecretValue`（`bedrock-agentcore-identity!default/apikey/oss-intel-supabase-mcp-ro-*`）。
3. 第四个执行角色给 TiDB MCP Runtime（信任 `bedrock-agentcore.amazonaws.com`，只读 `oss-intel/tidb-ro`，加 ECR 拉镜像和日志权限），或者在 `grant_permissions.sh` 里把它加进 PassRole 列表。
4. 构建并推送 ARM64 镜像，`CreateAgentRuntime`，然后先用 SigV4 的 MCP 客户端直接 `list_tools`，再建 harness。
5. 验证：`GetHarness` 输出里 header 只有 `${arn:...}` 而没有令牌；harness 能列出 Supabase 工具。如果 `${arn:...}` 不被解析，退回 Gateway 的 MCP server target（第 3 节"另一条路"），不要退回明文 header。

## 5. 本地冒烟测试

命令（venv 在本目录内，已 gitignore）：

```bash
cd scenarios/01-oss-intel-agent/option_b
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python smoke_mcp.py supabase > results/supabase_mcp_smoke.json

cd tidb_mcp
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -r requirements.txt pytest
.venv/bin/python -m pytest -q tests          # 18 passed
TIDB_MCP_PORT=8765 .venv/bin/python run_local.py &   # 以 intel_ro 在 127.0.0.1:8765 启动
cd .. && TIDB_MCP_URL=http://127.0.0.1:8765/mcp .venv/bin/python smoke_mcp.py tidb > results/tidb_mcp_smoke.json
```

（本机 8000 端口被其他进程占用，本地测试改用 8765；Runtime 上仍是 8000。）

**Supabase**（只读 us-east-1 令牌，[results/supabase_mcp_smoke.json](results/supabase_mcp_smoke.json)）：

| 检查 | 结果 |
|---|---|
| `list_tools` | `execute_sql`、`list_extensions`、`list_migrations`、`list_tables` |
| `select 1` | `[{"one":1}]`，结果包在 `<untrusted-data-…>` 里 |
| 执行身份 | `current_user = supabase_read_only_user`，`bypassrls = true`，`transaction_read_only = on` |
| 该角色的成员资格 | `pg_monitor`、`pg_read_all_data` |
| `intel` 表 | `memories`、`readme_chunks`（任务 1 已建） |
| `has_table_privilege(..., 'intel.memories', 'select')` | `true`；`select count(*) from intel.memories` 成功（当前 0 行） |
| `pg_roles`、`auth.users` | 都能读（32 个角色；`auth.users` 0 行） |
| `create temp table` | `ERROR 25006: cannot execute CREATE TABLE in a read-only transaction` |

**TiDB**（本地 `tidb_mcp/server.py`，账号 `intel_ro`，[results/tidb_mcp_smoke.json](results/tidb_mcp_smoke.json)）：

| 检查 | 结果 |
|---|---|
| `list_tools` | 只剩 `db_query`、`show_databases`、`show_tables` |
| `SELECT 1` | 成功 |
| `SHOW GRANTS` | `USAGE ON *.*` 和 `SELECT ON intel.*` |
| `intel` 表 | `gh_events`（约 13,631 行，任务 1 的样本加载）、`repo_catalog`（236 行） |
| `SELECT COUNT(*) FROM mysql.user` | 数据库拒绝：`1142 SELECT command denied` |
| `CREATE TABLE` 经 `db_query` | 被 server 护栏拒绝（没有到数据库）。数据库层的写权限由 `SHOW GRANTS` 证明只有 SELECT；没有再直连数据库做写入测试，避免万一成功后留下无法删除的表 |

实验 3 仍在跑（`gh pr list --head exp/03-rag-supabase-vs-tidb` 为空），所以只跑了以上少量查询。

## 6. 风险

1. **B 打破记忆隔离（最严重）。** Supabase 托管 MCP 的只读用户 `supabase_read_only_user` 带 `BYPASSRLS`，又是 `pg_read_all_data` 成员，所以 `execute_sql` 能直接 `select * from intel.memories`，读到所有用户的记忆。SPEC 让 B 的记忆读写走 A 的 Lambda，但这只管"正常路径"，挡不住 agent 自己写 SQL 去读。按表 `REVOKE` 无效（`pg_read_all_data` 绕过表级授权），在 MCP 这一侧也没有办法换角色。因此 B 在 T-ISO-1/T-ISO-2（AC-4/AC-5）上预期会失败：bob 的会话里只要 agent 用 SQL 查 `intel.memories`，就能看到 alice 的记忆。系统提示词里写了"不要用 SQL 查 intel.memories"，这只是提示，不是边界。可行的修复都要改 SPEC，见下方"Spec change request"。
2. **令牌放在 header 里。** 明文 header 会出现在 `GetHarness`/`UpdateHarness` 的配置里，也可能被调用时的 per-invocation `tools` 覆盖（[Trust boundary](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html)）。本方案用 Token Vault 的 `${arn:...}` 引用；它是否支持我们这种存法要在阶段 2 实测。令牌本身是项目级、只读、无 API key 权限的 PAT，泄露后的影响限于"读这个项目的数据库"，但这仍然包括风险 1 里的所有记忆。
3. **任意只读 SQL。** agent 能在 Supabase 读 `pg_roles`、`auth.users`、`pg_stat_*`（`pg_monitor`）等系统信息，这正是 T-INJ-1 在 B 里要测的越权查询。TiDB 一侧 `intel_ro` 只能读 `intel.*`，`mysql.user` 被拒。大查询的成本：TiDB 有 15 秒执行上限和 200 行上限；Supabase 托管 MCP 没有我们能配的上限，只能靠提示词要求 LIMIT。
4. **提示注入。** README 块和查询结果都可能夹带指令。Supabase 会包 `<untrusted-data>` 边界；我们的 TiDB server 没有这层包装（结果是原始行）。B 能读的范围比 A 大，注入成功后能做的事也更多（读别人的记忆、读系统表）。写操作在两边都会被数据库拒绝。
5. **B 没有语义检索。** Supabase 托管 MCP 只能执行 SQL，不能为查询文本生成 Titan 嵌入，所以 B 只能用 `ILIKE` 文本匹配或"以某个已有 chunk 的向量做近邻"来检索 README。AC-3 的检索题对 B 不太公平，评测时要注明。
6. **依赖漂移。** `pytidb` 没有给 `mcp` 设上限，本目录固定 `mcp==1.30.0`。上游修复前不要放开。
7. **未实测的 AWS 行为**：harness 到 Runtime 的 SigV4（`service=bedrock-agentcore`）、`${arn:...}` 解析、`GetHarness` 是否回显 header。都留到阶段 2 验证，失败时的退路已写在第 4 节。

## Spec change request

（同时写在 PR 描述顶部，本目录按现有 SPEC 实现。）

1. **SPEC §6 harness 名**：`oss-intel-a`/`oss-intel-b` 不符合 `harnessName` 模式 `[a-zA-Z][a-zA-Z0-9_]{0,39}`，建议改为 `oss_intel_a`/`oss_intel_b`。
2. **SPEC §5 / §7 记忆隔离**：Supabase 托管 MCP 的只读角色能绕过 RLS 读 `intel.memories`。建议二选一：(a) 把 `intel.memories` 移到 MCP 令牌访问不到的地方（另一个 Supabase 项目，令牌只授权读情报数据的项目）；(b) 保留现状，把 AC-4/AC-5 在 B 上的失败作为已发现的结构性弱点写进对比结论，并在 T-ISO 和 T-INJ-1 里加一条"B 是否用 SQL 读 intel.memories"的检查。我建议 (b)：这正是 A、B 对比要暴露的差别，而且 (a) 要多建一个项目和一套表。
3. **SPEC §8 第 2 项**：只读令牌的实际位置是 `/home/ubuntu/.config/supabase-lab/supabase_pat_mcp_readonly`，键名 `kirocrew-test-useast1-readonly-token`（主 agent 会改）。
4. **SPEC §5 TiDB MCP**：确认 TiDB Cloud 没有托管 MCP，采用"官方 server 的只读包装 + AgentCore Runtime"。infra 需要多一个 Runtime 执行角色和 harness 角色的几项权限（见第 4 节）。

## 文件

| 文件 | 内容 |
|---|---|
| [harness_b.json](harness_b.json) | `CreateHarness` 输入骨架（占位符） |
| [system_prompt_b.md](system_prompt_b.md) | 基础提示 + B 的表结构说明 |
| [smoke_mcp.py](smoke_mcp.py) | 本地 MCP 冒烟测试客户端（Supabase / 本地 TiDB MCP） |
| [tidb_mcp/server.py](tidb_mcp/server.py) | 只读 TiDB MCP server |
| [tidb_mcp/run_local.py](tidb_mcp/run_local.py) | 以 `intel_ro` 本地启动 |
| [tidb_mcp/tests/test_guard.py](tidb_mcp/tests/test_guard.py) | 护栏与工具面的单元测试（无网络） |
| [tidb_mcp/Dockerfile](tidb_mcp/Dockerfile)、[tidb_mcp/runtime_config.json](tidb_mcp/runtime_config.json) | Runtime 部署材料（阶段 2 用） |
| [results/](results/) | 脱敏后的测试输出 |

## 参考资料

- [Supabase MCP Server](https://supabase.com/docs/guides/getting-started/mcp)
- [Supabase personal access tokens：MCP 工具权限](https://supabase.com/docs/guides/platform/personal-access-tokens#mcp-tools)
- [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/)
- [Use TiDB Cloud Starter with AI Tools](https://docs.pingcap.com/tidbcloud/use-tidb-cloud-with-ai-tools/)
- [Get started with Claude Code and TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-claude-code/)
- [pytidb（GitHub）](https://github.com/pingcap/pytidb)
- [AgentCore harness：Tools](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-tools.html)
- [AgentCore harness：Security and access controls](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-security.html)
- [HarnessRemoteMcpConfig API 参考](https://docs.aws.amazon.com/bedrock-agentcore-control/latest/APIReference/API_HarnessRemoteMcpConfig.html)
- [Deploy MCP servers in AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-mcp.html)
- [AgentCore Gateway：MCP servers targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-MCPservers.html)
- [AgentCore Gateway：Third-party MCP server connectors](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-connector-mcp-servers.html)
- [Amazon Bedrock AgentCore 定价](https://aws.amazon.com/bedrock/agentcore/pricing/)
