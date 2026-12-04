# Neon（Databricks）是不是 Agent Ready Database？

> 最后查证日期: 2026-12-04
>
> 本文是 [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md) 的子文档。沿用 04 第 1 节的 10 项标准（C1–C10，每项 0–3 分）和 4 种 agent 模式（A 编码 Agent、B AI App Builder、C 记忆 / RAG、D 每会话一个临时库），所以分数可以和 Supabase 的 23/30 直接比较。
>
> 范围：Neon 托管平台（neon.com），顺带说明它与 Databricks Lakebase 的关系。价格、配额、功能状态以文中官方链接为准。本文所有 Neon 数据均来自文档，**没有做实测**；需要实测才能确认的地方标为"未实测"，查不到官方说法的标为"未查证"。

## TL;DR

- **结论：是（Yes），在 4 种模式里有 3 种强于 Supabase。** Neon 按 04 的标准得 **主分 23/30（含预览 24/30）**，主分与 Supabase 持平。主分只算 GA 功能：Realtime 仍是 beta，所以 C8 主分从 2 降到 1（2026-12-04 重评，见第 3 节）。Neon 领先在 C2（copy-on-write 分支 + 快照检查点）和 C3（按 CU-hour 计费、闲置归零、无单项目费用），这两项正是模式 D 和模式 A 最看重的；落后在 C7（审计）和 C8（实时）。所有 Neon 分项都来自文档，本仓库没有实测 Neon。
- **短板在审计与异步任务**：没有查到 Neon 的平台审计日志文档，扩展列表里也没有 pgaudit；没有原生队列（官方说是"即将推出"）；`pg_cron` 要求关闭 scale-to-zero。Realtime 还在 beta，只支持 Postgres 18、4 个区域，且不支持 RLS。Neon 上的计算高可用仍是"Coming soon"。
- **安全模型比 Supabase 更"服务端强制"**：MCP 的只读模式让 SQL 跑在 `READ ONLY` 事务里，`roleName` 可以把 Agent 钉到一个受限 Postgres 角色，`secrets=none` 不让密钥进入模型上下文。但 API key 永不过期，项目级 key 仍有该项目的 Editor 权限，官方同样只建议 MCP 用于开发测试。
- **模式 D 成本**：1,000 个短命（1 小时、实际活跃 30 分钟）会话库，Neon Launch 约 **$16–18/月**，Supabase Pro 约 **$38/月**，差距不大。如果会话库要保留 7 天，Supabase 涨到约 **$2,280/月**，Neon 按项目保留约 **$24–41/月**。真正的差距在保留期成本、开库速度和分支是否带数据（见第 7 节）。

## 1. 定位与历史

- **收购**：2025-05-14，Databricks 宣布收购 Neon，见 [Databricks 新闻稿](https://www.databricks.com/company/newsroom/press-releases/databricks-agrees-acquire-neon-help-developers-deliver-ai-systems)。媒体报道交易额约 10 亿美元，见 [CNBC](https://www.cnbc.com/2025/05/14/databricks-is-buying-database-startup-neon-for-about-1-billion.html)（第三方报道，Databricks 新闻稿未披露金额）。新闻稿引用 Neon 内部遥测：当时超过 80% 的新库由 AI Agent 自动创建，并称 Neon 能在 500 毫秒以内拉起一个隔离的 Postgres 实例。
- **Agent 占比的后续数据**：Databricks《2026 State of AI Agents》称超过 80% 的数据库由 Agent 创建，见 [Databricks 报告页](https://www.databricks.com/resources/ebook/state-of-ai-agents)；Databricks 社区帖转述该报告，称 97% 的测试分支也由 Agent 创建，见 [Databricks Community](https://community.databricks.com/t5/genie-hub/state-of-ai-agents/td-p/169344)。报告 PDF 正文未逐页核对（**未查证**）。
- **Neon 与 Lakebase 的关系**：Neon 官方说明，两者运行同一个数据库 **Lakebase Postgres**、同一套基础设施、同一组核心功能。区别在周边：Neon 面向开发者、初创公司和 Agent 平台，配套 Auth、Data API、Object Storage、Functions、AI Gateway；Databricks 上的 Lakebase 面向企业，接 Unity Catalog、Lakehouse 和 Databricks 的其他产品。见 [Neon and Lakebase](https://neon.com/docs/introduction/neon-and-lakebase.md)。该页把 Replit、Lovable、Bolt 这类 codegen 平台列为"适合选 Neon"的例子，这只是选型举例，不代表这些平台都在用 Neon。
- **Lakebase 状态**：Databricks Lakebase 已在 AWS GA，GA 时 Azure 为 beta，见 [Lakebase GA 博客](https://www.databricks.com/blog/databricks-lakebase-generally-available)；之后 Google Cloud 上也宣布 GA，见 [Lakebase Postgres GA on Google Cloud](https://www.databricks.com/blog/lakebase-postgres-now-generally-available-google-cloud)。Neon 的对比页（2026-08 更新）里 GCP 一栏还写着 beta，比 Databricks 博客旧。
- **云厂商**：Neon 只跑在 AWS 上，Azure 支持正在下线，不支持 GCP，见 [Neon and Lakebase](https://neon.com/docs/introduction/neon-and-lakebase.md)。
- **产品形态的变化**：Neon 现在把自己定位为"围绕 Lakebase Postgres 的一整套后端原语"，包括 Managed Better Auth、Data API、Functions、Object Storage、AI Gateway 和 Realtime（beta），见 [Neon Pricing](https://neon.com/pricing.md)。这让它在模式 B 上开始直接和 Supabase 竞争。

**怎么选 Neon 还是 Databricks Lakebase**：数据库层没有区别。只做 Agent / 应用后端选 Neon；需要 OLTP 数据直接进 Lakehouse 做分析、用 Unity Catalog 统一治理和审计、需要计算 HA 或多云时，选 Databricks Lakebase。下文只讨论 Neon。

## 2. 架构

Neon 把 Postgres 拆成**无状态计算层**和**持久存储层**，两者之间只传 WAL，见 [The lakebase architecture](https://neon.com/docs/introduction/architecture-overview.md)：

- **计算**：标准 Postgres 进程，只用 RAM 和本地 NVMe 做缓存，不持有持久状态，可以随时替换、扩缩或挂起。
- **Safekeepers**：计算节点把 WAL 流式发给多个 safekeeper，**多数派确认（Paxos）即视为提交**，不再依赖本地 fsync。
- **Pageserver**：按需把"基础页 + WAL"重放成指定 LSN 的页面版本，返回给计算节点；页面再异步持久化到对象存储。
- **对象存储**：保存不可变的历史页面，是最后一道持久性保障，但**从不出现在查询热路径上**，计算节点不直接读它。

```mermaid
flowchart LR
    subgraph Compute["无状态计算层（可扩缩 / 可归零）"]
      C1["Postgres compute<br/>main 分支"]
      C2["Postgres compute<br/>agent-session 分支"]
    end
    subgraph Storage["持久存储层"]
      SK["Safekeepers ×N<br/>WAL 多数派（Paxos）= 提交"]
      PS["Pageserver<br/>按 LSN 重建页面"]
      OS[("对象存储<br/>不可变历史")]
    end
    C1 -- "写：流式 WAL" --> SK
    C2 -- "写：流式 WAL" --> SK
    SK -- WAL --> PS
    C1 -- "读：缓存未命中时 GetPage@LSN" --> PS
    C2 -- "读：GetPage@LSN（分支起点之前共享父分支历史）" --> PS
    PS -- "异步上传页面" --> OS
    OS -. "冷读基础页" .-> PS
    CP["控制平面<br/>Neon API / MCP / CLI"] -. "建分支 = 元数据操作" .-> PS
    CP -. "启动 / 挂起计算" .-> Compute
```

由此得到四个对 Agent 有用的特性：

- **Copy-on-write 分支**：建分支不复制文件或页面，只是让新分支指向某个历史点，之后的写入作为增量保存，只有新写或改动的数据占存储。见 [架构文档](https://neon.com/docs/introduction/architecture-overview.md) 和 [Branching](https://neon.com/docs/introduction/branching.md)。
- **即时恢复**：历史以不可变页面版本保存，恢复时让计算重新挂到过去某个点，不需要把数据拷回来，见 [架构文档](https://neon.com/docs/introduction/architecture-overview.md)。
- **Scale-to-zero**：闲置 5 分钟后计算挂起，下次查询时"几百毫秒内"恢复；Free 计划不能关闭；超过 16 CU 的计算不参与归零；逻辑复制的订阅端连着时也不会归零。见 [Scale to Zero](https://neon.com/docs/introduction/scale-to-zero.md)。Scale 计划可以把挂起延迟配到 1 分钟，见 [Pricing](https://neon.com/pricing.md)。冷启动的实际延迟分布**未实测**。
- **自动扩缩**：Free 最高 2 CU，Launch / Scale 自动扩缩最高 16 CU（1 CU 约 4 GB 内存），见 [Pricing](https://neon.com/pricing.md)。

资源层级：Organization → Project → Branch → Compute endpoint / Database / Role，控制平面的每个动作是一个需要轮询的异步 Operation，见 [架构文档的 Resource hierarchy](https://neon.com/docs/introduction/architecture-overview.md)。

**架构带来的已知风险**：每个活跃库是 Kubernetes 里的一个 pod。2025 年 5–6 月 Agent 合作方上线后，新建库速率涨了 5 倍多、建分支速率涨了 50 倍多，us-east-1 触到约 1 万–1.2 万个并发活跃库的上限，两个月内的事故数超过此前一整年，Neon 随后改为多 Cell 的水平扩展架构。见 [A Recap on May/June Stability](https://neon.com/blog/may-june-recap) 和 [Postmortem: Delayed Start Compute Operations](https://neon.com/blog/postmortem-delayed-start-compute-operations)。这说明"海量短命库"的瓶颈会落在控制平面和计算编排上，不在存储上。

## 3. 逐项评分

**评分规则（2026-12-04 重评）**：主分只算 GA 功能，preview / beta 功能另算"含预览"分；C2 = 3 要求快速 API 供给 + 带数据的 copy-on-write 分支；每行标注证据来源（**实测** = 本仓库实验测过，**文档** = 只看了厂商文档）。功能状态按 2026-12-04 的 Neon 文档和 [Neon Roadmap](https://neon.com/docs/introduction/roadmap.md) 查证：Realtime、仅结构分支、脱敏分支是 beta；分支、快照、Functions、Function Triggers、Lakebase Search、Claimable Neon、项目级权限、Managed Better Auth 页面上没有 beta 标记（Roadmap 写明 Managed Better Auth 已 GA、项目级权限已对所有组织开放），按 GA 计。

| # | 标准 | Neon 主分 | 含预览 | Supabase（04） | 证据 | 一句话理由 |
|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **3** | 3 | 3 | 文档 | 托管 MCP（OAuth / API key，Claude 官方连接器）+ 所有能力都有 API + CLI；MCP 有通用 `call_api` 兜底。官方 Terraform provider 仍是 beta，不影响本项得分 |
| C2 | 快速临时供给与分支 | **3** | 3 | 2 | 文档 | 秒级建项目 / 分支，copy-on-write 默认带数据；快照检查点、即时恢复、reset、TTL（均为 GA）；仅结构分支、脱敏分支是 beta，不计入主分也不影响满分；免注册的 Claimable Neon |
| C3 | 成本模型 | **3** | 3 | 1 | 文档 | 按 CU-hour 计费，闲置归零；无单项目费用；Free 100 个项目且不因闲置暂停；Agent Plan 赞助平台的免费层 |
| C4 | 关系 + 向量 + 全文 | **3** | 3 | 3 | 文档 | pgvector 0.8.7 + Lakebase Search（存储侧向量索引、BM25、RRF 混合检索、CJK 分词器）；中文召回率未实测 |
| C5 | 细粒度最小权限 | **2** | 2 | 2 | 文档 | 项目级 API key、Collaborator 角色 + 单项目授权、MCP OAuth 只读作用域、`roleName` 钉角色；但 API key 永不过期，项目级 key 就是 Editor，没有只读 key |
| C6 | 护栏 | **2** | 2 | 2 | 文档 | 只读在 Postgres 层强制、项目范围、工具分类、`secrets=none`、保护分支、单项目消费上限；没有服务端的破坏性 SQL 确认，提示注入无专门缓解（未查证） |
| C7 | 可观测与审计 | **1** | 1 | 2 | 文档 | 有 Operations 记录、监控面板、`inspect_database`、Scale 计划可导出日志；自助审计日志在 Roadmap 上仍是"即将推出"，扩展列表里没有 pgaudit |
| C8 | 实时 / 事件 | **1**（原 2） | 2 | 3 | 文档 | GA 部分只有逻辑复制 / CDC；Realtime（任意 SQL 的 live query）仍是 beta（仅 PG18、4 个区域、不支持 RLS），只计入含预览分 |
| C9 | 队列 / 定时 | **2** | 2 | 2 | 文档 | Function Triggers 定时 + 可运行 15 分钟以上的 Functions；无原生队列（官方称即将推出）；`pg_cron` 与 scale-to-zero 冲突 |
| C10 | LLM 友好 | **3** | 3 | 3 | 文档 | 每页 `.md` + llms.txt、Agent Skills、Plugin、MCP 文档工具与 `search_api`、`auth.md` 供 Agent 自助开户、`list_incidents` |
| | **合计** | **23 / 30** | **24 / 30** | 23 / 30 | | **主分 23/30（含预览 24/30）** |

实测项 0 个，文档项 10 个。

**与上一版的差异**：只有 C8 变了（2 → 主分 1、含预览 2），原因是 Realtime 仍是 beta（[Neon Realtime](https://neon.com/docs/realtime/overview.md) 页首标注 Beta，[Roadmap](https://neon.com/docs/introduction/roadmap.md) 把 Realtime GA 列在"即将推出"）。C2 按新定义核对后仍是 3：copy-on-write 带数据的分支和快照都是 GA。Supabase 一列取自 04 第 2 节，未在本文重评。

### C1 Agent 可操作接口：3 分

- **托管 MCP**：`https://mcp.neon.tech/mcp`，Streamable HTTP，支持 OAuth 和 API key 两种认证；也是 Claude.ai / Claude Desktop 的官方连接器。工具按类别分组：projects、branches、endpoints、snapshots、schema、querying、neon_auth、data_api、observability、docs、functions、storage、realtime；全部打开时超过一百个工具。见 [Neon MCP Server](https://neon.com/docs/ai/neon-mcp-server)。
- **兜底**：`call_api` 可以调任意 Neon API 路由，但只在"全部类别、全部项目、未钉角色、写模式、`secrets` 为 setup / all"的连接上出现，同一文档。
- **API / CLI**：官方称供给、配额、分支、即时恢复、快照等每一项能力都暴露在 Neon API 上，见 [Agent Plan](https://neon.com/docs/introduction/agent-plan.md)。CLI 有 `neon mcp`、`neon skills`、`neon api` 透传等命令，见 [MCP 文档](https://neon.com/docs/ai/neon-mcp-server)。API 限流为每分钟 700 次、单路由突发每秒 40 次，见 [API key concepts](https://neon.com/docs/reference/api/key-concepts.md)；Agent Plan 可申请更高限额。
- **传输变化**：本地 stdio 包 `@neondatabase/mcp-server-neon` 已弃用，旧的 HTTP+SSE 端点返回 `410 Gone`，见 [MCP 文档](https://neon.com/docs/ai/neon-mcp-server)。MCP 服务器源码开源，见 [neondatabase/mcp-server-neon](https://github.com/neondatabase/mcp-server-neon)。

### C2 快速临时供给与分支：3 分

细节见第 4 节。要点：

- 分支是 copy-on-write，默认带父分支全部数据，不给父分支增加负载，见 [Branching](https://neon.com/docs/introduction/branching.md)。
- 快照 API 可以做"每次改动前打检查点、出错回滚且连接串不变"，见 [Database versioning with snapshots](https://neon.com/docs/ai/ai-database-versioning.md)。
- 敏感数据可选仅结构分支或脱敏分支（均为 beta）。
- **Claimable Neon**：Agent 不需要账号就能通过 `auth.md` 协议开一个项目，拿到只作用于该项目的凭证，之后由人认领；未认领的项目 72 小时后过期，上限 100 MB 存储和 1 GB 流量，见 [Claimable Neon](https://neon.com/docs/reference/claimable-neon.md)。
- 对比：Supabase 分支需 Pro、默认无数据、按 migration 重建，还原点只对选定客户开放，见 [04 的 C2](04-agent-ready.md#c2-快速临时供给与分支2-分)。
- 开库 / 建分支的实际耗时**未实测**；官方说法分别是"500 毫秒以内"（[新闻稿](https://www.databricks.com/company/newsroom/press-releases/databricks-agrees-acquire-neon-help-developers-deliver-ai-systems)）和"秒级"（[Agent Plan](https://neon.com/docs/introduction/agent-plan.md)）。

### C3 成本模型：3 分

- 付费计划按小时计量，月底结算，**没有月度最低消费，也没有单项目费用**；挂起的计算不计费。Launch $0.106/CU-hour，Scale $0.222/CU-hour，存储 $0.35/GB-month。见 [Pricing](https://neon.com/pricing.md)。
- Free 计划：100 个项目，每项目每月 100 CU-hour、1 GB 存储（账户总计 20 GB）、5 GB 出流量；**不会因闲置暂停项目**，只是计算归零后下次查询自动唤醒。超额时挂起计算或阻止写入，不删数据。同一页面。
- 分支：Free / Launch 每项目含 10 个，Scale 含 25 个；超出部分 $1.50/branch-month，按小时折算约 $0.002/小时；付费计划每项目上限 5,000 个。子分支存储从 $0 起，按写入增长，上限为该分支的数据量。同一页面。
- 控制费用的手段：限制自动扩缩上限、给分支设 TTL、缩短历史窗口、组织级消费通知（只提醒不拦截）、用 API 给单个项目设消费上限（到额度后挂起计算）。同一页面。
- 扣分项不足以降档：存储在闲置时仍计费；长期保留大量分支会累积 branch-month 费用（见第 7 节 D2）。

### C4 关系 + 向量 + 全文：3 分

- pgvector 0.8.7 全版本可用，见 [扩展列表](https://neon.com/docs/extensions/pg-extensions.md)。
- **Lakebase Search**：`lakebase_vector`（pgvector 的严格超集，`lakebase_ann` 索引为 IVF + RaBitQ，索引放在存储层而不是内存里，官方称单索引可达 1 亿向量以上）、`lakebase_text`（BM25 + Block-Max WAND）、`lakebase_tokenizer`（支持中日韩分词）；混合检索用 RRF，在一条 SQL 里完成。计算归零后唤醒不需要重建索引，但首个查询较慢，可以用 `lakebase_ann_prewarm` 预热。见 [Lakebase Search](https://neon.com/docs/ai/lakebase-search.md)。官方性能数据来自 Databricks 在 Lakebase 上的测试，Neon 自己也提示只作参考。
- 对本仓库的意义：[04 的实验 3](04-agent-ready.md#c4-关系--向量--全文3-分) 发现 Supabase 的短板是中文全文检索（没有 zhparser / pg_jieba）。`lakebase_tokenizer` 声称支持 CJK，可能补上这一块，但中文召回率**未实测**。
- 旧方案状态：`pg_search` 在 Neon 上不可用，`pgrag` 已弃用，官方都指向 Lakebase Search，见 [扩展列表](https://neon.com/docs/extensions/pg-extensions.md)。

### C5 细粒度最小权限：2 分

- **API key 三种**：个人 key（覆盖本人能访问的所有组织项目）、组织 key（组织内全部项目）、项目级 key（单个项目）。项目级 key 拥有该项目的 **Editor** 权限：不能删项目、不能建新项目、不能再签发 key，但 CLI 自己的提示写明它仍能修改和删除项目内的一切。**所有 key 都有效到被撤销为止，没有过期时间，也不自动轮换。** 只有组织 Admin 能建组织 key 和项目级 key。见 [Manage API Keys](https://neon.com/docs/manage/api-keys.md)。
- **人员与 Agent 的项目权限**：组织角色（Admin / Editor / Viewer / Collaborator）加单项目授权。Collaborator 默认看不到任何项目，授予哪个才能看到哪个，官方明确把它推荐给 Agent，并建议配合项目级 key 使用。授权只能往上加，不能扣减。见 [Get started with project permissions](https://neon.com/docs/manage/project-permissions-get-started.md)。
- **MCP 层**：OAuth 授权时可以选只读作用域；`roleName` 让所有 SQL 工具用指定 Postgres 角色登录。注意：通过 Console / API 建的角色，以及不带访问级别用 CLI / MCP 建的角色，都属于 `neon_superuser`，能读全部数据，钉这种角色等于没限制。见 [MCP 文档的 Postgres role 一节](https://neon.com/docs/ai/neon-mcp-server)。
- **数据层**：Managed Better Auth 签发的 JWT 映射到 Postgres 角色，可以配合 Data API 和行级权限使用，见 [Neon for AI Agent Platforms](https://neon.com/use-cases/ai-agents)。
- 扣分点：没有"只读 + 会过期"的 API key；项目级 key 只有组织 Admin 能建；对比 Supabase 的作用域 PAT（可选只读能力、最长 1 年过期），Neon 在 key 这一层更粗。Neon 在 MCP 层（`roleName`、只读事务）更细，所以同样是 2 分。

### C6 护栏：2 分

- **服务端强制**：`?readonly=true` 时 SQL 在 `READ ONLY` 事务中执行，脚本强行写入也会被 Postgres 拒绝；`run_sql_transaction`、`get_connection_string`、`call_api` 在只读模式下不可用；官方强调这些限制在服务端执行，与客户端或网关无关。见 [MCP 文档](https://neon.com/docs/ai/neon-mcp-server)。
- **范围与裁剪**：`?projectId=` 限定单项目并隐藏建项目 / 列项目工具；`?category=` 只开需要的工具组；`?secrets=none` 让连接串、密码等不出现在工具结果里（这些结果会进入模型提供商的上下文和记录）。同一文档。
- **对 code mode / MCP 网关的提醒**：官方指出，当模型写代码批量调用工具时，基于 `destructiveHint` 的审批弹窗可能根本不出现，此时应限制连接本身而不是依赖审批。同一文档。
- **平台层**：保护分支（Launch 及以上）、单项目消费上限、IP Allow（Scale），见 [Pricing](https://neon.com/pricing.md)。
- 扣分点：没有类似 Supabase elicitation 的"服务端识别破坏性 SQL 并要求确认"，`run_sql` 只保留 `destructiveHint` 注解，由客户端决定是否询问；SQL 结果是否做了防提示注入的包装，文档没写（**未查证**）。官方安全建议与 Supabase 相同：MCP 只用于开发测试，不连生产库，不暴露 PII，见同一文档。

### C7 可观测与审计：1 分

- **有的**：控制平面 Operations 记录每次用户或系统发起的变更（建分支、改配置、启停计算等），可在 Console / CLI / API 查看，见 [Operations](https://neon.com/docs/manage/operations.md)，但文档没写是否记录"由谁发起"（**未查证**）。监控面板保留 1 / 3 / 14 天（Free / Launch / Scale）；指标和 Postgres 日志导出到 Datadog / OTel 仅限 Scale，见 [Pricing](https://neon.com/pricing.md) 和 [Plans](https://neon.com/docs/introduction/plans.md)。MCP 有 `inspect_database`（15 项只读诊断）和 Functions / Object Storage 日志查询，见 [MCP 文档](https://neon.com/docs/ai/neon-mcp-server)。Data API 有安全 / 性能顾问接口（alpha），见 [Get advisor issues](https://neon.com/docs/reference/api/dataapi/get-project-advisor-security-issues.md)。
- **缺的**：Neon 文档索引里没有"平台审计日志"页面；[Neon Roadmap](https://neon.com/docs/introduction/roadmap.md) 把"自助查看全部数据库访问的审计日志"列为即将推出，目前只有 HIPAA 项目可以通过支持工单申请审计日志；Data API 顾问接口是 alpha，不计入主分；[扩展列表](https://neon.com/docs/extensions/pg-extensions.md) 里没有 pgaudit。Neon 博客介绍过 pgaudit 的用法，见 [Postgres logging vs PGAudit](https://neon.com/blog/postgres-logging-vs-pgaudit)，但没有说明 Neon 托管平台是否提供（**未查证**）。
- 要回答"Agent 做了什么"，目前主要靠 Operations 和 MCP 客户端自己的日志。需要统一审计的企业场景，Databricks Lakebase 通过 Unity Catalog 提供，见 [Lakebase GA 博客](https://www.databricks.com/blog/databricks-lakebase-generally-available)。

### C8 实时 / 事件：主分 1 分（含预览 2 分）

- **为什么主分是 1**：GA 部分只有逻辑复制 / CDC，与 PlanetScale Postgres、TiDB Cloud 在本项的依据相同。Realtime 到 2026-12-04 仍是 beta，Neon 自己把 Realtime GA 列在 Roadmap 的"即将推出"里，见 [Neon Roadmap](https://neon.com/docs/introduction/roadmap.md)，所以只计入含预览分（2 分）。
- **Realtime（beta，只计入含预览分）**：把任意只读、确定性的 SQL（含 join、聚合、窗口函数）变成 live query，带类型安全的订阅和乐观更新，支持分支和 scale-to-zero；它是 Electric 团队在 Neon 内部开发的后继产品。限制：只支持 Postgres 18；仅 4 个 AWS 区域；**不支持 RLS**（对开启 RLS 的表的 live query 会被拒绝）；与 IP Allow / Private Networking 不兼容；开启后整个项目永久切到 `wal_level=logical` 并重启所有计算；beta 期间免费、不做性能承诺。见 [Neon Realtime](https://neon.com/docs/realtime/overview.md)。
- **逻辑复制**：可以做 CDC 往外推，但订阅端连着时计算不会归零，见 [Scale to Zero](https://neon.com/docs/introduction/scale-to-zero.md)。
- 扣分点：没有查到类似 Supabase Database Webhooks 的"表变更 → HTTP"原生功能（**未查证**）；Function Triggers 只支持定时和对象上传触发，见 [Neon Functions](https://neon.com/docs/compute/functions/overview.md)。

### C9 队列 / 定时：2 分

- **Functions**：Node.js 24 上的 JS / TS 函数，部署在分支上，与数据同区域；首字节超时 15 分钟，有数据流动的 WebSocket / SSE 可以一直开着；内存固定 2048 MiB；闲置或运维原因可能被驱逐。见 [Neon Functions](https://neon.com/docs/compute/functions/overview.md) 和 [Runtime limits](https://neon.com/docs/compute/functions/reference/runtime-limits.md)。比 Supabase Edge Functions 的 400 秒墙钟上限更适合 Agent 循环。
- **定时**：Function Triggers 支持 cron；`pg_cron` 1.6 可用，但只在计算活跃时运行，所以需要关闭 scale-to-zero，官方推荐优先用 Function Triggers。见 [扩展列表](https://neon.com/docs/extensions/pg-extensions.md)。
- **队列**：官方明确说 Functions 不是任务队列，需要重试 / 取消的工作要接 QStash、Inngest 等第三方，原生的任务队列和工作流引擎是"即将推出"的独立产品，见 [Neon Functions](https://neon.com/docs/compute/functions/overview.md)。扩展列表里没有 pgmq。
- Functions、Object Storage 日志查询只在 4 个区域可用，见同一文档。

### C10 LLM 友好：3 分

- 每页文档都有 `.md` 版本，总索引 [llms.txt](https://neon.com/docs/llms.txt) 分区列出全部页面和 API 端点。
- [Agent Skills](https://neon.com/docs/ai/agent-skills.md)（源码 [neondatabase/agent-skills](https://github.com/neondatabase/agent-skills)），Neon plugin 一次装入 7 个 skill 和 MCP。
- MCP 的 `docs` 类别可以检索文档、API 参考、博客和变更日志，`search_api` 可以查任意 API 端点的字段；schema 工具支持比较两个分支的结构；`list_incidents` 读取 neonstatus.com，让 Agent 分清是 Neon 故障还是自己的问题。见 [MCP 文档](https://neon.com/docs/ai/neon-mcp-server)。
- `auth.md` 协议让 Agent 在没有人在场时自行开户并交给人认领，见 [Claimable Neon](https://neon.com/docs/reference/claimable-neon.md)。

## 4. 分支深入

### 4.1 怎么工作、多快、带不带数据

| 问题 | 答案 | 来源 |
|---|---|---|
| 实现 | 新分支指向父分支某个 LSN / 时间点，之后的写入作为增量保存；不复制文件或页面，是元数据操作 | [架构](https://neon.com/docs/introduction/architecture-overview.md) |
| 带数据吗 | 默认带父分支在创建点之前的全部数据 | [Branching](https://neon.com/docs/introduction/branching.md) |
| 对父分支的影响 | 不增加负载，不影响性能 | 同上 |
| 从过去建分支 | 可以，限历史窗口内（Free 6 小时，Launch 最长 7 天，Scale 最长 30 天） | 同上；[Pricing](https://neon.com/pricing.md) |
| 速度 | 官方称"即时 / 秒级"，**未实测** | [Agent Plan](https://neon.com/docs/introduction/agent-plan.md) |
| 计算 | 每个分支有自己的计算端点和连接串，各自归零 | [Branching](https://neon.com/docs/introduction/branching.md) |
| 陷阱 | 分支复制序列和 identity 列的当前值，父子分支会生成相同 ID，合并数据时不能只靠自增 ID 区分 | 同上 |
| 后端服务 | Auth（`neon_auth` schema）、Object Storage、Functions、AI Gateway 端点都跟着分支走；Data API 和 Realtime 按分支配置 | 同上 |

### 4.2 PII：仅结构分支和脱敏分支

- **仅结构分支（beta）**：只复制 schema，不复制行数据；它是独立的根分支，没有父分支、不共享历史，不支持 reset from parent。每项目根分支数量有限（Free 3、Launch 5、Scale 25），付费计划下每个仅结构分支有单独的存储上限（Launch 3 GB、Scale 20 GB）。见 [Schema-only branches](https://neon.com/docs/guides/branching-schema-only.md)。
- **脱敏分支（beta）**：基于 PostgreSQL Anonymizer 做**静态脱敏**，先从父分支复制 schema 和数据，再按规则永久改写分支里的敏感列，父分支不变。规则可以用 Console、API（`POST /projects/{id}/branch_anonymized`，可在创建时带 `masking_rules` 并直接 `start_anonymization`）或 SQL `SECURITY LABEL` 定义。限制：脱敏进行时分支不可连接；外键列不能直接脱敏，要脱敏对应主键；暂不支持 reset、restore 或删除读写端点；不支持 Postgres 19；对唯一约束等的保持还不完整。见 [Data anonymization](https://neon.com/docs/workflows/data-anonymization.md)。
- 对 Agent 的意义：模式 A 可以让 Agent 只连脱敏分支，既有生产形状的数据又不接触 PII。要注意脱敏期间有一段"分支已建但不可用"的窗口，自动化流程需要轮询状态，见 [anonymized_status 接口](https://neon.com/docs/workflows/data-anonymization.md)。

### 4.3 数量上限与费用

| 计划 | 含分支 / 项目 | 超出单价 | 每项目上限 | 根分支上限 |
|---|---|---|---|---|
| Free | 10 | 不可超出 | 10 | 3 |
| Launch | 10 | $1.50/branch-month（约 $0.002/小时） | 5,000 | 5 |
| Scale | 25 | 同上 | 5,000 | 25 |
| Agent | 未单列 | 未单列 | 1,000 | 5 |

来源：[Pricing](https://neon.com/pricing.md)、[Schema-only branches](https://neon.com/docs/guides/branching-schema-only.md)、[Agent Plan](https://neon.com/docs/introduction/agent-plan.md)。存储方面，子分支按"自创建以来的增量"与"逻辑数据量"中较小者计费；即时恢复的历史存储（$0.20/GB-month）只对根分支收费，见 [Plans](https://neon.com/docs/introduction/plans.md)。

### 4.4 重置、恢复、TTL

- **Reset from parent**：用父分支最新的 schema 和数据整体覆盖当前分支，连接串不变，连接会短暂中断；不保留备份（CLI / API 可传 `preserve_under_name` 留一个）；Object Storage 一起重置，Functions 不受影响；根分支不能 reset。见 [Reset from parent](https://neon.com/docs/guides/reset-from-parent.md)。
- **Instant restore**：把分支回滚到历史窗口内任意时间点，并留下备份分支；也可以只建一个恢复分支做分析；另有 Time Travel 查询，见 [Branching](https://neon.com/docs/introduction/branching.md)。
- **TTL**：`expires_at`（RFC 3339，最长 30 天后）到期自动删除分支和其计算，删除不可恢复。API / CLI 默认**不设**过期，只有 Console 默认勾选 1 天。保护分支、默认分支、有子分支的分支不能设 TTL；reset 后计时按原间隔重新开始。见 [Branch expiration](https://neon.com/docs/guides/branch-expiration.md)。Agent 平台调用 API 建分支时要显式传 `expires_at`，否则会一直计费。

### 4.5 快照与检查点（给 Agent 的"撤销"）

```mermaid
sequenceDiagram
    participant A as Agent / 平台
    participant N as Neon API
    participant R as 根分支（活动库，连接串固定）
    A->>N: POST /branches/{root}/snapshot?name=v3&expires_at=...
    N-->>A: snapshot_id
    A->>R: 执行迁移 / 写入（失败了）
    A->>N: POST /snapshots/{id}/restore {target_branch_id: root, finalize_restore: true}
    N-->>A: operations[]
    loop 直到全部 finished
      A->>N: GET /operations/{op_id}
    end
    Note over R: 计算端点移到新分支，连接串不变；<br/>旧分支改名为 "main (old)"，branch ID 变化
    A->>N: 删除 "(old)" 分支，更新保存的 branch ID
```

- 快照只能从根分支创建；`finalize_restore: true` 回滚到活动分支并保持连接串不变，`false` 则建一个预览分支。回滚后 branch ID 会变，必须重新读取；轮询操作完成前不要连接，否则连到的还是旧状态；每次回滚会留下 `(old)` 分支，要清理。见 [Database versioning with snapshots](https://neon.com/docs/ai/ai-database-versioning.md)。
- 配额：Free 1 个手动快照，付费计划（含 Agent Plan）100 个，定时快照不占额度；快照存储 $0.09/GB-month。同一文档和 [Pricing](https://neon.com/pricing.md)。
- 官方示例仓库：[snapshots-as-checkpoints-demo](https://github.com/neondatabase-labs/snapshots-as-checkpoints-demo)。
- 真实用例：Replit 的 App History 把每个检查点的代码和数据一起保存，预览某个检查点时按时间戳向 Neon 建分支并临时起计算，真正回滚时用分支恢复替换当前库。见 [Replit App History 博客](https://neon.com/blog/replit-app-history-powered-by-neon-branches)。

## 5. Agent 专项计划与生态

- **Agent Plan**：面向替终端用户开库的平台，需先开通 Scale 并由 Neon 审批。结构是两个组织：一个**由 Neon 赞助的免费组织**放平台的免费用户（平台不付钱），一个付费组织按 $0.106/CU-hour（Launch 价）计费，最高 $25,000 初始额度；项目数不设上限（按增长逐步调高）；每项目最多 1,000 个分支；即时恢复窗口最长 7 天；每项目含 100 GB 出流量；Management API 和 Data API 可申请更高限额；共享 Slack 支持。项目可在两个组织间迁移，每次最多 400 个。见 [Neon Agent Plan](https://neon.com/docs/introduction/agent-plan.md)。配套示例和 skill：[neon-for-agent-platforms](https://github.com/neondatabase/neon-for-agent-platforms)。
- **谁在用（已查证到官方材料的）**：
  - **Replit**：Replit Agent 为带持久化的应用开 Neon 库，App History 基于 Neon 分支，见 [Neon 博客](https://neon.com/blog/replit-app-history-powered-by-neon-branches)。
  - **Retool、Anything、Riff、Vapi、Dyad、xpander.ai**：列在 Neon 的 Agent 用例页上，各有一篇 Neon 博客，见 [Neon for AI Agent Platforms](https://neon.com/use-cases/ai-agents)。该页称有平台用一名工程师管理了 30 万个以上的 Postgres 库（链接指向 Retool 的案例）。
  - **v0 / Vercel**：v0 的数据库集成包含 Neon、Supabase、Upstash，通过 Vercel Marketplace 开通，见 [v0 Databases](https://v0.app/docs/databases)。原 Vercel Postgres 已全部迁到 Neon 的原生集成，见 [Vercel: Postgres on Vercel](https://vercel.com/docs/postgres)。
  - **Lovable、Bolt**：只在 Neon 的选型页作为"这类平台"的例子出现。按 [04 第 3 节](04-agent-ready.md#3-ai-app-builder-怎么用-supabase已查证)，它们的后端基于 Supabase 或自有后端。没有查到它们使用 Neon 的官方材料（**未查证**）。
- **Claimable Neon**：适合"Agent 先建、人后认领"的流程，见第 3 节 C2。认领前不能用 Functions、Object Storage、AI Gateway 和 Realtime，见 [Claimable Neon](https://neon.com/docs/reference/claimable-neon.md) 和 [Realtime FAQ](https://neon.com/docs/realtime/overview.md)。

## 6. API / MCP 安全模型、已知事件与限制

### 6.1 推荐配置

| 层 | 配置 | 作用 |
|---|---|---|
| 账号 | Agent 用 Collaborator 角色，只授一个项目 | 泄露的凭证只影响一个项目 |
| API key | 项目级 key；手动定期轮换（Neon key 不会过期） | 不能建项目、不能签发 key、看不到其他项目 |
| MCP URL | `https://mcp.neon.tech/mcp?projectId=<id>&readonly=true&roleName=<受限角色>&category=querying&category=schema&secrets=none` | 只读事务、单项目、受限角色、裁剪工具、不回传密钥 |
| Postgres 角色 | 用 SQL 或 `neon roles create --access` 建只授需要表的角色，**不要**用 Console 建的角色（属 `neon_superuser`） | 让 `roleName` 真正生效 |
| 数据 | Agent 连脱敏分支或仅结构分支；生产根分支开保护 | 不接触 PII，不误删主库 |
| 费用 | 自动扩缩上限 + 单项目消费上限 + 分支 `expires_at` | 防止 Agent 循环开库 |

来源：[MCP 文档](https://neon.com/docs/ai/neon-mcp-server)、[API keys](https://neon.com/docs/manage/api-keys.md)、[Project permissions](https://neon.com/docs/manage/project-permissions-get-started.md)、[Data anonymization](https://neon.com/docs/workflows/data-anonymization.md)、[Pricing](https://neon.com/pricing.md)。

需要写入时只在开发分支上去掉 `readonly`。注意：`call_api` 只在"全开"连接上出现，任何一个限制参数都会让它消失，这本身是一道护栏。

### 6.2 OAuth

授权页会显示授权完成后返回到哪里（例如 claude.ai 或 localhost）。支持 Client ID Metadata Document 的客户端会显示发布者域名，走动态客户端注册的客户端不显示应用身份。`roleName` 和 `secrets` 在 OAuth 授权时就固定下来。见 [MCP 文档的 Check the authorization page 一节](https://neon.com/docs/ai/neon-mcp-server)。和 Supabase 不同（Supabase 动态注册的客户端不走作用域），Neon 的只读作用域可以在 OAuth 授权页上选择，但它与客户端注册方式的关系文档没写清（**未查证**）。

### 6.3 已知事件

- **2025-05-16 / 05-19 us-east-1 中断**：客户无法新建或唤醒数据库，第一次约 2 小时内缓解，见 [Postmortem](https://neon.com/blog/postmortem-delayed-start-compute-operations)。触发原因是一次 Postgres 执行计划变化让闲置计算无法挂起，随后 IP 地址分配失败贯穿了大部分故障时间，见 [Delayed Start Compute Operations: triggering event](https://neon.com/blog/delayed-start-compute-operations-triggering-event) 和 [AWS CNI lessons](https://neon.com/blog/aws-cni-lessons-from-a-production-outage)。第三方汇总称两次合计约 5.5 小时、活跃库不受影响，见 [ilert](https://www.ilert.com/postmortems/neon-outage-may-2025)。
- **2025 年 5–6 月整体**：Agent 合作方带来建库 5 倍、建分支 50 倍的增长，事故数超过此前一整年，见 [May/June Recap](https://neon.com/blog/may-june-recap)。对模式 D 来说这是直接相关的风险：scale-to-zero 意味着"唤醒"本身依赖控制平面，控制平面出问题时，休眠的库全部不可用。
- **2024-08-14 pageserver 中断**：us-east-1 约 0.4% 项目中断最长 2 小时，见 [Incident Review](https://neon.com/blog/incident-review-pageserver-outage-in-us-east-1)。
- **MCP 相关**：本次检索没有找到针对 Neon MCP 的公开提示注入或数据泄露事件。这不代表风险不存在：04 第 4.1 节的 "lethal trifecta" 条件（私有数据 + 不可信内容 + 外发渠道）对任何数据库 MCP 都成立。

### 6.4 限制清单

| 限制 | 影响 | 来源 |
|---|---|---|
| Neon 上计算 HA 为 "Coming soon"（存储为多 AZ） | 生产记忆库的计算故障转移需自己评估 | [Neon and Lakebase](https://neon.com/docs/introduction/neon-and-lakebase.md)、[Pricing](https://neon.com/pricing.md) |
| 只在 AWS；Azure 下线中 | 多云或 GCP 场景选 Databricks Lakebase | [Neon and Lakebase](https://neon.com/docs/introduction/neon-and-lakebase.md) |
| Functions / Realtime / 日志查询仅 4 个区域 | 区域选择受限 | [Functions](https://neon.com/docs/compute/functions/overview.md)、[Realtime](https://neon.com/docs/realtime/overview.md) |
| Realtime beta：仅 PG18、无 RLS | 多租户实时推送要另做授权 | [Realtime](https://neon.com/docs/realtime/overview.md) |
| `pg_cron` 需关闭 scale-to-zero | 定时任务改用 Function Triggers | [扩展列表](https://neon.com/docs/extensions/pg-extensions.md) |
| 无原生队列 | 重试 / 取消类任务需第三方 | [Functions](https://neon.com/docs/compute/functions/overview.md) |
| API key 不过期 | 需自己轮换 | [API keys](https://neon.com/docs/manage/api-keys.md) |
| API 限流 700 次/分钟 | 大批量开库要做退避，或申请 Agent Plan 限额 | [API key concepts](https://neon.com/docs/reference/api/key-concepts.md) |
| 冷启动"几百毫秒" | 首个查询有延迟；Lakebase Search 首查更慢 | [Scale to Zero](https://neon.com/docs/introduction/scale-to-zero.md)、[Lakebase Search](https://neon.com/docs/ai/lakebase-search.md) |

## 7. 模式 D 成本示例：每月 1,000 个短命 Agent 库

**假设**（两家相同）：每月 1,000 个 Agent 会话，每个会话一个独立库；从一个约 100 MB 的模板起步；会话实际活跃 30 分钟，用最小规格；会话内新写入约 10 MB；不计出流量（假设在免费额度内）。

- **D1**：会话结束即删除，库存在约 1 小时。
- **D2**：库保留 7 天用于回放 / 审计，之后删除；平均同时存在约 1,000 × 7 / 30 ≈ 233 个库。

单价来源：Neon 见 [Pricing](https://neon.com/pricing.md)（Launch $0.106/CU-h，Scale $0.222/CU-h，存储 $0.35/GB-month，分支 $1.50/branch-month ≈ $0.002/h，最小 0.25 CU，闲置 5 分钟后归零）；Supabase 见 [Manage Compute usage](https://supabase.com/docs/guides/platform/manage-your-usage/compute)（Micro $0.01344/h，按整小时计，不足 1 小时按 1 小时算；Pro $25 含 $10 计算额度）和 [Manage Branching usage](https://supabase.com/docs/guides/platform/manage-your-usage/branching)（分支同价，计算额度**不抵**分支费用）。

### Neon

计算（所有方案相同）：每会话活跃 30 分钟 + 5 分钟归零延迟 = 35 分钟 × 0.25 CU ≈ 0.146 CU-h；1,000 个会话 ≈ **146 CU-h**。闲置时不计算费，所以 D2 的计算量和 D1 一样。

| 方案 | 计划 | 计算 | 存储 | 分支费 | 月合计 |
|---|---|---|---|---|---|
| D1-a 每会话一个分支（从模板分支 CoW 派生） | Launch | 146 × $0.106 ≈ $15.5 | 模板 0.1 GB ≈ $0.04；子分支只算增量，约 $0 | 1,000 分支·小时 × $0.002 ≈ $2.0 | **≈ $17.6** |
| D1-b 每会话一个项目 | Launch | ≈ $15.5 | 0.1 GB × 1 h × 1,000 ÷ 730 ≈ 0.14 GB-month ≈ $0.05 | 无 | **≈ $15.6**（另需每次导入模板数据） |
| D2-a 每会话一个分支，保留 7 天 | Launch | ≈ $15.5 | 增量约 0.01 GB × 168 h × 1,000 ÷ 730 ≈ 2.3 GB-month ≈ $0.8 | 168,000 分支·小时 × $0.002 ≈ **$345** | **≈ $361** |
| D2-b 每会话一个项目，保留 7 天 | Scale（同时约 233 个项目，超过 Launch 的 100 个） | 146 × $0.222 ≈ $32.4 | 0.11 GB × 168 h × 1,000 ÷ 730 ≈ 25 GB-month ≈ $8.9 | 无 | **≈ $41** |
| D2-b 同上 | Agent Plan | 146 × $0.106 ≈ $15.5 | ≈ $8.9 | 无 | **≈ $24**（需审批；有 $25k 额度） |

### Supabase

| 方案 | 计划 | 计算 | 月合计 |
|---|---|---|---|
| D1 每会话一个 Preview 分支，存在 1 小时 | Pro | 1,000 × 1 h × $0.01344 ≈ $13.4（计算额度不抵分支费用） | $25 + $13.4 ≈ **$38**（主项目 Micro 由 $10 额度覆盖） |
| D2 每会话一个分支或项目，保留 7 天 | Pro | 1,000 × 168 h × $0.01344 ≈ $2,258 | **≈ $2,283** |

Supabase 的磁盘按包含额度内估算，未单独计费；付费项目能否手动暂停来省计算费，本文未查证。

### 解读

- **短命库（D1）在价格上差距不大**：两家都是按小时计费，1,000 个 1 小时的库都只要十几美元的计算费。Supabase 多出来的主要是 $25 的 Pro 底费。
- **差距出在三个地方**：
  1. **保留期**：Supabase 按实例存在的墙钟时间计费，不能归零，保留 7 天的成本涨约 170 倍；Neon 闲置不计算费，只有存储（按项目保留时）或 branch-month（按分支保留时）。
  2. **开库速度和数据**：Neon 分支默认带模板数据，官方称秒级可用；Supabase 分支要按 migration 重建，健康检查最多等 2 分钟，数据要另外 seed，见 [04 的 C2](04-agent-ready.md#c2-快速临时供给与分支2-分)。按 1 小时会话算，Supabase 有几分钟花在开库上。
  3. **免费层**：Neon Free 可以有 100 个项目，Agent Plan 还替平台承担免费用户的库；Supabase Free 只能有 2 个活跃项目，分支需要 Pro。
- **Neon 内部的选择**：短命用分支（无需导入数据，branch-hour 很便宜）；需要长期保留就用项目或快照，不要保留大量分支，否则 $1.50/branch-month 会成为主要成本。
- **没算进去的**：出流量、Supabase 的磁盘超额、Neon 的即时恢复历史存储（根分支 $0.20/GB-month，量很小）、API 限流导致的排队。所有数字都按标价估算，**未实测**账单。

## 8. 什么时候选 Neon，什么时候选 Supabase

**选 Neon：**

- Agent 平台要"每会话 / 每任务一个带数据的库"，并且在意闲置成本（模式 D）。
- 编码 Agent 需要在生产形状的数据上试错，要检查点和一键回滚：用快照或分支，再配合脱敏分支（模式 A）。
- 做 codegen 平台，需要海量项目、赞助的免费层、按项目计量来做自己的计费（Agent Plan）。
- RAG 数据量会长到千万 / 亿级向量，不想为了把 HNSW 放进内存而一直开大实例（Lakebase Search，**未实测**）。
- 需要 Agent 在没有人在场时自行开户（Claimable Neon）。

**选 Supabase：**

- 需要成熟、GA 的全栈后端（Auth、Storage、Realtime、Edge Functions、Queues、Cron 全都可用），尤其是 Realtime 需要配合 RLS 做多租户推送。
- 需要平台审计日志和 pgaudit（Supabase 有，Neon 未查到）。
- 需要原生持久化队列（Supabase Queues / pgmq）。
- 生产库需要现成的计算高可用（Neon 计算 HA 仍是 Coming soon；也可以改选 Databricks Lakebase）。
- 团队已经在用 Lovable / Bolt 这类以 Supabase 为默认后端的 Builder。

**两家都要做的**：Agent 不直连生产数据；凭证限定单项目；MCP 用只读；保留人工审批；Agent 改 schema 之后跑安全检查。

## 9. 结论（按 agent 模式）

**是。** 按 04 的同一套标准，Neon 得主分 23/30（含预览 24/30），Supabase 得 23/30。两者强弱项几乎互补：Neon 强在供给、分支和成本，Supabase 强在全栈成熟度、实时和审计。下表提到的 beta 功能（Realtime、仅结构分支、脱敏分支）按规则不计入主分。

| Agent 模式 | Neon 是否 Agent Ready | Supabase（04） | 原因 |
|---|---|---|---|
| A. 编码 Agent 开发应用 | **是（略强于 Supabase）** | 是 | 托管 MCP + Skills + Plugin；带数据的 CoW 分支、快照回滚（GA），脱敏分支（beta）；MCP 的只读事务和 `roleName` 在服务端强制 |
| B. AI App Builder 替用户托管后端 | **是** | 是（事实标准） | Agent Plan、Claimable、无单项目费用；Replit、Retool、Anything 等在用。全栈原语较新（Realtime beta、Functions 只在 4 个区域），Lovable / Bolt 仍以 Supabase 为主 |
| C. 生产 Agent 的记忆 / RAG / 工作流状态 | **大体是** | 大体是 | 向量 + BM25 + CJK 分词在一个库里；但没有原生队列、GA 的事件推送只有逻辑复制（Realtime 是 beta 且无 RLS）、审计弱、计算 HA 未上线、有冷启动 |
| D. 每会话一个临时库（成百上千） | **是（目前最强之一）** | 否 / 弱 | 秒级 CoW 带数据、闲置归零、TTL、无单项目费；1,000 个短命库约 $16–18/月，保留 7 天约 $24–41/月 |
| 自主 Agent 带写权限直连生产 | **否** | 否 | Neon 官方同样建议 MCP 只用于开发测试，不接触生产和 PII |

## 参考资料

Neon 官方文档：

- [Neon Pricing](https://neon.com/pricing.md)
- [Plans](https://neon.com/docs/introduction/plans.md)
- [Neon Agent Plan](https://neon.com/docs/introduction/agent-plan.md)
- [Neon for AI Agent Platforms](https://neon.com/use-cases/ai-agents)
- [Neon and Lakebase](https://neon.com/docs/introduction/neon-and-lakebase.md)
- [The lakebase architecture](https://neon.com/docs/introduction/architecture-overview.md)
- [Scale to Zero](https://neon.com/docs/introduction/scale-to-zero.md)
- [Branching](https://neon.com/docs/introduction/branching.md)
- [Schema-only branches](https://neon.com/docs/guides/branching-schema-only.md)
- [Data anonymization](https://neon.com/docs/workflows/data-anonymization.md)
- [Branch expiration](https://neon.com/docs/guides/branch-expiration.md)
- [Reset from parent](https://neon.com/docs/guides/reset-from-parent.md)
- [Database versioning with snapshots](https://neon.com/docs/ai/ai-database-versioning.md)
- [Neon MCP Server](https://neon.com/docs/ai/neon-mcp-server)
- [Agent Skills](https://neon.com/docs/ai/agent-skills.md)
- [Claimable Neon](https://neon.com/docs/reference/claimable-neon.md)
- [Manage API Keys](https://neon.com/docs/manage/api-keys.md)
- [Get started with project permissions](https://neon.com/docs/manage/project-permissions-get-started.md)
- [Neon API key concepts（限流）](https://neon.com/docs/reference/api/key-concepts.md)
- [Operations](https://neon.com/docs/manage/operations.md)
- [Get advisor issues（Data API 顾问）](https://neon.com/docs/reference/api/dataapi/get-project-advisor-security-issues.md)
- [Postgres extensions](https://neon.com/docs/extensions/pg-extensions.md)
- [Lakebase Search](https://neon.com/docs/ai/lakebase-search.md)
- [Neon Realtime](https://neon.com/docs/realtime/overview.md)
- [Neon Functions](https://neon.com/docs/compute/functions/overview.md)
- [Functions runtime limits](https://neon.com/docs/compute/functions/reference/runtime-limits.md)
- [Neon docs llms.txt](https://neon.com/docs/llms.txt)

Neon GitHub：

- [neondatabase/mcp-server-neon](https://github.com/neondatabase/mcp-server-neon)
- [neondatabase/agent-skills](https://github.com/neondatabase/agent-skills)
- [neondatabase/neon-for-agent-platforms](https://github.com/neondatabase/neon-for-agent-platforms)
- [neondatabase-labs/snapshots-as-checkpoints-demo](https://github.com/neondatabase-labs/snapshots-as-checkpoints-demo)

Neon 博客（案例与事故）：

- [Replit App History, Powered by Neon Branches](https://neon.com/blog/replit-app-history-powered-by-neon-branches)
- [A Recap on May/June Stability](https://neon.com/blog/may-june-recap)
- [Postmortem: Delayed Start Compute Operations](https://neon.com/blog/postmortem-delayed-start-compute-operations)
- [Delayed Start Compute Operations: triggering event](https://neon.com/blog/delayed-start-compute-operations-triggering-event)
- [AWS CNI lessons from a Production Outage](https://neon.com/blog/aws-cni-lessons-from-a-production-outage)
- [Incident Review: Pageserver outage in us-east-1](https://neon.com/blog/incident-review-pageserver-outage-in-us-east-1)
- [The Difference Between Postgres Logging and PGAudit](https://neon.com/blog/postgres-logging-vs-pgaudit)

Databricks：

- [Databricks Agrees to Acquire Neon（2025-05-14）](https://www.databricks.com/company/newsroom/press-releases/databricks-agrees-acquire-neon-help-developers-deliver-ai-systems)
- [Databricks Lakebase is now Generally Available](https://www.databricks.com/blog/databricks-lakebase-generally-available)
- [Lakebase Postgres is now generally available on Google Cloud](https://www.databricks.com/blog/lakebase-postgres-now-generally-available-google-cloud)
- [2026 State of AI Agents](https://www.databricks.com/resources/ebook/state-of-ai-agents)
- [Databricks Community: State of AI Agents](https://community.databricks.com/t5/genie-hub/state-of-ai-agents/td-p/169344)

Supabase（成本对比）：

- [Manage Compute usage](https://supabase.com/docs/guides/platform/manage-your-usage/compute)
- [Manage Branching usage](https://supabase.com/docs/guides/platform/manage-your-usage/branching)

第三方：

- [CNBC: Databricks is buying Neon for about $1 billion](https://www.cnbc.com/2025/05/14/databricks-is-buying-database-startup-neon-for-about-1-billion.html)
- [ilert: Neon outage May 2025 汇总](https://www.ilert.com/postmortems/neon-outage-may-2025)
- [v0 Databases](https://v0.app/docs/databases)
- [Vercel: Postgres on Vercel](https://vercel.com/docs/postgres)
