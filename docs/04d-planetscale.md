# PlanetScale 是不是 Agent Ready Database？

> 最后查证日期: 2026-12-04
>
> 本文是 [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md) 的子文档。沿用 04 第 1 节的 10 项标准（C1–C10，每项 0–3 分）和 4 种 agent 模式（A 编码 Agent、B AI App Builder、C 记忆 / RAG、D 每会话一个临时库），分数可以和 Supabase 23/30、Neon 主分 23/30（含预览 24/30，[04a](04a-neon.md)）、TiDB Cloud（重评前 16/30，以 [04b](04b-tidb-cloud.md) 为准）直接比较。2026-12-04 按统一规则重评：主分只算 GA 功能、C2 按新定义核对、每项标注证据来源（见第 3 节）。
>
> 范围：PlanetScale 托管平台（planetscale.com）的 **Postgres** 和 **Vitess（MySQL 兼容）** 两条产品线，按两套分数分别打分（理由见第 3 节开头）。分片 Postgres 产品 Neki 仍处于 Platform Preview，只在第 1 节简单介绍，不打分。本文所有 PlanetScale 数据来自官方文档、博客、changelog 和 GitHub 上的公开源码，**没有做实测**；需要实测才能确认的地方标"未实测"，查不到官方说法的标"未查证"。

## TL;DR

- **结论：部分是，偏"生产库 + Agent 运维"，不偏"Agent 随手开库"。** 按 04 的标准，PlanetScale Postgres 得 **主分 19/30**，PlanetScale Vitess 得 **主分 16/30**（重评前 17，C2 从 2 降到 1，见第 3 节），都低于 Supabase（23）和 Neon（主分 23）；TiDB Cloud 的分数以 [04b](04b-tidb-cloud.md) 为准（重评前为 16）。计分用到的功能都已 GA，所以没有单独的"含预览"分；全部分项来自文档，本仓库没有实测 PlanetScale。
- **强项是 MCP 的权限模型**：OAuth 授权时可以按组织或按库选"无 / 只读 / 全部"；组织管理员可以全局把 MCP 查询权限压到"只读"或"不能查询"；每次查询现建现删一个临时凭证；Postgres 上读查询用的临时角色**不绕过 RLS**；另有一个不含查询工具的 insights-only 端点。Service token 有过期时间、可限 IP、可按库授予细粒度权限。见 [PlanetScale MCP](https://planetscale.com/docs/mcp-server) 和 [MCP service token](https://planetscale.com/docs/mcp/service-token.md)。
- **短板在分支和成本**：Postgres 分支要么是空库，要么从备份恢复成一个独立集群，**不是 copy-on-write**；也没有 deploy request。Vitess 分支只复制 schema，带数据要开 Data Branching（从最新备份整份恢复），但有 deploy request、gated deploy 和 30 分钟内的 schema revert。两条线都**没有 scale-to-zero、没有免费层**（Hobby 计划 2024-04-08 停止）。托管 MCP 只能查询和看指标，**不能建库或建分支**，这类操作要走 API / CLI。
- **模式 D 成本**（1,000 个会话库 / 月）：只存在 1 小时时，Postgres 约 **$12/月**、Vitess 约 **$39/月**，和 Supabase（约 $38）、Neon（约 $16–18）同一量级；保留 7 天时，Postgres 约 **$1,156/月**、Vitess 约 **$2,321/月**，和 Supabase（约 $2,283）接近，比 Neon（约 $24–41）高两个数量级。原因是 PlanetScale 按"分支存在的时间"计费，闲置不归零（第 7 节）。
- **适合的 agent 模式**：A（编码 Agent 在开发分支上改 schema，Vitess 上走 deploy request + 人工审批）和 C（生产库上的记忆 / RAG，Postgres 有 pgvector + pgvectorscale + TIN BM25 全文检索）。官方的 Agent 功能（MCP、Insights Agent、Skills）主要面向"让 Agent 帮你看懂和优化已有的生产库"。没有查到类似 Neon Agent Plan 或 Supabase for Platforms 的平台计划。

## 1. 定位与历史

- **Vitess 出身**：PlanetScale 2018 年由 Vitess 的共同作者和维护者创立，见 [About us](https://planetscale.com/about)。Vitess 是 YouTube 2010 年为横向扩展 MySQL 做的分片中间件，后来开源并进入 CNCF；PlanetScale 称自己雇用了约 75% 的 Vitess 维护者，见 [Self-managed vs managed Vitess](https://planetscale.com/blog/self-run-vs-managed-vitess-with-planetscale)。
- **免费层的变化**：2024-03-06 起不能再新建 Hobby 库，2024-04-08 Hobby 计划退役，未升级的库被置为休眠，见 [Deprecating the Hobby plan](https://planetscale.com/changelog/deprecating-hobby) 和 [Hobby plan deprecation](https://planetscale.com/changelog/hobby-deprecated)。现在官方明确说**没有免费计划**，所有库都要付费，最便宜的是 $5/月的单节点 Postgres，见 [PlanetScale plans](https://planetscale.com/docs/planetscale-plans.md)。原来的 Scaler Pro 计划改名为 Base。
- **Metal**：2025-03-11 发布，用本地 NVMe 盘代替 EBS 这类网络盘，官方称每个 M- 规格的 I/O 不设上限，见 [Announcing PlanetScale Metal](https://planetscale.com/blog/announcing-metal)。2025-12-15 推出 $50 起的 Postgres Metal 小规格（M-10 到 M-80），见 [$50 Metal for Postgres](https://planetscale.com/blog/50-dollar-planetscale-metal-is-ga-for-postgres)。
- **Postgres**：2025-07-01 宣布，PlanetScale 称跑的是真正的 Postgres，由自研的 Kubernetes operator 管理，见 [Announcing PlanetScale for Postgres](https://planetscale.com/blog/planetscale-for-postgres)；2025-09-22 GA，见 [Postgres GA](https://planetscale.com/changelog/postgres-ga)；2025-12-17 新库默认 Postgres 18，见 [Postgres 18 is now available](https://planetscale.com/blog/postgres-18-is-now-available)。
- **$5 单节点**：2025-10-30 宣布引入 PS-5 规格和非 HA 的单节点模式，理由是之前最便宜的 3 节点 HA 集群要 $30/月，见 [$5 PlanetScale](https://planetscale.com/blog/5-dollar-planetscale)；2025-11-14 对所有客户开放，见 [Single-node GA](https://planetscale.com/changelog/single-node)。单节点只能用网络盘，不能用 Metal，见 [Single node](https://planetscale.com/docs/postgres/cluster-configuration/single-node.md)。
- **Neki**：2025-08-11 宣布的分片 Postgres，见 [Announcing Neki](https://planetscale.com/blog/announcing-neki)；2026-09-10 进入 Platform Preview，见 [Introducing Neki](https://planetscale.com/blog/introducing-neki)。Neki 没有单节点配置，每个分片都是 1 主 2 从，见 [pricing.md](https://planetscale.com/pricing.md)。和 agent 关系不大，本文不打分。
- **Agent 相关时间线**：2025-04-11 第一次在 CLI 里提供本地 MCP（只读），见 [Model Context Protocol support](https://planetscale.com/changelog/mcp)；2026-01-29 改为托管、OAuth 认证的 MCP，见 [Introducing the PlanetScale MCP server](https://planetscale.com/blog/introducing-planetscale-mcp-server)；2026-04-02 增加 insights-only 端点，见 [Insights-only MCP server](https://planetscale.com/changelog/insights-only-mcp-server)；2026-08-14 支持 service token 认证，见 [MCP service token auth](https://planetscale.com/changelog/mcp-service-token-auth)；2026-11-05 MCP 换平台并改用 4 个固定出口 IP，见 [Dedicated egress IPs](https://planetscale.com/changelog/mcp-server-dedicated-egress-ips)。本地 `pscale mcp` 已移除，见 [MCP 文档](https://planetscale.com/docs/mcp-server)。

**定位一句话**：PlanetScale 卖的是"高性能、高可用的生产关系库"（Metal、3 AZ、分片、无停机 schema 变更），Agent 功能是围绕已有生产库的运维和优化来做的。这和 Neon / Supabase 把"Agent 批量开库"当成核心场景不同。

## 2. 架构

PlanetScale Postgres 是 **shared-nothing** 的主从架构：每个生产分支是 1 个主库 + 2 个副本，分布在 3 个可用区，用 Postgres 自带的流复制同步，提交至少要一个副本确认；集群跑在 Kubernetes 上，由自研 operator 负责故障切换、备份和扩缩；连接走 5432 直连或 6432 PgBouncer，强制 TLS。见 [PlanetScale Postgres architecture](https://planetscale.com/docs/postgres/postgres-architecture.md)。存储可选 EBS（最多 64 TB，可自动扩容）或 Metal 本地 NVMe（容量随规格固定）。

**每个分支都是一个独立集群**，单独计费、单独存储，分支之间不复制数据，见 [Postgres pricing](https://planetscale.com/docs/postgres/pricing.md) 和 [Branching](https://planetscale.com/docs/postgres/branching.md)。这一点决定了它在 C2、C3 上的得分。

Vitess 版本在 MySQL 前面加了 VTGate（路由 / 连接池）和 VTTablet，支持横向分片；对 agent 来说关键差异在 schema 变更流程（deploy request、online DDL、revert），见第 4 节。

```mermaid
flowchart LR
    subgraph Agent["Agent 侧"]
      A1["Claude / Cursor / Codex<br/>（OAuth）"]
      A2["CI / 无头 Agent<br/>（service token）"]
    end
    subgraph CP["PlanetScale 控制平面"]
      MCP["托管 MCP<br/>mcp.pscale.dev<br/>4 个固定出口 IP"]
      API["PlanetScale API / pscale CLI<br/>建库、建分支、deploy request"]
      INS["Insights<br/>全部查询 + source=planetscale-mcp 标记"]
    end
    subgraph DB["一个 database"]
      P["生产分支 main<br/>1 主 + 2 从，3 AZ<br/>（或 $5 单节点）"]
      D1["开发分支 PS-DEV<br/>独立集群，单节点"]
      D2["从备份恢复的分支<br/>独立集群，带数据"]
      BK[("备份<br/>每 12 小时 + WAL")]
    end
    A1 --> MCP
    A2 --> MCP
    A2 --> API
    MCP -- "每次查询：建临时凭证 → 执行 → 删除" --> P
    MCP -- "同上" --> D1
    MCP -. "只读：指标 / schema / Insights" .-> INS
    API -- "建空分支（Postgres）<br/>或复制 schema（Vitess）" --> D1
    P --> BK
    BK -- "整份恢复" --> D2
    P -. "查询遥测" .-> INS
```

## 3. 逐项评分

**为什么分开打分**：Postgres 和 Vitess 在 4 个对 agent 有影响的方面差别很大。

| 方面 | Postgres | Vitess |
|---|---|---|
| 分支 | 新分支是空库（不带 schema），或从备份恢复；没有 deploy request，改动要手工在生产上再做一遍 | 新分支自动复制 schema；Data Branching 可带数据；deploy request + 30 分钟 revert |
| 向量 | pgvector 0.8.5 + pgvectorscale 0.9.0 | 自研 MySQL 向量类型和 SPANN 索引，按分支开启，开启需 30–60 分钟且不可回退 |
| 数据层权限 | Postgres 角色 + RLS，角色可设 TTL | 只有 reader / writer / readwriter / admin 四种密码角色，没有 RLS |
| 最低价 | 单节点 $5/月；开发分支 $5/月（按毫秒计） | 生产 HA 最低 PS-10 $39/月；开发分支按小时计，每库每月含约 1,440 小时 |

来源：[Postgres branching](https://planetscale.com/docs/postgres/branching.md)、[Vitess branching](https://planetscale.com/docs/vitess/schema-changes/branching.md)、[Postgres extensions](https://planetscale.com/docs/postgres/extensions.md)、[Vitess vectors](https://planetscale.com/docs/vitess/vectors.md)、[Password roles](https://planetscale.com/docs/vitess/security/password-roles.md)、[PlanetScale plans](https://planetscale.com/docs/planetscale-plans.md)、[pricing.md](https://planetscale.com/pricing.md)。MCP 两边相同（两边都标注 "Available for Vitess and Postgres"）。

**评分规则（2026-12-04 重评）**：主分只算 GA 功能，preview / beta 功能另算"含预览"分；C2 = 2 要求"快速 API 供给 + 某种分支（仅结构 / 空库 / 完整副本）"，没有 copy-on-write 也没有已证实的快速供给时 C2 ≤ 1；每行标注证据来源（**实测** = 本仓库实验测过，**文档** = 只看了厂商文档）。

**功能状态查证（2026-12-04）**：计分用到的功能都是 GA。Postgres 本身 2025-09-22 GA（[Postgres GA](https://planetscale.com/changelog/postgres-ga)）；TIN 发布时即为 GA（[Introducing TIN](https://planetscale.com/blog/introducing-tin)）；Vitess 向量 2025-03-25 GA（[Vectors GA](https://planetscale.com/blog/announcing-planetscale-vectors-ga)）；托管 MCP、service token、Data Branching、deploy request、safe migrations、Traffic Control（Postgres 计划内含，见 [plans](https://planetscale.com/docs/planetscale-plans.md)）、审计日志、认证尝试导出、pg_cron 的文档页都没有 beta / preview 标记。处于预览的只有不计分的功能：库级休眠（beta，见 [Database sleeping](https://planetscale.com/docs/plans/database-sleeping.md)）、Stripe Projects（developer preview，见 [Stripe Projects](https://planetscale.com/docs/connect/stripe-projects.md)）、create_branch API 里的多区域 ARN 参数（Beta），以及 Neki（Platform Preview）。所以两条产品线的"含预览"分与主分相同。

| # | 标准 | PS Postgres | PS Vitess | Supabase（04） | Neon 主分（04a） | TiDB Cloud（04b，重评前） | 证据 | 一句话理由 |
|---|---|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **2** | **2** | 3 | 3 | 2 | 文档 | 托管 MCP（OAuth / service token）+ 完整 API + CLI + Terraform；但 MCP 只有查询、Insights、指标、账单类工具，不能建库、建分支、开 deploy request |
| C2 | 快速临时供给与分支 | **1** | **1**（原 2） | 2 | 3 | 3 | 文档 | 两边的分支都不是 CoW：Postgres 分支是空库或从备份整份恢复的独立集群；Vitess 分支复制 schema，带数据要走 Data Branching（从最新备份整份恢复）。官方没有给出建库 / 建分支耗时（未查证），API 要轮询到 `ready`，所以"快速供给"不能计入，按新定义两边都是 1。Vitess 的 deploy request 和 30 分钟 revert 是 schema 变更护栏，算在 C6 |
| C3 | 成本模型 | **1** | **1** | 1 | 3 | 3 | 文档 | 无 scale-to-zero（库级手动休眠是 beta，不计分）、无免费层；Postgres 开发分支 $5/月按毫秒计，Vitess 开发分支每库含约 1,440 小时 / 月，但生产分支最低 $39 |
| C4 | 关系 + 向量 + 全文 | **3** | **2** | 3 | 3 | 2 | 文档 | Postgres：pgvector + pgvectorscale + TIN（BM25、短语、邻近）+ pg_trgm；Vitess：自研向量索引，全文检索文档未写（未查证） |
| C5 | 细粒度最小权限 | **3** | **2** | 2 | 2 | 1 | 文档 | OAuth 按库选无 / 只读 / 全部；组织级 MCP 查询开关；每次查询临时凭证；service token 有 TTL、IP 限制、按库授权；Postgres 角色可设 TTL，MCP 读角色不绕过 RLS。Vitess 没有行级权限 |
| C6 | 护栏 | **2** | **2** | 2 | 2 | 1 | 文档 | 读查询由数据库角色强制只读；写工具在服务端拦截 TRUNCATE 和无 WHERE 的 UPDATE / DELETE；DDL 确认只是让模型自己设一个参数；删除保护、双管理员删除；Vitess 有 safe migrations + 部署审批，Postgres 有 Traffic Control 和 pg_strict；未见针对提示注入的结果包装 |
| C7 | 可观测与审计 | **2** | **2** | 2 | 1 | 1 | 文档 | 组织审计日志（含 service token、密码、分支、角色事件）+ Insights 记录全部查询并标出 MCP 来源 + 7 天日志 + 认证尝试导出；没有 pgaudit / SQL 级审计 |
| C8 | 实时 / 事件 | **1** | **1** | 3 | 1 | 1 | 文档 | Postgres 支持逻辑复制 / CDC（wal2json）；Vitess 有 Debezium / Airbyte 连接器；平台 webhook 只覆盖运维事件，没有表变更推送 |
| C9 | 队列 / 定时 | **1** | **0** | 2 | 2 | 0 | 文档 | Postgres 有 pg_cron，无队列、无函数；Vitess 不支持存储过程、触发器和 EVENT |
| C10 | LLM 友好 | **3** | **3** | 3 | 3 | 2 | 文档 | 每页 `.md` + llms.txt、`pscale agent-guide --format json`、Skills、Claude / Codex / VS Code 插件、MCP 文档搜索与 schema 工具、可用 SQL 查询的公开价格表 |
| | **合计（主分）** | **19 / 30** | **16 / 30** | 23 / 30 | 23 / 30（含预览 24） | 16 / 30 | | 含预览分与主分相同 |

实测项 0 个，文档项 10 个（Postgres、Vitess 各 10 项，全部为文档）。

**与上一版的差异**：只有 Vitess 的 C2 变了（2 → 1）。旧版给 2 分的依据是"自动复制 schema + Data Branching + deploy request"，但新定义要求 2 分必须有快速 API 供给，而 PlanetScale 官方没有给出建分支或备份恢复的耗时（未查证），带数据的分支又是从备份整份恢复；deploy request 和 revert 属于 C6 护栏，已在 C6 计分。Postgres 的 C2 按新定义核对后仍是 1。如果以后实测证明建分支是秒级，两条产品线的 C2 都应回到 2（Postgres 有空库分支，Vitess 有仅结构分支）。Neon 一列按 [04a](04a-neon.md#3-逐项评分) 重评后的主分更新（C8 2 → 1）。Supabase 和 TiDB Cloud 两列取自 [04 第 2 节](04-agent-ready.md#2-supabase-逐项评分)和 [04b 第 2 节](04b-tidb-cloud.md#2-逐项评分)的重评前数值，以各自文档为准。

### C1 Agent 可操作接口：Postgres 2 分，Vitess 2 分

- **托管 MCP**：`https://mcp.pscale.dev/mcp/planetscale`，HTTP 传输，默认 OAuth；CI 和无头 Agent 可以用 service token 作 Bearer。已是 Claude 连接器目录里的连接器，另有 Claude Code 插件、Claude Managed Agents、Cursor、VS Code、Codex、Gemini CLI、Notion 等接法。见 [PlanetScale MCP](https://planetscale.com/docs/mcp-server)。
- **工具清单**（文档列出 38 个）：列组织 / 库 / 分支、读 schema、`execute_read_query`、`execute_write_query`、Insights、schema 建议、查询错误、Postgres 日志、query tags、分支指标、活跃连接、备份状态、Insights Agent 的启动 / 取消 / 调度、发票与支付方式、文档搜索、反馈。同一文档。**没有建库、建分支、删分支、开 / 部署 deploy request 的工具**。
- **API / CLI**：API 能建删库和分支、建连接密码、全流程操作 deploy request，见 [PlanetScale API and OAuth applications](https://planetscale.com/docs/api/planetscale-api-oauth-applications.md)；API 不直接读写数据，数据要走驱动或 MCP。CLI 为 Agent 提供 `pscale agent-guide --format json`、`pscale auth check --format json`，自动化时要求加 `--format json`，见 [Agent setup prompt](https://planetscale.com/docs/agent-setup/prompt.md)。另有 [Terraform provider](https://planetscale.com/docs/terraform.md)。
- **开源情况**：[planetscale/mcp-server](https://github.com/planetscale/mcp-server)（Apache-2.0）只包含部分手写工具，README 说其余工具由 OpenAPI 生成、不在仓库里。
- **扣分点**：04 的 3 分要求"MCP、API、CLI 三者能力对齐"。PlanetScale 的 MCP 定位是"看懂和查询已有库"，供给类操作必须由 Agent 另外调 API / CLI，所以给 2 分。

### C2 快速临时供给与分支：Postgres 1 分，Vitess 1 分（重评前 2 分）

细节见第 4 节。按新定义的核对：没有 copy-on-write，所以最高 2 分；2 分还要求快速 API 供给，而 PlanetScale 文档没有给出建库、建分支或备份恢复的耗时，只要求建完后轮询到 `ready`（**未查证**，**未实测**），按规则不能计入。剩下的情况是"只有整份复制 / 恢复的带数据分支、没有已证实的快速供给"，两边都是 1 分。Vitess 的 deploy request、审批和 30 分钟 revert 是 schema 变更护栏，在 C6 计分，不再重复算在 C2。要点：

- **Postgres**：从 Branches 页或 API 建的分支是**完全空的库**，不复制 schema 也不复制数据；要带数据只能从备份恢复，恢复出来的是一个独立集群，规格默认继承父分支。没有 deploy request，开发分支上验证过的 DDL 要手工在生产上再执行一次。见 [Postgres branching](https://planetscale.com/docs/postgres/branching.md) 和 [create_branch API](https://planetscale.com/docs/api/reference/create_branch.md)。
- **Vitess**：新开发分支自动复制父分支 schema；开启 Data Branching 后可以选"从最新备份"带上数据；schema 变更走 deploy request，可要求管理员审批、可 gated（手动切换），部署后 30 分钟内可 revert 且保留期间写入的数据。见 [Vitess branching](https://planetscale.com/docs/vitess/schema-changes/branching.md)、[Data Branching](https://planetscale.com/docs/vitess/schema-changes/data-branching.md) 和 [Deploy requests](https://planetscale.com/docs/vitess/schema-changes/deploy-requests.md)。
- **两边都没有**：copy-on-write、按时间点的轻量快照 / 检查点、"reset from parent"、分支 TTL。分支创建和备份恢复的实际耗时官方没给数字（**未查证**，**未实测**）。API 文档要求建完后轮询 `get_branch` 直到 `ready`，见 [create_branch](https://planetscale.com/docs/api/reference/create_branch.md)。
- **数量**：Postgres 每库默认最多 100 个开发分支，可调到 5,000，更多要找支持，见 [Postgres branching](https://planetscale.com/docs/postgres/branching.md)。Vitess 的分支上限文档未写（**未查证**）。
- **免注册开库**：没有类似 TiDB Cloud Zero 或 Claimable Neon 的无账号开库方式。可以通过 Stripe Projects CLI（开发者预览）一条命令开 Postgres / MySQL 库，凭证以 Agent 可读的格式返回，见 [Stripe Projects](https://planetscale.com/docs/connect/stripe-projects.md)；也可以从 Cloudflare 控制台开库并由 Cloudflare 计费，见 [Cloudflare](https://planetscale.com/docs/connect/cloudflare.md)。两者都要有账号和付款方式。

### C3 成本模型：Postgres 1 分，Vitess 1 分

- **没有免费层**，见 [PlanetScale plans](https://planetscale.com/docs/planetscale-plans.md)。
- **Postgres**：每个分支是一个集群，按规格按毫秒计费；单节点 PS-5 $5/月，3 节点 HA 的 PS-5 $15/月（us-east-1，AWS），见 [pricing.md](https://planetscale.com/pricing.md)。开发分支 `PS-DEV` 每个 $5/月、按运行时间计费，每个集群含 10 GB 存储，开发分支含 10 GB 出流量，见 [plans](https://planetscale.com/docs/planetscale-plans.md) 和 [Postgres pricing](https://planetscale.com/docs/postgres/pricing.md)。
- **Vitess**：生产分支最低 PS-10 $39/月（3 节点），没有单节点，见 [pricing.md](https://planetscale.com/pricing.md)。开发分支按运行时间计费，每库每月含"当月小时数 × 2"（30 天月份为 1,440 小时），超出部分约 $0.014/小时，见 [plans](https://planetscale.com/docs/planetscale-plans.md)。注意：从**生产分支**做 Data Branching 时，新分支按生产分支同规格计费，并带 2 个副本的存储费，同一页 FAQ 举例 PS-80 + 100 GB 约 $314/月，见 [Data Branching](https://planetscale.com/docs/vitess/schema-changes/data-branching.md)。
- **Scale-to-zero**：没有自动归零。Postgres 有一个 beta 的手动"休眠整个库"功能（设置页或 API），休眠前要求每个分支都有成功的定时备份，唤醒时从最新备份 + 归档的写入恢复，见 [Database sleeping](https://planetscale.com/docs/plans/database-sleeping.md)。休眠期间是否计费，文档没写（**未查证**）。
- **对 Agent 友好的一点**：价格是公开的、可以用 SQL 查的 `planetscale_prices` 表，也有专门给 Agent 读的 [pricing.md](https://planetscale.com/pricing.md)，见 [Postgres pricing](https://planetscale.com/docs/postgres/pricing.md)。MCP 有 `list_cluster_sizes`（带单价）和按分支拆分的发票明细工具。
- 结论：比 Supabase 便宜（$5 起，不是 $10 起），但和 Supabase 一样按"实例存在的时间"计费，闲置照付，所以同为 1 分。

### C4 关系 + 向量 + 全文：Postgres 3 分，Vitess 2 分

- **Postgres 向量**：pgvector 0.8.5（HNSW、IVFFlat）和 pgvectorscale 0.9.0，PG 17 / 18 都有，安装需要有超级用户权限的角色，不需要重启，见 [Extensions](https://planetscale.com/docs/postgres/extensions.md) 和 [pgvector](https://planetscale.com/docs/postgres/extensions/pgvector.md)。
- **Postgres 全文**：PlanetScale 自研的 **TIN** 扩展（1.0.4），提供 BM25 排序、top-k、短语、邻近（`NEAR/5`）、span、模糊、通配、高亮和精确计数，查询语言叫 TINQL；官方称比 ParadeDB `pg_search` 和 `pg_textsearch` 快（厂商自测），并给了一个本地 / CI 用的兼容扩展 Lead。混合检索的写法是 TIN 和 pgvector 各查一次、在应用里合并结果，没有内置 RRF 函数。见 [TIN](https://planetscale.com/docs/postgres/search.md)。另有标准 Postgres 全文和 pg_trgm。
- **中文**：TIN 的默认分词器按 Unicode 词边界切分，可选空格分词和 Snowball 词干，见 [TIN indexes](https://planetscale.com/docs/postgres/search/reference/indexes.md)。文档没有提到中文 / CJK 分词（**未查证**）。按 [04 实验 3](04-agent-ready.md#c4-关系--向量--全文3-分)的经验，中文全文是 Postgres 系产品的共同短板，TIN 的中文召回率**未实测**。
- **Vitess 向量**：PlanetScale 在自己的 MySQL 版本里加了 `VECTOR` 类型、`DISTANCE()` 函数和 SPANN 向量索引，支持量化和带 `WHERE` 的过滤查询。限制：按分支开启，升级需要 30–60 分钟，开启后不能降回原 MySQL 版本；默认占用一半 InnoDB buffer pool；索引磁盘占用约为原始向量列的 3–4 倍；文档多处请用户反馈问题。见 [Vitess vectors](https://planetscale.com/docs/vitess/vectors.md)。
- **Vitess 全文**：MySQL 兼容性页没有把 `FULLTEXT` 列为不支持，但也没有专门的全文检索文档（**未查证**），见 [MySQL compatibility](https://planetscale.com/docs/vitess/troubleshooting/mysql-compatibility.md)。所以给 2 分。

### C5 细粒度最小权限：Postgres 3 分，Vitess 2 分

- **MCP OAuth 作用域**：授权页可以按组织或按单个库选"无 / 只读 / 全部"；活跃连接、备份、账单邮箱各有单独权限；生产分支上的活跃连接还要单独的生产权限；支付方式单独分"无 / 只读 / 全部"。见 [MCP 文档的 Scopes and permissions](https://planetscale.com/docs/mcp-server)。
- **组织级开关**：管理员可以在组织设置里把 **MCP query access** 设为"不能查询""只读"或"读写"（默认读写）。它只影响之后的新授权，已授权的客户端要撤销才生效；不影响 schema、Insights、账单类工具；**不限制 service token**。同一文档。
- **Service token**：权限分组织级和库级，可以只授某一个库；CLI 创建时 `--ttl` 必填，控制台默认 30 天过期；可以用 `--cidrs` 限定来源 IP。见 [Service tokens](https://planetscale.com/docs/cli/service-tokens.md)。MCP 文档给了最小权限清单：只读元数据只要 `read_organization`、`read_database`、`read_branch`；读查询再加 `connect_production_read_only_branch` 和对应的删除密码权限；**不要**授予 `connect_production_branch`，因为它能在生产上建可写凭证。见 [MCP service token](https://planetscale.com/docs/mcp/service-token.md)。
- **临时凭证**：MCP 每次查询现建一个短期凭证，执行完立即删除，见 [MCP 文档](https://planetscale.com/docs/mcp-server)。Vitess 上这个短期密码只接受来自 MCP 4 个出口 IP 的连接；Postgres 开了 IP 限制时要把 4 个 IP 加进去。同一文档。
- **数据层（Postgres）**：MCP 读查询用一个只有 `pg_read_all_data` 的临时角色，**不绕过 RLS**；查到 0 行时会检查 RLS 并返回 `postgres_rls_active` 警告。同一文档。这和本仓库[场景 01](../scenarios/01-oss-intel-agent/README.md) 里 Supabase 托管 MCP 的只读用户绕过 RLS 的情况相反。自建角色可以继承指定的预置角色并设 TTL（例如 `pscale role create ... --inherited-roles pg_read_all_data --ttl 24h`），见 [Postgres roles](https://planetscale.com/docs/postgres/connecting/roles.md)。注意默认的 `postgres` 角色带 `BYPASSRLS`，不要交给 Agent。
- **数据层（Vitess）**：Vitess 不支持 MySQL 的 `CREATE USER` 和授权语句，只能用 reader / writer / readwriter / admin 四种密码角色，没有表级或行级授权，见 [Password roles](https://planetscale.com/docs/vitess/security/password-roles.md) 和 [MySQL compatibility](https://planetscale.com/docs/vitess/troubleshooting/mysql-compatibility.md)。所以 Vitess 给 2 分。
- **组织角色**：Organization Administrator / Analyst / Member、库级 Database Administrator，以及自定义角色，见 [Access control](https://planetscale.com/docs/security/access-control.md)。Analyst 只能对生产分支做只读操作，适合给只读 Agent 的人类账号。

### C6 护栏：Postgres 2 分，Vitess 2 分

- **服务端强制的部分**：读工具用只读数据库角色执行，写操作会被数据库拒绝；写工具在执行前拦截 `TRUNCATE`，以及没有 `WHERE` 的 `UPDATE` / `DELETE`；查询最长 50 秒。见 [MCP 文档的 Write query safeguards](https://planetscale.com/docs/mcp-server) 和公开源码 [execute-write-query.ts](https://github.com/planetscale/mcp-server/blob/main/src/tools/execute-write-query.ts)。
- **不是服务端强制的部分**：DDL 和带 `WHERE` 的 `DELETE` 的"人工确认"，实现方式是工具先返回一段要求模型去问用户的文字，模型再带上 `confirm_destructive: true` 重新调用；服务器无法验证用户是否真的同意过，见源码 [query-validator.ts](https://github.com/planetscale/mcp-server/blob/main/src/lib/query-validator.ts)。这比 Supabase 的 elicitation（由客户端弹确认框）弱。另外，从公开源码看，校验是按语句开头的字符串判断，不是 SQL 解析器（按公开源码判断，托管版本是否相同**未查证**，**未实测**）。
- **提示注入**：公开源码和文档里没有找到对查询结果做"不可信数据"包装的处理（**未查证**）。官方警告是：给 LLM 生产库写权限要谨慎，执行前要审查查询，见 [MCP 文档](https://planetscale.com/docs/mcp-server)。
- **insights-only 端点**：`https://mcp.pscale.dev/mcp/planetscale-insights-only` 去掉了查询执行、账单、反馈工具，以及启动 / 取消 / 调度 Insights Agent 的工具，同一文档。它是"只让 Agent 看性能数据、不碰数据行"的最简单办法。
- **平台层**：删除保护（库和分支删除前要先关保护）、删除库需要两个管理员同意，见 [Deletion protection](https://planetscale.com/docs/security/deletion-protection.md) 和 [Require multiple administrators](https://planetscale.com/docs/security/multiple-admins-required-for-deletion.md)。只有组织管理员和库管理员能删 Postgres 生产分支，见 [Postgres branching](https://planetscale.com/docs/postgres/branching.md)。
- **Postgres 专有**：`pg_strict` 扩展默认安装且不能关闭，在数据库层拦截无 `WHERE` 的 `UPDATE` / `DELETE`，见 [Extensions](https://planetscale.com/docs/postgres/extensions.md)；Database Traffic Control 可以按 query tag 给某类查询设资源预算，可用来限制 Agent 的查询，见 [Traffic Control](https://planetscale.com/docs/postgres/traffic-control.md)。
- **Vitess 专有**：开启 safe migrations 的分支直接拒绝 DDL，schema 变更只能走 deploy request；可以要求管理员审批；审批后若改动又变了，审批自动作废；service token 不能审批自己建的 deploy request，人也不能审批自己建的 token 发起的 deploy request。见 [Vitess branching](https://planetscale.com/docs/vitess/schema-changes/branching.md)、[Deploy requests](https://planetscale.com/docs/vitess/schema-changes/deploy-requests.md) 和 [Service tokens](https://planetscale.com/docs/cli/service-tokens.md)。这让 Vitess 在"schema 变更必须有人批准"上接近 3 分，但数据层破坏性操作（带 WHERE 的 DELETE）的确认仍靠模型自觉，所以也给 2 分。

### C7 可观测与审计：Postgres 2 分，Vitess 2 分

- **组织审计日志**：只有组织管理员能看，可按操作者和动作过滤；记录 access token / service token 的创建、删除和泄露检测，分支创建 / 删除 / 改规格 / 开启向量，连接密码创建 / 删除 / 泄露，Postgres 角色创建 / 删除，deploy request（Vitess）等，见 [Audit log](https://planetscale.com/docs/security/audit-log.md)；也能用 API `list_audit_logs` 拉取。保留期：审计日志页写 Base 和 Enterprise 都是 15 天，计划对比表写 6 个月，两处不一致（**未查证**以哪个为准），见 [Audit log](https://planetscale.com/docs/security/audit-log.md) 和 [PlanetScale plans](https://planetscale.com/docs/planetscale-plans.md)。
- **查询层**：Insights 记录所有活跃查询，保留 7 天；MCP 发出的每条查询都带 `source=planetscale-mcp` 注释，可以在 Insights 里筛出来，见 [MCP 文档](https://planetscale.com/docs/mcp-server) 和 [plans](https://planetscale.com/docs/planetscale-plans.md)。Postgres 日志保留 7 天，含连接和认证日志，见 [Postgres architecture](https://planetscale.com/docs/postgres/postgres-architecture.md)；还可以导出所有认证尝试（真实客户端 IP、使用的凭证、允许或拒绝），见 [Authentication attempts](https://planetscale.com/docs/postgres/monitoring/authentication-attempts.md)。
- **Agent 可用**：MCP 的 `get_insights`、`list_query_error_patterns`、`get_postgres_logs`、`get_branch_metrics`、`list_live_connections`，见 [MCP 文档](https://planetscale.com/docs/mcp-server)。
- **缺的**：扩展列表里没有 pgaudit，见 [Extensions](https://planetscale.com/docs/postgres/extensions.md)；Insights 是按查询指纹聚合的性能数据，不是逐条、带操作者的 SQL 审计。审计日志事件表里没有"MCP 工具调用"这一类（**未查证**是否另有记录）。

### C8 实时 / 事件：Postgres 1 分，Vitess 1 分

- **Postgres**：支持逻辑复制，可以接 Debezium、Artie 等 CDC 工具，扩展里有 wal2json；官方提醒生产环境要配 `sync_replication_slots` 等参数，否则故障切换后 CDC 需要人工恢复，见 [Logical replication and CDC](https://planetscale.com/docs/postgres/integrations/logical-cdc.md)。扩展里还有 `tcn`（表变更通知），见 [Extensions](https://planetscale.com/docs/postgres/extensions.md)。没有托管的 Realtime / 订阅服务。
- **Vitess**：不支持把 binlog 复制到外部库，见 [MySQL compatibility](https://planetscale.com/docs/vitess/troubleshooting/mysql-compatibility.md)；GitHub 上有官方的 [Debezium connector](https://github.com/planetscale/debezium-connector-planetscale) 和 [Airbyte source](https://github.com/planetscale/airbyte-source)。
- **平台 webhook**：只覆盖分支就绪、异常、schema 建议、备份、维护、deploy request 状态等运维事件，没有"表数据变更"事件，见 [Webhook events](https://planetscale.com/docs/api/webhook-events.md)。这些事件对运维型 Agent（例如 Grok Bot 跟踪数据库事件）有用，但不能驱动应用层的 Agent。

### C9 队列 / 定时：Postgres 1 分，Vitess 0 分

- **Postgres**：pg_cron 1.6.7 可用，需要在控制台开启并重启，见 [Extensions](https://planetscale.com/docs/postgres/extensions.md) 和 [pg_cron](https://planetscale.com/docs/postgres/extensions/pg_cron.md)。扩展列表里没有 pgmq；平台没有函数 / 计算服务。
- **Vitess**：不支持存储过程、函数、触发器和 `EVENT`，见 [MySQL compatibility](https://planetscale.com/docs/vitess/troubleshooting/mysql-compatibility.md)。队列、定时、长任务全部要放在外部。

### C10 LLM 友好：Postgres 3 分，Vitess 3 分

- 每页文档都有 `.md` 版本，总索引 [llms.txt](https://planetscale.com/docs/llms.txt) 再按 Vitess / Postgres / API 分成子索引。
- [planetscale/skills](https://github.com/planetscale/skills)：只读评估、安全审查、Insights 分析、schema 建议、Traffic Control、变更闸门等操作流程，带一个 Class A–E 的风险分级模型；另有面向 MySQL / Vitess 查询模式的 [database-skills](https://database-skills.com/)。见 [AI-enhanced development](https://planetscale.com/docs/ai-tooling.md)。
- 插件：[Claude Code 插件](https://github.com/planetscale/claude-plugin)，GitHub 上另有 [Codex 插件](https://github.com/planetscale/codex-plugin) 和 [VS Code agent 插件](https://github.com/planetscale/vscode-agent-plugin)。
- [Agent setup prompt](https://planetscale.com/docs/agent-setup/prompt.md) 是一份直接写给 Agent 的安装说明，还列出了 service token 下注定失败、不要重试的命令和替代命令。
- MCP 有 `search_documentation`、`get_branch_schema`，以及让 Agent 向 PlanetScale 反馈文档缺口的 `submit_feedback` / `ask_question`，见 [MCP 文档](https://planetscale.com/docs/mcp-server)。

## 4. 分支深入

### 4.1 Postgres、Vitess 和 copy-on-write 的对比

| 问题 | PS Postgres | PS Vitess | Neon（对照） |
|---|---|---|---|
| 新分支默认带什么 | 什么都不带，空库 | 父分支的 schema，不带数据 | schema + 数据 |
| 怎么带数据 | 从备份恢复成新分支（API 传 `backup_id` + `cluster_size`）；也可按时间点恢复 | 开 Data Branching，选"从最新备份" | 默认就带 |
| 实现 | 新集群 + 整份恢复（独立存储） | 新集群 + 整份恢复（独立存储） | copy-on-write，元数据操作 |
| 存储成本 | 每个分支按自己的磁盘计费，"生产 + 开发"都要付 | 同左；开发分支存储 $0.50/GB | 只为改动的页付费 |
| 合并 schema 回生产 | 没有自动方式，手工在生产上再跑一遍 DDL | deploy request（diff、lint、审批、排队、online DDL） | 无 deploy request |
| 回滚 | 从备份 / PITR 恢复到新分支 | 部署后 30 分钟内 revert，保留期间写入的数据 | 即时恢复、快照、reset |
| 速度 | 官方未给数字（未查证） | 官方未给数字（未查证） | 官方称秒级 |
| 能否选表 / 脱敏 | 不能（文档未提） | 不能，整库带过去 | 仅结构分支、脱敏分支（beta） |

来源：[Postgres branching](https://planetscale.com/docs/postgres/branching.md)、[create_branch](https://planetscale.com/docs/api/reference/create_branch.md)、[Development environments](https://planetscale.com/docs/postgres/development-environments.md)、[Vitess branching](https://planetscale.com/docs/vitess/schema-changes/branching.md)、[Data Branching](https://planetscale.com/docs/vitess/schema-changes/data-branching.md)、[Deploy requests](https://planetscale.com/docs/vitess/schema-changes/deploy-requests.md)、[plans](https://planetscale.com/docs/planetscale-plans.md)；Neon 一栏见 [04a 第 4 节](04a-neon.md#4-分支深入)。

**结论：PlanetScale 的分支是"复制"，不是 copy-on-write。** 按 [04 的 CoW 小节](04-agent-ready.md#什么是-copy-on-write写时复制)的定义，CoW 分支建立时不复制数据页，只为改过的页付存储；PlanetScale 的每个分支都是一个独立集群，带数据的分支是从备份整份恢复出来的，耗时和存储都随数据量增长。官方自己的开发环境文档也提醒，从备份建分支会把生产数据复制到开发环境，带来安全风险，存储也要单独付费，见 [Development environments](https://planetscale.com/docs/postgres/development-environments.md)。Postgres 恢复出来的分支保留原表的属主，迁移要用属主角色运行，见 [create_branch](https://planetscale.com/docs/api/reference/create_branch.md)。

### 4.2 Vitess 的 deploy request 流程（给 Agent 的"schema 变更护栏"）

```mermaid
sequenceDiagram
    participant A as 编码 Agent（service token）
    participant API as PlanetScale API / pscale
    participant Dev as 开发分支（复制了 schema）
    participant H as 人类管理员
    participant Prod as 生产分支（safe migrations 开启）
    A->>API: pscale branch create db feat-x
    API-->>Dev: 复制 schema（不带数据）
    A->>Dev: ALTER TABLE ...（开发分支允许直接 DDL）
    A->>API: pscale deploy-request create db feat-x
    API-->>A: schema diff + lint（例如缺唯一键会被拦）
    Note over A,H: 开启"需要管理员审批"后，<br/>token 不能审批自己的 deploy request
    H->>API: 审批
    A->>API: deploy（可选 gated：等人手动 Apply）
    API->>Prod: online DDL，不锁表
    alt 30 分钟内发现问题
      H->>API: Revert changes
      API->>Prod: 恢复旧 schema，保留期间写入的数据
    end
```

要点（来源 [Deploy requests](https://planetscale.com/docs/vitess/schema-changes/deploy-requests.md)）：

- 部署后 **30 分钟内**可以 revert；之后变更变为永久。
- revert 时，新加的表或列里写入的数据会丢；放宽类型（如 `VARCHAR(10)` → `VARCHAR(50)`）后又写入了更长数据时，revert 会失败，以免截断数据。
- 用 MySQL `ALGORITHM=INSTANT` 的"即时部署"更快，但**不能 revert**，还会终止持有该表锁的查询。给 Agent 用时应禁止即时部署。
- 改动审批后又被修改，审批自动作废，`planetscale-bot` 会在 deploy request 上列出改动。

这是这几家里唯一"Agent 改生产 schema 必须经过一个服务端流程（diff、lint、审批、可撤销）"的方案，对模式 A 很有价值。Insights Agent 在 Vitess 上也会自动建 `insights-agent-<run ID>` 开发分支并开 deploy request，见 [Insights Agent](https://planetscale.com/docs/insights-agent.md)。Postgres 上没有这一套，Insights Agent 只在 PR 里放迁移文件。

### 4.3 费用与上限

| 项目 | Postgres | Vitess |
|---|---|---|
| 开发分支单价 | `PS-DEV` $5/月，按毫秒折算（约 $0.0068/小时） | 约 $0.014/小时（$10 ÷ 当月小时数） |
| 每库包含 | 无 | 每月"当月小时数 × 2"开发分支小时（30 天月份 1,440 小时） |
| 每库开发分支上限 | 默认 100，可调 1–5,000 | 未查证 |
| 带数据分支 | 继承父分支规格；从生产备份恢复的分支费用随所选规格 | 从开发分支 seed：开发小时 + 存储；从生产分支 seed：按生产规格 + 3 份存储计费 |

来源：[PlanetScale plans](https://planetscale.com/docs/planetscale-plans.md)、[Postgres branching](https://planetscale.com/docs/postgres/branching.md)、[Data Branching](https://planetscale.com/docs/vitess/schema-changes/data-branching.md)。

## 5. MCP 与权限模型

### 5.1 四层权限

```mermaid
flowchart TB
  L1["组织设置：MCP query access<br/>不能查询 / 只读 / 读写（默认）<br/>只限 OAuth 新授权，不限 service token"]
  L2["OAuth 授权页（每个客户端一次）<br/>按组织或按库：无 / 只读 / 全部<br/>活跃连接、备份、账单各自单独授权"]
  L3["成员自身角色<br/>授权不能超过本人权限"]
  L4["每次查询的临时凭证<br/>读：Vitess reader 密码 / Postgres pg_read_all_data 角色（不绕过 RLS）<br/>写：writer / admin 角色；执行后立即删除"]
  L1 --> L2 --> L3 --> L4
```

来源：[MCP 文档](https://planetscale.com/docs/mcp-server)、[MCP service token](https://planetscale.com/docs/mcp/service-token.md)、源码 [execute-read-query.ts](https://github.com/planetscale/mcp-server/blob/main/src/tools/execute-read-query.ts)。

和另外几家对比：

- **Supabase**：作用域 PAT 和作用域 OAuth 可以选能力和项目，但通过动态客户端注册接入的客户端（例如 Claude Code）不走作用域；只读模式下的数据库用户绕过 RLS（[04 C5](04-agent-ready.md#c5-细粒度最小权限2-分)、[场景 01](../scenarios/01-oss-intel-agent/README.md)）。PlanetScale 文档写的是**每个客户端都注册为 OAuth 应用**并在授权页选权限（[MCP 文档](https://planetscale.com/docs/mcp-server)），读角色不绕过 RLS。
- **Neon**：只读在 Postgres 层用 `READ ONLY` 事务强制，`roleName` 可钉受限角色，但 API key 不过期（[04a C5](04a-neon.md#c5-细粒度最小权限2-分)）。PlanetScale 的 service token 必须设 TTL，可限 IP。
- **PlanetScale 独有**：组织管理员可以一键限制全组织所有成员的 MCP 查询权限；每次查询的凭证用完即删，Agent 拿不到长期数据库密码。

### 5.2 推荐配置

| 场景 | 配置 |
|---|---|
| 只让 Agent 看性能、给优化建议 | insights-only 端点；或 service token 只授 `read_organization` + 单库 `read_database` / `read_branch` |
| 让 Agent 查生产数据 | 组织 MCP query access 设"只读"；OAuth 只对一个库授"只读"；Postgres 上对敏感表开 RLS（MCP 读角色会遵守） |
| 编码 Agent 改 schema（Vitess） | 生产分支开 safe migrations + 部署需管理员审批；token 授 `create_branch`、开 deploy request 的权限，不授 `connect_production_branch`；禁止即时部署 |
| 编码 Agent 改 schema（Postgres） | Agent 只连开发分支；迁移文件进 PR，由 CI 在生产上执行；生产开删除保护 |
| CI / 无头 Agent | service token：短 TTL、`--cidrs` 限定 IP、只授单库；不要把 `pscale_tkn_` 写进提交的配置文件 |
| 应用里的记忆库 | 应用自建 Postgres 角色（继承 `pg_read_all_data` / `pg_write_all_data` 或逐表授权，设 `--ttl`），不用默认 `postgres` 角色（带 `BYPASSRLS`） |

来源同 5.1，另见 [Postgres roles](https://planetscale.com/docs/postgres/connecting/roles.md) 和 [Service tokens](https://planetscale.com/docs/cli/service-tokens.md)。

### 5.3 已知事件

- 本次检索没有找到针对 PlanetScale MCP 的公开提示注入或数据泄露事件。审计日志会记录 token 和密码的"泄露检测"事件（`token_leaked`、`password_leaked`），见 [Audit log](https://planetscale.com/docs/security/audit-log.md)，说明平台会扫描泄露的凭证，但扫描范围文档没写（**未查证**）。
- 04 第 4.1 节的 "lethal trifecta"（私有数据 + 不可信内容 + 外发渠道）对任何数据库 MCP 都成立。PlanetScale MCP 没有结果包装（见 C6），而读查询默认走副本、权限可压到只读，挡得住"写回外泄"，挡不住"读出来再通过别的工具发出去"。

## 6. Agent 专项计划与客户

- **Agent 功能**：托管 MCP、[Insights Agent](https://planetscale.com/docs/insights-agent.md)（PlanetScale 托管的 Agent，结合 Insights 和连接的 GitHub / Cursor 仓库，开 PR 修慢查询或落实 schema 建议；只提建议，不合并 PR、不写库；按 token 用量计费）、[Self-improving database](https://planetscale.com/docs/self-improving-database.md)（用 Cursor Automations 等定时跑自己的 Agent）、[Grok Bot 模板](https://planetscale.com/docs/agents/grok-bot.md)。这些都面向"已有生产库的持续优化"。
- **开库渠道**：Stripe Projects（PlanetScale 是首发合作方，2026-03-26 公布，见 [Stripe Projects 合作博客](https://planetscale.com/blog/planetscale-stripe-projects-partnership)）和 Cloudflare 控制台开库（[Cloudflare](https://planetscale.com/docs/connect/cloudflare.md)）。对 Agent 来说，Stripe Projects 的 `--no-interactive --json` 是最接近"一条命令开库"的方式。
- **平台计划**：**没有查到**类似 Neon Agent Plan（赞助免费层、海量项目）或 Supabase for Platforms（白标托管、项目 Claim）的计划（**未查证**，可能存在但未公开）。PlanetScale 提供 OAuth 应用，第三方可以代用户操作其 PlanetScale 账号，见 [OAuth applications](https://planetscale.com/docs/api/planetscale-api-oauth-applications.md)，但这不同于"平台替终端用户托管库"。
- **AI 公司客户（厂商自述）**：
  - **Cursor（Anysphere）**：PlanetScale 首页引用 Cursor CPO 的话，称把要求最高的 Vitess 和 Postgres 负载放在 PlanetScale，见 [planetscale.com](https://planetscale.com/)；创业公司页称 Vitess 承载 Cursor、Block、Intercom 等公司的 tier 0 负载，见 [PlanetScale for Startups](https://planetscale.com/startups)。这是 Cursor 公司自己的生产库，不代表 Cursor 的 Agent 用 PlanetScale 给用户开库。
  - **Core Flow AI**：从 Supabase 迁到 PlanetScale 的生成式 AI 消费应用案例，见 [Core Flow AI 案例](https://planetscale.com/case-studies/coreflow)。
  - 没有查到 Lovable、Bolt、v0、Replit 这类 AI App Builder 用 PlanetScale 作为默认后端的官方材料（**未查证**）。

## 7. 模式 D 成本示例：每月 1,000 个短命 Agent 库

**假设**与 [04a 第 7 节](04a-neon.md#7-模式-d-成本示例每月-1000-个短命-agent-库)相同：每月 1,000 个会话，每个会话一个独立库；模板约 100 MB；会话活跃 30 分钟；新写入约 10 MB；出流量在包含额度内。

- **D1**：会话结束即删除，库存在约 1 小时。
- **D2**：库保留 7 天，之后删除；平均同时存在约 1,000 × 7 / 30 ≈ 233 个。

PlanetScale 没有闲置归零，所以计费时长 = 分支存在的时长，"活跃 30 分钟"这个假设对它不起作用。单价来源：[PlanetScale plans](https://planetscale.com/docs/planetscale-plans.md)、[pricing.md](https://planetscale.com/pricing.md)（us-east-1，生成于 2026-12-04）。

### PlanetScale Postgres

一个库：生产分支用单节点 PS-5（$5/月），每个会话一个 `PS-DEV` 开发分支（$5/月 ÷ 730 小时 ≈ $0.00685/小时）。每个集群含 10 GB 存储，100 MB 模板不额外计费。

| 方案 | 计算 | 月合计 |
|---|---|---|
| D1-a 空分支 + 每次跑迁移和 seed | 1,000 分支·小时 × $0.00685 ≈ $6.85 | $5 + $6.85 ≈ **$12** |
| D1-b 从模板库备份恢复（带数据，规格选 PS-5） | 同上（假设恢复分支按 PS-5 单节点计价，**未查证**） | **≈ $12**，另加恢复耗时（**未实测**） |
| D2 每会话一个分支，保留 7 天 | 168,000 分支·小时 × $0.00685 ≈ $1,151；需把开发分支上限调到 ≥ 240 | **≈ $1,156** |

改成"每会话一个独立库（单节点 PS-5）"价格相同，只是每个库都是生产分支。

### PlanetScale Vitess

一个库：生产分支最低 PS-10 HA（$39/月）；开发分支自动带 schema；每月含 1,440 开发分支小时，超出约 $0.0137/小时（$10 ÷ 730）。

| 方案 | 计算 | 月合计 |
|---|---|---|
| D1 每会话一个开发分支，存在 1 小时 | 1,000 小时 < 1,440 包含小时 → $0 | **≈ $39** |
| D1 + 带数据（从开发分支做 Data Branching） | 开发小时同上 + 少量存储（$0.50/GB） | **≈ $39** |
| D2 保留 7 天 | (168,000 − 1,440) × $0.0137 ≈ $2,282 | **≈ $2,321** |

### 对比

| | D1（1 小时） | D2（保留 7 天） | 带数据的分支 |
|---|---|---|---|
| PlanetScale Postgres | ≈ $12 | ≈ $1,156 | 从备份整份恢复 |
| PlanetScale Vitess | ≈ $39 | ≈ $2,321 | Data Branching（从最新备份） |
| Supabase Pro（[04a](04a-neon.md#7-模式-d-成本示例每月-1000-个短命-agent-库)） | ≈ $38 | ≈ $2,283 | 默认不带，按 migration 重建 |
| Neon Launch / Agent Plan（[04a](04a-neon.md#7-模式-d-成本示例每月-1000-个短命-agent-库)） | ≈ $16–18 | ≈ $24–41 | copy-on-write，默认带 |

**解读**：

- 短命库（D1）上，PlanetScale Postgres 是这几家里标价最低的，因为开发分支 $5/月按毫秒计费、没有 $25 底费；但每个分支要么是空库，要么要从备份恢复，开库的等待时间官方没给数字。
- 一旦要保留，PlanetScale 和 Supabase 一样按墙钟时间付费，D2 比 Neon 贵约 30–90 倍。PlanetScale 没有可以按分支自动休眠的机制（库级手动休眠还在 beta）。
- **没算进去的**：出流量、备份超额（$0.023/GB-月）、API 限流（文档未查到具体数字，**未查证**）、Metal 规格。所有数字按标价估算，**未实测**账单。

## 8. 什么时候选 PlanetScale，什么时候选 Supabase / Neon

**选 PlanetScale：**

- 生产库要的是性能和可用性（Metal 本地 NVMe、3 AZ、Vitess / Neki 分片），同时想让 Agent 安全地看和查这个库：用 insights-only 端点或只读 OAuth 作用域做性能诊断、慢查询修复（Insights Agent 或自己的 Agent）。
- 团队希望**Agent 改生产 schema 必须走审批流程**：Vitess 的 safe migrations + deploy request + 管理员审批 + 30 分钟 revert 是这几家里最完整的服务端流程。
- 需要组织级、可集中管控的 MCP 权限（一键限制全组织 MCP 查询，service token 必带 TTL）。
- Postgres 记忆 / RAG 库要 BM25 全文检索（TIN）和 pgvectorscale，且接受在应用里合并混合检索结果。

**选 Supabase：**

- 要一整套后端（Auth、Storage、Realtime、Edge Functions、Queues、Cron），或者做 AI App Builder（Supabase for Platforms、Claim 流程）。
- 需要 Realtime、Database Webhooks、pgmq 队列这类事件和异步能力（PlanetScale 的 C8、C9 只有 1 分或 0 分）。
- 需要 pgaudit 级的 SQL 审计。

**选 Neon：**

- 模式 D：每会话 / 每任务一个带数据的库，并且在意闲置和保留成本。
- 编码 Agent 需要带数据的 copy-on-write 分支、快照检查点和一键回滚。
- 需要免费层或平台赞助的免费层（Neon Free、Agent Plan）。

## 9. 结论（按 agent 模式）

**部分是。** 按 04 的同一套标准，PlanetScale Postgres 得主分 19/30，Vitess 得主分 16/30（计分功能都已 GA，含预览分相同；全部为文档证据）。它在权限和 schema 变更流程上是这几家里最严的之一，但分支是复制而不是 CoW、没有 scale-to-zero、MCP 不能开库，这三点让它不适合"Agent 批量开库"。

| Agent 模式 | PS Postgres | PS Vitess | Supabase（04） | Neon（04a） | 原因 |
|---|---|---|---|---|---|
| A. 编码 Agent 开发应用 | **大体是** | **是** | 是 | 是（略强） | MCP + Skills + 插件 + agent-guide 齐全；Vitess 有 deploy request + 审批 + revert；Postgres 分支是空库，改动要手工同步到生产 |
| B. AI App Builder 替用户托管后端 | **否 / 弱** | **否 / 弱** | 是（事实标准） | 是 | 没有平台计划、没有免费层、没有 Auth / Storage / Functions；MCP 不能建库 |
| C. 生产 Agent 的记忆 / RAG / 工作流状态 | **大体是** | **部分是** | 大体是 | 大体是 | Postgres：pgvector + pgvectorscale + TIN + RLS，HA 和 Metal 成熟；缺队列和实时推送。Vitess：向量需逐分支开启且不可回退，无行级权限，无定时 |
| D. 每会话一个临时库（成百上千） | **弱** | **否** | 否 / 弱 | 是 | 1 小时短命库便宜（≈ $12 / $39），但分支不带数据或要整份恢复，保留 7 天要 ≈ $1,156 / $2,321，无闲置归零 |
| 自主 Agent 带写权限直连生产 | **否** | **否** | 否 | 否 | 官方提示给 LLM 生产写权限要谨慎、执行前审查；DDL / DELETE 的确认靠模型自己设参数 |

## 参考资料

PlanetScale 官方文档：

- [What is PlanetScale / llms.txt](https://planetscale.com/docs/llms.txt)
- [PlanetScale plans](https://planetscale.com/docs/planetscale-plans.md)
- [pricing.md（Agent 可读价格表）](https://planetscale.com/pricing.md)
- [Postgres pricing](https://planetscale.com/docs/postgres/pricing.md)
- [Cluster sizes](https://planetscale.com/docs/plans/planetscale-skus.md)
- [Single node](https://planetscale.com/docs/postgres/cluster-configuration/single-node.md)
- [Database sleeping](https://planetscale.com/docs/plans/database-sleeping.md)
- [PlanetScale Postgres architecture](https://planetscale.com/docs/postgres/postgres-architecture.md)
- [Postgres branching](https://planetscale.com/docs/postgres/branching.md)
- [Postgres development environments](https://planetscale.com/docs/postgres/development-environments.md)
- [Postgres settings（开发分支上限）](https://planetscale.com/docs/postgres/settings.md)
- [Vitess branching](https://planetscale.com/docs/vitess/schema-changes/branching.md)
- [Data Branching®](https://planetscale.com/docs/vitess/schema-changes/data-branching.md)
- [Deploy requests](https://planetscale.com/docs/vitess/schema-changes/deploy-requests.md)
- [Safe migrations](https://planetscale.com/docs/vitess/schema-changes/safe-migrations.md)
- [MySQL compatibility](https://planetscale.com/docs/vitess/troubleshooting/mysql-compatibility.md)
- [PlanetScale MCP server](https://planetscale.com/docs/mcp-server)
- [MCP service token](https://planetscale.com/docs/mcp/service-token.md)
- [Service tokens](https://planetscale.com/docs/cli/service-tokens.md)
- [Access control](https://planetscale.com/docs/security/access-control.md)
- [Audit log](https://planetscale.com/docs/security/audit-log.md)
- [Deletion protection](https://planetscale.com/docs/security/deletion-protection.md)
- [Require multiple administrators for deletion](https://planetscale.com/docs/security/multiple-admins-required-for-deletion.md)
- [Postgres roles](https://planetscale.com/docs/postgres/connecting/roles.md)
- [Vitess password roles](https://planetscale.com/docs/vitess/security/password-roles.md)
- [Postgres extensions](https://planetscale.com/docs/postgres/extensions.md)
- [pgvector](https://planetscale.com/docs/postgres/extensions/pgvector.md)
- [pg_cron](https://planetscale.com/docs/postgres/extensions/pg_cron.md)
- [TIN: Postgres Search](https://planetscale.com/docs/postgres/search.md)
- [TIN index options](https://planetscale.com/docs/postgres/search/reference/indexes.md)
- [Vitess vectors](https://planetscale.com/docs/vitess/vectors.md)
- [Database Traffic Control](https://planetscale.com/docs/postgres/traffic-control.md)
- [Logical replication and CDC](https://planetscale.com/docs/postgres/integrations/logical-cdc.md)
- [Authentication attempts](https://planetscale.com/docs/postgres/monitoring/authentication-attempts.md)
- [Webhook events](https://planetscale.com/docs/api/webhook-events.md)
- [create_branch API](https://planetscale.com/docs/api/reference/create_branch.md)
- [PlanetScale API and OAuth applications](https://planetscale.com/docs/api/planetscale-api-oauth-applications.md)
- [Agents](https://planetscale.com/docs/agents.md)
- [Agent setup prompt](https://planetscale.com/docs/agent-setup/prompt.md)
- [AI-enhanced development](https://planetscale.com/docs/ai-tooling.md)
- [Insights Agent](https://planetscale.com/docs/insights-agent.md)
- [Self-improving database](https://planetscale.com/docs/self-improving-database.md)
- [Stripe Projects](https://planetscale.com/docs/connect/stripe-projects.md)
- [Cloudflare](https://planetscale.com/docs/connect/cloudflare.md)
- [Terraform provider](https://planetscale.com/docs/terraform.md)

PlanetScale 博客与 changelog：

- [About us](https://planetscale.com/about)
- [Self-managed vs managed Vitess](https://planetscale.com/blog/self-run-vs-managed-vitess-with-planetscale)
- [Deprecating the Hobby plan（2024-03-06）](https://planetscale.com/changelog/deprecating-hobby)
- [Hobby plan deprecation（2024-04-08）](https://planetscale.com/changelog/hobby-deprecated)
- [Announcing PlanetScale Metal（2025-03-11）](https://planetscale.com/blog/announcing-metal)
- [Model Context Protocol support（2025-04-11）](https://planetscale.com/changelog/mcp)
- [Announcing PlanetScale for Postgres（2025-07-01）](https://planetscale.com/blog/planetscale-for-postgres)
- [Announcing Neki（2025-08-11）](https://planetscale.com/blog/announcing-neki)
- [Postgres GA（2025-09-22）](https://planetscale.com/changelog/postgres-ga)
- [$5 PlanetScale（2025-10-30）](https://planetscale.com/blog/5-dollar-planetscale)
- [Single-node GA（2025-11-14）](https://planetscale.com/changelog/single-node)
- [$50 Metal for Postgres（2025-12-15）](https://planetscale.com/blog/50-dollar-planetscale-metal-is-ga-for-postgres)
- [Postgres 18 is now available（2025-12-17）](https://planetscale.com/blog/postgres-18-is-now-available)
- [Introducing the PlanetScale MCP server（2026-01-29）](https://planetscale.com/blog/introducing-planetscale-mcp-server)
- [Stripe Projects 合作（2026-03-26）](https://planetscale.com/blog/planetscale-stripe-projects-partnership)
- [Insights-only MCP server（2026-04-02）](https://planetscale.com/changelog/insights-only-mcp-server)
- [MCP service token auth（2026-08-14）](https://planetscale.com/changelog/mcp-service-token-auth)
- [Introducing Neki（2026-09-10）](https://planetscale.com/blog/introducing-neki)
- [MCP dedicated egress IPs（2026-11-05）](https://planetscale.com/changelog/mcp-server-dedicated-egress-ips)
- [Core Flow AI 案例](https://planetscale.com/case-studies/coreflow)
- [PlanetScale for Startups](https://planetscale.com/startups)

GitHub（planetscale 组织）：

- [planetscale/mcp-server](https://github.com/planetscale/mcp-server)（[execute-write-query.ts](https://github.com/planetscale/mcp-server/blob/main/src/tools/execute-write-query.ts)、[execute-read-query.ts](https://github.com/planetscale/mcp-server/blob/main/src/tools/execute-read-query.ts)、[query-validator.ts](https://github.com/planetscale/mcp-server/blob/main/src/lib/query-validator.ts)）
- [planetscale/skills](https://github.com/planetscale/skills)
- [planetscale/claude-plugin](https://github.com/planetscale/claude-plugin)
- [planetscale/codex-plugin](https://github.com/planetscale/codex-plugin)
- [planetscale/vscode-agent-plugin](https://github.com/planetscale/vscode-agent-plugin)
- [planetscale/cli](https://github.com/planetscale/cli)
- [planetscale/debezium-connector-planetscale](https://github.com/planetscale/debezium-connector-planetscale)
- [planetscale/airbyte-source](https://github.com/planetscale/airbyte-source)

第三方 / 本仓库：

- [Database Skills](https://database-skills.com/)
- [04 Supabase 是不是 Agent Ready](04-agent-ready.md)、[04a Neon](04a-neon.md)、[04b TiDB Cloud](04b-tidb-cloud.md)
- [场景 01](../scenarios/01-oss-intel-agent/README.md)

> 本文引用的外部资料均为改写，未超过 30 个连续英文单词的原文引用。
