# OceanBase 是不是 Agent Ready Database？

> 最后查证日期: 2026-12-07
>
> 名称假设：需求里写的 "OceanDB" 本文按 **OceanBase** 理解，即源自蚂蚁集团、由 OceanBase 公司开发的分布式数据库。
>
> 本文是 [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md) 的子文档，沿用 04 第 1 节的 10 项评分（C1–C10，每项 0–3 分）、agent 模式 A–D 和 2026-12-04 统一计分规则：主分只算 GA 功能，预览 / 实验 / 试用功能只进"含预览"分；C2 的"快速创建"需要文档写明的时间上限或实测时间；C10 = 3 需要 schema 自省 + 文档检索 + llms.txt 或 Agent Skills。结构参照最接近的同类 [04b · TiDB Cloud](04b-tidb-cloud.md)（同为 MySQL 兼容的分布式 HTAP），入门档和更高档分开打分。
>
> **本仓库没有实测过 OceanBase 的任何产品**，下文每一项评分的依据都是**文档**。只看文档的产品不会因为实测缺陷被扣分（TiDB 就因实测缺陷被扣过分），比较时要考虑这一点。官方资料均为改写；找不到官方依据的内容标"未查证"。

## TL;DR

- **结论：部分是。强项在检索和审计，弱项在 agent 的操作面和成本模型。** 三个对 agent 有意义的形态分开打分：**OceanBase Cloud 集群实例（AWS，MySQL 租户）主分 15/30（含预览 16/30）**；**seekdb（开源、可嵌入的 AI 原生版本）主分 13/30（含预览 16/30）**；**自建 OceanBase 社区版（V4.4.2 LTS）主分 15/30（含预览 16/30）**。对照 04 的主分：Aurora PostgreSQL 24（25）、Supabase 23、Neon 23（24）、PlanetScale Postgres 19、Aurora DSQL 18、PlanetScale Vitess 16、TiDB Cloud Starter 10（15）。
- **和 TiDB 正好相反**：TiDB 把向量、全文、分支、Zero 都标成预览，但入门档能缩到零；OceanBase 的向量、全文（含 IK / jieba 中文分词）、混合检索、SQL 内 AI 函数在当前文档里没有预览标注（C4 主分 3），但 OceanBase Cloud **没有 serverless / 缩到零的入门档**，AWS 上最小的集群是 2 副本 4C16G，us-east-1 约 $1.46/小时、约 $1,065/月（[AWS 实例计费](https://docs.oceanbase.com/oceanbase-cloud/master-aws-instance-billing)），C3 为 0。
- **agent 化的新东西都在 seekdb 一侧，且大多不是 GA**：seekdb 是 Apache 2.0 开源的单机 / 嵌入式版本（[GitHub](https://github.com/oceanbase/seekdb)），带 `FORK DATABASE` 写时复制沙箱；seekdb **D0** 是免注册的临时库 API（一次 POST 建库、可 fork），最长 7 天、每库 $0.20 硬上限（[D0](https://d0.seekdb.ai/)）。但 FORK 在 V1.1.0 发布时标为实验，之后的发布说明没有写它转为稳定（[v1.1.0](https://github.com/oceanbase/seekdb/releases/tag/v1.1.0)），OceanBase AI Database 文档里同一功能仍标"实验"（[Fork 概览](https://docs.oceanbase.com/oceanbase-ai-database/data-branching-overview)）；D0 自称免费试用、无 SLA、不建议放生产数据。这些都只进含预览分。
- **MCP 和权限是短板**：官方 MCP（`oceanbase/mcp-oceanbase` 现在重定向到 [awesome-oceanbase-mcp](https://github.com/oceanbase/awesome-oceanbase-mcp)）只能自托管，`execute_sql` 原样执行任意 SQL 并提交，没有服务端只读；可选的 bearer token 一律授予固定的 read/write 范围（[server.py](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/oceanbase_mcp/server.py)）。OceanBase Cloud 的 AccessKey 带账号的全部权限，每个账号最多 2 个（[Manage AccessKeys](https://docs.oceanbase.com/oceanbase-cloud/manage-accesskeys)）。MySQL 模式没有行级安全；`DBMS_RLS` 只在 Oracle 模式、且只在企业版（[DBMS_RLS](https://docs.oceanbase.com/oceanbase-database/dbms_rls-overview-oracle-compatible-mode)）。
- **适合的模式**：C（生产 agent 的记忆 / RAG / 工作流状态，尤其中文检索 + 需要审计和 CDC）是 OceanBase Cloud 的强项；D（每会话一个临时库）只有 seekdb D0 和自建 seekdb 的 FORK 能做，且都不是 GA；A、B 都偏弱。

## 1. 产品与档位

| 形态 | 和 agent 相关的特点 | 计费 | 状态 | 本文是否打分 |
|---|---|---|---|---|
| **OceanBase Cloud 集群实例**（Transactional / Flagship / Ultimate，Shared Nothing） | 多云托管（AWS、Google Cloud、华为云、阿里云），AWS 实例只有 Shared Nothing 架构、只有按小时后付费；最小规格 4C16G，2 或 3 个全功能副本；可暂停（暂停期间不收计算费，存储和备份照收） | 按小时：计算 + 存储容量 + 存储 IOPS | GA（[产品规格](https://docs.oceanbase.com/oceanbase-cloud/product-specifications)、[计费概览](https://docs.oceanbase.com/oceanbase-cloud/billing)、[AWS 实例计费](https://docs.oceanbase.com/oceanbase-cloud/master-aws-instance-billing)） | **是**（2.1 节，按 MySQL 租户） |
| OceanBase Cloud Tenant Instance | 国际站文档在实例类型列表里提到它，但没找到它在 AWS 上的规格和价格 | — | **未查证**（[Configure an AWS endpoint](https://docs.oceanbase.com/oceanbase-cloud/configure-aws-endpoint)） | 否 |
| OceanBase Cloud BYOC | 集群建在客户自己的云账号里，控制台管理；目前建 BYOC 只支持 AWS | — | 见 [Create BYOC instance](https://docs.oceanbase.com/oceanbase-cloud/create-instance-byoc) | 否（对 agent 的能力同集群实例） |
| Serverless / 缩到零 | OceanBase Cloud 国际站 2025、2026 发布说明里的 "Serverless" / "Shared" 指的是**数据库代理**的部署模式，不是数据库实例（[2026 发布说明](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2026)）；阿里云上的 ApsaraDB for OceanBase 曾有 Serverless 实例，但其文档整体标为 Deprecated（[阿里云帮助中心](https://help.aliyun.com/en/document_detail/186693.html)） | — | 国际站**未找到**数据库层的 serverless 档 | 否 |
| **seekdb** | Apache 2.0 开源；MySQL 兼容；嵌入式（Python / Node.js / Go 库）或单机服务；向量 + 全文 + 标量混合检索、SQL 内 AI 函数、`FORK TABLE` / `FORK DATABASE` / `DIFF` / `MERGE`；最新 V1.4.1（2026-11-25） | 开源免费，自己出主机 | 版本 GA；FORK 系列为实验（见 3.2 节） | **是**（2.2 节） |
| seekdb D0 | 免注册、免 key，`POST https://d0.seekdb.ai/api/v1/instances` 返回连接串；`/fork` 端点按写时复制派生整库；最长 7 天，每库 $0.20 硬上限；数据在新加坡或吉隆坡 | 免费 | 免费试用，无 SLA，不建议生产（[D0](https://d0.seekdb.ai/)、[SKILL.md](https://d0.seekdb.ai/SKILL.md)） | 计入 seekdb 含预览分 |
| seekdb M0 | 页面标题为 OpenClaw 的"演进式记忆"服务；内容是前端渲染，本文读不到细节 | 未查证 | **未查证**（[m0.seekdb.ai](https://m0.seekdb.ai/)） | 否 |
| **OceanBase 社区版（自建）** | 开源（GitHub 仓库许可证为 Apache-2.0），只有 MySQL 模式；最新 V4.4.2 LTS BP3、V4.6.0 BP1、V5.0.1 | 免费，自己出主机 | GA（[GitHub releases](https://github.com/oceanbase/oceanbase/releases)、[CE / EE 差异](https://docs.oceanbase.com/oceanbase-database/V4.4.2-differences-between-enterprise-edition-and-community-edition)） | **是**（2.3 节） |
| OceanBase AI Database（V4.6.3） | 基于 OceanBase 的多模态、存算分离版本，用 OCP 部署；有 Fork Table / Fork Database（标"实验"）、逻辑表（称可隔离百万到千万级 agent 实例）；OceanBase Cloud 的 CreateInstance API 提到 Flagship 共享存储集群可用 "4.6.2.0 及以后的 AI 版本" | 未查证 | 引擎版本已发布，Fork 为实验；在 AWS 上的可用性**未查证**（[AI Database 概览](https://docs.oceanbase.com/oceanbase-ai-database/about-oceanbase-ai-database)、[CreateInstance](https://docs.oceanbase.com/oceanbase-cloud/master-create-instance-of-api)） | 否（列出供参考） |

**MySQL 模式还是 Oracle 模式？** 对 agent 有差别的只有两点：Oracle 模式（企业版 / Cloud）有 `DBMS_RLS` 行级安全，MySQL 模式没有（[DBMS_RLS](https://docs.oceanbase.com/oceanbase-database/dbms_rls-overview-oracle-compatible-mode)）；而 AI 函数、`DBMS_HYBRID_SEARCH`、MCP、seekdb 的文档都是按 MySQL 模式写的（[AI 函数](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-search-ai-function)）。Oracle 模式下向量 / 混合检索是否同样可用，本文**未查证**。下文的分数按 MySQL 租户打。

### 架构

OceanBase 是 shared-nothing 的分布式集群：每个节点跑一个 `observer` 进程，自带 SQL、事务和存储引擎；节点分布在多个 zone（通常一个 zone 对应一个机房）。表按分区切成 tablet，写入先记到日志流（log stream）的 redo 日志，日志流和 tablet 有多个副本，leader 和 follower 之间用 Multi-Paxos 保持一致，leader 宕机时 follower 被选为新 leader。**租户**是集群里互相隔离的"数据库实例"，资源以每个节点上的资源单元（CPU + 内存）分配，一个租户在多个节点上的单元组成资源池。应用不直连 observer，而是连无状态的 **ODP（OBProxy）**，由它把 SQL 路由到合适的节点（[System architecture](https://docs.oceanbase.com/oceanbase-database/V4.4.2-system-architecture)）。存储引擎是 LSM-Tree：增量数据在内存 MemTable，转储成磁盘上只读的 SSTable，再定期合并成基线（[Storage architecture](https://docs.oceanbase.com/oceanbase-database/V4.4.2-storage-architecture-overview)）。OceanBase Cloud 的双机房部署用 2 个全功能副本 + 1 个仲裁节点，仲裁只参与选举和成员变更投票，不存日志也不提供读写（[Deployment modes](https://docs.oceanbase.com/oceanbase-cloud/deployment-modes)）。

```mermaid
flowchart LR
    subgraph CP["OceanBase Cloud 控制面"]
      API["OpenAPI（AccessKey，Digest 认证）<br/>集群 / 租户 / 账号 / 库 / 备份 / SQL 审计"]
      CON["控制台：组织 / 项目角色、操作审计、Event Center"]
    end
    AG["Agent / 平台"] -->|HTTPS| API
    AG -->|"自托管 MCP（stdio / SSE / streamable HTTP）"| MCP["OceanBase MCP Server<br/>execute_sql、全文 / 向量 / 混合检索"]
    MCP -->|MySQL 协议| ODP
    AG -->|MySQL 协议| ODP["ODP / OBProxy（无状态路由）"]
    subgraph CL["OceanBase 集群（shared-nothing）"]
      subgraph Z1["Zone 1"]
        O1["observer<br/>SQL + 事务 + 存储"]
      end
      subgraph Z2["Zone 2"]
        O2["observer"]
      end
      subgraph Z3["Zone 3"]
        O3["observer 或仲裁节点"]
      end
      O1 <-->|"日志流 Multi-Paxos"| O2
      O1 <-->|Multi-Paxos| O3
      T["租户 = 各节点上的资源单元（CPU + 内存）<br/>MySQL 模式 / Oracle 模式"]
      L["LSM-Tree：MemTable → SSTable → 基线合并<br/>向量索引（HNSW / IVF）、全文索引（IK / jieba / ngram）"]
    end
    ODP --> O1 & O2
    CL -->|clog 转 MySQL Binlog| BL["Binlog 服务 / OMS 订阅 → Kafka 等"]
    subgraph SK["seekdb（单进程）"]
      EM["嵌入式库 或 单机服务<br/>同一 SQL 引擎 + FORK / DIFF / MERGE"]
      D0["D0 试用 API：建库 / fork / HTTP 查询"]
    end
    AG -.->|pip / npm 本地打开| EM
    AG -.->|无鉴权 POST| D0
```

## 2. 逐项评分

三个形态分开打分。本仓库都没有实测，所有行的证据都是**文档**。

### 2.1 OceanBase Cloud 集群实例（AWS，Transactional / Flagship，MySQL 租户）

| # | 标准 | **主分** | 含预览 | 证据 | 理由 |
|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **2** | 2 | 文档 | GA 的 OpenAPI 覆盖集群（建 / 删 / 暂停 / 启动 / 改规格）、租户、租户账号、数据库、备份恢复、SQL 审计查询、诊断（[API overview](https://docs.oceanbase.com/oceanbase-cloud/api-overview)）。但 `CreateInstance` 的 `cloudProvider` 参数注明当前只支持阿里云，即 AWS 上不能用 API 建集群（[CreateInstance](https://docs.oceanbase.com/oceanbase-cloud/master-create-instance-of-api)）。没有托管远程 MCP；官方 MCP 只能自托管（第 4 节）；另有 OBCloud MCP，用控制台账号密码登录，指向中国站控制台，工具只有列实例 / 租户 / 库、诊断和查询，不能建资源（[OBCloud MCP](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/obcloud_mcp_server/README.md)）。官方 CLI 未找到（**未查证**） |
| C2 | 快速临时供给与分支 | **1** | 1 | 文档 | 没有分支、没有带数据的克隆；可用的是"创建租户恢复任务"从备份恢复出一个完整副本（[API overview](https://docs.oceanbase.com/oceanbase-cloud/api-overview)、[Backup and restore](https://docs.oceanbase.com/oceanbase-cloud/backup-restore-overview-tp)）。建集群和租户的耗时文档没写（只写了公网 endpoint 约 1 分钟，[Public IP](https://docs.oceanbase.com/oceanbase-cloud/public-ip-flagship)），按规则 2 不算"快速创建"。只有慢速完整恢复，记 1。AI 版本的 Fork 在 Cloud 上是否可用未查证，不计入含预览 |
| C3 | 成本模型 | **0** | 0 | 文档 | 不缩到零：AWS 只有按小时后付费，最小 2 副本 4C16G 在 us-east-1 起价 $1.458942/小时（含最低 50 GiB 存储和 IOPS），约 $1,065/月（[AWS 实例计费](https://docs.oceanbase.com/oceanbase-cloud/master-aws-instance-billing)）。手动暂停只停计算费，暂停 7 天后会自动恢复运行（[2026 发布说明 2-06](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2026)），不算"闲置归零" |
| C4 | 关系 + 向量 + 全文 | **3** | 3 | 文档 | 向量（最高 16,000 维稠密 + 稀疏，HNSW / IVF，增量更新和删除，[Vector search overview](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-search-overview)）、全文（Space / Beng / Ngram / Ngram2 / IK / jieba 分词，[全文索引](https://docs.oceanbase.com/oceanbase-database/V4.4.2-full-text-indexes-mysql-compatible-mode)）、`DBMS_HYBRID_SEARCH` 混合检索（[Hybrid search](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-index-hybrid-search)）、SQL join，文档均无预览标注。Cloud 文档写明 V4.4.1 起可在 Cloud 实例上用 AI 函数和混合检索（[AI function built-in models](https://docs.oceanbase.com/oceanbase-cloud/ai-function-flagship)）。限制：混合检索只支持堆表。Cloud 内置模型是白名单功能，但不影响本项（可自己注册外部模型） |
| C5 | 细粒度最小权限 | **1** | 1 | 文档 | 有组织 / 项目角色（[Manage members](https://docs.oceanbase.com/oceanbase-cloud/manage-members)）、MySQL 式库表权限和角色（[Account privileges](https://docs.oceanbase.com/oceanbase-cloud/account-privileges)）、IP 白名单和 PrivateLink。但 OpenAPI 的 AccessKey 带账号全部权限、每账号最多 2 个、文档没写过期（[Manage AccessKeys](https://docs.oceanbase.com/oceanbase-cloud/manage-accesskeys)），给 agent 一把"只读、单项目、可过期"的管理凭证做不到；MySQL 模式没有 RLS |
| C6 | 护栏 | **1** | 1 | 文档 | MCP 没有服务端只读、确认或结果包装（第 4 节）；唯一可靠的护栏是数据库账号权限。没有消费上限类护栏（只有余额不足停服的提醒，[计费概览](https://docs.oceanbase.com/oceanbase-cloud/billing)） |
| C7 | 可观测与审计 | **3** | 3 | 文档 | SQL 审计是 GA 的计费项（us-east-1 热存储 $0.003854/GiB/小时，[SQL audit billing](https://docs.oceanbase.com/oceanbase-cloud/sql-audit-billing)），可按 SQL 类型过滤、投递到对象存储（[2026 发布说明 7-28、8-18](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2026)）；`DescribeSqlAudits`、慢 SQL、Top SQL 都有 API，agent 可以直接查（[API overview](https://docs.oceanbase.com/oceanbase-cloud/api-overview)）；组织级操作审计（[Operation audit](https://docs.oceanbase.com/oceanbase-cloud/operation-audit)）和 Event Center。MCP 调用本身没有平台日志 |
| C8 | 实时 / 事件 | **2** | 2 | 文档 | Binlog 服务把 clog 转成 MySQL Binlog，延迟通常 1 秒内，2025-10-15 起商用（[Binlog overview](https://docs.oceanbase.com/oceanbase-cloud/binlog-overview)、[2025 发布说明](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2025)）；数据迁移 / 订阅可到 Kafka。没有 webhook 或面向前端的订阅 |
| C9 | 队列 / 定时 | **1** | 1 | 文档 | MySQL 模式有 Event（默认关闭，需开 `event_scheduler`，[Event](https://docs.oceanbase.com/oceanbase-database/V4.6.0-pl-event-mysql-compatible-mode)），Cloud 账号权限里有 `EVENT`（[Account privileges](https://docs.oceanbase.com/oceanbase-cloud/account-privileges)）；`SELECT ... FOR UPDATE SKIP LOCKED` 支持（[SELECT FOR UPDATE](https://docs.oceanbase.com/oceanbase-database/V4.4.2-use-select-for-update-to-lock-query-results-mysql-compatible-mode)），能自建任务表。没有托管队列或函数运行时 |
| C10 | LLM 友好 | **1** | 2 | 文档 | schema 自省有（MCP 列表、`DescribeTableSchema` API）。docs.oceanbase.com 没有 llms.txt（请求返回文档首页的 404），en.oceanbase.com 有访问校验，读不到（**未查证**）。官方 [oceanbase-skills](https://github.com/oceanbase/oceanbase-skills) 只覆盖自建部署（obd）和 seekdb，不覆盖 Cloud。MCP 的文档检索工具标"实验"，只进含预览 |
| | **合计** | **主分 15 / 30** | **含预览 16 / 30** | | |

**OceanBase Cloud 集群实例：主分 15/30（含预览 16/30）。** 实测项 0 个，文档项 10 个。

### 2.2 seekdb（开源 V1.4.1，自托管；D0 计入含预览）

| # | 标准 | **主分** | 含预览 | 证据 | 理由 |
|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **1** | 2 | 文档 | 自托管：嵌入式库可以 `pip install` 后在代码里直接打开（[README](https://github.com/oceanbase/seekdb)）；seekdb MCP server 提供集合、全文 / 混合检索、AI 模型、记忆、CSV 导入导出等工具（[seekdb MCP server](https://docs.seekdb.ai/seekdb/seekdb-mcp-server)）；`seekdb-cli` 面向 agent、输出 JSON（PyPI 0.1.7）。没有托管控制面。含预览加上 D0 的建库 / fork / HTTP 查询 API |
| C2 | 快速临时供给与分支 | **1** | 3 | 文档 | 主分：GA 部分里没有分支；嵌入式打开一个库、`CREATE DATABASE` 都很快，但文档没给时间上限，按规则 2 不算；能做的完整复制（CTAS、导出导入）记 1。含预览：`FORK DATABASE` 是写时复制、带数据，V1.1.0 说明 `FORK TABLE` 通常几百毫秒完成（[v1.1.0](https://github.com/oceanbase/seekdb/releases/tag/v1.1.0)、[v1.2.0](https://github.com/oceanbase/seekdb/releases/tag/v1.2.0)）；D0 一次无鉴权 POST 建库，fork 端点标"毫秒级"（[D0](https://d0.seekdb.ai/)），记 3 |
| C3 | 成本模型 | **2** | 2 | 文档 | 无许可费；官网称 1C2G 可跑 VectorDBBench（[seekdb.ai](https://www.seekdb.ai/)）；嵌入式模式不运行时没有计算开销，一个库就是一个目录或一个 database。但没有托管、按用量计费的版本，主机费用自己承担。D0 免费、每库 $0.20 上限，但是试用，不改变本项 |
| C4 | 关系 + 向量 + 全文 | **3** | 3 | 文档 | 稠密 / 稀疏向量、HNSW / IVF 系列索引、BM25 全文（关键词、短语、布尔查询）、`DBMS_HYBRID_SEARCH`、`AI_EMBED` / `AI_COMPLETE` / `AI_RERANK`（[seekdb.ai](https://www.seekdb.ai/)）；V1.2.0 修复过 IK 分词词典加载的并发问题，说明内置 IK 中文分词（[v1.2.0](https://github.com/oceanbase/seekdb/releases/tag/v1.2.0)）；V1.3.0 起异步向量索引，写入不等建索引（[v1.3.0](https://github.com/oceanbase/seekdb/releases/tag/v1.3.0)）。D0 匿名模式不能用 HNSW、AI 函数被关闭（[SKILL.md](https://d0.seekdb.ai/SKILL.md)） |
| C5 | 细粒度最小权限 | **1** | 1 | 文档 | MySQL 式用户、角色和授权（seekdb 文档有完整的角色管理章节，[seekdb-doc](https://github.com/oceanbase/seekdb-doc)）。没有 RLS。D0 的凭证就是一次性返回的密码，文档没有轮换或撤销端点（[SKILL.md](https://d0.seekdb.ai/SKILL.md)） |
| C6 | 护栏 | **1** | 1 | 文档 | MCP 没有服务端只读或确认；D0 的 HTTP 查询接口有服务端 SQL 黑名单和限流，但只是试用接口（[SKILL.md](https://d0.seekdb.ai/SKILL.md)）。`seekdb-cli` 称有内置安全护栏，具体规则**未查证** |
| C7 | 可观测与审计 | **0** | 0 | 文档 | seekdb 文档里没找到 SQL 审计或审计日志章节；社区版内核不支持安全审计（[CE / EE 差异](https://docs.oceanbase.com/oceanbase-database/V4.4.2-differences-between-enterprise-edition-and-community-edition)）。seekdb 是否保留 `GV$OB_SQL_AUDIT` **未查证** |
| C8 | 实时 / 事件 | **0** | 0 | 文档 | 没有对外 CDC。V1.3.0 的 Change Stream 只用于内部异步索引，发布说明称以后可能扩展到 binlog 类消费者（[v1.3.0](https://github.com/oceanbase/seekdb/releases/tag/v1.3.0)） |
| C9 | 队列 / 定时 | **1** | 1 | 文档 | seekdb 文档有 `CREATE EVENT` 和 PL 事件章节（[seekdb-doc](https://github.com/oceanbase/seekdb-doc)）；没有队列和函数运行时；`SKIP LOCKED` 在 seekdb 上**未查证** |
| C10 | LLM 友好 | **3** | 3 | 文档 | schema 自省（`seekdb-cli` 的 schema 命令、MCP 的集合工具）；文档检索（[oceanbase-skills](https://github.com/oceanbase/oceanbase-skills) 的 `seekdb/docs` 技能称收录约 1,000 条文档目录）；Agent Skills（[seekdb Agent Skills](https://docs.seekdb.ai/seekdb/agent-skills)）。llms.txt 在 docs.seekdb.ai 返回 404，但按规则 3 有 skills 即可 |
| | **合计** | **主分 13 / 30** | **含预览 16 / 30** | | |

**seekdb：主分 13/30（含预览 16/30）。** 实测项 0 个，文档项 10 个。主分和含预览差 3 分，全部来自 FORK 和 D0（C1 +1、C2 +2）。

### 2.3 OceanBase 社区版（自建，V4.4.2 LTS）

| # | 标准 | **主分** | 含预览 | 证据 | 理由 |
|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **2** | 2 | 文档 | 自建有 `obd` CLI、OCP API，以及 awesome-oceanbase-mcp 里的 OceanBase（SQL）、OCP、obshell、okctl（K8s 上管集群 / 租户 / 备份，[okctl MCP](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/doc/okctl_mcp_server.md)）、obdiag 等 MCP；建租户可以直接 `CREATE TENANT`。全部自托管，彼此能力不对齐 |
| C2 | 快速临时供给与分支 | **1** | 1 | 文档 | `CREATE TENANT ... FROM` 可从已有租户克隆，但只能由 `root@sys` 执行、要求开启日志归档、克隆出来默认是备租户（[Clone tenant](https://docs.oceanbase.com/oceanbase-database/clone-tenant)），文档没给耗时；另有物理备份恢复。没有带数据的分支，记 1 |
| C3 | 成本模型 | **1** | 1 | 文档 | 无许可费，但集群和每个租户都要常驻资源单元（CPU + 内存，[System architecture](https://docs.oceanbase.com/oceanbase-database/V4.4.2-system-architecture)），不缩到零；在一个租户里每会话一个 database 没有额外固定费 |
| C4 | 关系 + 向量 + 全文 | **3** | 3 | 文档 | 同 2.1：社区版功能表里向量、全文索引都是"支持"（[CE / EE 差异](https://docs.oceanbase.com/oceanbase-database/V4.4.2-differences-between-enterprise-edition-and-community-edition)）；V4.4.1 起 `DBMS_HYBRID_SEARCH`，V4.6.0 加了 SQL 原生的 `HYBRID_SEARCH` 语法（[v4.6.0_CE](https://github.com/oceanbase/oceanbase/releases/tag/v4.6.0_CE)） |
| C5 | 细粒度最小权限 | **1** | 1 | 文档 | MySQL RBAC + 租户隔离；社区版只有 MySQL 模式，没有 `DBMS_RLS` 和行级标签（[CE / EE 差异](https://docs.oceanbase.com/oceanbase-database/V4.4.2-differences-between-enterprise-edition-and-community-edition)） |
| C6 | 护栏 | **1** | 1 | 文档 | 同 2.1，只有数据库账号权限 |
| C7 | 可观测与审计 | **1** | 1 | 文档 | 社区版不支持安全审计（[Security overview](https://docs.oceanbase.com/oceanbase-database/V4.4.2-security-privilege-overview)、[审计规则](https://docs.oceanbase.com/oceanbase-database/V4.4.2-set-auditing-rules-mysql-compatible-mode)）；有 `GV$OB_SQL_AUDIT` 视图可用 SQL 查最近执行的语句（V4.6.0 还优化了它的查询性能，[v4.6.0_CE](https://github.com/oceanbase/oceanbase/releases/tag/v4.6.0_CE)），但它是内存视图，不是持久审计 |
| C8 | 实时 / 事件 | **2** | 2 | 文档 | OBCDC 和 Binlog 服务（MySQL Binlog 兼容输出）随社区版发布，V4.4.2 BP3 还加了分布式 CDC 消费（[v4.4.2_CE_BP3](https://github.com/oceanbase/oceanbase/releases/tag/v4.4.2_CE_BP3)）；没有 webhook / 订阅 |
| C9 | 队列 / 定时 | **1** | 1 | 文档 | Event + `DBMS_SCHEDULER`（V5.0.1 新增调度器运行中任务视图，[v5.0.1_CE](https://github.com/oceanbase/oceanbase/releases/tag/v5.0.1_CE)）+ `SKIP LOCKED`；没有队列和函数 |
| C10 | LLM 友好 | **2** | 3 | 文档 | schema 自省（MCP）+ Agent Skills（[oceanbase-skills](https://github.com/oceanbase/oceanbase-skills) 的 `oceanbase-deploy` 覆盖部署、租户管理、诊断）；MCP 的文档检索工具标"实验"，含预览才凑齐 3 项 |
| | **合计** | **主分 15 / 30** | **含预览 16 / 30** | | |

**OceanBase 社区版：主分 15/30（含预览 16/30）。** 实测项 0 个，文档项 10 个。

### 2.4 并排对比

| # | 标准 | Cloud 集群 主分 | Cloud 含预览 | seekdb 主分 | seekdb 含预览 | 社区版 主分 | 社区版 含预览 | TiDB Starter（04b） | Supabase（04） |
|---|---|---|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | 2 | 2 | 1 | 2 | 2 | 2 | 1（2） | 3 |
| C2 | 快速临时供给与分支 | 1 | 1 | 1 | 3 | 1 | 1 | 1（3） | 2 |
| C3 | 成本模型 | 0 | 0 | 2 | 2 | 1 | 1 | 3 | 1 |
| C4 | 关系 + 向量 + 全文 | 3 | 3 | 3 | 3 | 3 | 3 | 0（2） | 3 |
| C5 | 细粒度最小权限 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 |
| C6 | 护栏 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 2 |
| C7 | 可观测与审计 | 3 | 3 | 0 | 0 | 1 | 1 | 1 | 2 |
| C8 | 实时 / 事件 | 2 | 2 | 0 | 0 | 2 | 2 | 0 | 3 |
| C9 | 队列 / 定时 | 1 | 1 | 1 | 1 | 1 | 1 | 0 | 2 |
| C10 | LLM 友好 | 1 | 2 | 3 | 3 | 2 | 3 | 2 | 3 |
| | **合计** | **15** | **16** | **13** | **16** | **15** | **16** | **10（15）** | **23** |

读法：

- 三个形态总分接近，但强项完全不同。Cloud 集群强在 C7 审计和 C8 CDC，输在 C3 成本；seekdb 强在 C3、C10 和（预览的）C2 分支，输在 C7、C8；社区版居中。
- OceanBase 和 TiDB Starter 的主分差（15 vs 10）主要来自 C4：同样的向量、全文、混合检索，OceanBase 文档里没有预览标注，TiDB 标着 Public Preview。C4 是只看文档打的 3 分，没有像 TiDB 那样经过本仓库的 DELETE、召回率测试；上生产前应该先测（见第 3.3 节）。
- 和 04 里的其他产品比，OceanBase 三个形态都落在 PlanetScale Vitess（16）和 TiDB Starter（10）之间，低于 Supabase / Neon / Aurora 的 23–24。拉低的共同原因是 C5、C6（凭证粒度粗、MCP 无服务端护栏）。

## 3. 向量与全文检索

### 3.1 OceanBase 内核（Cloud 和社区版共用）

| 能力 | 现状 | 版本 / 状态 | 来源 |
|---|---|---|---|
| 向量类型 | 稠密 float 向量最高 16,000 维，另有稀疏向量；曼哈顿、欧氏、内积、余弦距离 | V4.3.3 起；文档无预览标注 | [Vector search overview](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-search-overview)、[AI 场景体验](https://docs.oceanbase.com/oceanbase-database/experience-ai-scenarios) |
| 向量索引 | HNSW / IVF 系列，支持增量更新和删除且官方称不影响召回；V4.6.0 加了 `sindi_sq` 稀疏索引、`vector_index` hint、`DBMS_VECTOR.query_recall` / `index_recall` 召回评估、内存估算函数 | 同上 | [v4.6.0_CE](https://github.com/oceanbase/oceanbase/releases/tag/v4.6.0_CE) |
| 全文索引 | CHAR / VARCHAR / TEXT 列；只能建本地索引；同一列可建多个全文索引；默认 Space 分词，可选 Beng、Ngram、Ngram2、IK、jieba | 文档无预览标注 | [全文索引（MySQL 模式）](https://docs.oceanbase.com/oceanbase-database/V4.4.2-full-text-indexes-mysql-compatible-mode)、[CREATE INDEX](https://docs.oceanbase.com/oceanbase-database/V4.4.2-create-index-mysql-compatible-mode) |
| 中文分词 | IK 和 jieba 是面向中文的词典分词，Ngram / Ngram2 按字切片；V5.0.1 支持租户内自定义词典表（`FULLTEXT_DICT = 'Y'`，`ALTER SYSTEM REFRESH FULLTEXT DICT`）；V4.6.0 称 IK smart 模式在中文数据集上的建索引时间大幅缩短 | V5.0.1 / V4.6.0 | [v5.0.1_CE](https://github.com/oceanbase/oceanbase/releases/tag/v5.0.1_CE)、[v4.6.0_CE](https://github.com/oceanbase/oceanbase/releases/tag/v4.6.0_CE) |
| 同表向量 + 全文 | 同一张表上同时建向量索引和全文索引需要 V4.4.0 及以后 | V4.4.0 | [AI 场景体验](https://docs.oceanbase.com/oceanbase-database/experience-ai-scenarios) |
| 混合检索 | `DBMS_HYBRID_SEARCH.SEARCH` 返回 JSON 结果，`GET_SQL` 返回实际执行的 SQL；支持 RRF；**只支持堆表**；不指定 `_source` 会把向量列也返回，响应变慢。V4.6.0 新增 `SELECT ... FROM HYBRID_SEARCH(...)` 原生 SQL 语法 | V4.4.1 起；V4.6.0 | [Hybrid search](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-index-hybrid-search)、[v4.6.0_CE](https://github.com/oceanbase/oceanbase/releases/tag/v4.6.0_CE) |
| SQL 内 AI 函数 | `DBMS_AI_SERVICE` 管理模型和 endpoint；`AI_EMBED`、`AI_COMPLETE`、`AI_RERANK`；V4.6.0 加 `AI_PARSE_DOCUMENT`、`AI_SPLIT_DOCUMENT`；V5.0.1 支持图片输入和并发请求。备库的 endpoint 不会同步，要手工配 | V4.4.1 起 | [AI 函数](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-search-ai-function)、[v4.6.0_CE](https://github.com/oceanbase/oceanbase/releases/tag/v4.6.0_CE)、[v5.0.1_CE](https://github.com/oceanbase/oceanbase/releases/tag/v5.0.1_CE) |
| Cloud 内置模型 | 开启后不用自己配外部模型即可用 AI 函数和混合检索；要求 V4.4.1+、Shared Nothing、项目 owner / admin 或实例 admin，并给用户授 `ACCESS AI MODEL` | **白名单**（非 GA） | [AI function built-in models](https://docs.oceanbase.com/oceanbase-cloud/ai-function-flagship) |
| Cloud AI 服务（MaaS） | 统一 API Key 调 Qwen、GPT、Gemini 等模型，项目和 API Key 级配额 / 限流；中国站 2026-04 起白名单开放，国际站 2026-05 上线 | 中国站白名单；国际站 GA 状态未查证 | [2026 发布说明](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2026) |

### 3.2 seekdb 的额外部分

- **混合检索在一条 SQL 里**：向量距离排序 + `MATCH ... AGAINST` 全文条件 + 标量过滤可以放进同一个执行计划（[README](https://github.com/oceanbase/seekdb)）；V1.4.1 允许给 RRF 两路结果设权重（[v1.4.1](https://github.com/oceanbase/seekdb/releases/tag/v1.4.1)）。
- **异步向量索引**：V1.3.0 引入 Change Stream，DML 同步落主表，后台消费 clog 维护向量索引，两级 HNSW（增量 + 快照）让新写的向量马上能查到（[v1.3.0](https://github.com/oceanbase/seekdb/releases/tag/v1.3.0)）。README 里的"1,523 QPS、10 倍于 Milvus"是厂商自测（[README](https://github.com/oceanbase/seekdb)）。
- **FORK / DIFF / MERGE**：`FORK TABLE`（V1.1.0）、`FORK DATABASE`（V1.2.0）、`DIFF` / `MERGE`（V1.2.0，V1.3.0 支持向量列）。`FORK DATABASE` 所有表共用一个快照，保留库内外键，但不复制存储过程、函数、触发器、序列和统计信息（[v1.2.0](https://github.com/oceanbase/seekdb/releases/tag/v1.2.0)）。**状态**：V1.1.0 明确写 `FORK TABLE` 是实验功能、不建议生产依赖，"等以后的版本转为稳定"；之后的 V1.2.0–V1.4.1 发布说明没有宣布转正（[releases](https://github.com/oceanbase/seekdb/releases)）；同一功能在 OceanBase AI Database V4.6.3 文档里仍标"实验"（[Fork 概览](https://docs.oceanbase.com/oceanbase-ai-database/data-branching-overview)、[Fork Database](https://docs.oceanbase.com/oceanbase-ai-database/data-branching-fork-db)）。按规则 1，本文只把它计入含预览分。
- **D0 的限制**：每个 fork 谱系最多 5 个实例；fork 必须在源实例同一节点上，节点 fork 槽位用完返回 503；匿名模式只能用 IVF 索引；禁止压测（[SKILL.md](https://d0.seekdb.ai/SKILL.md)）。FAQ 还说 D0 上 AI 函数出于安全考虑被关闭，fork 可能因资源限制失败（[D0](https://d0.seekdb.ai/)）。

### 3.3 和本仓库实测的关系

本仓库的中文检索数据来自 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)（Supabase vs TiDB），没有包含 OceanBase。OceanBase 的 IK / jieba 分词是词典分词，TiDB 实测的是 MULTILINGUAL 解析器，两者不能互相替代证据。实验 3 在 TiDB 上发现"带向量索引的表 DELETE 后向量查询失败"，OceanBase 文档称索引支持增量删除，但本仓库没测过。如果要把 OceanBase 用于需要"遗忘"的 agent 记忆，应该用实验 3 的同一套脚本复测召回率和 DELETE 后的查询。

一个小插曲（不是证据）：[场景 01](../scenarios/01-oss-intel-agent/README.md) 的方案 B 只能用 `ILIKE` 做 README 文本匹配，检索题 R-2（问的是 MySQL 兼容的 HTAP 数据库）因此命中了 `oceanbase/oceanbase` 的 README 而判错；按期望答案，用嵌入检索排第一的是 `pingcap/tidb`（[eval README](../scenarios/01-oss-intel-agent/eval/README.md)）。这说明 OceanBase 的 README 和这个问题的字面高度重合，和它是否 agent ready 无关。

## 4. MCP 与安全模型

### 4.1 官方 MCP

`github.com/oceanbase/mcp-oceanbase` 现在重定向到 [oceanbase/awesome-oceanbase-mcp](https://github.com/oceanbase/awesome-oceanbase-mcp)（Apache 2.0），里面有 7 个 MCP server：OceanBase（SQL）、OCP、OBCloud、okctl、obdiag、obshell、PowerMem。和 agent 关系最大的是 OceanBase MCP Server（PyPI `oceanbase-mcp` 0.0.4，2025-12-05）：

| 问题 | 现状（2026-12-07 读源码和 README） | 来源 |
|---|---|---|
| 托管远程 MCP | **没有**。只能本地 stdio，或自己起 SSE / streamable HTTP（默认绑 127.0.0.1） | [README](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/README.md) |
| 工具 | `execute_sql`、`get_current_tenant`、`get_all_server_nodes` / `get_resource_capacity`（仅 sys 租户）、`get_ob_ash_report`、`search_oceanbase_document`（实验）、`oceanbase_text_search`、`oceanbase_vector_search`、`oceanbase_hybrid_search`、AI 记忆工具（实验，含 `ob_memory_delete`、`ob_memory_update`） | 同上、[server.py](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/oceanbase_mcp/server.py) |
| 只读 | **否**。`execute_sql` 直接执行传入的 SQL，没有结果集时调用 `commit()`；没有只读开关、语句检查或破坏性操作确认 | [server.py](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/oceanbase_mcp/server.py) |
| 鉴权 | 设了 `ALLOWED_TOKENS` 环境变量才开启 bearer token 校验；通过的 token 一律授予 `read`、`write` 两个 scope，`expires_at=None` | 同上 |
| 凭证 | 数据库账号密码以环境变量 `OB_USER` / `OB_PASSWORD` 明文传入 | [README](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/README.md) |
| 结果包装 | 结果原样返回 JSON，没有"不可信数据"边界 | [server.py](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/oceanbase_mcp/server.py) |
| 日志 | 每次 `execute_sql` 用 `logger.info` 记下 SQL 原文（本地日志，不是平台审计） | 同上 |
| 官方安全建议 | 给 MCP 建专用的最小权限账号，不用 root，开日志，定期审查 | [README](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/README.md) |

seekdb 另有自己的 MCP server，工具偏向集合和检索，也带 `delete_documents`、`drop_ai_model` 这类写操作（[seekdb MCP server](https://docs.seekdb.ai/seekdb/seekdb-mcp-server)）。OBCloud MCP 用控制台账号和密码登录（不是 AccessKey），工具里有 `connect` 和 `query`（[OBCloud MCP](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/obcloud_mcp_server/README.md)）。

结论和 [04b 第 4 节](04b-tidb-cloud.md#4-mcp-安全场景-01-的结论还成立吗) 对 TiDB 的结论一样：安全边界只有数据库账号。要给 agent 用，至少：(1) 给 MCP 一个只有 `SELECT`、只授权目标库的账号；(2) 在 harness 的允许列表里去掉 `execute_sql` 和记忆写入 / 删除工具，或自己包一层只读检查；(3) 在包装层加超时、行数上限、调用日志和结果边界；(4) 凭证放 Secrets Manager。

### 4.2 权限、行级安全、审计

| 层 | OceanBase Cloud | 社区版 | seekdb | 来源 |
|---|---|---|---|---|
| 管理面凭证 | AccessKey = 账号全部权限，每账号最多 2 个，可禁用 / 删除；组织 / 项目角色 | 自建（OCP 账号、obd） | 无 | [Manage AccessKeys](https://docs.oceanbase.com/oceanbase-cloud/manage-accesskeys)、[Manage members](https://docs.oceanbase.com/oceanbase-cloud/manage-members) |
| 租户 / 库 / 表权限 | 租户隔离 + MySQL 式全局 / 库级权限 + 角色；OpenAPI 可建账号、改角色 | 同左 | MySQL 式用户和角色 | [Account privileges](https://docs.oceanbase.com/oceanbase-cloud/account-privileges)、[API overview](https://docs.oceanbase.com/oceanbase-cloud/api-overview) |
| 行级安全 | 只有 Oracle 模式的 `DBMS_RLS`（企业版内核）；MySQL 模式没有 | 没有（社区版不支持行级标签） | 没有 | [DBMS_RLS](https://docs.oceanbase.com/oceanbase-database/dbms_rls-overview-oracle-compatible-mode)、[CE / EE 差异](https://docs.oceanbase.com/oceanbase-database/V4.4.2-differences-between-enterprise-edition-and-community-edition) |
| SQL 审计 | 有，计费，可投递对象存储，API 可查 | 无安全审计；有 `GV$OB_SQL_AUDIT` 内存视图 | 未查证 | [SQL audit billing](https://docs.oceanbase.com/oceanbase-cloud/sql-audit-billing)、[Security overview](https://docs.oceanbase.com/oceanbase-database/V4.4.2-security-privilege-overview) |
| 操作审计 | 组织级操作审计 + Event Center（可推送到外部存储） | 自建 | 无 | [Operation audit](https://docs.oceanbase.com/oceanbase-cloud/operation-audit)、[2026 发布说明 9-10](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2026) |
| CDC | Binlog 服务（商用）、数据订阅 | OBCDC、Binlog 服务 | 无 | [Binlog overview](https://docs.oceanbase.com/oceanbase-cloud/binlog-overview)、[v4.4.2_CE_BP3](https://github.com/oceanbase/oceanbase/releases/tag/v4.4.2_CE_BP3) |
| 定时任务 | Event（需开 `event_scheduler`）、`DBMS_SCHEDULER` | 同左 | `CREATE EVENT` | [Event](https://docs.oceanbase.com/oceanbase-database/V4.6.0-pl-event-mysql-compatible-mode)、[v5.0.1_CE](https://github.com/oceanbase/oceanbase/releases/tag/v5.0.1_CE) |

多用户 agent 记忆的隔离因此只能靠应用层过滤、每用户一个库 / 账号，或者 OceanBase AI Database 的"逻辑表"和 namespace（文档称可隔离百万到千万级 agent 实例，本文未评，[AI Database 概览](https://docs.oceanbase.com/oceanbase-ai-database/about-oceanbase-ai-database)）。

## 5. Agent 专项产品与生态（厂商自述）

| 名称 | 内容 | 状态 | 来源 |
|---|---|---|---|
| seekdb | 2025-10 建仓、2025-11 发布的 AI 原生检索库，README 定位为"AI agent 的状态存储" | V1.4.1，Apache 2.0 | [GitHub](https://github.com/oceanbase/seekdb)、[MarkTechPost 报道](https://www.marktechpost.com/2025/11/26/oceanbase-releases-seekdb-an-open-source-ai-native-hybrid-search-database-for-multi-model-rag-and-ai-agents/)（第三方） |
| seekdb D0 | 给 agent 的免注册临时库；SKILL.md 让 agent 自己读了去建库 | 免费试用 | [D0](https://d0.seekdb.ai/)、[SKILL.md](https://d0.seekdb.ai/SKILL.md) |
| seekdb M0 | OpenClaw 记忆服务；另有 `hermes-memory-m0` 仓库 | 未查证 | [m0.seekdb.ai](https://m0.seekdb.ai/)、[hermes-memory-m0](https://github.com/oceanbase/hermes-memory-m0) |
| PowerMem → PowerContext | `github.com/oceanbase/powermem` 现在重定向到 [oceanbase/powercontext](https://github.com/oceanbase/powercontext)：给 agent / harness 的上下文与记忆服务，支持 HTTP、MCP、Python，记忆可追溯到来源证据，按 Scope 隔离；PyPI 上旧包 `powermem` 停在 1.1.7（2026-06-30），新包 `powercontext` 1.6.1（2026-12-01） | 开源，Apache 2.0 | [powercontext README](https://github.com/oceanbase/powercontext) |
| OceanBase AI Database / OceanSeek | 面向 AI 的多模态版本，Fork、逻辑表、文档解析入库；搜索结果里还出现了 `docs.oceanbase.com/oceanseek/` 路径的同内容文档，部分页面已下线，命名是否在调整**未查证** | V4.6.3；Fork 为实验 | [AI Database 概览](https://docs.oceanbase.com/oceanbase-ai-database/about-oceanbase-ai-database) |
| OceanBase OAgent | OceanBase Cloud 控制台里的 LLM 运维助手（实例查询、巡检、SQL 诊断等），给人用，不是给 agent 的接口 | 2026-05-25 发布 | [2026 发布说明](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2026) |
| oceanbase-skills | Agent Skills：`oceanbase-deploy`（obd 部署、租户、诊断、压测）和 `seekdb`（安装、构建、文档、CLI、导入、查询） | 开源 | [oceanbase-skills](https://github.com/oceanbase/oceanbase-skills) |
| AWS 上的 OceanBase | AWS Marketplace 有 OceanBase Cloud 按量付费的条目；AWS 合作伙伴博客介绍在 AWS 上统一 TP、AP 和向量检索 | — | [AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-d2evwth3ztaja)、[APN 博客](https://aws.amazon.com/blogs/apn/how-oceanbase-unifies-transactions-analytics-and-ai-on-aws/) |

## 6. 算例：模式 D，每月 1,000 个短命 agent 库

假设和 [04b 第 8 节](04b-tidb-cloud.md#8-算例模式-d每月-1000-个短命-agent-库) 相同：每月 1,000 个会话，每个会话一个库，存活 24 小时后删除，平均同时约 33 个；每库约 0.25 GiB；区域 us-east-1；按公开标价，不算免费额度。

| 方案 | 计算 | 月成本（约） |
|---|---|---|
| **OceanBase Cloud，每会话一个集群**（2 副本 4C16G） | 1,000 × 24 h × $1.458942 = $35,014.6。另外 AWS 上不能用 API 建集群（`CreateInstance` 只支持阿里云），建集群耗时文档没写 | **≈ $35,000**，实际不可行 |
| **OceanBase Cloud，一个常开集群，每会话一个 database + 一个专用账号** | 集群 $1.458942 × 730 h = $1,065.0（起价已含 50 GiB 存储和 IOPS，33 × 0.25 GiB ≈ 8 GiB 在内）；建库、建账号用 OpenAPI 或 SQL。一个 4C16G 能否同时撑 33 个带向量索引的会话库**未查证**（向量索引吃内存） | **≈ $1,065**（与会话数基本无关；3 副本 ≈ $1,481） |
| OceanBase Cloud，每会话一个租户 | 每个租户要独占资源单元，最小租户规格本文**未查证**；4C16G 集群装不下 33 个常驻租户的可能性很大 | 未估算 |
| **seekdb D0** | 免费，每库 $0.20 硬上限；但最长 7 天、全局和单 IP 限流、谱系最多 5 个、无 SLA、数据在新加坡 / 吉隆坡、匿名模式无 HNSW 和 AI 函数 | $0（试用，不能当平台后端） |
| **自建 seekdb，一台常开主机，每会话 `FORK DATABASE` 或 `CREATE DATABASE`** | 成本 = 一台主机 + 磁盘；fork 只记增量存储。FORK 是实验功能；主机规格和价格本文不估算 | 主机费用（未估算） |
| TiDB Cloud Starter（04b） | RU + 存储，同一假设 | ≈ $12 |
| Neon（04a） | 04a 的假设不同：存活 1 小时 Launch 约 $16–18；保留 7 天约 $24–41 | ≈ $16–41 |

来源：[AWS 实例计费](https://docs.oceanbase.com/oceanbase-cloud/master-aws-instance-billing)、[CreateInstance](https://docs.oceanbase.com/oceanbase-cloud/master-create-instance-of-api)、[D0](https://d0.seekdb.ai/)、[SKILL.md](https://d0.seekdb.ai/SKILL.md)、[04a 第 7 节](04a-neon.md#7-模式-d-成本示例每月-1000-个短命-agent-库)、[04b 第 8 节](04b-tidb-cloud.md#8-算例模式-d每月-1000-个短命-agent-库)。

读这张表：

- OceanBase Cloud 的计费单位是集群小时，和库的数量、负载都无关。会话少时"一个常开集群"比 TiDB / Neon 贵两个数量级；会话越多，均摊越低，但隔离从"每会话一个实例"降成"每会话一个 database + 账号"，MySQL 模式又没有 RLS 兜底。
- 真正按会话付费、秒级建库和 fork 的只有 seekdb D0，但它明确是试用。自建 seekdb 的 FORK 是最接近 Neon "每会话一个 CoW 分支"的做法，代价是自己运维、功能仍是实验。
- 如果需要每个会话从一份带数据的模板开始，OceanBase Cloud 上没有 GA 的办法（只有整租户恢复）；seekdb 的 `FORK DATABASE` 可以，但不复制存储过程和触发器。

## 7. 按 agent 模式看（Verdict）

分数：OceanBase Cloud 集群实例主分 15/30（含预览 16/30）；seekdb 主分 13/30（含预览 16/30）；OceanBase 社区版主分 15/30（含预览 16/30）。下表按模式列出强项和阻断项，不算加权分。

| Agent 模式 | OceanBase Cloud 集群实例 | seekdb（含 D0） | OceanBase 社区版（自建） |
|---|---|---|---|
| A. 编码 Agent 开发应用 | **否 / 弱**：没有分支和带数据克隆；AWS 上 API 不能建集群；MCP 无只读 | **部分是，靠实验 / 试用功能**：本地嵌入式库 `pip install` 即用，`FORK DATABASE` + `DIFF` / `MERGE` 很适合"先在副本上改"；但 FORK 是实验，D0 是试用 | **部分是**：本地或 K8s 起一个集群，okctl / obd + skills 可让 agent 管租户；没有分支，克隆租户要 sys 权限和日志归档 |
| B. AI App Builder 替用户托管后端 | **否**：每集群约 $1,065/月起、不缩到零；没有 Auth / Storage / Realtime / 函数 | **否 / 弱**：没有托管服务，D0 不能当生产后端 | **否**：要自己运维多租户平台 |
| C. 生产 Agent 的记忆 / RAG / 工作流状态 | **是（这几种形态里最合适）**：GA 的向量 + IK / jieba 中文全文 + 混合检索 + SQL 内 AI 函数，SQL 审计和 Binlog CDC，Event 定时。阻断项：MySQL 模式无 RLS，AccessKey 全权限，MCP 无服务端只读，混合检索只支持堆表，检索质量本仓库未测 | **大体是（单机 / 嵌入式）**：同一检索能力 + 异步向量索引，1C2G 起；阻断项：没有审计和 CDC，高可用只有主备，自己运维 | **大体是**：检索能力同 Cloud，有 OBCDC；阻断项：社区版没有安全审计，自己运维 |
| D. 每会话一个临时库（成百上千） | **否**：按集群小时计费，一个常开集群约 $1,065/月，每会话一个集群约 $35,000/月 | **是，但只有试用 / 实验接口**：D0 一次 POST 建库、毫秒级 fork；自建时每会话 `FORK DATABASE` | **部分是 / 弱**：一个租户里每会话一个 database 成本低，但没有 fork，也不缩到零 |
| 自主 Agent 带写权限直连生产 | **否**：MCP 默认可写、无确认 | **否** | **否** |

## 8. 什么时候选 OceanBase

- **中文为主的 agent 记忆 / RAG，同时要事务、审计、CDC，预算按"常开一个集群"算得过来** → OceanBase Cloud 集群实例。和 TiDB Cloud 比：OceanBase 的检索功能在文档里是 GA、有 IK / jieba 词典分词和 SQL 内 AI 函数、有 SQL 审计和 Binlog；TiDB Starter 的同类功能还是预览，但 Starter 能缩到零、单库没有固定费，Premium / Dedicated 又没有向量和全文（[04b](04b-tidb-cloud.md)）。上线前用 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md) 的脚本复测召回和 DELETE。
- **每个 agent / 会话要一个能随手 fork 的库，能接受实验功能或自己运维** → 自建 seekdb（`FORK DATABASE` / `MERGE`）；原型、评测、教程用 seekdb D0。要 GA 的 CoW 分支和闲置归零，Neon 更稳（[04a](04a-neon.md)）。
- **已经在用 MySQL 或 Oracle，想把 OLTP、分析和向量检索放进一个分布式库** → OceanBase（Oracle 模式要企业版 / Cloud，且只有 Oracle 模式有 `DBMS_RLS`）。
- **要全栈后端（登录、文件、实时）或靠 RLS 做多用户隔离** → Supabase（[04](04-agent-ready.md)）。
- **要 IAM 短期令牌、CloudTrail 审计和 GA 的 fast clone，跑在 AWS 上** → Aurora PostgreSQL（[04c](04c-aurora.md)）；它的 database branching 仍是预览。
- **要给 agent 接 OceanBase 的 MCP** → 自托管 `oceanbase-mcp`，配只读账号，去掉 `execute_sql` 写路径和记忆写工具，加日志和结果边界（第 4.1 节）。

## 参考资料

OceanBase Cloud：

- [Product specifications](https://docs.oceanbase.com/oceanbase-cloud/product-specifications)
- [Billing overview](https://docs.oceanbase.com/oceanbase-cloud/billing)
- [AWS instance billing](https://docs.oceanbase.com/oceanbase-cloud/master-aws-instance-billing)
- [Deployment modes](https://docs.oceanbase.com/oceanbase-cloud/deployment-modes)
- [SQL audit billing](https://docs.oceanbase.com/oceanbase-cloud/sql-audit-billing)
- [Database proxy billing](https://docs.oceanbase.com/oceanbase-cloud/database-proxy-billing)
- [Release notes for 2026](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2026)、[Release notes for 2025](https://docs.oceanbase.com/oceanbase-cloud/oceanbase-cloud-2025)
- [Open API overview](https://docs.oceanbase.com/oceanbase-cloud/api-overview)
- [CreateInstance API](https://docs.oceanbase.com/oceanbase-cloud/master-create-instance-of-api)
- [Manage AccessKeys](https://docs.oceanbase.com/oceanbase-cloud/manage-accesskeys)
- [Manage members](https://docs.oceanbase.com/oceanbase-cloud/manage-members)
- [Account privileges](https://docs.oceanbase.com/oceanbase-cloud/account-privileges)
- [Operation audit](https://docs.oceanbase.com/oceanbase-cloud/operation-audit)
- [Binlog overview](https://docs.oceanbase.com/oceanbase-cloud/binlog-overview)
- [Backup and restore overview](https://docs.oceanbase.com/oceanbase-cloud/backup-restore-overview-tp)
- [Connect using a public IP address](https://docs.oceanbase.com/oceanbase-cloud/public-ip-flagship)
- [Create a tenant](https://docs.oceanbase.com/oceanbase-cloud/create-tenant-tp)
- [Enable the AI function built-in AI models](https://docs.oceanbase.com/oceanbase-cloud/ai-function-flagship)
- [Create a BYOC instance](https://docs.oceanbase.com/oceanbase-cloud/create-instance-byoc)
- [Configure an AWS endpoint](https://docs.oceanbase.com/oceanbase-cloud/configure-aws-endpoint)
- [AWS Marketplace: OceanBase Cloud-Pay As You Go](https://aws.amazon.com/marketplace/pp/prodview-d2evwth3ztaja)
- [APN 博客：How OceanBase unifies transactions, analytics, and AI on AWS](https://aws.amazon.com/blogs/apn/how-oceanbase-unifies-transactions-analytics-and-ai-on-aws/)
- [阿里云 ApsaraDB for OceanBase（Deprecated）实例类型与价格](https://help.aliyun.com/en/document_detail/186693.html)

OceanBase Database（内核、社区版）：

- [System architecture](https://docs.oceanbase.com/oceanbase-database/V4.4.2-system-architecture)
- [Storage architecture overview](https://docs.oceanbase.com/oceanbase-database/V4.4.2-storage-architecture-overview)
- [Feature differences between Enterprise Edition and Community Edition](https://docs.oceanbase.com/oceanbase-database/V4.4.2-differences-between-enterprise-edition-and-community-edition)
- [Vector search overview](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-search-overview)
- [Full-text indexes (MySQL mode)](https://docs.oceanbase.com/oceanbase-database/V4.4.2-full-text-indexes-mysql-compatible-mode)
- [CREATE INDEX (MySQL mode)](https://docs.oceanbase.com/oceanbase-database/V4.4.2-create-index-mysql-compatible-mode)
- [Hybrid search](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-index-hybrid-search)
- [AI function syntax and examples](https://docs.oceanbase.com/oceanbase-database/V4.4.2-vector-search-ai-function)
- [Experience AI scenarios](https://docs.oceanbase.com/oceanbase-database/experience-ai-scenarios)
- [DBMS_RLS overview (Oracle mode)](https://docs.oceanbase.com/oceanbase-database/dbms_rls-overview-oracle-compatible-mode)
- [Security and privileges overview](https://docs.oceanbase.com/oceanbase-database/V4.4.2-security-privilege-overview)
- [Set auditing rules (MySQL mode)](https://docs.oceanbase.com/oceanbase-database/V4.4.2-set-auditing-rules-mysql-compatible-mode)
- [Clone a tenant](https://docs.oceanbase.com/oceanbase-database/clone-tenant)
- [Events (MySQL mode)](https://docs.oceanbase.com/oceanbase-database/V4.6.0-pl-event-mysql-compatible-mode)
- [SELECT FOR UPDATE / SKIP LOCKED](https://docs.oceanbase.com/oceanbase-database/V4.4.2-use-select-for-update-to-lock-query-results-mysql-compatible-mode)
- [oceanbase/oceanbase releases](https://github.com/oceanbase/oceanbase/releases)：[v4.4.2_CE_BP3](https://github.com/oceanbase/oceanbase/releases/tag/v4.4.2_CE_BP3)、[v4.6.0_CE](https://github.com/oceanbase/oceanbase/releases/tag/v4.6.0_CE)、[v5.0.1_CE](https://github.com/oceanbase/oceanbase/releases/tag/v5.0.1_CE)

OceanBase AI Database：

- [OceanBase AI Database overview](https://docs.oceanbase.com/oceanbase-ai-database/about-oceanbase-ai-database)
- [Overview of Fork](https://docs.oceanbase.com/oceanbase-ai-database/data-branching-overview)
- [Fork Database](https://docs.oceanbase.com/oceanbase-ai-database/data-branching-fork-db)

seekdb：

- [oceanbase/seekdb](https://github.com/oceanbase/seekdb)、[releases](https://github.com/oceanbase/seekdb/releases)
- [seekdb 官网](https://www.seekdb.ai/)
- [seekdb D0](https://d0.seekdb.ai/)、[D0 SKILL.md](https://d0.seekdb.ai/SKILL.md)
- [seekdb MCP server](https://docs.seekdb.ai/seekdb/seekdb-mcp-server)
- [seekdb Agent Skills](https://docs.seekdb.ai/seekdb/agent-skills)
- [oceanbase/seekdb-doc](https://github.com/oceanbase/seekdb-doc)
- [seekdb M0](https://m0.seekdb.ai/)
- [MarkTechPost：OceanBase Releases seekdb](https://www.marktechpost.com/2025/11/26/oceanbase-releases-seekdb-an-open-source-ai-native-hybrid-search-database-for-multi-model-rag-and-ai-agents/)（第三方）

MCP、Skills、记忆：

- [oceanbase/awesome-oceanbase-mcp](https://github.com/oceanbase/awesome-oceanbase-mcp)
- [OceanBase MCP Server README](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/README.md)、[server.py](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/oceanbase_mcp_server/oceanbase_mcp/server.py)
- [OBCloud MCP Server](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/src/obcloud_mcp_server/README.md)
- [okctl MCP Server](https://github.com/oceanbase/awesome-oceanbase-mcp/blob/main/doc/okctl_mcp_server.md)
- [oceanbase/oceanbase-skills](https://github.com/oceanbase/oceanbase-skills)
- [oceanbase/powercontext（原 powermem）](https://github.com/oceanbase/powercontext)
- [oceanbase/hermes-memory-m0](https://github.com/oceanbase/hermes-memory-m0)

本仓库：

- [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md)
- [04a · Neon](04a-neon.md)
- [04b · TiDB Cloud](04b-tidb-cloud.md)
- [04c · Aurora](04c-aurora.md)
- [实验 3：Agent 记忆 / RAG，Supabase vs TiDB Cloud Starter](../experiments/03-rag-supabase-vs-tidb/README.md)
- [场景 01：开源项目情报 Agent](../scenarios/01-oss-intel-agent/README.md)、[场景 01 评测说明](../scenarios/01-oss-intel-agent/eval/README.md)
