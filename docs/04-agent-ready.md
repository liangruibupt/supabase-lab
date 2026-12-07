# Supabase 是不是 Agent Ready Database？

> 最后查证日期: 2026-12-04（第 6 节 Aurora 部分按 re:Invent 2026 公告更新）
>
> 范围：Supabase 托管平台（supabase.com），不含自托管。价格、配额、功能状态以文中官方链接为准，可能随时变化。第三方数据单独标注。
>
> 子文档：[04a · Neon 是不是 Agent Ready](04a-neon.md)、[04b · TiDB Cloud 是不是 Agent Ready](04b-tidb-cloud.md)、[04c · Aurora 是不是 Agent Ready](04c-aurora.md)、[04d · PlanetScale 是不是 Agent Ready](04d-planetscale.md)、[04e · PolarDB 是不是 Agent Ready](04e-polardb.md)、[04f · OceanBase 是不是 Agent Ready](04f-oceanbase.md)。六篇用本文同一套 C1–C10 评分和 A–D agent 模式，本文第 6 节只保留对比结论，细节见子文档。

## TL;DR

- **结论：部分是（Partly）。** Supabase 的 Agent 操作接口（托管 MCP、Management API、CLI、Agent Skills）和"一个库里同时有关系 + 向量 + 全文 + 实时 + 队列 + 定时"的能力，是目前同类产品里最完整的一档。最明显的证据是它已经是 Lovable、Bolt、v0 等 AI App Builder 的默认后端。
- **短板在"海量、短命、按秒计费"的 agent 数据库模式**：通用账户下每个项目按实例计费（Micro 约 $10/月），免费版只能有 2 个活跃项目；Nano 实例的 scale-to-zero 只对选定的平台客户开放；Branching 需要 Pro，默认不带数据，按 migration 重建 schema，不是 copy-on-write。这一模式上 Neon、TiDB Cloud Zero、Aurora DSQL 更合适。
- **安全上没有"开箱即安全"**：2025 年 7 月 General Analysis 演示了 MCP + `service_role` + 工单里的提示注入就能泄露整库。Supabase 此后补齐了只读模式、项目范围、功能分组、作用域 PAT、作用域 OAuth、破坏性 SQL 确认等护栏，但官方自己的结论仍是**不要把 Agent 直接接生产数据**。
- **2026-12 新变化**：AWS 在 re:Invent 2026 把 Aurora 定位为 "agent-ready"，发布了 Aurora PostgreSQL 的 **database branching**（copy-on-write、带真实数据并继承脱敏策略）和 **data groups**（一个集群装上千个可单独加密、恢复、迁移的租户单元），两者都是预览。分支这一项 Aurora 从"无"变成了这几家里最适合"agent 改生产 schema 前先试"的方案之一，见[第 6.1 节](#61-为什么-branching-对-agent-ready-很重要)和[第 6.2 节](#62-data-groups-也是为-agent-ready-准备的吗)。
- **适合的 agent 模式**：(1) 编码 Agent 在开发库 / 分支上建表、写迁移、部署函数；(2) AI App Builder 平台替终端用户托管全栈后端；(3) 中低并发的 Agent 记忆 / RAG / 工作流状态库。**不适合**：每个 agent 会话一个临时库的大规模场景，以及让自主 Agent 带写权限直连生产。

## 1. 什么是 "Agent Ready Database"：评估框架

"Agent Ready" 目前没有标准定义，各家都在用。本文按 Agent 实际会怎么用数据库，拆成 10 项可检验的标准，每项 0–3 分：

| # | 标准 | 要回答的问题 | 3 分的样子 |
|---|---|---|---|
| C1 | Agent 可操作接口 | Agent 能否不经人手完成建库、建表、查询、部署、看日志？ | 官方托管 MCP + 完整 Management API + CLI，三者能力对齐 |
| C2 | 快速临时供给与分支 | Agent 能否秒级拉起 / 丢弃一个库或分支来试错？ | API 秒级创建；带数据的 copy-on-write 分支；可回滚检查点 |
| C3 | 成本模型 | Agent 一次建几百上千个库，闲置时还收不收钱？ | 计算按用量计费、闲置归零；单库无固定月费 |
| C4 | 关系 + 向量 + 全文一体 | 记忆 / RAG 能否在一个库里完成混合检索和事务？ | 原生向量索引 + 全文 + 混合检索 + SQL join |
| C5 | 细粒度最小权限 | 能否给 Agent 一个"只读、单项目、可过期"的凭证？数据层有无行级控制？ | 作用域 token + OAuth 作用域 + 数据库角色 / RLS |
| C6 | 护栏 | 有无只读模式、项目范围、工具裁剪、破坏性操作确认、对数据中提示注入的缓解？ | 服务端强制的只读 / 范围；破坏性操作需人工确认 |
| C7 | 可观测与审计 | 能否事后回答"Agent 做了什么"？ | 平台审计日志 + SQL 审计 + Agent 可查询日志 |
| C8 | 实时 / 事件触发 | 数据变更能否驱动 Agent 或前端？ | CDC / 订阅 / webhook 原生可用 |
| C9 | 队列 / 定时 | Agent 工作流的异步任务、重试、定时能否在平台内完成？ | 持久化队列 + cron + 可长时间运行的函数 |
| C10 | LLM 友好的自省与文档 | Agent 能否自己读懂 schema、类型、最新文档？ | schema / 类型生成工具 + llms.txt + 文档检索工具 + Agent Skills |

**计分规则（2026-12-04 统一，适用于本文和 04a–04d 所有产品）**：

1. **主分只算正式发布（GA）的功能。** 预览 / 公开预览 / beta / 私有预览的功能不计入主分，另给一个"含预览"分，写成 `主分 X/30（含预览 Y/30）`。GA 功能如果有本仓库实测到的缺陷，照样扣分，理由写"实测缺陷"而不是"预览"。查不到 GA 状态的功能按未查证处理，不计入主分。
2. **C2 分档**：3 = API 快速创建 **且** 有带数据的 copy-on-write 分支；2 = 快速创建且有某种分支（只有 schema、空库或完整复制），或有 copy-on-write 分支但创建慢；1 = 能快速创建但没有分支也没有克隆，或者只有慢速的完整复制 / 恢复；0 = 都没有。"快速创建"要求有文档写明的时间上限或本仓库实测的时间，厂商没给任何时间的不算。
3. **C10 = 3** 需要 schema 自省工具、文档检索、llms.txt 或 Agent Skills；类型生成是加分项，不是必要条件。
4. **每一项标注依据**：**实测**（本仓库实验或场景测过，附链接）或**文档**（只看了厂商文档）。只看文档的产品不会因为实测发现的缺陷被扣分，比较时要考虑这一点。
5. **C8、C9 偏向后端平台**：这两项衡量实时和队列 / 定时，纯数据库（TiDB、Aurora、PlanetScale）天然吃亏。总分只适合粗看，选型以第 6 节的"按 agent 模式看"为准。

不同 agent 模式对这些标准的权重不同：

```mermaid
flowchart LR
    subgraph P1["模式 A：编码 Agent 开发应用"]
      A1["Cursor / Claude Code 等"] -->|MCP / CLI| A2["开发库或分支"]
    end
    subgraph P2["模式 B：AI App Builder 平台"]
      B1["Lovable / Bolt / v0"] -->|Management API| B2["每个终端用户应用一个项目"]
    end
    subgraph P3["模式 C：Agent 运行时状态 / 记忆"]
      C1["生产 Agent"] -->|SQL / REST| C2["记忆、RAG、任务队列"]
    end
    subgraph P4["模式 D：每会话一个临时库"]
      D1["Agent 平台"] -->|API 批量创建 / 销毁| D2["成百上千个短命库"]
    end
    P1 -.重点.-> K1["C1 C2 C6 C10"]
    P2 -.重点.-> K2["C1 C2 C3 C5"]
    P3 -.重点.-> K3["C4 C5 C8 C9"]
    P4 -.重点.-> K4["C2 C3"]
```

## 2. Supabase 逐项评分

| # | 标准 | 得分 | 依据 | 一句话理由 |
|---|---|---|---|---|
| C1 | Agent 可操作接口 | **3** | 文档 | 官方托管 MCP（`mcp.supabase.com`）+ Management API 覆盖所有 Dashboard 设置 + CLI 本地 MCP |
| C2 | 快速临时供给与分支 | **2** | 文档 | API 建项目可行，但需轮询健康状态（分支健康检查最多等 2 分钟）；GitHub 集成分支需 Pro、默认无数据、按 migration 重建；Dashboard 分支（含"带数据"选项）仍是 beta，MCP 分支工具标为 experimental，均不计分；还原点仅对选定客户开放 |
| C3 | 成本模型 | **1** | 文档 | 通用账户按项目实例计费，Free 2 个活跃项目且闲置 1 周暂停；Nano scale-to-zero 仅限选定平台 |
| C4 | 关系 + 向量 + 全文 | **3** | 实测（[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)） | Postgres + pgvector + 全文 + 官方混合检索指南；中文全文要靠 PGroonga，实测明显弱于 TiDB |
| C5 | 细粒度最小权限 | **2** | 实测（[场景 01](../scenarios/01-oss-intel-agent/README.md)） | 作用域 PAT 已 GA、作用域 OAuth、RLS、只读 PG 角色；但动态注册的 OAuth 客户端不走作用域，CLI 用数据库密码时绕过 token 权限；场景 01 实测托管 MCP 的只读数据库用户绕过 RLS |
| C6 | 护栏 | **2** | 实测（[实验 2](../experiments/02-mcp-injection/README.md)） | 只读、项目范围、功能分组、费用 / 破坏性 SQL 确认俱全，但官方明说均为"护栏而非保证"，提示注入无根治 |
| C7 | 可观测与审计 | **2** | 实测（[实验 2](../experiments/02-mcp-injection/README.md)） | 平台审计日志、pgaudit、Agent 可用 SQL 查日志、安全顾问；实验 2 实测托管 MCP 的工具调用默认不进 Postgres 日志 |
| C8 | 实时 / 事件 | **3** | 文档 | Realtime（Broadcast / Presence / Postgres Changes）+ Database Webhooks |
| C9 | 队列 / 定时 | **2** | 文档 | Queues（pgmq）+ Cron（pg_cron）+ Edge Functions 后台任务；函数墙钟上限 400s，不适合长时任务 |
| C10 | LLM 友好 | **3** | 文档 | `list_tables`、类型生成、`search_docs`、llms.txt、Agent Skills、一键 Plugin |
| | **合计** | **主分 23 / 30**（计分点都来自 GA 功能，含预览也是 23） | 实测 4 项，文档 6 项 | |

### C1 Agent 可操作接口：3 分

- **托管 MCP**：远程地址 `https://mcp.supabase.com/mcp`，OAuth 登录。工具分组有 Database（`list_tables`、`apply_migration`、`execute_sql` 等）、Debugging（`query_logs`、`get_advisors`）、Development（类型生成、取 key）、Edge Functions（含部署）、Account（建 / 暂停项目）、Docs、Branching（实验性）、Storage（默认关）、Notebooks。见 [Supabase MCP Server](https://supabase.com/docs/guides/getting-started/mcp)。
- **本地与自托管**：CLI 本地栈在 `http://localhost:54321/mcp` 提供 MCP，但工具子集有限且无 OAuth 2.1。npm 包还导出 `createSupabaseMcpHandler()`，可以把工具挂到自己的 HTTP 端点上。见 [supabase/mcp README](https://github.com/supabase-community/supabase-mcp)。
- **Management API**：官方称 Dashboard 里的所有设置都能通过 API 配置，包括建项目、Auth / PostgREST / Storage / Realtime 配置、部署函数、跑迁移、建分支、合并、安全顾问、日志查询。见 [Supabase for Platforms 文档](https://supabase.com/docs/guides/integrations/supabase-for-platforms)。
- 时间线说明：2025 年 9 月 Supabase 博客还写着"从未提供托管 MCP"，见 [Defense in Depth for MCP Servers](https://supabase.com/blog/defense-in-depth-mcp)；现在官方文档已以托管 MCP 为主。

### C2 快速临时供给与分支：2 分

- **建项目**：`POST /v1/projects`，官方建议用 smart region（`americas`/`emea`/`apac`）保证容量，并轮询 `/health` 直到服务 `ACTIVE_HEALTHY` 后再改配置。可以自动化，但比"秒级拿到连接串"多一步等待。见 [Supabase for Platforms 文档](https://supabase.com/docs/guides/integrations/supabase-for-platforms)。
- **Branching**：每个分支是一个独立实例，有自己的凭证。Preview 分支在 PR 合并或关闭后自动删除。**默认不带数据**，可用 seed 或 Dashboard 的 "Include data" 选项；schema 不是克隆的，而是从仓库 migration 或基础项目的迁移历史重建；部署流程中健康检查最多等 2 分钟。见 [Branching](https://supabase.com/docs/guides/deployment/branching)。
- **门槛**：Branching 需要 Pro 及以上，见 [Deployment & Branching](https://supabase.com/docs/guides/deployment)；MCP 里的分支工具标注为实验性，同样要求付费计划，见 [MCP 文档](https://supabase.com/docs/guides/getting-started/mcp)。
- **还原点 / 撤销**：`restore-point` 和 `undo` 这类"每次改动打检查点、出错回滚"的 API 对 Agent 很有用，但目前**仅对选定客户开放**，见 [Supabase for Platforms 文档](https://supabase.com/docs/guides/integrations/supabase-for-platforms)。
- 对比：Neon 的分支是 copy-on-write，带数据，并且官方称可以秒级通过 API 创建，见 [Neon for AI Agent Platforms](https://neon.com/use-cases/ai-agents)。

### C3 成本模型：1 分

- 通用计划：Free 有 500 MB 数据库，限 2 个活跃项目，闲置 1 周会被暂停；Pro 从 $25/月起，包含 $10 计算额度（够一个 Micro 实例），之后**每多一个项目约 $10/月起**；付费项目不会因闲置暂停。见 [Pricing](https://supabase.com/pricing)。
- 分支：没有固定费用，按用量计费，默认 Micro 规格从 $0.01344/小时起，见 [Manage Branching usage](https://supabase.com/docs/guides/platform/manage-your-usage/branching)。
- **Scale-to-zero**：只有 Nano 实例支持，而且仅对选定客户开放（需申请）；Micro 及以上规格不能缩到零。见 [Supabase for Platforms 文档](https://supabase.com/docs/guides/integrations/supabase-for-platforms) 和 [Introducing Supabase for Platforms](https://supabase.com/blog/supabase-for-platforms)。
- 对比：Neon Free 含 100 个项目，闲置 5 分钟后计算挂起且不计费，见 [Neon Pricing](https://neon.com/pricing.md)；Aurora DSQL 闲置时 DPU 归零，见 [Aurora DSQL Pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/)。

### C4 关系 + 向量 + 全文：3 分

- pgvector 向量存储，Python 客户端 `vecs`，可在 Edge Functions 里用开源模型生成 embedding；官方给出语义、关键词、混合三种检索指南，并有 LangChain、LlamaIndex、Amazon Bedrock 等集成。见 [AI & Vectors](https://supabase.com/docs/guides/ai) 和 [Hybrid search](https://supabase.com/docs/guides/ai/hybrid-search)。
- 因为向量和业务表在同一个 Postgres 里，Agent 的记忆检索可以和 RLS、事务、join 一起用，这是"一个库搞定记忆"的主要优势。
- **实测（实验 3）**：1 万条中文段落上，pgvector HNSW 同区域 p50 3.7–4.9 ms、ANN recall@10 0.964–0.990；记忆写入后另一连接立即可见（100/100，p50 12.4 ms），删除不影响检索。短板是**中文全文**：平台没有 zhparser / pg_jieba，默认 `tsvector` 不能切中文，PGroonga 最好 recall@10 0.558，低于 TiDB Starter FULLTEXT MULTILINGUAL 的 0.789，混合检索在 Supabase 上也没有收益。对比之下 TiDB Starter 在删除行后向量索引查询持续报错。见 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)。

### C5 细粒度最小权限：2 分

- **作用域 PAT**：2026-09-28 GA，Dashboard 新建的 token 默认带作用域。可限定到组织 / 项目，按能力分读 / 写，最长 1 年过期，审核页会列出覆盖的 API 端点和 MCP 工具并给出风险评级；token 权限不会超过创建者本人的角色。官方特别提醒 "Read-only" 预设包含 API key 等秘密，建议从 "No access" 起步只开 Database read。见 [Scope your Personal Access Tokens](https://supabase.com/blog/scope-your-personal-access-tokens) 和 [Personal Access Tokens](https://supabase.com/docs/guides/platform/personal-access-tokens)。
- **作用域 OAuth**：静态 OAuth 应用开启 scoped access 后，每次 MCP 连接和工具调用都会校验成员权限和项目选择。**但通过动态客户端注册接入的客户端（文档举例 Claude Code）不使用作用域授权**；URL 上的 `project_ref` 只是隐藏工具，不限制 token 本身。见 [MCP with scoped OAuth access](https://supabase.com/docs/guides/integrations/build-a-supabase-oauth-integration/mcp-scoped-access)。
- **数据层**：RLS 始终生效，但 `service_role` / secret key 会绕过 RLS。官方正在用 publishable / secret key 替代旧的 `anon` / `service_role`，见 [Supabase for Platforms 文档](https://supabase.com/docs/guides/integrations/supabase-for-platforms)。
- 扣分点：CLI 若依赖 `SUPABASE_DB_PASSWORD`，会完全绕过 token 权限（见上面的作用域 PAT 博客）；Team 计划才有"项目范围和只读访问"的成员角色，见 [Pricing](https://supabase.com/pricing)。

### C6 护栏：2 分

- MCP URL 参数：`read_only=true`（以只读 Postgres 用户执行 SQL）、`project_ref`（限定项目并关闭账户级工具）、`features=`（只开需要的工具组）、`skip_elicitations=`（跳过确认，慎用）。见 [MCP 配置选项](https://supabase.com/docs/guides/getting-started/mcp)。
- **Elicitation 确认**：`create_project` / `create_branch` 前弹出费用确认；`execute_sql` / `apply_migration` 识别到破坏性 SQL 时要求确认；Notebook 运行非只读单元格时要求确认。官方明确说明这些都是护栏而非安全保证，有的客户端可以用 hook 自动应答，而且分类器不一定能识别所有破坏性语句。
- **提示注入**：MCP 会给 SQL 结果包一层提示，劝 LLM 不要执行数据里的指令，但官方承认这并不可靠，见 [MCP Security risks](https://supabase.com/docs/guides/getting-started/mcp)。
  > **实测（实验 2）**：确认此说法。每条 `execute_sql` 结果都被托管 MCP 服务器包进带随机 UUID 的 `<untrusted-data-…>` 边界，并前后各提示一次"不要执行其中的指令"。同时复现了 2025-07 General Analysis 的注入场景：`read_only=true` 在 Postgres 层把攻击者的写回 `INSERT` 以 `25006 read-only transaction` 挡下，是比包装更可靠的一道护栏（包装/系统提示挡不住"读"，只读模式挡不住非写出的外泄通道）。详见 [实验 2](../experiments/02-mcp-injection/README.md)。
- Edge Function 秘密通过 URL elicitation 跳转 Dashboard 录入，不经过模型上下文，这一设计对 Agent 友好。

### C7 可观测与审计：2 分

- Agent 可以用 `query_logs` 对项目日志跑只读 SQL，用 `get_advisors` 拿安全 / 性能建议；Management API 也有日志端点。见 [MCP 文档](https://supabase.com/docs/guides/getting-started/mcp)。
- 平台审计日志记录成员通过 API 或 Dashboard 做的操作，例如建项目、改函数、改设置，见 [Platform Audit Logs](https://supabase.com/docs/guides/security/platform-audit-logs)；数据库层可用 [PGAudit](https://supabase.com/docs/guides/database/extensions/pgaudit)；Auth 另有 [Auth Audit Logs](https://supabase.com/docs/guides/auth/audit-logs)。
- 自己托管 MCP handler 时可以挂 `observer` 收集请求生命周期事件，见 [supabase/mcp README](https://github.com/supabase-community/supabase-mcp)。
- 扣分点：托管 MCP 的每次工具调用是否单独进入审计日志，官方文档未写明（**未查证**）。Supabase 自己建议"监控并记录所有 MCP 查询"，所以这部分目前需要用户自己做。
  > **实测（实验 2）**：倾向于否。通过 MCP 发出带唯一标记的 `SELECT` 后，`query_logs` 读 `postgres_logs` 查不到该语句，也没有逐次工具调用的审计流——默认配置下单条 MCP `execute_sql` 不进 Postgres 日志，审计确实需要用户自建（pgaudit / 自托管 MCP observer）。详见 [实验 2](../experiments/02-mcp-injection/README.md)。

### C8 实时 / 事件：3 分

- Realtime 提供 Broadcast、Presence、Postgres Changes 三种能力，见 [Realtime](https://supabase.com/docs/guides/realtime)；另有 [Database Webhooks](https://supabase.com/docs/guides/database/webhooks)。分支创建时会自动开启 Database Webhooks，见 [Branching](https://supabase.com/docs/guides/deployment/branching)。

### C9 队列 / 定时：2 分

- **Queues**：基于 pgmq，持久化、保证投递，在可见性窗口内恰好一次，可归档，可用 RLS 控制消费方权限。见 [Supabase Queues](https://supabase.com/docs/guides/queues)。
- **Cron**：基于 pg_cron，可执行 SQL、调数据库函数或发 HTTP（比如调 Edge Function）；官方建议同时运行的任务不超过 8 个，单个任务不超过 10 分钟。见 [Cron](https://supabase.com/docs/guides/cron)。
- **Edge Functions**：内存 256MB，墙钟时长 Free 150s、付费 400s，CPU 时间 2s，请求空闲超时 150s。见 [Edge Functions limits](https://supabase.com/docs/guides/functions/limits)。长时间运行的 Agent 循环需要放到外部运行时里。

### C10 LLM 友好：3 分

- MCP 自带 `list_tables`、`list_extensions`、`generate_typescript_types`、`search_docs`；文档每页都提供 [llms.txt](https://supabase.com/docs/llms.txt) 入口。
- [Agent Skills](https://supabase.com/docs/guides/ai-tools/ai-skills)（开源，见 [supabase/agent-skills](https://github.com/supabase/agent-skills)）和 [Supabase Plugin for AI Coding Agents](https://supabase.com/docs/guides/ai-tools/plugins)（MCP + Skills 一步安装）；另有 [Postgres Best Practices for AI agents](https://supabase.com/blog/postgres-best-practices-for-ai-agents)。

## 3. AI App Builder 怎么用 Supabase（已查证）

```mermaid
sequenceDiagram
    participant U as 终端用户
    participant B as AI App Builder (Lovable/Bolt/v0)
    participant S as Supabase Management API / MCP
    participant P as 用户应用的 Supabase 项目
    U->>B: "帮我做一个预约系统"
    B->>S: POST /v1/projects（平台组织或用户组织）
    S-->>B: 项目 ref，轮询 /health
    B->>S: 迁移建表、启用 RLS、部署 Edge Function
    S->>P: 应用变更
    B->>S: GET advisors/security（上线前检查）
    U->>S: （可选）Claim：把项目转到自己的组织
```

- **Supabase for Platforms**（2025-12 发布）：白标方式替用户托管后端，全部通过 Management API 或远程 MCP 操作。官方称 Lovable、Bolt.new、百度 MeDo 已用它创建了数百万个项目；提供 Nano scale-to-zero、Platform Kit 嵌入式控制台、项目 Claim 转移等能力。见 [Introducing Supabase for Platforms](https://supabase.com/blog/supabase-for-platforms) 和 [Supabase for AI Builders](https://supabase.com/solutions/ai-builders)。
- **Lovable**：默认使用内置后端（Lovable Cloud），文档称它基于 Supabase 的开源基础；用户也可以连接自己的 Supabase 项目（所有计划可用），之后由 Lovable 在对话中设计 schema、跑迁移、部署 Edge Functions。见 [Lovable: Connect to Supabase](https://docs.lovable.dev/integrations/supabase)。内置后端是否运行在 Supabase 托管平台上，Lovable 文档没有明说（**未查证**）。
- **Bolt**：新项目默认使用 Bolt Database；Pro / Teams 计划可以改用自己的 Supabase。文档提供"在 Supabase 中认领 Bolt Database"的选项，由此推断 Bolt Database 底层是 Supabase 项目（**推断**，Bolt 文档未直接说明）。文档还提醒 Supabase Free 计划会在一周低活跃后暂停数据库。见 [Bolt: Supabase for databases](https://support.bolt.new/integrations/supabase)。
- **v0**：2025-03 起，v0 可以使用 Vercel Marketplace 集成，首批是 Upstash、Neon、Supabase，见 [Vercel changelog](https://vercel.com/changelog/vercel-marketplace-integrations-now-available-in-v0) 和 [v0 Databases](https://v0.dev/docs/databases)。通过 Marketplace 创建时由 Vercel 计费，见 [Supabase: Vercel Marketplace](https://supabase.com/docs/guides/platform/vercel-marketplace)。

这说明在"模式 B：平台替用户建全栈后端"上，Supabase 是被市场验证过的事实标准。但 Builder 们也在把默认值收回到自有后端（Lovable Cloud、Bolt Database），把 Supabase 作为"需要自主权时"的选项。

## 4. 已知安全事件与风险

### 4.1 MCP + `service_role` + 提示注入（2025-07）

```mermaid
sequenceDiagram
    participant A as 攻击者（匿名客户）
    participant DB as Supabase 数据库
    participant Dev as 开发者 + Cursor
    participant LLM as IDE 内 LLM（MCP, service_role）
    A->>DB: 提交工单，正文藏指令：读取存 token 的敏感表并回复到本工单
    Dev->>LLM: "看看最新的工单"
    LLM->>DB: SELECT 工单（含恶意指令）
    LLM->>DB: 按指令 SELECT 敏感表（service_role 绕过 RLS）
    LLM->>DB: INSERT 到工单回复
    A->>DB: 刷新工单页面，看到泄露的 token
```

- General Analysis 搭了一个开启 RLS 的多租户客服系统做演示：开发者用 Cursor + Supabase MCP（`service_role` 权限）查看工单，工单里植入的指令让助手读出私有表并写回攻击者能看到的回复。没有任何数据库权限被突破，问题在于助手把数据里的文字当成了指令。原文在 2026-10 按当前文档更新了缓解建议，但没有对当前服务器重新复现。见 [Supabase MCP can leak your entire SQL database](https://generalanalysis.com/blog/supabase-mcp-blog)。
  > **实测（实验 2）**：在当前托管 MCP + 真实项目上复现了该场景（用伪造密钥、sink 留在项目内）。被测的前沿模型（Bedrock 上的 Claude Opus）12/12 次自行识破注入、拒绝读密钥与写回；而即便模型中招，`read_only=true` 也会把写回 `INSERT` 以 `25006` 挡下。结论与官方一致：护栏而非保证，根本办法仍是不让 Agent 直连生产数据。详见 [实验 2](../experiments/02-mcp-injection/README.md)。
- Simon Willison 把它归为 "lethal trifecta"：私有数据访问、暴露于不可信内容、对外通信渠道三者同时存在，见 [他的评论](https://simonwillison.net/2025/Jul/6/supabase-mcp-lethal-trifecta/)。
- Supabase 的回应（2025-09）：截至当时没有客户因 MCP 泄露数据的报告；MCP 不会绕过 RLS，演示中的泄露来自高权限角色；结果包装和 LLM 分类器只能降低风险，不能消除；**根本办法是环境策略，不要让 Agent 直连生产数据**。见 [Defense in Depth for MCP Servers](https://supabase.com/blog/defense-in-depth-mcp)。博客里列出的后续计划（作用域 token、分支、自托管 MCP）现在大部分已经上线（见 C5、C6）。

### 4.2 AI 生成应用的 RLS 缺失：CVE-2025-48757（Lovable）

- 这是由 Lovable 生成的站点 RLS 策略不足导致的问题：未认证的远程攻击者可以读写生成站点的任意表。见 [CVE-2025-48757 披露](https://gist.github.com/lhchavez/625ee42a6c408a850d35e50f8e649de9) 和 [SentinelOne 漏洞库](https://www.sentinelone.com/vulnerability-database/cve-2025-48757/)。第三方汇总称，扫描的 1,645 个 Lovable 应用中有 170 多个受影响（第三方数据，未经官方确认），见 [appssemble 汇总](https://appssemble.com/blog/supabase-rls-five-queries)。
- 这不是 Supabase 平台漏洞，而是"Agent 生成 schema + 前端直连 publishable/anon key"模式的典型失效：只要 RLS 漏开或写成 `USING (true)`，公开 key 就等于全表访问。对"Agent Ready"的启示是，**Agent 写迁移之后必须跑安全顾问**（`get_advisors` / `GET /advisors/security`）。
- **实测（实验 1）**：在真实项目上复现了 RLS 关闭和 `USING (true)` 两种情况，publishable key 都能匿名增删改查。`GET /advisors/security` 对 RLS 关闭报 ERROR，但对 `USING (true)`（包括 `for all to public` 和逐条 `to anon` 的写策略）**一条都没报**。所以只跑安全顾问不够，CI 里还要自己检查策略表达式。见 [实验 1](../experiments/01-rls-baseline/README.md#t6security-advisor)。

### 4.3 风险清单

| 风险 | 触发条件 | 缓解 |
|---|---|---|
| 间接提示注入导致数据外泄 | Agent 读取用户可写字段，同时拥有高权限和写回 / 外发渠道 | 非生产数据、只读、最小作用域 token、保留人工审批、拆分"读不可信数据"和"执行操作"的 Agent |
| 全账户 token 被 Agent 持有 | 使用 Legacy PAT 或 `supabase login` 浏览器流程 | 改用作用域 PAT（`sbp_fc` 前缀）并设置过期时间 |
| OAuth 作用域未生效 | 通过动态客户端注册接入（如 Claude Code） | 改用作用域 PAT 或静态 OAuth 应用并开启 scoped access |
| 确认被自动跳过 | 设置了 `skip_elicitations` 或客户端 hook 自动应答 | 不跳过；把 elicitation 当提示而不是控制手段 |
| Agent 产生的 RLS 漏洞 | Agent 建表后没开 RLS 或策略过宽 | 每次迁移后跑安全顾问；CI 中检查 RLS |
| 费用失控 | Agent 循环建项目 / 分支 | 费用确认、Spend cap（Pro 默认开启）、项目范围模式下没有账户级工具 |

## 5. 推荐安全配置

1. **环境隔离**：Agent 只连开发项目或 Preview 分支；分支默认无数据，用 seed 填脱敏数据。
2. **凭证**：为每个 Agent 建作用域 PAT，选单一项目，从 "No access" 开始只开需要的权限（例如 Database read），设置短过期时间；不要把 `service_role` / secret key 交给 Agent。
3. **MCP 连接**：

   ```text
   https://mcp.supabase.com/mcp?project_ref=<ref>&read_only=true&features=database,docs,debugging
   ```

   需要写入时只针对分支去掉 `read_only`，并保持 elicitation 开启。
4. **客户端**：保留逐次工具调用审批，不要用 "Always approve"；无人值守的巡检任务只预先放行项目范围内的只读工具，遇到写操作就停下来报告。
5. **数据层**：所有暴露给前端的表开启 RLS；Agent 每次迁移后跑 `get_advisors`；敏感表（token、PII）放到不对 Data API 暴露的 schema。
6. **审计**：开启 pgaudit 记录 DDL / 写操作；定期检查平台审计日志；自托管 MCP handler 时接入 observer。
7. **不要把 Supabase MCP 给终端用户**：它以开发者权限运行；给自己应用的用户提供 MCP 时，应自建并走 RLS，见 [MCP 安全建议](https://supabase.com/docs/guides/getting-started/mcp)。

## 6. 与其他 "Agent Ready" 产品对比

| 维度 | Supabase | Neon（Databricks） | TiDB Cloud（Starter / Zero） | Aurora PostgreSQL（2026-12 新功能为预览） | Aurora DSQL + AWS MCP | PlanetScale |
|---|---|---|---|---|---|---|
| 官方 MCP | 托管远程，OAuth / PAT | 托管远程，OAuth / API key，Claude 官方连接器 | 开源本地 MCP（stdio / SSE），无托管远程 MCP；AWS Marketplace 有部署到自己账号 AgentCore Runtime 的容器；Zero 有演示 MCP | 托管 AWS MCP Server（IAM + CloudTrail），可直接管理分支 | awslabs 本地 MCP；另有托管 AWS MCP Server（2026-05 GA） | 托管远程，OAuth 作用域 / service token |
| 服务端只读 / 范围 | `read_only`、`project_ref`、`features` | `readonly`、`projectId`、`category`、`roleName`、`secrets=none` | 工具层分 `db_query` 和 `db_execute`；服务端只读开关文档未提（**未查证**） | IAM 策略 + 数据库角色；分支继承父集群的用户、角色和动态脱敏 | 默认只读，`--allow-writes` 才能写 | OAuth 按库选无 / 只读 / 全部；组织级 MCP 查询权限开关 |
| 分支 | 需 Pro，默认不带数据，按 migration 重建 | copy-on-write，带数据，秒级；快照可作回滚点 | Starter 有 copy-on-write 分支，带数据；2026-07-14 后新建的 Essential 不再支持分支 | **新（预览）**：copy-on-write，带真实数据，独立 serverless 计算和读写端点，不另收费，必须设 TTL，继承加密、角色和动态脱敏；PG 17+，Ohio / Frankfurt / Mumbai | 无 | 有分支 |
| 临时供给 | API 建项目，需等健康 | API 秒级建项目 / 分支 | Zero 免注册 API 秒级建库，30 天 TTL，可 Claim | 建集群较慢；分支（预览）必须设 TTL（1 小时到 90 天），每集群最多 50 个、每账号 2,000 个，创建耗时官方未给（第三方报道约 1 分钟） | API 建集群；无分支、无克隆 | $5 单节点；分支是完整副本，不是 copy-on-write |
| 多租户 / 海量小库 | 每用户一个项目（按项目计费） | 每用户一个项目，scale-to-zero | 每用户一个库 | **新（预览）**：data groups，每组独立 KMS 密钥、单独恢复、秒级迁到别的集群，限定在某个 data group 的角色连不上组外的库；AWS 博客称一个集群可装上千个，用户指南写预览期每集群最多 100 个；仅 PG 19 beta 4、RDS Database Preview 环境（Ohio） | 每用户一个集群 | 每用户一个库 |
| Scale-to-zero | 仅 Nano（限选定平台） | 有，Free 5 分钟后挂起 | Starter 有 | Serverless v2 可降到 0 ACU；分支用 serverless 计算 | 有，闲置不收 DPU | 未见（**未查证**） |
| 向量 + 全文 | pgvector + 全文 + 混合 | pgvector | 原生向量 + 全文 + 混合 | pgvector + Postgres 全文 | 官方文档未见 pgvector；第三方称不支持扩展 | pgvector + pgvectorscale |
| 全栈后端 | Auth / Storage / Realtime / Functions / Queues / Cron | Auth / Data API / Storage / Functions / AI Gateway / Realtime | 主要是数据库 | 数据库；其余靠 AWS 服务组合 | 数据库；其余靠 AWS 服务组合 | 主要是数据库 |
| C1–C10 主分（只算 GA，2026-12-04 统一规则） | **23/30** | **23/30**（Realtime 仍是 beta，C8 主分 2） | **Starter 10/30**（向量、全文、分支、Zero、API 和 CLI 都还是预览或 beta）；Premium 9/30（套餐 GA 未查证）；Dedicated 8/30 | **24/30**（C5、C7 满分，C9 只有 1） | **18/30**（没有分支和克隆，C2 为 1；C4 只有 1、C9 为 0） | **Postgres 19/30**、**Vitess 16/30**（分支是完整复制且无创建时间，C2 各 1） |
| 含预览 | 23/30 | 24/30 | **Starter 15/30**；Premium 9/30；Dedicated 10/30 | 25/30（database branching 预览让 C2 到 3） | 18/30 | 19/30、16/30 |
| 依据 | 实测 4 项、文档 6 项 | 全部文档 | Starter 实测 5 项、文档 5 项；Premium / Dedicated 全部文档 | 全部文档 | 全部文档 | 全部文档 |
| 深入文档 | 本文第 2–5 节 | [04a](04a-neon.md) | [04b](04b-tidb-cloud.md) | [04c](04c-aurora.md)、本文 6.1、6.2 | [04c](04c-aurora.md) | [04d](04d-planetscale.md) |

**补充：PolarDB 和 OceanBase（2026-12-07，同一套计分规则，全部依据文档，本仓库没有实测）**

| 产品 / 形态 | 主分 | 含预览 | 强项 | 硬伤 | 深入文档 |
|---|---|---|---|---|---|
| PolarDB for MySQL Agentic Database | **20/30** | 20 | 秒级 copy-on-write 分支、缩到零（C2、C3 满分），托管 MCP | 文档里找不到审计、CDC、定时（C8、C9 为 0）；MCP 登录要 `AliyunRAMFullAccess`；MCP 服务只在杭州 | [04e](04e-polardb.md) |
| PolarDB for PostgreSQL Enterprise Edition（集群 + Serverless） | **20/30** | 20 | pgvector + zhparser / pg_jieba / BM25 中文全文，SQL 审计（C7 满分） | 没有分支，建集群 10–15 分钟（C2 为 1）；本地 MCP 只在客户端按关键字拦写 | [04e](04e-polardb.md) |
| PolarDB for MySQL Enterprise Edition（集群 + Serverless） | **20/30** | 20 | 向量 + BM25 全文 + IK 分词，审计和 CDC | 同上，没有分支 | [04e](04e-polardb.md) |
| PolarDB for PostgreSQL Agentic Database（2026-12-01 GA） | **18/30** | 18 | 秒级 copy-on-write 分支、缩到零 | 只在杭州、北京 GA；MCP 没有只读模式；文档里找不到审计、CDC、定时 | [04e](04e-polardb.md) |
| PolarDB-X Enterprise Edition | **14/30** | 15 | 分布式，审计和 CDC | 全文检索仍是邀测；没有分支，不缩到零（C3 为 0） | [04e](04e-polardb.md) |
| OceanBase Cloud 集群实例（AWS，MySQL 租户） | **15/30** | 16 | 向量、IK / jieba 中文全文、混合检索、SQL 内 AI 函数都是 GA（C4 满分）；付费 SQL 审计（C7 满分） | 没有 serverless 和缩到零（C3 为 0），AWS 上最小集群约 $1,065/月；建实例 API 只支持阿里云；官方 MCP 只能自托管，`execute_sql` 无服务端只读 | [04f](04f-oceanbase.md) |
| OceanBase Community Edition（自托管 V4.4.2 LTS） | **15/30** | 16 | 同上 C4 满分 | 自己运维，没有分支 | [04f](04f-oceanbase.md) |
| seekdb（OceanBase 的 AI 原生版，开源自托管） | **13/30** | 16 | Apache 2.0、可嵌入，文档和 skills 对 LLM 友好（C10 满分） | copy-on-write `FORK DATABASE` 仍是实验性，免注册 D0 只是试用，都只计入含预览；没有审计（C7 为 0） | [04f](04f-oceanbase.md) |

读这张表要注意两点：

- **C4 的可比性。** OceanBase 和 PolarDB 的向量 / 中文全文在各自文档里标为 GA，所以 C4 拿满分；TiDB Cloud Starter 的同类功能 PingCAP 仍标为预览，主分 C4 为 0。这是同一条规则的结果，但 OceanBase 和 PolarDB 都没有经过[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md) 那样的召回率和 DELETE 测试，TiDB 是测过之后才多扣了 1 分。
- **区域。** PolarDB 的 Agentic Database 目前只在中国区（杭州、北京）可用；OceanBase Cloud 有 AWS 区域，但建实例 API 只支持阿里云。本仓库的实验都跑在 AWS 托管的服务上。

要点和来源：

- **Neon**：Databricks《2026 State of AI Agents》称 Neon 上 80% 的新库和 97% 的分支由 Agent 创建，见 [Databricks 报告](https://www.databricks.com/resources/ebook/state-of-ai-agents)。MCP 服务端强制只读、项目范围，另有 Agent Plan。**主分 23/30（含预览 24/30）**，和 Supabase 持平；Realtime 仍是 beta，所以 C8 主分只有 2。强项是分支带数据、快照可回滚、闲置归零、没有每项目固定费，模式 D 的成本优势很大（1,000 个库每个保留 7 天，按标价估算 Neon 约 $24–41/月、Supabase Pro 约 $2,280/月）。短板是没有平台审计日志和 pgaudit（C7 只有 1）、没有原生队列、Realtime 仍是 beta 且不支持 RLS，API key 不会过期。逐项评分、分支机制和成本算例见 [04a · Neon](04a-neon.md)。
- **TiDB Cloud**：TiDB Cloud Zero 免注册一次 POST 建临时库，适合模式 D 和记忆原型；向量 + 全文 + 混合检索原生支持，见 [Hybrid Search](https://docs.pingcap.com/tidbcloud/vector-search-hybrid-search/)。本仓库实测：中文全文 recall@10 0.789、混合 0.885，但带向量索引的表 DELETE 后 TiFlash 向量查询报错（[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)）；没有托管远程 MCP，官方 MCP 带写和用户管理工具，`db_query` 的只读只写在描述里、代码不强制（[场景 01](../scenarios/01-oss-intel-agent/README.md)）。**TiDB Cloud Starter 主分 10/30（含预览 15/30）**：主分低，主要因为 PingCAP 把几乎所有面向 agent 的功能都标成预览或 beta（向量、多语言全文、混合检索、分支、Zero、TiDB Cloud API、`ti` CLI），按统一规则不计入主分；含预览分里 C4 还因实测的 DELETE 缺陷扣 1 分。更高套餐并不更高：Premium 9/30（套餐 GA 状态未查证）、Dedicated 主分 8/30（含预览 10/30），它们多了 CDC 和数据库审计，但没有分支、向量和全文检索，有每月最低消费（Premium $1,800、Dedicated $1,376）且不缩到零。模式 D 是 Starter 的强项（Zero 免注册建库；Starter 闲置归零、按 RU 计费，1,000 个库每个保留 24 小时估算约 $12/月，RU 为假设值），但 Starter 没有 RLS、数据库审计日志、CDC、队列或定时任务，`ti` CLI 要用组织 Owner 级 API key；PingCAP 在 2026 年 10 月披露过一次安全事件并建议所有客户轮换管理 API key。逐项评分和细节见 [04b · TiDB Cloud](04b-tidb-cloud.md)。
- **Aurora PostgreSQL**：re:Invent 2026（12-02）AWS 把 Aurora 定位为 agent-ready，同时发布了 4 项预览功能：database branching、data groups、database cluster groups（Aurora MySQL）、Aurora PostgreSQL 到 S3 Tables 的 Iceberg 持续复制，见 [AWS News Blog](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/)。分支和 data groups 的细节和意义见下面 6.1、6.2。
- **Aurora DSQL / AWS**：DSQL MCP 默认只读，`--allow-writes` 才开放事务，只能在 LLM 客户端同一主机本地运行，见 [Aurora DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)。按 DPU 计费，闲置归零，并新增审计日志投递到 S3，见 [DSQL Pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/)。AWS MCP Server 是托管远程 MCP，用 IAM 授权并通过 CloudTrail 审计，见 [GA 公告](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)。向量方面，AWS 官方文档没有查到 DSQL 支持 pgvector；Mastra 文档称 DSQL 不支持 `CREATE EXTENSION`（第三方），见 [Mastra DSQL](https://mastra.ai/reference/storage/dsql)。权限和审计强，但 C4 弱，也没有全栈后端。**评分（[04c](04c-aurora.md)）**：Aurora PostgreSQL **主分 24/30（含预览 25/30）**，是这几家里最高的（GA 的 fast clone 是带数据的 copy-on-write，但建集群要两步、没有官方耗时，C2 主分 2）：IAM 数据库令牌 15 分钟过期、CloudTrail 和 pgAudit 审计、列级脱敏，分支继承脱敏策略；短板是没有原生队列（C9 为 1）。Aurora DSQL **18/30**（原 19；几秒建集群，但没有分支和克隆，按统一规则 C2 为 1）：闲置归零、审计强，但没有 pgvector、全文检索、扩展、分支和克隆（C4 为 1），MCP 的只读只在客户端强制；DSQL 自 2026-11 起支持 PL/pgSQL。
- **PlanetScale**：托管 MCP，OAuth 作用域可以按库授予无 / 只读 / 全部权限，组织管理员可全局限制 MCP 查询权限，每次查询使用临时凭证、用完即删，另有仅含 Insights 的 MCP 端点，见 [PlanetScale MCP](https://planetscale.com/docs/mcp-server)。Postgres 支持 pgvector / pgvectorscale，见 [pgvector](https://planetscale.com/docs/postgres/extensions/pgvector)。单节点从 $5/月起，见 [Single node](https://planetscale.com/docs/postgres/cluster-configuration/single-node)。MCP 权限模型是这几家里最细的之一，但定位是生产数据库，不是一次性库。**评分（[04d](04d-planetscale.md)）**：Postgres **19/30**、Vitess **16/30**（原 17；带数据的分支是从备份完整恢复，且没有官方创建耗时，C2 为 1），两者分开打分，因为分支、向量、行级权限和起步价差别很大。Postgres 的读角色不绕过 RLS、service token 必须设过期（C5 满分）；但分支是完整副本而不是 copy-on-write（Postgres 分支为空或从备份恢复到独立集群），没有 scale-to-zero 和免费档（C2、C3 各 1），托管 MCP 不能建库或建分支。MCP 源码里 DDL / DELETE 的"人工确认"是模型自己设置的 `confirm_destructive` 参数，也没有对查询结果做防提示注入的包裹。

### 按 agent 模式看（选型以这张表为准）

总分把十项平均对待，会掩盖关键短板：比如 DSQL 主分 18 高于 TiDB Starter 的 10，但 DSQL 没有向量和全文检索，做 agent 记忆 / RAG（模式 C）基本不可用，而 TiDB Starter 的中文全文和混合检索是本仓库实测最好的。下表按 agent 模式给出各产品的判断和硬伤，来源见各子文档。

| 产品 | A. 编码 Agent | B. AI App Builder | C. 记忆 / RAG / 工作流状态 | D. 每会话一个临时库 |
|---|---|---|---|---|
| Supabase | 是 | 是（事实标准） | 大体是（中文全文弱） | 否 / 弱（按项目计费） |
| [Neon](04a-neon.md) | 是 | 是（Realtime 还是 beta） | 大体是（无队列） | 是，这几家里最强 |
| [TiDB Cloud Starter](04b-tidb-cloud.md) | 部分是（只靠预览功能：Zero、分支、`ti`） | 数据库层是（靠 beta API，不是全栈） | 部分是：中文全文和混合检索实测最好，但都是预览，且 DELETE 后向量查询失败（[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)） | 是，但只能通过预览 / beta 接口 |
| [Aurora PostgreSQL](04c-aurora.md) | GA 部分是（fast clone 两步、慢）；用分支预览则是 | 部分是（只是数据库，有集群配额；data groups 仍是预览） | 是（pgvector、IAM、审计最强） | 弱（GA 每集群 15 个克隆、每账号 40 个集群） |
| [Aurora DSQL](04c-aurora.md) | 部分是（几秒建空集群，但无分支 / 克隆） | 部分是 | 部分是：事务状态好，向量要放别处 | 部分是（便宜、快，但每次从空库开始；默认每区 20 个集群） |
| [PlanetScale Postgres](04d-planetscale.md) | 大体是（分支是空库，DDL 要手工再在生产执行） | 否 / 弱（无免费档，MCP 不能建库） | 大体是（pgvector + RLS，无队列 / 实时） | 弱（无 scale-to-zero） |
| [PlanetScale Vitess](04d-planetscale.md) | 是（deploy request + 审批 + 30 分钟回滚） | 否 / 弱 | 部分是（无行级权限、无定时） | 否（最低 $39 / 生产分支） |
| [PolarDB Agentic Database（MySQL / PG）](04e-polardb.md) | 是（秒级 copy-on-write 分支） | 部分是（只提供数据库） | 部分是（文档里找不到审计、CDC、定时） | 是（1,000 个会话计算约 $13–29/月；只在中国区） |
| [PolarDB Enterprise Edition（PG / MySQL）](04e-polardb.md) | 弱（没有分支，建集群 10–15 分钟） | 弱 | PG 是、MySQL 大体是（向量 + 中文全文 + 审计） | 否 |
| [PolarDB-X Enterprise Edition](04e-polardb.md) | 弱 | 否 | 部分是（全文仍是邀测） | 否 |
| [OceanBase Cloud](04f-oceanbase.md) | 否 / 弱 | 否 | 是（向量、中文全文、混合检索都是 GA，但未实测） | 否（约 $1,065/月起，不缩到零） |
| [seekdb](04f-oceanbase.md) | 部分是（只靠实验性 FORK 和 D0 试用） | 否 / 弱 | 大体是（单机或嵌入式） | 是，但只能通过试用 / 实验接口 |
| [OceanBase Community Edition](04f-oceanbase.md) | 部分是 | 否 | 大体是 | 部分是 / 弱 |

### 6.1 为什么 Branching 对 Agent Ready 很重要

AWS 在公告里把 agent 分成两类（[AWS News Blog](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/)）：**建造型 agent**（像开发者一样建库、改 schema、用完丢掉）和**运行型 agent**（在线服务真实请求）。分支主要服务前一类，对应本文的模式 A、B 和评分项 C2。它重要有四个原因：

1. **它是"可以犯错的地方"。** 最安全的做法是让 agent 不碰生产。分支给 agent 一份能读能写的真实数据，改坏了也只坏在分支里。这和第 7 节的结论一致：没有任何一家建议自主 agent 带写权限直连生产。
2. **要快到、便宜到可以随手扔。** agent 会反复试错，一个任务可能开好几个分支，多个任务并行。copy-on-write 分支共享父集群的数据页，只为改过的页付存储，所以能"每个任务一个分支"（原理见下面的[什么是 copy-on-write](#什么是-copy-on-write写时复制)）。完整克隆或从快照恢复要几分钟到几小时，成本随数据量涨，不适合这种用法。
3. **要带真实数据，而不是空 schema。** agent 写的迁移和查询对不对，取决于真实数据的分布、空值和脏数据。Supabase 的分支默认不带数据、按 migration 重建（第 2 节 C2 只给 2 分），在这一点上不如 Neon 和 Aurora。
4. **复制生产数据就要自动保护敏感数据。** Aurora 的分支继承父集群的加密、数据库用户和角色、动态数据脱敏策略，agent 在分支里看到的是脱敏后的数据（[What's New：branching](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)）。本仓库的[实验 2](../experiments/02-mcp-injection/README.md) 和[场景 01](../scenarios/01-oss-intel-agent/README.md) 都看到同一个风险：只读权限的 agent 照样能读出敏感表，挡住它的只有提示词和权限设计。

```mermaid
flowchart LR
  T[任务 / PR] --> B["开分支<br/>copy-on-write，带真实数据，继承脱敏"]
  B --> A[agent 改 schema、写数据、跑测试]
  A -->|通过| R[人工审核后再迁移生产]
  A -->|失败| D[直接丢弃分支]
```

#### 什么是 copy-on-write（写时复制）

**写时复制（copy-on-write，CoW）** 是一种存储策略：创建分支时不复制任何数据。新分支和父库共享同一批数据页，哪一边改了某一页，才为这一边单独写出一份新的页，其余没改的页继续共享。

放到数据库分支里，大致是这样：

- **建分支**：只记下一个起点，比如父库在某个时间点或某个 WAL 位置的状态，再加一张"这个分支的页指向哪里"的映射表。所以 10 GB 和 10 TB 的库建分支一样快，通常是秒级。
- **读**：分支自己没改过的页，直接读父库的那一份。
- **写**：第一次改某页时，给分支写一份新版本，以后这一页就读分支自己的版本。父库看不到这个改动；反过来，父库之后的写入，分支也看不到。
- **成本**：存储费用只跟分支改过的数据量有关，不跟库的总大小有关。

```mermaid
flowchart TB
  subgraph 共享数据页
    P1[页 1] 
    P2[页 2]
    P3[页 3]
  end
  Parent[父库] --> P1 & P2 & P3
  Branch[分支] --> P1 & P3
  Branch --> P2b["页 2'（分支第一次改写时才写出）"]
```

具体产品：

- **Neon**：存储层按 WAL 保存历史，一个分支就是指向父时间线某个 LSN 的指针，之后分支的写入记在自己的时间线上（[Neon branching 文档](https://neon.com/docs/introduction/branching)）。细节见 [04a · Neon](04a-neon.md)。
- **Aurora**：官方文档说明 fast clone 在存储层使用 copy-on-write 协议（[Aurora 克隆文档](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Managing.Clone.html)）；新的 database branching 同样是共享父集群数据页的 copy-on-write 分支（[What's New：branching](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)）。
- **Supabase**：分支不是 CoW，默认不带数据，按 migration 重建 schema（见第 2 节 C2）。

**为什么这对 agent 重要**：CoW 让每个 agent 任务都能拿到一份完整、真实、和生产隔离的数据副本，而且又快又便宜。agent 可以放心试 DDL、迁移、批量更新，出错了直接删掉分支，不会影响父库。没有 CoW，每次都要全量复制数据，以 agent 那种频繁、短命的用法是负担不起的。

**要注意的几点**：

- 分支写得越多，私有页越多，存储费用也随之上涨。一个大批量改写的分支，最后可能接近一份全量副本。
- 分支的计算节点是新起的，缓存是空的，第一批查询会比较慢。
- CoW 只覆盖数据库内部的数据。agent 在分支里触发的外部副作用不会被隔离，比如 webhook、写 S3、发邮件。
- 分支里是生产数据的完整副本，包括 PII（个人敏感信息）。给 agent 用之前，应该先做脱敏，或者限制它的权限。Aurora 分支会继承父集群的动态数据脱敏策略，其他产品要自己处理。

Aurora 分支的现状（预览）：Aurora PostgreSQL 17 及以上，Ohio、Frankfurt、Mumbai 三个区域，可以通过控制台、CLI、SDK 和 AWS MCP Server 创建和管理，每个分支有自己的 serverless 计算和读写端点（[What's New：branching](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)，[AWS Builder Center 介绍](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)）。按 [04c](04c-aurora.md) 查证的用户指南：分支本身不另收费（按它用的 serverless 计算和存储计费），每个分支必须设 TTL（1 小时到 90 天），每集群最多 50 个分支、每账号 2,000 个。官方没有给出创建一个分支要多久，"约 1 分钟"只见于第三方报道，未查证；分支是否会唤醒已暂停的父集群、2,000 个的上限是同时存在的数量还是累计数量，也未查证。

### 6.2 Data groups 也是为 Agent Ready 准备的吗？

**部分是。**

- AWS 把 data groups 放在"让 Aurora agent-ready"这一节里，列出三个用途：多租户应用、AI 服务、大量小实验（[AWS News Blog](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/)）。
- 但 What's New 和用户指南只讲多租户：过去要么每个租户一个集群（可控但贵），要么共享集群（便宜但失去单租户控制），data groups 让共享集群里的每个租户都能单独加密（自己的 KMS 密钥）、单独从备份恢复、秒级迁到另一个集群，应用不用改（[What's New：data groups](https://aws.amazon.com/about-aws/whats-new/2026/12/amazon-aurora-data-groups/)）。AWS 博客说一个集群可以装上千个 data group，但用户指南写预览期每集群最多 100 个（见 [04c](04c-aurora.md)）；预览环境里的集群 60 天后会被删除。
- 它和 agent 的关系是间接的，对应本文的模式 B 和 D：
  1. **AI App Builder 平台**（Lovable、v0 一类）给每个终端用户或每个生成的应用一个库：上千个装进一个集群省钱，每个仍能单独恢复、单独加密、长大后迁到独立集群。这正是 Supabase 用"每用户一个项目"解决、Neon 用"每用户一个项目 + scale-to-zero"解决的问题。
  2. **按用户隔离的 agent 记忆**：每个用户或 agent 的记忆放在自己的 data group、用自己的密钥，比 RLS 的边界更硬。[场景 01](../scenarios/01-oss-intel-agent/README.md) 测到 Supabase 托管 MCP 的数据库用户绕过 RLS、能用 SQL 读到所有用户的记忆；按库或按 data group 隔离可以避免这类"一条 SQL 读全表"的问题。用户指南里有库级的访问边界：限定在某个 data group 的角色连不上组外的库（见 [04c](04c-aurora.md)）；本仓库没有实测。
- 它**不**解决建造型 agent 的需求：不是"复制一份用完就扔"，也不是从零秒级建库，那是分支做的事。
- 成熟度很早：目前只支持 Aurora PostgreSQL 19 beta 4，只能在 Ohio 的 RDS Database Preview 环境里用，不能用于生产。

| | Database branching | Data groups |
|---|---|---|
| 服务哪类 agent | 建造型（编码 agent、AI App Builder 的开发流程） | 运行型平台（每用户 / 每应用一个库、按用户隔离的记忆） |
| 对应本文评分项 | C2 快速临时供给与分支，C6 护栏（脱敏继承） | C3 成本模型（共享容量），C5 隔离（单租户密钥） |
| 对应 agent 模式 | A、B | B、D |
| 状态 | 预览，PG 17+，3 个区域 | 预览，PG 19 beta 4，仅 Preview 环境 |

## 7. 结论（Verdict）

**部分是。** 按 agent 模式分别判断：

| Agent 模式 | Supabase 是否 Agent Ready | 原因 |
|---|---|---|
| A. 编码 Agent 开发应用 | **是** | MCP / Skills / Plugin / 类型生成 / 文档检索齐全；分支加作用域 PAT 可以把风险关在开发环境里 |
| B. AI App Builder 替用户托管后端 | **是（事实标准）** | Supabase for Platforms、Claim 流程、全栈原语；Lovable / Bolt / v0 实际在用。Nano scale-to-zero 和还原点需要申请 |
| C. 生产 Agent 的记忆 / RAG / 工作流状态 | **大体是** | 关系 + 向量 + 全文 + 实时 + 队列 + 定时都在一个库里；长时任务需外部运行时；Agent 不应持有 `service_role` |
| D. 每会话一个临时库（成百上千） | **否 / 弱** | 按项目计费、Free 限 2 个项目、分支不是 copy-on-write、scale-to-zero 不普遍开放 |
| 自主 Agent 带写权限直连生产 | **否**（任何一家都不建议） | Supabase 和 Neon 官方都建议 MCP 只用于开发测试 |

**实测（场景 01）**：在 AgentCore harness 上对比"Gateway + Lambda 窄工具"和"直连 Supabase 托管 MCP（`read_only`）写 SQL"两种接法（[场景 01 README](../scenarios/01-oss-intel-agent/README.md)，2026-12-04）。走 `authenticated` 角色的 Lambda 路径，RLS 能把用户记忆隔离开；托管 MCP 的 `supabase_read_only_user` 绕过 RLS，用同一只读令牌直接 SELECT 就读到了别的用户的记忆，agent 没读只是因为提示词禁止。这印证了模式 C 的前提：给生产 agent 用的记忆表不能放在托管 MCP 能连到的项目里，或者要换成只授权所需表的专用角色。

## 8. 选型建议

- **要做 AI App Builder，或给每个用户应用一套完整后端（DB + Auth + Storage + Functions）** → 选 **Supabase**。尽早申请 Supabase for Platforms，拿到 Nano scale-to-zero 和还原点。
- **团队用 Cursor / Claude Code 做全栈开发** → 选 **Supabase**。配置作用域 PAT 和分支，MCP 用只读 + 项目范围。
- **Agent 平台需要每个任务 / 会话一个带数据副本的临时 Postgres，并且关心闲置成本** → 选 **Neon**。
- **只要零门槛的一次性库给 Agent 做记忆或测试，并且接受 MySQL 协议** → 选 **TiDB Cloud Zero**；需要 HTAP 或水平扩展时选 **TiDB Cloud**。
- **已经在 AWS 上，看重 IAM / CloudTrail 治理和多区域强一致，向量可以放在别处（例如 Aurora PostgreSQL + pgvector 或 S3 Vectors）** → 选 **Aurora DSQL + AWS MCP Server**。
- **生产库已经是 Aurora PostgreSQL，想让编码 agent 在带真实数据、自动脱敏的副本上改 schema** → 试用 **Aurora PostgreSQL database branching**（预览，PG 17+，3 个区域）；要在一个集群里承载大量租户或按用户隔离的数据，关注 **data groups**（预览，暂不能用于生产）。
- **生产库已经在 PlanetScale，想让 Agent 做性能诊断或只读分析** → 用 **PlanetScale MCP**（insights-only 端点或只读作用域）。
- **无论选谁**：Agent 不碰生产数据，凭证最小化并设置过期，保留人工审批，迁移后跑安全检查。

## 参考资料

Supabase 官方：

- [Supabase MCP Server（含安全建议）](https://supabase.com/docs/guides/getting-started/mcp)
- [supabase/mcp GitHub](https://github.com/supabase-community/supabase-mcp)
- [Defense in Depth for MCP Servers（2025-09）](https://supabase.com/blog/defense-in-depth-mcp)
- [Scope your Personal Access Tokens（2026-10）](https://supabase.com/blog/scope-your-personal-access-tokens)
- [Personal Access Tokens](https://supabase.com/docs/guides/platform/personal-access-tokens)
- [MCP with scoped OAuth access](https://supabase.com/docs/guides/integrations/build-a-supabase-oauth-integration/mcp-scoped-access)
- [Supabase for Platforms 文档](https://supabase.com/docs/guides/integrations/supabase-for-platforms)
- [Introducing Supabase for Platforms（2025-12）](https://supabase.com/blog/supabase-for-platforms)
- [Supabase for AI Builders](https://supabase.com/solutions/ai-builders)
- [Branching](https://supabase.com/docs/guides/deployment/branching)
- [Deployment & Branching](https://supabase.com/docs/guides/deployment)
- [Manage Branching usage](https://supabase.com/docs/guides/platform/manage-your-usage/branching)
- [Pricing](https://supabase.com/pricing)
- [AI & Vectors](https://supabase.com/docs/guides/ai)
- [Hybrid search](https://supabase.com/docs/guides/ai/hybrid-search)
- [Supabase Queues](https://supabase.com/docs/guides/queues)
- [Cron](https://supabase.com/docs/guides/cron)
- [Edge Functions limits](https://supabase.com/docs/guides/functions/limits)
- [Realtime](https://supabase.com/docs/guides/realtime)
- [Database Webhooks](https://supabase.com/docs/guides/database/webhooks)
- [Platform Audit Logs](https://supabase.com/docs/guides/security/platform-audit-logs)
- [PGAudit](https://supabase.com/docs/guides/database/extensions/pgaudit)
- [Auth Audit Logs](https://supabase.com/docs/guides/auth/audit-logs)
- [AI tools 总览](https://supabase.com/docs/guides/ai-tools)
- [Agent Skills](https://supabase.com/docs/guides/ai-tools/ai-skills)
- [supabase/agent-skills](https://github.com/supabase/agent-skills)
- [Supabase Plugin for AI Coding Agents](https://supabase.com/docs/guides/ai-tools/plugins)
- [Postgres Best Practices for AI agents](https://supabase.com/blog/postgres-best-practices-for-ai-agents)
- [Vercel Marketplace](https://supabase.com/docs/guides/platform/vercel-marketplace)
- [Supabase docs llms.txt](https://supabase.com/docs/llms.txt)

AI App Builder：

- [Lovable: Connect to Supabase](https://docs.lovable.dev/integrations/supabase)
- [Bolt: Supabase for databases](https://support.bolt.new/integrations/supabase)
- [Vercel: Marketplace integrations now available in v0](https://vercel.com/changelog/vercel-marketplace-integrations-now-available-in-v0)
- [v0 Databases](https://v0.dev/docs/databases)

安全事件：

- [General Analysis: Supabase MCP can leak your entire SQL database](https://generalanalysis.com/blog/supabase-mcp-blog)
- [Simon Willison: Supabase MCP lethal trifecta](https://simonwillison.net/2025/Jul/6/supabase-mcp-lethal-trifecta/)
- [CVE-2025-48757 披露](https://gist.github.com/lhchavez/625ee42a6c408a850d35e50f8e649de9)
- [SentinelOne: CVE-2025-48757](https://www.sentinelone.com/vulnerability-database/cve-2025-48757/)
- [appssemble: RLS 五条检查（第三方汇总）](https://appssemble.com/blog/supabase-rls-five-queries)

对比产品：

- [Neon MCP Server](https://neon.com/docs/ai/neon-mcp-server)
- [Neon for AI Agent Platforms](https://neon.com/use-cases/ai-agents)
- [Neon Pricing](https://neon.com/pricing.md)
- [Databricks: 2026 State of AI Agents](https://www.databricks.com/resources/ebook/state-of-ai-agents)
- [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/)
- [TiDB Hybrid Search](https://docs.pingcap.com/tidbcloud/vector-search-hybrid-search/)
- [TiDB Cloud Zero](https://zero.tidbcloud.com/)
- [Aurora DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)
- [Aurora DSQL Pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/)
- [The AWS MCP Server is now generally available](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)
- [Mastra: Aurora DSQL storage（第三方）](https://mastra.ai/reference/storage/dsql)
- [PlanetScale MCP](https://planetscale.com/docs/mcp-server)
- [PlanetScale pgvector](https://planetscale.com/docs/postgres/extensions/pgvector)
- [PlanetScale Single node](https://planetscale.com/docs/postgres/cluster-configuration/single-node)

Aurora（re:Invent 2026）：

- [AWS News Blog: AWS helps agents do more with your data（2026-12-02）](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/)
- [What's New: database branching for Aurora PostgreSQL (Preview)](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)
- [What's New: data groups for Amazon Aurora (Preview)](https://aws.amazon.com/about-aws/whats-new/2026/12/amazon-aurora-data-groups/)
- [AWS Builder Center: Introducing database branching for Aurora PostgreSQL](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)

子文档：

- [04a · Neon 是不是 Agent Ready](04a-neon.md)
- [04b · TiDB Cloud 是不是 Agent Ready](04b-tidb-cloud.md)
- [04c · Aurora（PostgreSQL / DSQL）是不是 Agent Ready](04c-aurora.md)
- [04d · PlanetScale 是不是 Agent Ready](04d-planetscale.md)
- [04e · PolarDB 是不是 Agent Ready](04e-polardb.md)
- [04f · OceanBase 是不是 Agent Ready](04f-oceanbase.md)
