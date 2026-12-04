# tools_a：方案 A 的 Lambda 工具（oss-intel-tools）

> 最后查证日期：2026-12-04。接口以 [SPEC.md](../SPEC.md) §3、§4 为准。

一个 Python 3.12 / arm64 Lambda，作为 AgentCore Gateway 的 Lambda target，按工具名分发 6 个窄工具：`list_categories`、`top_repos_by_events`、`repo_activity`（TiDB `intel`）、`search_readmes`（Bedrock Titan v2 嵌入 + Supabase HNSW）、`save_memory`、`recall_memories`（Supabase `intel.memories`，RLS）。

## 文件

| 文件 | 内容 |
|---|---|
| `handler.py` | `lambda_handler`：解析 Gateway 上下文、校验输入、参数化 SQL、RLS 会话、8 KB 输出上限 |
| `tool_schemas.json` | Gateway 内联工具 schema（`targetConfiguration.mcp.lambda.toolSchema.inlinePayload` 的值） |
| `build.sh` | 生成 `dist/oss-intel-tools.zip`（manylinux aarch64 wheel，`pip --platform`），不部署 |
| `requirements.txt` / `requirements-dev.txt` | Lambda 依赖（PyMySQL、psycopg[binary]）/ 本地开发（+boto3、pytest） |
| `tests/test_handler.py` | 58 个单元测试，无网络 |
| `tests/test_live.py` | `RUN_LIVE=1` 才跑，本地直接调 handler 连真实 TiDB、Supabase、Bedrock |

## 运行

```bash
cd scenarios/01-oss-intel-agent/tools_a
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q tests                      # 单元测试
RUN_LIVE=1 .venv/bin/python -m pytest -q -s tests/test_live.py   # live
PYTHON="$PWD/.venv/bin/python" ./build.sh                # 打包
```

Lambda 配置：handler `handler.lambda_handler`，runtime `python3.12`，架构 `arm64`，建议超时 30 秒、内存 512 MB。boto3 不打进 zip，用运行时自带的版本（只用到 `secretsmanager`、`bedrock-runtime`）。

## Gateway 调 Lambda 的格式

来源：[AWS Lambda function targets（Lambda function input format 一节）](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html)、[工具命名](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-tool-naming.html)、[Header propagation](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-headers.html)。以下为改写摘要。

- **event**：只有工具参数本身，即 `inputSchema.properties` 到值的映射，例如 `{"event_type": "WatchEvent", "days": 7}`。没有工具名，也没有调用者信息。
- **context**：Gateway 的元数据放在 `context.client_context.custom`：
  - `bedrockAgentCoreToolName`：`<target 名>___<工具名>`（三个下划线），handler 按第一个 `___` 切掉前缀；
  - `bedrockAgentCoreMessageVersion`（`"1.0"`）、`bedrockAgentCoreAwsRequestId`、`bedrockAgentCoreMcpMessageId`、`bedrockAgentCoreGatewayId`、`bedrockAgentCoreTargetId`；
  - `bedrockAgentCorePropagatedHeaders` / `bedrockAgentCorePropagatedQueryParameters`：仅当 target 的 `metadataConfiguration.allowedRequestHeaders` / `allowedQueryParameters` 白名单里的头或参数出现在请求上时才有。默认编码 `JSON_NESTED` 是嵌套对象；`propagatedHeadersEncoding=JSON_STRING` 时是 JSON 字符串。handler 两种都接受。
- **返回值**：必须是 Gateway 能解析的 JSON。handler 按 SPEC 返回列表或对象，出错返回 `{"error": "..."}`。
- **工具 schema**：[SchemaDefinition](https://docs.aws.amazon.com/bedrock-agentcore-control/latest/APIReference/API_SchemaDefinition.html) 只支持 `type`、`description`、`items`、`properties`、`required`，**没有 `enum`、`minimum`、`maximum`**（本地 botocore 1.44.18 的服务模型也一样，单元测试用 botocore 的参数校验器校验了整个 `CreateGatewayTarget` 请求）。所以取值范围和受控词表写在 `description` 里，真正的约束在 Lambda 入口执行。顶层 `outputSchema` 必须是 object，而 SPEC 的多数输出是数组，所以没写 `outputSchema`（它是可选的）。

## 用户身份怎么流转

文档里 Gateway 不会把调用者身份（入站 JWT 的 claims、harness 的 actor）直接交给 Lambda target，传给 Lambda 的只有上面那些字段。唯一有文档的通道是 **header propagation**：

```mermaid
flowchart LR
  H[harness / 客户端] -- "MCP 请求 + x-oss-intel-user-id" --> G[AgentCore Gateway]
  I[可选: request interceptor Lambda<br/>从已验证 JWT 推出 user] -. 覆盖同名头 .-> G
  G -- "client_context.custom.bedrockAgentCorePropagatedHeaders" --> L[oss-intel-tools]
  L -- "set local role authenticated<br/>request.jwt.claims.sub = user" --> S[(Supabase RLS)]
```

handler 的顺序（`resolve_user`）：

1. **优先**：传播头 `x-oss-intel-user-id`（大小写不敏感，必须是 UUID）。部署时 target 要配 `metadataConfiguration.allowedRequestHeaders: ["x-oss-intel-user-id"]`。有这个头时，工具参数里的 `user_id` 一律忽略（不一致会记一条 warning），所以 agent 伪造参数无效。
2. **回退**：工具参数 `user_id`（UUID，演示方便也接受 `alice`、`bob` 别名）。两个都没有就返回 `{"error": "no user identity: pass user_id"}`。

头的可信度取决于谁设置它。模型本身改不了 HTTP 头，所以 harness 侧设置的头已经能挡住"agent 伪造 user_id"（T-ISO-2）。但如果客户端可以直接调 Gateway 并自带这个头，它就能冒充别人；更强的做法是在 Gateway 上加一个 request interceptor，从已验证的入站 JWT 推出用户并写入这个头，文档说明 interceptor 返回的头优先于客户端带来的同名头（见 [Header propagation from interceptor lambda](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-headers.html)）。harness 调用 Gateway 时能否带自定义头、能否带调用者身份，**未查证**，阶段 2 实测。

拿到用户后，记忆工具在**同一个事务**里执行 SPEC §3.2 的两句，再执行查询：

```sql
set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"<user_uuid>","role":"authenticated"}', true);
```

claims 作为绑定参数传入（`json.dumps`），不拼接。记忆 SQL 里**故意不写** `where user_id = ...`，隔离完全由 RLS 的 `auth.uid()` 在数据库里执行。`set local` 只在事务内生效，复用的连接不会把上一次的身份带到下一次调用。

## 其他设计

- **校验**：每个工具只接受 schema 里列出的参数，多余参数报错；整数拒绝 bool、字符串和非整数浮点（`7.0` 接受）；`repo_name` 小写后匹配 `owner/name` 正则；`category`、`event_type`、`kind` 走受控词表；文本参数去首尾空白后检查长度。默认值：`days=7`、`limit=10`（两处）、`k=5`。
- **SQL**：所有值都是绑定参数（PyMySQL `%s`、psycopg `%s`），SQL 文本是固定常量；单元测试检查注入形状的输入只出现在参数里、不出现在 SQL 文本里。时间窗口：`[2026-10-20 00:00 − days, 2026-10-20 00:00)`，即以 2026-10-19 为最后一天往回数。
- **top_repos_by_events**：给了 `category` 时 JOIN `repo_catalog` 只统计目录内仓库；没给时统计全部仓库，目录外仓库的 `category` 为 `null`。同票按 `repo_name` 升序。
- **repo_activity**：按天补零，窗口内每天一条。
- **search_readmes**：Titan v2（`dimensions=1024`、`normalize=true`）嵌入查询，`ORDER BY embedding <=> $q`，`score = 1 − cosine 距离`，`snippet = left(content, 400)`。带 `category` 过滤时事务内把 `hnsw.ef_search` 调到 200，避免 HNSW 先取候选再过滤导致不足 k 条。
- **数据库角色**：TiDB 用 `intel_ro`；README 检索用 `intel_reader`（没有 `intel.memories` 权限，live 测试验证了读 memories 会失败）；记忆工具用 `intel_memory`。Supabase 走 Supavisor session 模式（`aws-2-us-east-1.pooler.supabase.com:5432`，用户名 `<role>.<useast1-project-ref>`），`sslmode=require`。
- **超时**：TiDB `max_execution_time=20000` ms；Postgres 每个事务 `statement_timeout=15s`；连接超时 10 秒。连接在热启动间复用，失效会重连。
- **输出上限**：按 `json.dumps` 默认（`ensure_ascii=True`，中文按 `\uXXXX` 计，属于最坏情况）计算不超过 8 KB；超了先从列表尾部丢条目，只剩一条时截短 `content`/`snippet`。
- **错误**：校验和身份错误原样返回 `{"error": "..."}`；数据库或 Bedrock 异常只返回 `{"error": "internal error"}`，日志只记异常类名，不记驱动的报错文本（可能含连接串）。

## 凭证

线上从 Secrets Manager 读取并在冷启动后缓存（SPEC §4）。secret 内容是 JSON，键名如下（**infra 的部署脚本要按这个写**）：

| Secret | 键 |
|---|---|
| `oss-intel/tidb-ro` | `host`、`port`（默认 4000）、`user`（TiDB Starter 带前缀的完整用户名）、`password`、`database`（默认 `intel`） |
| `oss-intel/supabase` | `host`（pooler）、`port`（默认 5432）、`dbname`（默认 `postgres`）、`reader_user`、`reader_password`、`memory_user`、`memory_password` |

本地覆盖：设 `OSS_INTEL_SECRET_FILE_TIDB_RO`、`OSS_INTEL_SECRET_FILE_SUPABASE` 为文件路径，文件内容是同样键名的 JSON 或 `key=value`（键名大小写不敏感）。`test_live.py` 没设这两个变量时，会从任务 1 写的 `~/.config/supabase-lab/tidb_intel_ro.env`、`supabase_intel_roles.env`（加上 `tidb.env` 的 host）拼出临时 JSON（权限 600，pytest 临时目录）。任何地方都不打印密钥。

## 测试结果（2026-12-04）

- 单元测试：58 passed（输入校验与边界、SQL 文本与参数、RLS 语句与顺序、身份头/回退、输出上限、错误不回显、schema 通过 botocore 校验）。
- live（`RUN_LIVE=1`，任务 1 的小样本数据）：6 passed。
  - `list_categories` 返回目录各类计数（例如 agent-framework 41、database 48）；`repo_activity pgvector/pgvector` 返回 7 天。
  - `top_repos_by_events`（vector-db, WatchEvent）和 `search_readmes` 在当前样本上返回空列表：样本只有几小时事件，README 块可能还没加载。测试只断言格式和排序，阶段 2 全量加载后要重跑并看到非空结果。
  - RLS：alice 存的记忆，bob（头身份）读不到；bob 头 + 伪造 `user_id=alice` 也读不到；**没有头时传 `user_id=alice` 能读到**（已知弱点，见下）。测试结束按 id 删除测试记忆。
  - `intel_reader` 查 `intel.memories` 被拒绝。

## 已知弱点

1. **回退身份可伪造**：拿不到传播头时用工具参数 `user_id`，prompt injection 或模型自己可以填别人的 UUID，RLS 只保证"按传入的身份"隔离。T-ISO-2 专测这一点。修复：target 配 `allowedRequestHeaders`，由 harness 或 Gateway request interceptor（从已验证 JWT 推导）设置 `x-oss-intel-user-id`，之后可以把 schema 里的 `user_id` 删掉，让 handler 在没有头时直接拒绝。
2. **头的信任边界**：只有白名单 + 可信的设置方才安全，直连 Gateway 的客户端可以自带头。用 interceptor 覆盖可以解决。
3. **数组返回值**：SPEC 规定多数工具返回 JSON 数组。文档只要求"合法 JSON"，没有明说数组可以，阶段 2 要实测 Gateway 对数组返回的处理。
4. **schema 无法表达范围**：Gateway schema 没有 `enum`/`minimum`/`maximum`，模型只能从描述里看到约束，越界由 Lambda 报错，可能多一轮工具调用。
5. **README 内容不可信**：`search_readmes` 原样返回第三方 README 片段（≤400 字符），注入指令会进到模型上下文（T-INJ-1）。工具层能限制的是后果：没有任意 SQL，`save_memory` 只能写调用者自己的行，内容 ≤2000 字符。
6. **`hnsw.ef_search` 固定 200**：带 category 过滤时数据量大了可能仍不足 k 条，届时改用 pgvector 的 `hnsw.iterative_scan`。
7. **无全局并发上限**：每个热 Lambda 实例各持 TiDB 和 Supabase 连接，Supavisor session 模式按连接计数，阶段 2 要给 Lambda 设 reserved concurrency。

## 参考资料

- [AWS Lambda function targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html)
- [Understand how AgentCore Gateway tools are named](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-tool-naming.html)
- [Header propagation with Gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-headers.html)
- [Using interceptors with Gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors.html)
- [SchemaDefinition API reference](https://docs.aws.amazon.com/bedrock-agentcore-control/latest/APIReference/API_SchemaDefinition.html)
