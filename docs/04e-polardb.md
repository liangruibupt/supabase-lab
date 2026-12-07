# 阿里云 PolarDB 是不是 Agent Ready Database？

> 最后查证日期: 2026-12-07
>
> 本文是 [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md) 的子文档。沿用 04 第 1 节的 10 项标准（C1–C10，每项 0–3 分）、4 种 agent 模式（A 编码 Agent、B AI App Builder、C 记忆 / RAG / 工作流状态、D 每会话一个临时库）和 2026-12-04 统一的计分规则：主分只算 GA 功能，预览功能另计"含预览"分；C2 的"快速创建"要有文档写明的时间或实测时间；C10 = 3 需要 schema 自省、文档检索、llms.txt 或 Skills。分数可以直接和 04 第 6 节的表比较。
>
> 范围：阿里云 PolarDB 的五种对 agent 差别很大的产品形态，分开评分：**PolarDB PostgreSQL 版 Agentic Database**、**PolarDB PostgreSQL 版企业版（集群版 + Serverless）**、**PolarDB MySQL 版 Agentic Database**、**PolarDB MySQL 版企业版（集群版 + Serverless）**、**PolarDB 分布式版（PolarDB-X）企业版**（标准版和 PolarDB-X Zero 单独说明）。PolarDB PostgreSQL 版（兼容 Oracle）、PolarDB Supabase、PolarDB-X BaaS 不评分，只在相关处提到。
>
> 来源以 help.aliyun.com（中国站文档）、阿里云发布说明和产品公告、阿里云官方 GitHub 仓库为主，全部改写。本文**没有创建任何阿里云资源，也没有做实测**，所有评分都只依据厂商文档；查不到官方说法的标"未查证"，按规则不计分。本仓库的实验 1–4、4b、4c 和场景 01 都跑在 AWS 上的托管服务里（Supabase 和 TiDB Cloud Starter 的 us-east-1 等区域、AWS EC2 客户端、AgentCore），没有一项在阿里云上运行过。

## TL;DR

- **PolarDB 现在有两条线。** 一条是传统的 PolarDB 集群版和 Serverless：共享存储、计算存储分离，扩展能力强，但建集群要 10–15 分钟，没有分支。另一条是 2026 年新推出的 **Agentic Database** 形态：秒级建库、秒级 copy-on-write 分支、Scale to Zero、MCP 接入。MySQL 版 Agentic Database 文档写明"已商业化"（2026-06 上线），PostgreSQL 版在 2026-12-01 结束公测转为 GA。两者都只在国内区域：PostgreSQL 版是杭州、北京，MySQL 版的 MCP 服务只在杭州。
- **主分**（全部 GA，含预览分数相同，PolarDB-X 除外）：
  - PolarDB MySQL 版 Agentic Database **20/30**
  - PolarDB PostgreSQL 版企业版 **20/30**
  - PolarDB MySQL 版企业版 **20/30**
  - PolarDB PostgreSQL 版 Agentic Database **18/30**
  - PolarDB-X 企业版 **14/30（含预览 15/30）**
- **Agentic 形态分数不比传统形态高**：它在 C2（分支）和 C3（闲置归零）上拿满分，但 C7–C9（审计、CDC、定时任务）在 Agentic 形态的文档里查不到，按规则不计分；传统形态正好相反。所以选型要看第 9 节的"按 agent 模式"表：模式 D（每会话一个临时库）选 Agentic，模式 C（生产记忆 / RAG）选企业版。
- **和其他产品比**：五个形态的主分都低于 Aurora PostgreSQL 24、Supabase 23、Neon 23，和 PlanetScale Postgres 19、Aurora DSQL 18 在同一档。PolarDB-X 14 介于 PlanetScale Vitess 16 和 TiDB Cloud Starter 10 之间。差距主要在 C1（官方 SQL MCP 大多只能本地运行）、C6（没有服务端只读模式）和 C10（没有文档检索 MCP 工具）。
- **中文检索是亮点**：PostgreSQL 版的扩展列表里有 zhparser、pg_jieba、pg_bigm、BM25（pg_search）和 pgvector 0.8.0；MySQL 版有 `VECTOR` 类型 + HNSW、列存索引全文检索（BM25）和带 IK / Ansj 分词的 PolarSearch。这一点比 Supabase（只有 PGroonga）和 Aurora（只有 pg_bigm）强，召回率**未实测**。
- **模式 D 成本**（1,000 个短命 agent 库 / 月，计算部分）：PostgreSQL 版 Agentic Database 约 **¥90–181（约 $13–25）**，MySQL 版 Agentic Database 约 **¥103–207（约 $15–29，单价为推断）**，和 Neon（$16–41）同一量级，远低于 Supabase 保留 7 天的 $2,283。存储单价未查证。瓶颈在配额和区域：PostgreSQL 版每个项目最多 10 个分支，数据库集群配额默认 1 个。
- **安全上要注意**：PostgreSQL 版 Agentic Database 的 MCP 文档明说当前不支持只读模式；MySQL 版 Agentic Database 的 MCP 登录要求账号有 `AliyunRAMFullAccess` 权限；传统形态的本地 MCP 只靠 sqlparse 关键字判断来拦写操作。和所有产品一样，不要让 agent 带写权限直连生产。

## 1. 定位

- **PolarDB 是什么**：阿里云自研的云原生关系型数据库，有 MySQL 版、PostgreSQL 版、PostgreSQL 版（兼容 Oracle）和分布式版（PolarDB-X）四个引擎，计算存储分离、秒级弹性、跨可用区高可用，见 [PolarDB llms.txt](https://help.aliyun.com/en/polardb/llms.txt)。PostgreSQL 版兼容 PostgreSQL 11/14/15/16/17，一主最多 15 个只读节点，见 [PolarDB PostgreSQL 版 llms.txt](https://help.aliyun.com/en/polardb/polardb-for-postgresql/llms.txt)。
- **阿里云把 agent 当成新的主战场**：发布说明里 2026 年连续出现 Agent Lakebase（5 月）、Agentic Database（6 月、7 月）、Agent Squad（8 月公测）、企业知识空间、Agent Memory（Mem0 兼容）等，见 [PolarDB MySQL 版发布说明](https://help.aliyun.com/en/polardb/polardb-for-mysql/release-notes)。"AI 能力"目录下列了十几个面向 agent 的子产品，见 [PolarDB AI Capabilities](https://help.aliyun.com/en/polardb/polardb-for-mysql/ability-of-polardb-ai)。本文只评"数据库本身"，Agent Memory、Agent Flow、Agent Express 这类托管 agent 应用不评分。
- **Agentic Database 的定位**：MySQL 版文档称它面向大规模 AI agent 场景，基于"敏态 Serverless"，提供 Scale to Zero、秒级分支、库内多模检索与推理、原生 MCP / CLI 交互，见 [What is PolarDB Agentic Database](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database)。PostgreSQL 版的说法类似，另加了基于 OSS 的低成本存储，见 [What is PolarDB PostgreSQL Agentic Database](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database)。
- **和 Supabase / Neon 的区别**：PolarDB 本身只是数据库。阿里云另有托管的 **PolarDB Supabase**（在 PolarDB PostgreSQL 上跑 Supabase 的 Realtime、Auth、REST、Storage，限杭州、上海、北京、深圳、香港、新加坡），见 [PolarDB Supabase](https://help.aliyun.com/en/polardb/polardb-for-postgresql/ai-supabase-application)；以及 PolarDB-X 上兼容 Supabase 的 BaaS 服务（公测），见 [PolarDB-X BaaS](https://help.aliyun.com/en/polardb/polardb-for-xscale/overview-of-polardb-x-baas-service)。它们是另一类产品，本文不评分。
- **区域**：传统 PolarDB 在国际站也有大量区域，Serverless 计算包的抵扣系数表里列了香港、新加坡、美国（弗吉尼亚、硅谷）、东京、首尔、法兰克福、雅加达、马尼拉、曼谷、吉隆坡、伦敦，见 [Serverless 计算包](https://help.aliyun.com/en/polardb/polardb-for-mysql/serverless-computing-package)；2026-09-30 又加了巴西圣保罗，见 [发布说明](https://help.aliyun.com/en/polardb/polardb-for-mysql/release-notes)。Agentic Database 目前只在国内：PostgreSQL 版限杭州、北京，见 [GA 公告](https://help.aliyun.com/en/polardb/polardb-postgresql-agentic-database-commercial-launch)；MySQL 版的 MCP 服务只在杭州，见 [通过 MCP 接入](https://help.aliyun.com/zh/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork)；MySQL 版实例本身支持哪些区域、国际站能否购买，**未查证**。

## 2. 架构

```mermaid
flowchart TB
  subgraph CLASSIC["PolarDB 集群版 / Serverless（MySQL 版、PostgreSQL 版）"]
    PX["PolarProxy<br/>读写分离、SQL 防火墙、动态脱敏"]
    RW["主节点 RW<br/>固定规格或 Serverless PCU"]
    RO["只读节点 RO ×0–15"]
    subgraph STORE["PolarStore 共享分布式存储（一份数据，多节点共享）"]
      S1[数据页]
      SNAP["一级备份：ROW 快照，秒级"]
    end
    PX --> RW & RO
    RW --> STORE
    RO --> STORE
  end
  SNAP -->|"恢复 / 克隆成新集群，约 10 分钟起"| NEWC["新集群（完整副本）"]

  subgraph AGM["PolarDB MySQL 版 Agentic Database"]
    WP["预热池：秒级建实例<br/>0–8 PCU，0.1 PCU 粒度，闲置不计算费"]
    MAIN["main 分支"]
    DEV["分支 dev / 库 fork / 表 fork<br/>Timeline 快照 + CoW 页"]
    WP --> MAIN
    MAIN -->|"CREATE BRANCH dev（秒级）"| DEV
    TEN["租户 user@tenant<br/>数据、账号、CPU 隔离"]
  end
  HMCP["托管 MCP（杭州）<br/>OAuth → 专属实例 → run_sql"] --> AGM

  subgraph AGP["PolarDB PostgreSQL 版 Agentic Database"]
    LC["AgenticDB 逻辑集群"] --> T1["租户（每个 API Key 一个）"]
    T1 --> PJ["项目"]
    PJ --> BM["main 分支 = 一个数据库集群"]
    BM -->|"create_branch：秒级 CoW 分叉"| BD["分支 ≤10 个 / 项目"]
    OSS[("OSS 全量数据 + 计算节点本地缓存")]
    BM --- OSS
    BD --- OSS
  end
  LMCP["本地 MCP（npx，API Key + AccessKey）"] --> AGP

  subgraph PXD["PolarDB-X 企业版（分布式）"]
    CN["计算节点 CN"] --> DN["数据节点 DN（Paxos 多副本）"]
    GMS["元数据 GMS"] -.-> CN
    DN --> CDC["CDC：兼容 MySQL Binlog"]
    DN --> COL["列存只读"]
  end
```

- **共享存储**：PolarDB 的计算节点共享同一份分布式存储，加只读节点不复制数据。MySQL 版的一级备份用 redirect-on-write 快照存在分布式存储里，备份时不复制数据，可以秒级完成；从快照恢复一个集群约 10 分钟（开了热备集群时间翻倍），见 [MySQL 版备份与恢复](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/backup-and-restoration)。这是 Agentic Database 能做 copy-on-write 分支的基础，但传统形态并没有把它开放成"分支"。
- **Serverless**：以 PCU 计费，1 PCU 约等于 1 核 2 GB；单次扩缩至少 0.5 PCU；检测 5 秒、扩容 1 秒，见 [MySQL 版 Serverless](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/serverless)。PostgreSQL 版 Serverless 原地扩缩在 12 秒内完成，见 [PostgreSQL 版 Serverless FAQ](https://help.aliyun.com/en/polardb/polardb-for-postgresql/serverless-faq)。
- **MySQL 版 Agentic Database 分支**：建分支时引擎打一个 Timeline 快照，源和分支起初共享底层数据，写入时把改过的数据分离到分支自己的表空间；主节点和只读节点共享同一份 CoW 文件，见 [AgenticDB - Branch](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-agentic-database-branch)。分支和源**在同一个实例里**，切换分支只要 `SET SESSION branch = 'dev'`。
- **PostgreSQL 版 Agentic Database 分支**：资源按"集群 → 租户 → 项目 → 分支"分层，每个分支是一个真正的数据库集群；全量数据放在 OSS 上，分支用 copy-on-write 避免重复存储，计算节点用本地缓存加速热数据，见 [基本概念](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-and-manage-polardb-postgresql-agentic-database-instance) 和 [What is](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database)。和 MySQL 版不同，这里的分支有**独立的计算和连接串**。
- **PolarDB-X**：标准版是集中式（DN 多副本 Paxos），企业版是分布式（CN / DN / CDC / 列存 / GMS），兼容 MySQL Binlog，可以从集中式原地升级到分布式，见 [PolarDB-X llms.txt](https://help.aliyun.com/en/polardb/polardb-for-xscale/llms.txt) 和 [产品系列](https://help.aliyun.com/en/polardb/polardb-for-xscale/product-series)。

## 3. 逐项评分

列名里的产品形态：**PG-Agentic** = PolarDB PostgreSQL 版 Agentic Database（2026-12-01 GA）；**PG-EE** = PolarDB PostgreSQL 版企业版，集群版和 Serverless 集群；**MY-Agentic** = PolarDB MySQL 版 Agentic Database（已商业化）；**MY-EE** = PolarDB MySQL 版企业版，集群版和 Serverless 集群（MySQL 8.0.1 / 8.0.2）；**PX-EE** = PolarDB-X 企业版（分布式，2.x）。

| # | 标准 | PG-Agentic | PG-EE | MY-Agentic | MY-EE | PX-EE 主分 | PX-EE 含预览 | 证据 | Aurora PG（04c） | Supabase（04） | Neon（04a） |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **2** | **2** | **3** | **2** | **2** | 2 | 文档 | 3 | 3 | 3 |
| C2 | 快速临时供给与分支 | **3** | **1** | **3** | **1** | **1** | 1 | 文档 | 2（含预览 3） | 2 | 3 |
| C3 | 成本模型 | **3** | **2** | **3** | **2** | **0** | 0 | 文档 | 2 | 1 | 3 |
| C4 | 关系 + 向量 + 全文 | **3** | **3** | **3** | **3** | **2** | 3 | 文档 | 3 | 3 | 3 |
| C5 | 细粒度最小权限 | **2** | **2** | **2** | **2** | **1** | 1 | 文档 | 3 | 2 | 2 |
| C6 | 护栏 | **2** | **2** | **2** | **2** | **1** | 1 | 文档 | 2 | 2 | 2 |
| C7 | 可观测与审计 | **1** | **3** | **2** | **3** | **3** | 3 | 文档 | 3 | 2 | 1 |
| C8 | 实时 / 事件 | **0** | **2** | **0** | **2** | **2** | 2 | 文档 | 2 | 3 | 2 |
| C9 | 队列 / 定时 | **0** | **1** | **0** | **1** | **0** | 0 | 文档 | 1 | 2 | 2 |
| C10 | LLM 友好 | **2** | **2** | **2** | **2** | **2** | 2 | 文档 | 3 | 3 | 3 |
| | **合计** | **18 / 30** | **20 / 30** | **20 / 30** | **20 / 30** | **14 / 30** | **15 / 30** | | 24（25） | 23 | 23（24） |

实测项 0 个，文档项 50 个（五个产品形态各 10 项，全部只依据厂商文档；本仓库的实验 1–4、4b、4c 和场景 01 都没有在 PolarDB 上运行）。

写法：PG-Agentic `主分 18/30`、PG-EE `主分 20/30`、MY-Agentic `主分 20/30`、MY-EE `主分 20/30`，这四个的计分点都来自 GA 功能，含预览分数相同；PX-EE `主分 14/30（含预览 15/30）`。

**预览怎么计分**（2026-12-07 按厂商文档核对）：

- **PG-Agentic**：2026-08-13 开始公测、2026-12-01 起 GA，GA 带 SLA，见 [公测公告](https://help.aliyun.com/en/polardb/polardb-agentic-postgresql-public-beta) 和 [GA 公告](https://help.aliyun.com/en/polardb/polardb-postgresql-agentic-database-commercial-launch)。所以它的分支、Scale to Zero、MCP 都算 GA。
- **MY-Agentic**：各页面都写着"已商业化"，发布说明里 2026-06-16 和 2026-07-29 两条上线记录都没有"公测"字样，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database) 和 [发布说明](https://help.aliyun.com/en/polardb/polardb-for-mysql/release-notes)。多租户和 Resource Control 页面同样写"已商业化"，见 [多租户与资源隔离](https://help.aliyun.com/en/polardb/polardb-for-mysql/multi-tenant-and-resource-control)。
- **PG-EE / MY-EE**：Serverless 两个引擎都已结束公测转正式版，见 [PostgreSQL 版公告](https://help.aliyun.com/en/polardb/polardb-for-postgresql/service-notices-2) 和 [MySQL 版公告](https://help.aliyun.com/zh/polardb/polardb-for-mysql/service-notices)。MySQL 版向量索引、列存索引全文检索的文档页没有预览字样。PolarSearch（搜索节点）曾有"邀测"公告，现在快速入门页写明搜索节点按普通计算节点收费，但没找到 GA 公告，所以 MY-EE 的 C4 不依赖它。
- **PX-EE**：原生向量索引的文档页没有预览字样，要求存储节点版本 2026-06 之后，见 [PolarDB-X 向量检索](https://help.aliyun.com/en/polardb/polardb-for-xscale/vector-user-guide)；**智能搜索（Search 引擎）处于邀测**，见 [What is Search engine](https://help.aliyun.com/en/polardb/polardb-for-xscale/what-is-search-engine)，全文检索只进含预览分（C4 从 2 到 3）。**PolarDB-X Zero 处于公测**，官网首页写"公测已上线"，见 [zero.polardbx.com](https://zero.polardbx.com)；它带来秒级建库但没有分支，按规则 C2 仍是 1，不改变含预览分。
- **托管 OpenAPI MCP Server**、**本地 PolarDB MCP Server**、**官方 Skills 仓库**：文档和 README 里都没有预览标记，按 GA 处理（04c 对 AWS 资料用的是同一做法）。

### 3.1 PolarDB PostgreSQL 版 Agentic Database：主分 18/30

#### C1 Agent 可操作接口：2 分 · 证据：文档

- **专用 MCP**：`mcp-server-polardb-agentic`，用 `npx` 在本地以 stdio 运行，工具分项目管理（`list_projects`、`create_project`、`delete_project`）、分支管理（`create_branch`、`delete_branch`、`get_connection_string`）、schema 浏览（`get_database_tables`、`describe_table_schema`）、SQL 执行（`run_sql`、`run_sql_transaction`、`explain_sql_statement`）和 Lakebase 对象存储，见 [通过 MCP Server 访问](https://help.aliyun.com/en/polardb/polardb-for-postgresql/access-polardb-postgresql-agentic-database-via-mcp-server)。
- **控制面**：同一页给出的最小权限 RAM 策略里有 `polardb:CreateAgenticDBProject`、`polardb:CreateAgenticDBBranch` 等动作，说明项目和分支有对应的 OpenAPI。阿里云另有官方托管的 **OpenAPI MCP Server**，核心版覆盖全部阿里云 OpenAPI，支持 OAuth 和 AccessKey 两种认证，见 [OpenAPI MCP Server 指南](https://help.aliyun.com/en/openapi/user-guide/openapi-mcp-server-guide)。
- **为什么不是 3 分**：专用 MCP 只能本地运行，而且除了 API Key 还要在环境变量里放一对长期 AccessKey；托管的 OpenAPI MCP 只管控制面，不执行 SQL。这和 Aurora DSQL（托管 MCP 管控制面、SQL 只能走本地 MCP）是同一档。Agentic 形态专用 CLI 的文档**未查证**。

#### C2 快速临时供给与分支：3 分 · 证据：文档

- **快速创建**：用"沙箱 + 预热池"做到秒级建集群，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database)。
- **带数据的 CoW 分支**：秒级创建集群级分支，新分支带源分支创建时刻的数据，用 copy-on-write 避免重复存储；MCP 的 `create_branch` 以"即时分叉"方式从已有分支建新分支，`get_connection_string` 没有计算节点时会自动分配，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database) 和 [MCP 文档](https://help.aliyun.com/en/polardb/polardb-for-postgresql/access-polardb-postgresql-agentic-database-via-mcp-server)。按规则 2 记 3 分。
- **限制**：每个项目最多 10 个分支；每个 AgenticDB 逻辑集群可建的数据库集群数（"资源数"配额）默认只有 1，可在控制台调高，上限**未查证**；首次购买逻辑集群要"几分钟"，见 [基本概念](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-and-manage-polardb-postgresql-agentic-database-instance)。"秒级"是厂商说法，没有给出具体上限，本文**未实测**。分支能否合并回父分支、能否设 TTL，文档没写（**未查证**）。

#### C3 成本模型：3 分 · 证据：文档

- 计算层没有流量时自动暂停、有请求时快速恢复（Scale to Zero / Scale from Zero），全量数据在 OSS 上，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database)。按实际用量计费，GA 后单价 **¥0.35 / PCU·小时**，见 [GA 公告](https://help.aliyun.com/en/polardb/polardb-postgresql-agentic-database-commercial-launch)。没有单库月费。
- **给 3 分而 Aurora 只给 2 分的原因**：Aurora Serverless v2 闲置至少 5 分钟才暂停、恢复约 15 秒，每区域默认 40 个集群；PG-Agentic 的闲置检测是秒级，按 0.5 PCU 粒度弹升。
- **保留**：没有找到免费额度（公测期免费，GA 后收费）；OSS 存储单价、恢复耗时、内置备节点是否单独计费都**未查证**。如果这几项不理想，这一项应降到 2 分。

#### C4 关系 + 向量 + 全文：3 分 · 证据：文档

- 文档称基于 PolarDB PostgreSQL 的扩展生态，支持全文、时序、向量和图分析，把关键词、语义、时间和关系检索融合起来做 RAG 和长期记忆，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database)。
- **保留**：Agentic 形态有没有单独的扩展清单、是否和企业版一样带 zhparser / pg_jieba / pgvector 0.8.0，**未查证**。企业版的扩展见 3.2 节 C4。

#### C5 细粒度最小权限：2 分 · 证据：文档

- API Key 内嵌集群 ID 和租户 ID，只能访问绑定的集群和租户；可以设过期时间（也可以设为永不过期），可以随时吊销，一个租户可以建多个 key 分给不同 agent；租户之间的数据库集群互相不可见，见 [MCP 文档](https://help.aliyun.com/en/polardb/polardb-for-postgresql/access-polardb-postgresql-agentic-database-via-mcp-server) 和 [基本概念](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-and-manage-polardb-postgresql-agentic-database-instance)。
- 文档给了一份只含 13 个 Agentic 相关动作的最小权限 RAM 策略模板。
- **扣分点**：API Key 没有只读或按工具裁剪的作用域；MCP 还要一对长期 AccessKey；数据库账号由 MCP Server 托管，agent 无法指定一个只读的 PostgreSQL 角色。RLS 是 PostgreSQL 内核功能，Agentic 形态是否可用**未查证**。

#### C6 护栏：2 分 · 证据：文档

- 有：`delete_project`、`delete_branch`、含 `DROP` / `DELETE` / `TRUNCATE` 的 `run_sql`、`lakebase_delete_object` 不会自动执行，要先征得用户确认；数据库地址、账号、密码由 MCP Server 加密保管，不进 agent 上下文；会话之间完全隔离；分支本身就是沙箱，见 [MCP 文档](https://help.aliyun.com/en/polardb/polardb-for-postgresql/access-polardb-postgresql-agentic-database-via-mcp-server)。
- 扣分点：FAQ 明说**当前版本不支持配置只读模式**；确认是在 MCP 服务端强制还是靠客户端提示，文档没写清（**未查证**）；`UPDATE` 不在确认列表里。官方建议只在受控的开发、测试或 IDE 流程里用 MCP，并逐次审核 LLM 请求的操作。

#### C7 可观测与审计：1 分 · 证据：文档

- 控制面调用（建项目、建分支）走 OpenAPI，ActionTrail 记录调用者身份，见 [OpenAPI MCP Server 指南](https://help.aliyun.com/en/openapi/user-guide/openapi-mcp-server-guide)。文档建议给每个 API Key 写用途描述，方便审计和轮换。
- Agentic 形态有没有 SQL 洞察（SQL 审计）、MCP 工具调用是否有日志，**未查证**。

#### C8 实时 / 事件：0 分 · 证据：文档

- Agentic 形态的文档没有提到逻辑复制、CDC 或 DTS 支持（**未查证**），按规则不计分。

#### C9 队列 / 定时：0 分 · 证据：文档

- 没有找到 Agentic 形态支持 `pg_cron` 的说法，也没有队列（**未查证**）。Scale to Zero 和定时任务的关系同样没写。

#### C10 LLM 友好：2 分 · 证据：文档

- 有：MCP 的 `get_database_tables`、`describe_table_schema` 做 schema 自省；PolarDB 有 llms.txt（总目录和各引擎分目录），文档页都有 `.md` 版本（2026-12-07 访问 [PolarDB llms.txt](https://help.aliyun.com/en/polardb/llms.txt) 返回 200）；阿里云官方 Skills 仓库里有 PolarDB 运维 skill，见 [aliyun/alibabacloud-aiops-skills](https://github.com/aliyun/alibabacloud-aiops-skills)。
- 没有：文档检索 MCP 工具。按规则 3，C10 = 3 需要 schema 自省 + 文档检索 + llms.txt 或 Skills，缺文档检索给 2 分（TiDB Cloud 同样因此是 2 分）。

### 3.2 PolarDB PostgreSQL 版企业版（集群版 + Serverless）：主分 20/30

#### C1 Agent 可操作接口：2 分 · 证据：文档

- 官方 [alibabacloud-polardb-mcp-server](https://github.com/aliyun/alibabacloud-polardb-mcp-server) 仓库有三个本地 MCP：`polardb-postgresql-mcp-server`（工具 `execute_sql`，资源列 schema、表、字段和前 50 行数据）、`polardb-mysql-mcp-server`、`polardb-openapi-mcp-server`（建集群、建账号、改白名单、查慢日志和性能等约 30 个工具）。三者都只能本地以 stdio 或 SSE 运行，连接要数据库密码或 AccessKey。
- 托管的 OpenAPI MCP Server 覆盖全部 OpenAPI，见 [OpenAPI MCP Server 指南](https://help.aliyun.com/en/openapi/user-guide/openapi-mcp-server-guide)；另有 aliyun CLI，见 [CLI 示例](https://help.aliyun.com/en/polardb/cli-integration-example)。
- 没有类似 RDS Data API 的 HTTPS SQL 接口（**未查证**），所以 SQL 只能走本地 MCP 或驱动。与 Aurora DSQL 同档，给 2 分。

#### C2 快速临时供给与分支：1 分 · 证据：文档

- 建 Serverless 集群要 10–15 分钟，见 [创建 Serverless 集群](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-a-serverless-cluster)。
- 没有分支。"克隆集群"是建一个新集群并复制克隆开始前已有的数据，企业版会克隆账号和 TDE 配置，不克隆参数、白名单和 SSL，耗时没有给出，见 [克隆集群](https://help.aliyun.com/en/polardb/polardb-for-postgresql/clone-a-cluster-1)。按规则 2，"只有慢速完整复制、没有快速创建"记 1 分。

#### C3 成本模型：2 分 · 证据：文档

- Serverless 每节点的最小 PCU 可设 1–31，按 0.5 PCU 步长扩缩；可以开"无活动暂停"，检测周期在购买页默认 60 分钟、之后可改，暂停期间只收存储费，有连接时自动恢复，见 [创建 Serverless 集群](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-a-serverless-cluster)。
- 单价：Serverless 计算包统一 ¥0.38 / PCU·小时，等于中国内地 Serverless 原价的 95%，由此推算内地按量单价约 **¥0.40 / PCU·小时**（**推断**），海外区域按抵扣系数更贵（新加坡 1.9 倍），见 [Serverless 计算包](https://help.aliyun.com/en/polardb/polardb-for-mysql/serverless-computing-package)。
- 不给 3 分：暂停最短检测 5 分钟（MySQL 版文档写 5 分钟到 24 小时，见 [自动启停](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/set-automatic-manual-start-stop-serverless-cluster)），建库 10–15 分钟，没有免费库额度。和 Aurora PostgreSQL 同档。

#### C4 关系 + 向量 + 全文：3 分 · 证据：文档

- **向量**：pgvector 0.8.0（PG 11 上是 0.5.0），另有阿里自研的 PASE，见 [支持的扩展](https://help.aliyun.com/en/polardb/polardb-for-postgresql/list-of-supported-plug-ins)。
- **全文**：同一扩展列表里有 **zhparser**（中文全文）、**pg_jieba**（中文分词）、pg_bigm（二元组索引）、rum；另有基于 `pg_search` 的 BM25 全文检索，支持短语、模糊、正则等查询，见 [全文检索快速入门](https://help.aliyun.com/en/polardb/polardb-for-postgresql/quick-start)。
- **库内 AI**：`polar_ai` 扩展可以在 SQL 里调用百炼的 embedding 模型，并做文档切块、向量化、问答的一体化 RAG，见 [Build a RAG system](https://help.aliyun.com/en/polardb/polardb-for-postgresql/build-a-rag-system)。
- 和本仓库[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md) 对照：Supabase 的短板是平台没有 zhparser / pg_jieba，只能用 PGroonga（recall@10 0.558）。PolarDB PostgreSQL 版同时有两种中文分词器，理论上能补上这一块，但**未实测**。

#### C5 细粒度最小权限：2 分 · 证据：文档

- RAM 自定义策略可以把动作限定到具体集群 ID（`acs:polardb:*:*:*/<集群 ID>`），也可以加条件，见 [自定义 RAM 策略](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/authorize-ram-users-to-manage-polardb-by-using-custom-policies)（MySQL 版页面，PostgreSQL 版共用同一套 RAM 资源格式）。
- 数据库层：PostgreSQL 角色和授权；RLS 是社区内核功能，PolarDB 官方称 100% 兼容 PostgreSQL（见第 1 节），本文没找到 PolarDB 专门的 RLS 页面（**推断可用**，不作为给分依据）。
- 扣分点：没有找到类似 IAM 数据库认证那种短时效的数据库令牌，MCP 连库用的是长期密码。

#### C6 护栏：2 分 · 证据：文档

- 服务端：RAM 策略可以只授予只读的 OpenAPI 动作；托管 OpenAPI MCP 在 OAuth 模式下以授权用户的身份执行，权限不超过用户本人，见 [OpenAPI MCP Server 指南](https://help.aliyun.com/en/openapi/user-guide/openapi-mcp-server-guide)；数据库只读角色。
- 客户端：本地 MCP 的 `INSERT`、`UPDATE`、`DELETE`、DDL 默认全部关闭，要用环境变量逐项打开；实现是用 sqlparse 扫描关键字，并拒绝一次执行多条语句（2026-06 仓库代码）。这是尽力拦截，不是安全边界。
- 没有分支当沙箱，也没有破坏性操作确认。和 Aurora PostgreSQL 的 GA 部分同档。

#### C7 可观测与审计：3 分 · 证据：文档

- SQL 洞察（DAS 提供）记录全量 SQL，可以检索、分析、导出，用于安全审计，见 [SQL Explorer](https://help.aliyun.com/en/polardb/polardb-for-postgresql/sql-explorer-1)；扩展列表里也有 `pgaudit`，见 [支持的扩展](https://help.aliyun.com/en/polardb/polardb-for-postgresql/list-of-supported-plug-ins)。
- 控制面：ActionTrail 记录 agent 的 RAM 用户或角色身份；官方建议在 agent 层记录调用者信息并和 ActionTrail 关联，做端到端审计，见 [OpenAPI MCP Server 指南](https://help.aliyun.com/en/openapi/user-guide/openapi-mcp-server-guide)。
- agent 可查询：`polardb-openapi-mcp-server` 有查慢日志、节点和集群性能的工具，见 [MCP 仓库](https://github.com/aliyun/alibabacloud-polardb-mcp-server)。

#### C8 实时 / 事件：2 分 · 证据：文档

- 支持逻辑复制，控制台可以查看和管理复制槽，见 [订阅管理](https://help.aliyun.com/en/polardb/polardb-for-postgresql/subscription-management)；DTS 可以在集群之间同步，见 [迁移与同步](https://help.aliyun.com/en/polardb/polardb-for-postgresql/migration-and-synchronization)。
- 没有直接推给前端的实时订阅服务（PolarDB Supabase 有 Realtime，但不在本形态里）。

#### C9 队列 / 定时：1 分 · 证据：文档

- `pg_cron` 1.5（PG 11 上是 1.2）可用，见 [支持的扩展](https://help.aliyun.com/en/polardb/polardb-for-postgresql/list-of-supported-plug-ins)。扩展列表里没有 pgmq，库内没有持久化队列。Serverless 暂停期间 `pg_cron` 任务是否会唤醒集群，**未查证**。

#### C10 LLM 友好：2 分 · 证据：文档

- llms.txt 和 `.md` 页面（同 3.1）；本地 MCP 的资源能列 schema、表和字段；官方 Skills 里的 `alibabacloud-polardb-ai-assistant` 覆盖 PolarDB MySQL / PostgreSQL 的巡检、诊断、参数、备份、安全审计等运维问题，见 [aliyun/alibabacloud-aiops-skills](https://github.com/aliyun/alibabacloud-aiops-skills)。没有文档检索 MCP 工具，给 2 分。

### 3.3 PolarDB MySQL 版 Agentic Database：主分 20/30

#### C1 Agent 可操作接口：3 分 · 证据：文档

- **托管远程 MCP**：地址 `https://mcp-polardb.cn-hangzhou.aliyuncs.com/mcp/`，Streamable HTTP。客户端第一次连接拿到 401 和 OAuth 元数据，自动走标准 OAuth；第二步在浏览器里开通一个专属实例（约 1 分钟），之后客户端用 MCP token 调 `run_sql` 等 SQL 工具；QoderWork 的连接器市场里有一键接入，Cursor、Claude Desktop 也能用，见 [通过 MCP 接入](https://help.aliyun.com/en/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork)。
- **分支也走 SQL**：`CREATE BRANCH`、`SET SESSION branch`、`DROP BRANCH`，文档说明在 Agentic Database 里这些操作都可以由 agent 通过 MCP 调用完成，见 [AgenticDB - Branch](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-agentic-database-branch)。
- **控制面**：托管 OpenAPI MCP Server、OpenAPI、aliyun CLI（同 3.2）。文档称支持"MCP / CLI 原生交互"和企业 SSO，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database)，CLI 的具体命令**未查证**。
- 这是 PolarDB 唯一一个"托管 MCP 能直接跑 SQL"的形态，和 Aurora PostgreSQL（托管 AWS MCP + Data API）同档。保留：MCP 只在杭州；工具清单除 `run_sql` 外没有完整列出（**未查证**）。

#### C2 快速临时供给与分支：3 分 · 证据：文档

- **快速创建**：预热池预分配把建实例缩短到秒级；表格对比里 Agentic Database 的"创建速度"写秒级，集群版和敏态 Serverless 是分钟级，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database)。经 MCP 开通专属实例约 1 分钟，见 [通过 MCP 接入](https://help.aliyun.com/en/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork)。
- **带数据的 CoW 分支**：实例、库、表三级分支，一条 SQL 秒级完成，和数据量无关；语句返回时分支即可用，不用等数据复制；读写和 DDL 都互不影响，见 [AgenticDB - Branch](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-agentic-database-branch)。按规则 2 记 3 分。
- **限制**（同一页面）：要求每表独立表空间；不支持压缩行格式表、加密表、分区表、有外键或触发器的表；不支持视图、存储过程和事件；不支持多主集群和二级缓存；不支持从分支再分支；分支不能合并回源；建 fork 时会在源表上持有 MDL 锁；分叉表第一次读继承的页会有额外 I/O。生产 schema 里只要有外键或分区表，就不能对那些表开分支，这一点对编码 agent 影响很大。

#### C3 成本模型：3 分 · 证据：文档

- 0–8 PCU，PCU 下限为 0，无负载时不收计算费、实例常驻；按每 PCU 每秒计费、按小时结算；存储默认 ESSD PL1，按实际用量计费，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database)。没有单库月费；多个分支在同一实例里共享计算。
- **保留**：PCU 单价文档只链接到"计算节点"计费页，本文没有找到 Agentic 形态的具体单价（**未查证**，第 8 节按普通 Serverless 的 ¥0.40 推断）；同一页面里弹升粒度一处写 0.1 PCU、一处写 0.5 PCU，前后不一致；8 PCU 上限意味着大量并发会话要分多个实例；免费额度未查证。

#### C4 关系 + 向量 + 全文：3 分 · 证据：文档

- 文档称支持标量正排索引、倒排索引和向量检索的多路融合召回，并提供 Chunk Parser、Embedding、Rerank 等模型管道算子，用于 RAG 和 ChatBI，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database)。
- 底层能力见 3.4 节 C4（`VECTOR` 类型、HNSW、列存索引全文检索、`EMBEDDING()`）。Agentic 形态的内核版本是否满足向量索引要求的 8.0.2.2.30，**未查证**。

#### C5 细粒度最小权限：2 分 · 证据：文档

- MCP 的 OAuth 只请求 `openid`、`aliuid`、`profile` 三个作用域，不申请操作任何云资源的权限；每个用户只能操作绑定给自己的专属实例；同一主账号下的 RAM 用户各自开通、互不干扰；MCP token 自动刷新，refresh token 默认 30 天有效，见 [通过 MCP 接入](https://help.aliyun.com/en/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork)。
- 多租户：同一集群内建多个租户，每个租户有独立的库命名空间、用户命名空间（`user@tenant`）和 CPU 配额，租户内账号不能访问系统租户或其他租户，泄露一个凭证只影响一个租户，见 [多租户与资源隔离](https://help.aliyun.com/en/polardb/polardb-for-mysql/multi-tenant-and-resource-control)。这比 RLS 的边界更硬。
- 扣分点：登录 MCP 的账号要有 `AliyunRAMFullAccess`，这是一个很宽的权限；MCP token 没有只读作用域；MySQL 没有 RLS。

#### C6 护栏：2 分 · 证据：文档

- 有：分支当沙箱；**Resource Control** 可以按 USER、DATABASE、CONNECTION、QUERY 给 CPU 设上限，防止 LLM 生成的全表扫描拖垮生产，也能抑制 Serverless 因异常查询自动扩容带来的费用，比 `KILL` 更平滑，见 [多租户与资源隔离](https://help.aliyun.com/en/polardb/polardb-for-mysql/multi-tenant-and-resource-control)；凭证由 MCP Server 加密托管，不进 agent 上下文。
- 没有：文档没提托管 MCP 的只读模式或破坏性 SQL 确认（**未查证**）。Resource Control 限的是资源，不限写入。

#### C7 可观测与审计：2 分 · 证据：文档

- 多租户文档提到审计日志以 `db@tenant` 的形式标识库，说明审计日志能区分租户，见 [多租户与资源隔离](https://help.aliyun.com/en/polardb/polardb-for-mysql/multi-tenant-and-resource-control)；控制面有 ActionTrail（同 3.2）。
- Agentic 形态是否提供 SQL 洞察、MCP 每次工具调用是否留痕，**未查证**。

#### C8 实时 / 事件：0 分 · 证据：文档

- Agentic 形态的文档没有提到 Binlog、DTS 或 CDC（**未查证**），不计分。

#### C9 队列 / 定时：0 分 · 证据：文档

- 分支页明说分支不支持事件（Event）；Agentic 主实例上 Event Scheduler 是否可用，**未查证**。没有队列。

#### C10 LLM 友好：2 分 · 证据：文档

- llms.txt、`.md` 页面；官方 Skills 里有 `alibabacloud-polardb-mysql-sql-lint`（28 条以上静态规则 + DAS 动态诊断，能查出不带 `WHERE` 的 `UPDATE` / `DELETE`）和 `alibabacloud-polardb-mysql-inspection`，见 [aliyun/alibabacloud-aiops-skills](https://github.com/aliyun/alibabacloud-aiops-skills)。托管 MCP 是否有 schema 工具，文档只举了 `run_sql`（**未查证**，agent 可以用 SQL 查 `information_schema`）。没有文档检索工具，给 2 分。

### 3.4 PolarDB MySQL 版企业版（集群版 + Serverless）：主分 20/30

#### C1 Agent 可操作接口：2 分 · 证据：文档

- 本地 `polardb-mysql-mcp-server`：`execute_sql` 加一组 `polar4ai_*` 工具（给表建 NL2SQL 索引、文本转 SQL、文本转图表、导入文档建知识库、知识库检索、建模型），资源能列表、字段、前 50 行和模型，见 [MCP 仓库](https://github.com/aliyun/alibabacloud-polardb-mcp-server)。控制面同 3.2。SQL 没有托管 MCP 路径，给 2 分。

#### C2 快速临时供给与分支：1 分 · 证据：文档

- 建 Serverless 集群 10–15 分钟，见 [创建 Serverless 集群](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/create-a-serverless-cluster)。
- 没有分支。一级备份是秒级 ROW 快照，但用它恢复要新建集群，约 10 分钟，见 [备份与恢复](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/backup-and-restoration)；库表恢复有 Fast Import，提交任务后约 5–10 分钟就能只读查询，和数据量无关，见 [Fast Import](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/fast-import-instructions)。按规则 2 记 1 分。

#### C3 成本模型：2 分 · 证据：文档

- Serverless 集群可以开"无活动暂停"：检测周期 5 分钟到 24 小时，没有连接就暂停，暂停后释放所有只读节点，连接到达时立即启动；只有集群地址和自定义地址的连接能触发启动，主地址不行；固定规格集群开 Serverless 功能后不支持自动启停，见 [自动启停](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/set-automatic-manual-start-stop-serverless-cluster)。暂停期间不收计算费，存储、超额备份和 SQL 洞察照收，见 [计费项](https://help.aliyun.com/en/polardb/polardb-for-mysql/billing-item)。
- 不给 3 分的理由同 3.2。

#### C4 关系 + 向量 + 全文：3 分 · 证据：文档

- **向量**：`VECTOR(N)` 类型（最多 16383 维）、距离函数、HNSW 等索引，结合列存索引（IMCI）可以做精确 KNN，支持 ACID；要求 MySQL 8.0.2 且修订版 8.0.2.2.30 以上，见 [MySQL 协议向量检索](https://help.aliyun.com/en/polardb/polardb-for-mysql/vector-index-usage)。另有 OpenSearch 协议的向量检索（IVF、PQ），见 [PolarVector](https://help.aliyun.com/en/polardb/polardb-for-mysql/polarvector-vector-search-engine)。
- **embedding**：`EMBEDDING()` 函数在 SQL 里调用百炼 text-embedding-v4/v3/v2，见 [EMBEDDING()](https://help.aliyun.com/en/polardb/polardb-for-mysql/use-the-embedding-function)。
- **全文**：8.0.1 发布说明写到列存索引全文索引新增 BM25 打分、短语查询、组合查询和同义词，并修过 InnoDB FTS ngram 短语查询的问题，见 [8.0.1 发布说明](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-for-mysql-8-0-1)。PolarSearch（基于 OpenSearch，独立搜索节点，AutoETL 自动同步）提供 IK、Ansj 中文分词插件和词典管理，见 [PolarSearch](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/intelligent-search-polarsearch) 和 [分词与词典管理](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/word-segmentation-and-dictionary-management)，GA 状态见第 3 节开头。
- **库内 AI**：PolarDB for AI 可以在 SQL 里调用通义千问做情感、摘要、翻译，以及 NL2SQL 和 RAG，见 [What is PolarDB for AI](https://help.aliyun.com/en/polardb/what-is-polardb-for-ai)。

#### C5 细粒度最小权限：2 分 · 证据：文档

- 账号分高权限账号（每集群一个）、普通账号（按库授权）、全局只读账号（可以有多个，默认对全部数据只读），见 [账号类型](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/account-management-1)；RAM 按集群 ID 授权（同 3.2）；Proxy 上按账号配置动态脱敏，见 [动态脱敏](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/dynamic-data-masking)。
- 扣分点：没有 RLS，没有短时效数据库令牌。

#### C6 护栏：2 分 · 证据：文档

- 服务端：**SQL 防火墙**在 Proxy 上用黑白名单拦截高风险 SQL，例如不带 `WHERE` 的 `DELETE`，见 [SQL 防火墙](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/sql-firewalls)；全局只读账号；RAM 只读策略。Resource Control 文档写的是企业版能力（见 3.3 C6）。
- 客户端：本地 MCP 默认关闭写操作（同 3.2）。没有分支沙箱。

#### C7 可观测与审计：3 分 · 证据：文档

- SQL 洞察提供安全审计和性能诊断，中国内地 ¥0.008 / GB·小时（企业版 V0），之后的版本由 DAS 计费，见 [SQL 洞察计费](https://help.aliyun.com/en/polardb/polardb-for-mysql/sql-insight-optional)；控制面 ActionTrail；`polardb-openapi-mcp-server` 能查慢日志和性能。安全能力总览见 [Security Capabilities](https://help.aliyun.com/en/polardb/polardb-for-mysql/security-capabilities)。

#### C8 实时 / 事件：2 分 · 证据：文档

- Binlog 要手动开启，另有大事务优化，见 [Binlog 管理](https://help.aliyun.com/zh/polardb/polardb-for-mysql/user-guide/binlog-management)；DTS 可以同步到 AnalyticDB、RDS 等，AutoETL 可以同步到 PolarSearch。没有面向前端的订阅。

#### C9 队列 / 定时：1 分 · 证据：文档

- 支持 MySQL `CREATE EVENT` 定时任务，官方用它自动增删分区，见 [自动化管理分区](https://help.aliyun.com/zh/polardb/polardb-for-mysql/user-guide/automated-management-of-partitions)；另有原生 TTL 按时间列删过期行，见 [TTL 概述](https://help.aliyun.com/zh/polardb/polardb-for-mysql/user-guide/ttl-overview)。没有队列。

#### C10 LLM 友好：2 分 · 证据：文档

- 同 3.3 C10，另有本地 MCP 的 schema 资源。没有文档检索工具。

### 3.5 PolarDB-X 企业版（分布式）：主分 14/30（含预览 15/30）

#### C1 Agent 可操作接口：2 分 · 证据：文档

- 官方 `polardbx-mcp`（npm，本地运行），工具只有 `query`、查看实例状态、列出 PolarDB-X 专有命令，资源提供每张表的 schema，见 [alibabacloud-polardbx-mcp-server](https://github.com/aliyun/alibabacloud-polardbx-mcp-server)；控制面走托管 OpenAPI MCP、OpenAPI 和 CLI。给 2 分。
- PolarDB-X Zero（公测）另有 `polardbx-zero-mcp`，首页写 10 个工具、不需要 API Key，见 [zero.polardbx.com](https://zero.polardbx.com)，不改变分数。

#### C2 快速临时供给与分支：1 分 · 证据：文档

- 没有分支。克隆实例用 `RestoreDBInstance`，是从备份恢复出新实例，见 [RestoreDBInstance](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-restoredbinstance)；建实例和克隆的耗时**未查证**。按规则 2 记 1 分。
- 含预览：PolarDB-X Zero 一次无认证 HTTP 调用、几秒拿到连接串，TTL 默认 1 天、最长 30 天，每个 IP 最多 2 个活跃实例、每分钟最多建 5 个，见 [PolarDB-X Zero](https://help.aliyun.com/en/polardb/polardb-for-xscale/polardb-x-zero) 和 [SKILL.md](https://zero.polardbx.com/SKILL.md)。有快速创建、没有分支，仍是 1 分。

#### C3 成本模型：0 分 · 证据：文档

- 只有包年包月和按量付费，没有 Serverless 或自动暂停（PolarDB-X 文档目录里**没有找到**相关功能）。企业版最小规格按量：计算节点 2 核 8 GB ¥0.846 / 小时，存储节点 2 核 8 GB ¥1.974 / 小时，见 [实例规格与价格](https://help.aliyun.com/en/polardb/polardb-for-xscale/instance-types-2)。Zero 免费但只是公测沙箱。

#### C4 关系 + 向量 + 全文：主分 2 分（含预览 3 分）· 证据：文档

- 向量：标准版和企业版都支持 `VECTOR(N)`（float32）和 HNSW 索引；基础能力要求存储节点版本 2026-06-05 之后，标量 + 向量混合检索要求 2026-11-01 之后；只支持 InnoDB 表，见 [PolarDB-X 向量检索](https://help.aliyun.com/en/polardb/polardb-for-xscale/vector-user-guide)。AI Function 可以在 SQL 里调用 `AI_PROMPT`、`AI_EMBEDDING`、`AI_TEXT2SQL`，见 [AI Function](https://help.aliyun.com/en/polardb/polardb-for-xscale/ai-function)。
- 全文：Search 引擎（OpenSearch 兼容，IK 分词）和基于它的 Search Index / Search View 目前是**邀测**，见 [What is Search engine](https://help.aliyun.com/en/polardb/polardb-for-xscale/what-is-search-engine) 和 [Search Index](https://help.aliyun.com/en/polardb/polardb-for-xscale/search-index-overview)。企业版上能否直接用 InnoDB `FULLTEXT`，**未查证**。所以主分只有关系 + 向量，记 2；含预览加上全文和混合检索，记 3。

#### C5 细粒度最小权限：1 分 · 证据：文档

- RAM、MySQL 账号权限，另有"三权分立"（安全员、审计员账号），见 [EnableRightsSeparation](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-enablerightsseparation)。没有 RLS，没有短时效令牌；官方 MCP 用长期密码连库。和 TiDB Cloud 同档。

#### C6 护栏：1 分 · 证据：文档

- `polardbx-mcp` 的 README 没有任何只读开关或写操作限制，唯一可靠的护栏是数据库账号权限。Zero 的 SKILL.md 说明每个实例给的是完整管理员权限。

#### C7 可观测与审计：3 分 · 证据：文档

- SQL 审计写到日志服务（SLS），可以设 30–365 天保留，见 [EnableSqlAudit](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-enablesqlaudit)；`QueryColumnarLog` API 可以对审计和慢查询日志跑单条 `SELECT`，agent 能直接用 API 查"做过什么"，见 [QueryColumnarLog](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-querycolumnarlog)；控制面 ActionTrail。

#### C8 实时 / 事件：2 分 · 证据：文档

- CDC 组件提供兼容 MySQL 的全局 Binlog，有 Binlog 大小、保留时间等管理 API，见 [DescribeCdcInfo](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-describecdcinfo)。没有面向前端的订阅。

#### C9 队列 / 定时：0 分 · 证据：文档

- 企业版不支持 `CREATE EVENT`；标准版语法兼容但出于安全原因拦截，见 [MySQL 兼容性](https://help.aliyun.com/en/polardb/polardb-for-xscale/mysql-compatibility)。没有队列。

#### C10 LLM 友好：2 分 · 证据：文档

- llms.txt；官方 Skills 有 `alibabacloud-polardbx-sql`（分区键、GSI、CCI、TTL 等 PolarDB-X 与 MySQL 差异）、`alibabacloud-polardbx-ops`、`alibabacloud-polardbx-ai-assistant`，见 [aliyun/alibabacloud-aiops-skills](https://github.com/aliyun/alibabacloud-aiops-skills)；MCP 提供表 schema。没有文档检索工具，给 2 分。

## 4. 分支 / 克隆深入

### 4.1 四种"复制一份"的方式怎么选

| | MySQL 版 Agentic：Branch / Fork | PostgreSQL 版 Agentic：Branch | 企业版：克隆集群 / 备份恢复 | PolarDB-X：RestoreDBInstance |
|---|---|---|---|---|
| 粒度 | 实例、库、表三级 | 集群级（每个分支是一个数据库集群） | 整个集群；MySQL 版另有库表恢复 | 整个实例 |
| 是否带数据 | 带，创建时刻的一致快照 | 带，源分支创建时刻的数据 | 带，克隆开始前已有的数据 | 带 |
| 机制 | Timeline 快照 + CoW 页，改写时分离到分支自己的表空间 | CoW，数据在 OSS 上 | 从快照 / 备份恢复成完整副本 | 从备份恢复 |
| 速度 | 秒级，和数据量无关 | 秒级（厂商说法） | 新建集群 10–15 分钟；快照恢复约 10 分钟；Fast Import 5–10 分钟可读 | 未查证 |
| 计算 | 和源共用同一实例（0–8 PCU） | 分支有独立计算和连接串，没有计算节点时自动分配 | 新集群自己的计算 | 新实例自己的计算 |
| 怎么切换 | `SET SESSION branch = 'dev'`，不换连接 | 换连接串 | 换连接串 | 换连接串 |
| 数量上限 | 文档没写（**未查证**） | 每项目 10 个；数据库集群配额默认 1，可调 | 受集群配额限制（**未查证**） | 未查证 |
| 能否再分支 | 不能 | 文档没写（**未查证**） | — | — |
| 能否合并回源 | 不能 | 文档没写（**未查证**） | 不能 | 不能 |
| 主要限制 | 分区表、外键、触发器、加密表、压缩表、视图、存储过程、事件都不支持 | 区域只有杭州、北京 | 慢 | 慢，按节点计费 |

来源：[AgenticDB - Branch](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-agentic-database-branch)、[PG Agentic 基本概念](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-and-manage-polardb-postgresql-agentic-database-instance)、[PG Agentic MCP](https://help.aliyun.com/en/polardb/polardb-for-postgresql/access-polardb-postgresql-agentic-database-via-mcp-server)、[PG 克隆集群](https://help.aliyun.com/en/polardb/polardb-for-postgresql/clone-a-cluster-1)、[MySQL 备份与恢复](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/backup-and-restoration)、[Fast Import](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/fast-import-instructions)、[RestoreDBInstance](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-restoredbinstance)。

### 4.2 和 Neon、Aurora、Supabase 的分支比

- **MySQL 版 Agentic 的分支是"库内分支"**：分支和主分支住在同一个实例里，切分支只是一个会话变量，没有新的连接串，也没有新的计算。好处是快、便宜，一个实例里可以放很多 agent 任务的分支；代价是所有分支共享 0–8 PCU 的计算，一个分支上的重查询会拖慢别的分支（要用 Resource Control 限 CPU），而且隔离的边界是会话变量，不是网络或账号。官方推荐的组合是"每个 agent 团队一个租户、每个任务一个分支、Resource Control 兜底"，见 [多租户与资源隔离](https://help.aliyun.com/en/polardb/polardb-for-mysql/multi-tenant-and-resource-control)。
- **PostgreSQL 版 Agentic 的分支更像 Neon**：每个分支一个数据库集群、一个连接串，按项目组织，MCP 有 `create_branch` / `delete_branch` / `get_connection_string`。和 Neon 的差别：每项目只能 10 个分支（Neon 按计划给更多），没有文档写明的快照 / 回滚 / TTL（Aurora 分支必须设 TTL）。PostgreSQL 版的对比表里把 Supabase 的分支写成"只有 schema"，这里的 Supabase 指 PolarDB Supabase，见 [What is](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database)。
- **敏感数据**：Aurora 分支会继承父集群的动态脱敏策略（04c 第 4 节）。PolarDB 的两种 Agentic 分支文档都没提脱敏继承（**未查证**）。MySQL 版企业版的动态脱敏做在 Proxy 上、按账号配置；如果 agent 用的账号在脱敏规则里，分支数据是否同样被遮盖，要实测。
- **外部副作用**：和其他产品一样，CoW 只隔离库内数据。PolarDB for AI、`polar_ai`、`EMBEDDING()` 在分支里调用外部模型，照样会产生调用和费用。

### 4.3 给编码 agent 的推荐流程（MySQL 版 Agentic）

```mermaid
sequenceDiagram
    participant Admin as 管理员（一次性）
    participant DB as Agentic 实例（main）
    participant Ag as 编码 agent
    participant MCP as 托管 MCP（杭州）
    Admin->>DB: 建租户 tenant_agent_1 + 专用账号；Resource Control 给账号设 max_cpu
    Admin->>DB: 确认要分支的表没有外键、分区、触发器
    Ag->>MCP: OAuth 登录（openid / aliuid / profile）
    Ag->>MCP: run_sql：CREATE BRANCH task_1423 WITH DATABASE app
    Ag->>MCP: run_sql：SET SESSION branch = 'task_1423'，再跑 ALTER TABLE 和测试
    alt 测试通过
      Ag->>Ag: 生成迁移脚本，提 PR，由人在 main 上执行
    else 失败
      Ag->>MCP: run_sql：DROP BRANCH task_1423
    end
```

依据：[AgenticDB - Branch](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-agentic-database-branch)、[多租户与资源隔离](https://help.aliyun.com/en/polardb/polardb-for-mysql/multi-tenant-and-resource-control)、[通过 MCP 接入](https://help.aliyun.com/en/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork)。要点：

- `SET SESSION branch` 是会话级的，连接池复用连接时可能把别的会话留在分支上；关闭分支视图要显式 `SET SESSION branch = ''`（文档说明空值表示全局可见，是默认值）。这一点在共享连接池的 agent 框架里容易出错，**未实测**。
- 分支不能合并回源，结果要由应用逻辑或人工迁移回 main，这和 Aurora、Neon 一样。

## 5. MCP 与安全模型

| 层 | PG-Agentic | MY-Agentic | PG-EE / MY-EE | PX-EE |
|---|---|---|---|---|
| SQL MCP | `mcp-server-polardb-agentic`，本地 stdio | 托管远程 MCP（Streamable HTTP，仅杭州） | `polardb-postgresql-mcp-server` / `polardb-mysql-mcp-server`，本地 stdio 或 SSE | `polardbx-mcp`，本地 |
| 控制面 MCP | 同一 MCP 管项目和分支；托管 OpenAPI MCP | 托管 OpenAPI MCP | 本地 `polardb-openapi-mcp-server`；托管 OpenAPI MCP | 托管 OpenAPI MCP |
| 认证 | API Key（`pagc_key_`，绑定集群 + 租户）+ RAM AccessKey | OAuth（只要身份作用域）→ MCP token，refresh token 30 天 | 数据库账号密码；OpenAPI 用 AccessKey 或 OAuth | 数据库账号密码 |
| 只读 | **不支持**（FAQ 明说） | 文档未提（**未查证**） | 写操作默认关，sqlparse 关键字判断，客户端尽力 | 无 |
| 破坏性操作确认 | 删项目、删分支、`DROP` / `DELETE` / `TRUNCATE` 需确认 | 未查证 | 无 | 无 |
| 凭证进不进 agent 上下文 | 不进 | 不进 | 进（环境变量里的密码） | 进 |
| 范围 | API Key 只能访问绑定的集群和租户 | 每个用户只能操作自己的专属实例；`user@tenant` 租户隔离 | RAM 按集群 ID；数据库授权 | RAM；数据库授权 |
| 资源护栏 | — | Resource Control 按用户 / 库 / 连接 / 查询限 CPU | MySQL：SQL 防火墙、Resource Control | — |
| 审计 | ActionTrail；SQL 审计未查证 | 审计日志按 `db@tenant` 标识；ActionTrail | SQL 洞察、pgaudit（PG）、ActionTrail | SQL 审计到 SLS、`QueryColumnarLog`、ActionTrail |

来源：见第 3 节各项。补充三点：

1. **托管 OpenAPI MCP Server** 有核心版（自动覆盖全部 OpenAPI，LLM 用语义检索找 API）和自定义版（只暴露选定的 API，可以改描述和参数）。OAuth 模式下 agent 的权限不超过授权用户本人，ActionTrail 记录的是该用户；AccessKey 模式建议只给 `AliyunOpenAPIMCPServerStaticCredentialAccess` 加业务需要的 API 权限，见 [OpenAPI MCP Server 指南](https://help.aliyun.com/en/openapi/user-guide/openapi-mcp-server-guide)。对 agent 来说，**用自定义版只挑只读 API** 是目前最接近"服务端只读"的做法。
2. **DMS 的 MCP**：数据管理服务 DMS 的 MCP 宣称支持实例、库、表、字段、行级的访问控制，见 [alibabacloud-dms-mcp-server](https://github.com/aliyun/alibabacloud-dms-mcp-server)；旧版 DMS MCP 将在 2026-12-30 停用，改为 Agent Data Gateway MCP，新 token 专为 agent 设计、权限更细，见 [升级公告](https://help.aliyun.com/en/dms/announcement-upgrade-dms-mcp-to-agent-data-gateway-mcp)。它不是 PolarDB 自带的，本文没有核对细节，不计分，但想在 SQL 层做细粒度控制时值得评估。
3. **提示注入**：PolarDB 的几个 MCP 文档都没有提到对 SQL 结果做防注入包裹（**未查证**）。04 第 4.1 节的"lethal trifecta"在这里同样成立。PostgreSQL 版 Agentic 自己的建议也是：MCP 只用于受控的开发、测试或 IDE 流程，逐次审核 LLM 请求的操作；生产负载用连接串和驱动直连，见 [MCP 文档](https://help.aliyun.com/en/polardb/polardb-for-postgresql/access-polardb-postgresql-agentic-database-via-mcp-server)。

**推荐配置**：

1. agent 只连 Agentic 分支或开发集群，不连生产。
2. MySQL 版 Agentic：每个 agent 一个租户和专用账号，Resource Control 设 `max_cpu`（文档示例 10%–20%）；登录 MCP 的 RAM 用户只用于开通，不要拿它日常跑别的事。
3. PostgreSQL 版 Agentic：每个 agent 一个 API Key、设过期时间、写清用途描述；MCP 用的 AccessKey 只挂文档里那份 13 个动作的最小权限策略。
4. 企业版：本地 MCP 保持写操作关闭，数据库账号用全局只读账号（MySQL）或只读角色（PostgreSQL）；MySQL 开 SQL 防火墙拦不带 `WHERE` 的 `DELETE` / `UPDATE`；开 SQL 洞察。
5. 控制面：用托管 OpenAPI MCP 的自定义版，只放需要的 API；OAuth 优先于长期 AccessKey。

## 6. 向量与全文检索

| | PG-EE（企业版扩展） | MY-EE | PX-EE |
|---|---|---|---|
| 向量类型与索引 | pgvector 0.8.0（HNSW / IVFFlat）、PASE | `VECTOR(N)` ≤16383 维，HNSW、FAISS_HNSW_FLAT / PQ；OpenSearch 协议另有 IVF、PQ | `VECTOR(N)`，HNSW（SQ16） |
| 中文全文 | zhparser、pg_jieba、pg_bigm、rum；`pg_search` BM25 | 列存索引全文（BM25、短语、同义词）；InnoDB FTS ngram；PolarSearch IK / Ansj | Search 引擎 IK（邀测） |
| 混合检索 | 自己用 SQL 组合（RRF 等） | PolarSearch 混合检索；MySQL 协议下自己组合 | 标量 + 向量混合过滤（2026-11 版本起）；全文混合要 Search 引擎（邀测） |
| 库内 embedding / LLM | `polar_ai`（百炼 embedding、RAG 一体化） | `EMBEDDING()`、PolarDB for AI（通义千问、NL2SQL、RAG） | `AI_EMBEDDING`、`AI_PROMPT`、`AI_TEXT2SQL` |
| 托管记忆服务 | Agent Memory（Mem0 + 图） | Agent Memory（Mem0 兼容） | Mem0、Context0 |

来源：[PG 支持的扩展](https://help.aliyun.com/en/polardb/polardb-for-postgresql/list-of-supported-plug-ins)、[PG BM25](https://help.aliyun.com/en/polardb/polardb-for-postgresql/quick-start)、[PG RAG](https://help.aliyun.com/en/polardb/polardb-for-postgresql/build-a-rag-system)、[PG 长期记忆方案](https://help.aliyun.com/en/polardb/polardb-for-postgresql/ganos-age-based-on-polardb-ai-agent-long-memory-solution)、[MySQL 向量](https://help.aliyun.com/en/polardb/polardb-for-mysql/vector-index-usage)、[PolarVector](https://help.aliyun.com/en/polardb/polardb-for-mysql/polarvector-vector-search-engine)、[MySQL 8.0.1 发布说明](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-for-mysql-8-0-1)、[PolarSearch 分词](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/word-segmentation-and-dictionary-management)、[Agent Memory](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-polardb-agent-memory)、[PolarDB-X 向量](https://help.aliyun.com/en/polardb/polardb-for-xscale/vector-user-guide)、[PolarDB-X AI Function](https://help.aliyun.com/en/polardb/polardb-for-xscale/ai-function)。

- **和本仓库实验 3 的关系**：[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md) 在 1 万条中文段落上测得 Supabase（PGroonga）关键词 recall@10 0.558、TiDB Starter `FULLTEXT ... MULTILINGUAL` 0.789。PolarDB PostgreSQL 版同时有 zhparser 和 pg_jieba 两种服务端中文分词，MySQL 版有 BM25 列存全文和 IK 分词，按功能清单看是这几家里中文全文选项最多的；但没有实测，不能说比 TiDB 好。
- **Agentic 形态的扩展清单**没有单独文档（**未查证**）。如果模式 C 打算放在 Agentic 形态上，先确认要用的扩展在那里可用。
- **embedding 模型**：库内调用的是百炼（阿里云 Model Studio）的模型，数据要在阿里云里走一遍；如果团队的 embedding 用的是 Bedrock 或 OpenAI，要在库外生成。

## 7. 区域与本仓库实验的关系

- **Agentic 形态只在中国内地**：PostgreSQL 版 Agentic Database GA 区域是杭州、北京，见 [GA 公告](https://help.aliyun.com/en/polardb/polardb-postgresql-agentic-database-commercial-launch)；MySQL 版 Agentic Database 的 MCP 服务只在杭州，见 [通过 MCP 接入](https://help.aliyun.com/zh/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork)。国际站（alibabacloud.com）上有对应的文档页面，但能否在海外区域购买**未查证**。
- **传统形态有海外区域**：见第 1 节。海外区域 Serverless 价格按抵扣系数更高，例如新加坡、香港、伦敦是内地的 1.9 倍，弗吉尼亚 1.3 倍，见 [Serverless 计算包](https://help.aliyun.com/en/polardb/polardb-for-mysql/serverless-computing-package)。
- **PolarDB Supabase** 支持杭州、上海、北京、深圳、香港、新加坡，见 [PolarDB Supabase](https://help.aliyun.com/en/polardb/polardb-for-postgresql/ai-supabase-application)。
- **本仓库的实验都在 AWS 上**：实验 3 的客户端是 us-east-1 的 EC2，被测的是 us-east-1 的 Supabase 和 TiDB Cloud Starter，见 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)；场景 01 跑在 AgentCore 上，见 [场景 01](../scenarios/01-oss-intel-agent/README.md)。PolarDB 不在 AWS 上运行，从 AWS 区域访问阿里云区域的延迟、跨云网络和数据出境要求都没有测过，也不在本文范围内。如果 agent 运行时在 AWS 上而数据库在杭州，04 实验 4 那类冷启动 / 连接延迟的结论不能直接套用。
- **控制台和文档语言**：中国站文档有中英文两版，本文引用的英文页面来自 help.aliyun.com/en（中国站英文版），国际站另有一套 llms.txt，见 [alibabacloud.com/help/llms.txt](https://www.alibabacloud.com/help/llms.txt)。

## 8. 模式 D 成本示例：每月 1,000 个短命 agent 库

**假设**（与 [04a 第 7 节](04a-neon.md) 和 [04c 第 9 节](04c-aurora.md) 相同）：每月 1,000 个 agent 会话，每会话一个独立库或分支；模板约 100 MB；会话实际活跃 30 分钟；会话内新写入约 10 MB；不计出流量。

- **D1**：会话结束即删，库存在约 1 小时。
- **D2**：保留 7 天，平均同时存在约 1,000 × 168 / 730 ≈ 230 个。

单价：PG-Agentic ¥0.35 / PCU·小时（[GA 公告](https://help.aliyun.com/en/polardb/polardb-postgresql-agentic-database-commercial-launch)）；MY-Agentic 的单价没查到，按内地 Serverless 原价 ¥0.40 / PCU·小时推断（¥0.38 计算包 = 原价 95%，见 [Serverless 计算包](https://help.aliyun.com/en/polardb/polardb-for-mysql/serverless-computing-package)）；PolarDB-X 企业版最小规格 CN + DN 按量 ¥0.846 + ¥1.974 = ¥2.82 / 小时（[实例规格与价格](https://help.aliyun.com/en/polardb/polardb-for-xscale/instance-types-2)）。存储单价（PG-Agentic 的 OSS、MY-Agentic 的 ESSD PL1）都**未查证**，下表只算计算。汇率按 1 USD ≈ 7.1 CNY（**假设**）。

### PG-Agentic：每会话一个分支

计算：假设分支活跃时平均 0.5 PCU（文档写的弹升粒度）到 1 PCU，活跃 30 分钟 + 闲置检测约 1 分钟（**假设**，文档只说秒级检测）= 31 分钟；1,000 个 ≈ **258–517 PCU·小时**。闲置分支缩到 0，所以 D2 的计算量和 D1 一样。

| 方案 | 计算 | 存储 | 配额 | 月合计（只算计算） |
|---|---|---|---|---|
| D1 每会话一个分支，用完即删 | 258–517 × ¥0.35 ≈ ¥90–181 | 分支改动 10 MB，约 0.014 GB·月 | 同时存在的分支很少，1 个项目够 | **≈ ¥90–181（≈ $13–25）** |
| D2 每会话一个分支，保留 7 天 | 同上 | 分支改动约 2.3 GB·月 + 每个项目一份模板 | 同时约 230 个分支 > 每项目 10 个，至少 23 个项目，数据库集群配额要从默认 1 调高 | **≈ ¥90–181（≈ $13–25）+ 存储** |

### MY-Agentic：一个实例、每会话一个分支

1,000 个会话平均同时活跃约 1,000 × 0.5 / 730 ≈ 0.7 个，一个 0–8 PCU 的实例在平均负载下够用，高峰并发要多开实例。计算量同上：258–517 PCU·小时 × ¥0.40（推断）≈ **¥103–207（≈ $15–29）**。D2 的分支留在实例里，闲置时实例缩到 0，计算量不变，多出约 2.3 GB·月的 CoW 存储（单价未查证）。

如果改成"每会话一个专属实例"，开通约 1 分钟，计算同量级，但每个实例自带的备节点、最小存储是否另收费**未查证**。

### PG-EE / MY-EE：每会话一个 Serverless 集群

每个集群建 10–15 分钟，还要再花约 10 分钟从快照恢复或克隆模板数据（第 4.1 节）。计算按 1 PCU × （30 分钟活跃 + 5 分钟最短暂停检测）≈ 0.58 PCU·小时，1,000 个 ≈ 583 PCU·小时 × ¥0.40 ≈ **¥233（≈ $33）**，建库期间是否计费未查证。D2 暂停后只收存储。钱不是问题，问题是每个会话开库要等 20 分钟以上，对 30 分钟的会话来说不可用。

### PX-EE：每会话一个实例

D1：1,000 × 1 小时 × ¥2.82 ≈ **¥2,820（≈ $397）**；D2：1,000 × 168 小时 × ¥2.82 ≈ **¥473,760（≈ $66,700）**。不缩到零，不适合模式 D。PolarDB-X Zero（公测）免费，但每个 IP 最多 2 个活跃实例，只能做原型。

### 对比

| | D1（1 小时） | D2（保留 7 天） | 开库要等多久 | 是否带模板数据 | 主要上限 |
|---|---|---|---|---|---|
| PG-Agentic 分支 | ≈ $13–25 | ≈ $13–25 + 存储 | 秒级（厂商说法） | 是（CoW） | 10 个分支 / 项目，集群配额默认 1，杭州 / 北京 |
| MY-Agentic 分支 | ≈ $15–29（单价推断） | ≈ $15–29 + 存储 | 秒级 | 是（CoW） | 0–8 PCU / 实例；分区表、外键、触发器表不能分支；MCP 仅杭州 |
| PG-EE / MY-EE Serverless | ≈ $33 | 存储为主 | 20 分钟以上 | 要恢复 / 克隆 | 建库慢 |
| PX-EE | ≈ $397 | ≈ $66,700 | 未查证 | 要恢复 | 不缩到零 |
| Aurora PostgreSQL 分支（预览，04c） | ≈ $35–52 | ≈ $35–53 | 未查证 | 是（CoW） | 50 个 / 集群，3 个区域 |
| Aurora DSQL（04c） | ≈ $7–159 | ≈ $15–167 | 秒级 | 否 | 20 个集群 / 区域 |
| Neon Launch / Scale（04a） | ≈ $16–18 | ≈ $24–41（按项目）/ $361（按分支） | 官方称秒级 | 是（CoW） | API 700 次 / 分钟 |
| Supabase Pro（04a） | ≈ $38 | ≈ $2,283 | 分钟级 | 否 | 按实例小时计费 |
| TiDB Cloud Starter（04b，保留 24 小时） | ≈ $12（另一套假设） | — | 秒级 | 是（分支，预览） | — |

解读：

- 两个 Agentic 形态的计算单价（¥0.35–0.40 / PCU·小时，约 $0.05–0.06）和 Aurora Serverless v2 的 $0.12 / ACU·小时相比便宜一半以上（PCU 约 1 核 2 GB，ACU 约 2 GB 内存，两者不完全可比）。D1 和 Neon 在同一量级，D2 因为闲置不收计算费，不会像 Supabase 那样涨到上千美元，也不会像 Neon 按分支保留那样涨到 $361（前提是 PolarDB 没有按分支小时收费，文档没写，**未查证**）。
- 真正的限制是配额和区域：PG-Agentic 每项目 10 个分支、集群配额默认 1；MY-Agentic 单实例 8 PCU；两者都只在国内区域。所有数字都按标价和假设估算，**未实测**账单。

## 9. 结论（按 agent 模式）

判断以 GA 功能为准。分数相同的形态，在不同模式下的结论差别很大，所以选型以这张表为准。

| 产品形态 | A. 编码 Agent | B. AI App Builder | C. 记忆 / RAG / 工作流状态 | D. 每会话一个临时库 |
|---|---|---|---|---|
| **PG-Agentic**（主分 18） | **是**：优势是 GA 的秒级 CoW 分支、MCP 能直接建分支和拿连接串、凭证不进上下文；阻碍是 MCP 只能本地运行、没有只读模式、只在杭州 / 北京 | **部分是**：租户 / 项目 / API Key 分层适合平台给每个用户一个空间；阻碍是只有数据库，Auth、Storage 要用 PolarDB Supabase 或自己拼 | **部分是**：文档称支持向量、全文、图；阻碍是 Agentic 形态的扩展清单、SQL 审计、CDC、`pg_cron` 都查不到 | **是**：便宜（约 $13–25）、秒级、闲置归零；阻碍是每项目 10 个分支、集群配额默认 1 |
| **PG-EE**（主分 20） | **弱**：没有分支，建库 10–15 分钟，只能在共享开发库上试 | **弱**：每用户一个集群太慢、太贵 | **是**：pgvector + zhparser / pg_jieba / BM25、`polar_ai`、SQL 洞察、pgaudit、逻辑复制、`pg_cron`；这是 PolarDB 里做 agent 记忆最完整的形态 | **否**：开库 20 分钟以上 |
| **MY-Agentic**（主分 20） | **是**：一条 `CREATE BRANCH` 秒级拿到带数据的分支，托管 MCP + OAuth；阻碍是有外键、分区、触发器的表不能分支，分支不能合并，MCP 只在杭州 | **部分是**：OAuth 后自动给每个用户开专属实例，`user@tenant` 租户隔离；阻碍是登录要 `AliyunRAMFullAccess`，没有全栈后端 | **部分是**：向量 + 倒排 + 模型管道；阻碍是没有 RLS，CDC、事件、SQL 审计在 Agentic 形态查不到 | **是**：一个实例里放很多分支，闲置归零；阻碍是单实例 8 PCU、单价未公开 |
| **MY-EE**（主分 20） | **弱**：没有分支；SQL 防火墙和全局只读账号适合只读诊断 agent | **弱** | **大体是**：`VECTOR` + HNSW、列存 BM25 全文、PolarSearch 中文分词、SQL 洞察、Binlog、`CREATE EVENT`；阻碍是没有 RLS | **否** |
| **PX-EE**（主分 14，含预览 15） | **弱**：没有分支；Zero（公测）可以秒级拿一个空库 | **否**：按节点计费，不缩到零；BaaS 还在公测 | **部分是**：向量 GA、审计和 CDC 强、能水平扩展；阻碍是全文检索还在邀测、没有定时任务、MCP 没有只读开关 | **否**：Zero 只能做原型（每 IP 2 个） |
| 自主 Agent 带写权限直连生产 | **否** | **否** | **否** | **否** |

和其他产品放在一起（04 第 6 节的"按 agent 模式看"）：

- **模式 A**：MY-Agentic 和 PG-Agentic 与 Neon、Supabase 同属"是"，比 Aurora PostgreSQL 的 GA 部分（fast clone 两步、慢）更合适，但只在中国内地可用。
- **模式 C**：PG-EE 的功能清单接近 Aurora PostgreSQL（pgvector、审计、逻辑复制），中文全文选项比 Aurora 和 Supabase 多；权限上没有 Aurora 的 15 分钟 IAM 数据库令牌和分支脱敏继承。
- **模式 D**：两个 Agentic 形态在价格和速度上接近 Neon，比 Aurora 分支（预览）便宜；配额比 Neon 紧，区域比所有 AWS 托管的选项都少。

## 10. 什么时候选 PolarDB，什么时候选 Aurora / Supabase / Neon

- **业务和用户在中国内地、已经在阿里云上，要给编码 agent 一个带真实数据的沙箱** → 选 **PolarDB MySQL 版 Agentic Database**（MySQL 栈）或 **PostgreSQL 版 Agentic Database**（PostgreSQL 栈）。上线前确认：要分支的表没有外键、分区和触发器（MySQL 版）；分支数和集群配额够用（PostgreSQL 版）；MCP 所在区域（杭州）满足合规。
- **agent 平台要在国内给每个会话一个短命库，并且在意闲置成本** → 选 **PostgreSQL 版 Agentic Database**（每个分支独立计算和连接串，更像 Neon）；如果会话之间可以共享计算，选 **MySQL 版 Agentic Database** 一个实例放多个分支。
- **生产 agent 的记忆 / RAG 要和业务数据放在一起，并且中文全文很重要** → 选 **PolarDB PostgreSQL 版企业版**（zhparser / pg_jieba / BM25 + pgvector + SQL 洞察），先用实验 3 的数据集实测召回率。
- **MySQL 栈的生产库，想让 agent 只读诊断** → **PolarDB MySQL 版企业版** + 全局只读账号 + SQL 防火墙 + 官方 `polardb-mysql-sql-lint` skill。
- **数据量大、要水平扩展的 MySQL 业务** → **PolarDB-X 企业版**；但它目前不适合当 agent 的临时库或全文检索库。
- **agent 运行时和数据都在 AWS 上** → 选 **Aurora PostgreSQL**（权限和审计最强，分支是预览）、**Neon**（模式 D 最强）或 **Supabase**（模式 B 事实标准），见 [04c](04c-aurora.md)、[04a](04a-neon.md)、[04](04-agent-ready.md)。跨云访问 PolarDB 没有测过。
- **要 DB + Auth + Storage + Functions + Realtime 一整套** → 在阿里云上看 **PolarDB Supabase**（本文未评分），在海外用 **Supabase** 或 **Neon**。
- **无论选谁**：agent 不碰生产数据或只读；凭证最小化并设置过期；保留人工审批；PolarDB 的 MCP 都没有服务端只读，所以只读要靠数据库账号和 RAM 策略来保证。

## 参考资料

PolarDB Agentic Database：

- [What is PolarDB Agentic Database（MySQL 版）](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database) · [中文版](https://help.aliyun.com/zh/polardb/polardb-for-mysql/what-is-the-polardb-agentic-database)
- [AgenticDB - Branch（MySQL 版）](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-agentic-database-branch)
- [AgenticDB - 多租户与资源隔离（MySQL 版）](https://help.aliyun.com/en/polardb/polardb-for-mysql/multi-tenant-and-resource-control)
- [通过 MCP 接入 PolarDB Agentic Database（MySQL 版）](https://help.aliyun.com/en/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork) · [中文版](https://help.aliyun.com/zh/polardb/polardb-for-mysql/access-polardb-agentic-database-through-qoderwork)
- [What is PolarDB PostgreSQL Agentic Database](https://help.aliyun.com/en/polardb/polardb-for-postgresql/what-is-polardb-postgresql-agentic-database)
- [PostgreSQL 版 Agentic Database 基本概念与集群管理](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-and-manage-polardb-postgresql-agentic-database-instance)
- [通过 MCP Server 访问 PostgreSQL 版 Agentic Database](https://help.aliyun.com/en/polardb/polardb-for-postgresql/access-polardb-postgresql-agentic-database-via-mcp-server)
- [【公测】PostgreSQL 版 Agentic Database（2026-08）](https://help.aliyun.com/en/polardb/polardb-agentic-postgresql-public-beta) · [【GA】PostgreSQL 版 Agentic Database（2026-12-01）](https://help.aliyun.com/en/polardb/polardb-postgresql-agentic-database-commercial-launch)
- [PolarDB MySQL 版发布说明](https://help.aliyun.com/en/polardb/polardb-for-mysql/release-notes) · [PolarDB MySQL 版产品公告](https://help.aliyun.com/zh/polardb/polardb-for-mysql/service-notices) · [PolarDB PostgreSQL 版产品公告](https://help.aliyun.com/en/polardb/polardb-for-postgresql/service-notices-2)

PolarDB 企业版（MySQL / PostgreSQL）：

- [MySQL 版 Serverless](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/serverless) · [创建 Serverless 集群](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/create-a-serverless-cluster) · [自动启停](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/set-automatic-manual-start-stop-serverless-cluster) · [Serverless FAQ](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/faq-20) · [计费项](https://help.aliyun.com/en/polardb/polardb-for-mysql/billing-item) · [Serverless 计算包](https://help.aliyun.com/en/polardb/polardb-for-mysql/serverless-computing-package)
- [PostgreSQL 版创建 Serverless 集群](https://help.aliyun.com/en/polardb/polardb-for-postgresql/create-a-serverless-cluster) · [PostgreSQL 版 Serverless FAQ](https://help.aliyun.com/en/polardb/polardb-for-postgresql/serverless-faq) · [克隆集群](https://help.aliyun.com/en/polardb/polardb-for-postgresql/clone-a-cluster-1)
- [MySQL 版备份与恢复](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/backup-and-restoration) · [Fast Import](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/fast-import-instructions)
- [PostgreSQL 版支持的扩展](https://help.aliyun.com/en/polardb/polardb-for-postgresql/list-of-supported-plug-ins) · [BM25 全文检索](https://help.aliyun.com/en/polardb/polardb-for-postgresql/quick-start) · [polar_ai RAG](https://help.aliyun.com/en/polardb/polardb-for-postgresql/build-a-rag-system) · [长期记忆方案](https://help.aliyun.com/en/polardb/polardb-for-postgresql/ganos-age-based-on-polardb-ai-agent-long-memory-solution)
- [MySQL 协议向量检索](https://help.aliyun.com/en/polardb/polardb-for-mysql/vector-index-usage) · [PolarVector](https://help.aliyun.com/en/polardb/polardb-for-mysql/polarvector-vector-search-engine) · [EMBEDDING()](https://help.aliyun.com/en/polardb/polardb-for-mysql/use-the-embedding-function) · [MySQL 8.0.1 发布说明](https://help.aliyun.com/en/polardb/polardb-for-mysql/polardb-for-mysql-8-0-1) · [PolarSearch](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/intelligent-search-polarsearch) · [分词与词典管理](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/word-segmentation-and-dictionary-management) · [What is PolarDB for AI](https://help.aliyun.com/en/polardb/what-is-polardb-for-ai) · [Agent Memory](https://help.aliyun.com/en/polardb/polardb-for-mysql/what-is-polardb-agent-memory) · [PolarDB AI 能力总览](https://help.aliyun.com/en/polardb/polardb-for-mysql/ability-of-polardb-ai)
- [账号类型](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/account-management-1) · [自定义 RAM 策略](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/authorize-ram-users-to-manage-polardb-by-using-custom-policies) · [SQL 防火墙](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/sql-firewalls) · [动态脱敏](https://help.aliyun.com/en/polardb/polardb-for-mysql/user-guide/dynamic-data-masking) · [安全能力](https://help.aliyun.com/en/polardb/polardb-for-mysql/security-capabilities)
- [MySQL 版 SQL 洞察计费](https://help.aliyun.com/en/polardb/polardb-for-mysql/sql-insight-optional) · [PostgreSQL 版 SQL Explorer](https://help.aliyun.com/en/polardb/polardb-for-postgresql/sql-explorer-1) · [Binlog 管理](https://help.aliyun.com/zh/polardb/polardb-for-mysql/user-guide/binlog-management) · [逻辑复制订阅管理](https://help.aliyun.com/en/polardb/polardb-for-postgresql/subscription-management) · [PostgreSQL 版迁移与同步](https://help.aliyun.com/en/polardb/polardb-for-postgresql/migration-and-synchronization) · [自动化管理分区（CREATE EVENT）](https://help.aliyun.com/zh/polardb/polardb-for-mysql/user-guide/automated-management-of-partitions) · [TTL 概述](https://help.aliyun.com/zh/polardb/polardb-for-mysql/user-guide/ttl-overview)
- [PolarDB Supabase](https://help.aliyun.com/en/polardb/polardb-for-postgresql/ai-supabase-application) · [PolarDB CLI 示例](https://help.aliyun.com/en/polardb/cli-integration-example)

PolarDB-X：

- [产品系列](https://help.aliyun.com/en/polardb/polardb-for-xscale/product-series) · [MySQL 兼容性](https://help.aliyun.com/en/polardb/polardb-for-xscale/mysql-compatibility) · [实例规格与价格](https://help.aliyun.com/en/polardb/polardb-for-xscale/instance-types-2)
- [向量检索](https://help.aliyun.com/en/polardb/polardb-for-xscale/vector-user-guide) · [AI Function](https://help.aliyun.com/en/polardb/polardb-for-xscale/ai-function) · [Search 引擎（邀测）](https://help.aliyun.com/en/polardb/polardb-for-xscale/what-is-search-engine) · [Search Index](https://help.aliyun.com/en/polardb/polardb-for-xscale/search-index-overview) · [BaaS 服务（公测）](https://help.aliyun.com/en/polardb/polardb-for-xscale/overview-of-polardb-x-baas-service)
- [PolarDB-X Zero](https://help.aliyun.com/en/polardb/polardb-for-xscale/polardb-x-zero) · [zero.polardbx.com](https://zero.polardbx.com) · [Zero SKILL.md](https://zero.polardbx.com/SKILL.md)
- API：[EnableSqlAudit](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-enablesqlaudit) · [QueryColumnarLog](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-querycolumnarlog) · [DescribeCdcInfo](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-describecdcinfo) · [RestoreDBInstance](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-restoredbinstance) · [EnableRightsSeparation](https://help.aliyun.com/en/polardb/api-polardbx-2020-02-02-enablerightsseparation)

MCP、Skills 与 LLM 友好文档：

- [OpenAPI MCP Server 指南](https://help.aliyun.com/en/openapi/user-guide/openapi-mcp-server-guide) · [aliyun/alibabacloud-api-mcp-server](https://github.com/aliyun/alibabacloud-api-mcp-server)
- [aliyun/alibabacloud-polardb-mcp-server](https://github.com/aliyun/alibabacloud-polardb-mcp-server)（MySQL、PostgreSQL、OpenAPI 三个本地 MCP，2026-12-07 读取 main 分支）· [aliyun/alibabacloud-polardbx-mcp-server](https://github.com/aliyun/alibabacloud-polardbx-mcp-server)
- [aliyun/alibabacloud-dms-mcp-server](https://github.com/aliyun/alibabacloud-dms-mcp-server) · [DMS MCP 升级为 Agent Data Gateway MCP 公告](https://help.aliyun.com/en/dms/announcement-upgrade-dms-mcp-to-agent-data-gateway-mcp)
- [aliyun/alibabacloud-aiops-skills（官方 Agent Skills）](https://github.com/aliyun/alibabacloud-aiops-skills)
- [PolarDB llms.txt](https://help.aliyun.com/en/polardb/llms.txt) · [MySQL 版](https://help.aliyun.com/en/polardb/polardb-for-mysql/llms.txt) · [PostgreSQL 版](https://help.aliyun.com/en/polardb/polardb-for-postgresql/llms.txt) · [PolarDB-X](https://help.aliyun.com/en/polardb/polardb-for-xscale/llms.txt) · [国际站 llms.txt](https://www.alibabacloud.com/help/llms.txt)

本仓库：

- [04 Supabase 是不是 Agent Ready](04-agent-ready.md) · [04a Neon](04a-neon.md) · [04b TiDB Cloud](04b-tidb-cloud.md) · [04c Aurora](04c-aurora.md) · [04d PlanetScale](04d-planetscale.md)
- [实验 3：Agent 记忆 / RAG](../experiments/03-rag-supabase-vs-tidb/README.md) · [场景 01](../scenarios/01-oss-intel-agent/README.md)

内容均为对上述来源的改写（Content was rephrased for compliance with licensing restrictions）。
