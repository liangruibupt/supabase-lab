# Supabase vs TiDB

最后查证日期: 2026-12-03

> 本文对比 Supabase（托管与自托管）和 TiDB（开源 TiDB Self-Managed 与 TiDB Cloud 各档）。所有价格、配额、功能状态以文末链接的官方页面为准；带"未查证"标记的内容没有找到官方依据。价格示例只用公开的最低区域单价，实际账单以各家计算器和账单为准。

## TL;DR

- **两者不是同一类产品。** Supabase 是基于单个 Postgres 实例的后端平台（BaaS），数据库之外还提供 Auth、Storage、Realtime、Edge Functions。TiDB 是分布式、MySQL 兼容的 HTAP NewSQL 数据库，核心卖点是写入可水平扩展和行列混合存储，不提供终端用户认证、对象存储、实时订阅这类应用后端能力。
- **协议：** Supabase 是原生 Postgres。TiDB 默认走 MySQL 协议；2026 年 TiDB Cloud Starter 新增了 PostgreSQL 兼容模式，但目前是 Public Preview、仅 `us-east-1`、无 SLA，官方建议等 GA 再上生产（[PG FAQ](https://docs.pingcap.com/tidbcloud/pg-faq/)）。
- **扩展性：** Supabase 写入只能靠单主实例纵向扩容（最大 16XL，64 vCPU），读可以加 Read Replica；官方的分布式方案 Multigres 还是 Private Alpha，而且 Alpha 不含分片。TiDB 的计算层（TiDB）和存储层（TiKV）都能加节点，写入随节点数横向扩展。
- **分析：** TiDB 有 TiFlash 列存副本，能在同一份实时数据上跑 OLAP（HTAP）。Supabase 的思路是用只读副本，或把数据同步到外部数仓（Pipelines 处于 Public Alpha）。
- **选型一句话：** 要尽快做出一个带登录、文件、实时推送的应用，选 Supabase。数据量或写入量预计会超过单机 Postgres、需要在实时数据上做分析、技术栈本来就是 MySQL，选 TiDB。两者也可以组合：Supabase 做应用后端，TiDB 承载规模化的核心数据。

## 产品版图与档位（2026-12 现状）

### TiDB

| 形态 | 定位 | 计费 | 状态 |
|---|---|---|---|
| TiDB Self-Managed（开源） | 自己部署 TiDB/TiKV/PD/TiFlash，Apache-2.0 许可（[GitHub](https://github.com/pingcap/tidb)） | 免费，自付基础设施 | 当前 LTS 为 v8.5.x（[Release Timeline](https://docs.pingcap.com/tidb/stable/release-timeline/)） |
| TiDB Cloud **Starter**（旧称 Serverless / Serverless Tier） | 多租户、自动伸缩、空闲时缩到零 | 按 RU（Request Unit）+ 存储用量计费，有免费额度和消费上限 | GA（MySQL 兼容）；PostgreSQL 兼容为 Public Preview |
| TiDB Cloud **Essential** | 预置容量、上限内自动伸缩 | 按 RCU（Request Capacity Unit）+ 存储，最低 2,000 RCU | Public Preview |
| TiDB Cloud **Premium** | 关键业务、隔离资源、多可用区 | 按 RCU + 存储，起价约 $1,800/月 | Public Preview |
| TiDB Cloud **Dedicated** | 自选节点规格和数量，支持 AWS / Google Cloud / Azure | 按节点 | GA，起价约 $1,376/月 |
| TiDB Cloud **BYOC** | 控制面由 PingCAP 托管，数据面在客户自己的云账号 | 联系销售 | — |
| TiDB Cloud **Lake** / **Filesystem** | 数仓服务 / 给应用和 Agent 用的共享文件系统 | 另计 | Public Preview |

档位与起价来源：[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)、[Pricing](https://www.pingcap.com/pricing/)、[Architecture](https://docs.pingcap.com/tidbcloud/architecture-concepts/)。按官方架构页，AWS 上四档都有；Google Cloud 和 Azure 只有 Dedicated；阿里云有 Starter、Essential、Premium。

另外，PingCAP 推出了 **TiDB Cloud Zero**（Public Preview）：免注册秒级拿到一个临时库（30 天有效），面向 AI Agent 场景，可"认领"转成持久的 Starter 实例（[博客](https://www.pingcap.com/blog/tidb-cloud-zero-public-preview/)）。

### Supabase

计划分 Free / Pro（$25 起）/ Team（$599 起）/ Enterprise。组织订阅计划，每个项目单独计算算力实例（Micro $10 到 16XL $3,730/月），Pro 和 Team 每月含 $10 算力额度（[Pricing](https://supabase.com/pricing)）。可以通过 Docker 自托管，代码为 Apache-2.0（[GitHub](https://github.com/supabase/supabase)、[Self-Hosting](https://supabase.com/docs/guides/self-hosting)）。

## 总览对比表

| 维度 | Supabase | TiDB |
|---|---|---|
| 品类 | Postgres + BaaS（Auth / Storage / Realtime / Functions / Data API） | 分布式 SQL 数据库（NewSQL, HTAP） |
| 协议 / 方言 | 原生 PostgreSQL，扩展生态完整 | MySQL 5.7/8.0 协议兼容；Starter 另有 PG 兼容模式（Preview） |
| 架构 | 单主 Postgres + 异步只读副本 | 无状态 TiDB SQL 层 + TiKV（行存, Raft 三副本）+ TiFlash（列存）+ PD（调度/时间戳） |
| 写入扩展 | 纵向（最大 16XL）；Multigres（Private Alpha，暂无分片） | 水平，加 TiKV/TiDB 节点即可 |
| 分析（OLAP） | 只读副本、外部数仓（Pipelines Public Alpha）、Analytics Buckets（Private Alpha） | TiFlash 列存副本 + MPP，同一事务数据上实时分析 |
| 默认隔离级别 | Read Committed，支持真正的 SERIALIZABLE (SSI) | Snapshot Isolation（对外称 REPEATABLE READ），支持 RC；无 SERIALIZABLE |
| 向量检索 | pgvector（HNSW / IVFFlat） | TiDB Vector Search（HNSW，依赖 TiFlash；文档标注 beta） |
| 全文检索 | Postgres `tsvector`/`tsquery` + GIN | `FULLTEXT` + `FTS_MATCH_WORD()`，BM25；仅 Starter/Essential 的部分 AWS 区域（Preview） |
| 应用后端能力 | Auth、RLS、Storage、Realtime、Edge Functions、自动 REST/GraphQL | 无终端用户 Auth/Storage/Realtime；有 Data Service（SQL→HTTPS 端点，Preview）、AI 辅助 SQL Editor（Chat2Query） |
| 分支 | Git 驱动的 Preview/Persistent 分支，默认不带数据 | Starter/Essential 的数据分支（copy-on-write，带数据） |
| 缩到零 | 不支持；Free 项目闲置 1 周会被暂停，付费项目不暂停 | Starter 空闲时缩到零，按用量付费 |
| 计费模型 | 计划费 + 每项目算力实例（按小时）+ 用量 | Starter 按 RU；Essential/Premium 按 RCU；Dedicated 按节点 |
| 自托管 | Docker Compose，单机即可起 | TiUP / TiDB Operator；生产最少 PD×3、TiKV×3、TiDB×2 |
| 开源许可 | Apache-2.0 | Apache-2.0 |

## 分维度展开

### 1. 品类：BaaS 与分布式数据库

Supabase 卖的是"一个完整后端"。每个项目自带一个专属 Postgres，再加上围绕它的 Auth（GoTrue）、基于 Postgres RLS 的权限、PostgREST 自动 API、对象存储、Realtime 和 Deno 运行时的 Edge Functions。数据库本身就是标准 Postgres，可以只当数据库用（[Pricing - Database-only projects](https://supabase.com/pricing)）。

TiDB 卖的是"一个能横向扩展的数据库"。它解决的是单机 MySQL/Postgres 到达容量或写入上限后需要手工分库分表的问题，并把 OLTP 和 OLAP 放进同一个系统（[TiDB Cloud Architecture](https://docs.pingcap.com/tidbcloud/architecture-concepts/)）。应用层的登录、文件、推送需要另找服务。

所以两者的直接竞争只发生在"托管数据库"这一层，而且更接近的对手分别是：Supabase 对 Neon、Firebase、AWS Amplify；TiDB 对 CockroachDB、YugabyteDB、Aurora、PlanetScale/Vitess。

### 2. 协议与 SQL 兼容性

**Supabase** 就是 Postgres，可以用 psql、Prisma、Drizzle 或任何 Postgres 客户端连接，扩展（pgvector、PostGIS、pg_cron 等）按需开启。

**TiDB（MySQL 模式）** 兼容 MySQL 协议和大部分语法，但官方列出的不支持项对迁移影响较大，包括存储过程与函数、触发器、事件、UDF、`SPATIAL`/GIS、`XA`、`SKIP LOCKED`、降序索引，以及 `CREATE TABLE ... AS SELECT`（[MySQL Compatibility](https://docs.pingcap.com/tidb/stable/mysql-compatibility/)）。依赖这些特性的 MySQL 应用需要改造。

**TiDB Cloud Starter（PostgreSQL 兼容，Public Preview）** 支持 pgwire v3、常见 DDL/DML、CTE、窗口函数、`ON CONFLICT`、JSONB、数组、部分 PL/pgSQL 和触发器。它和真正的 Postgres 差距仍明显（[PostgreSQL Compatibility](https://docs.pingcap.com/tidbcloud/postgresql-compatibility/)）：

- 不支持表分区、继承、FDW、逻辑/流复制、真正的 SERIALIZABLE（会降级为 REPEATABLE READ 并给出警告）、可延迟约束。
- 不能安装自定义或第三方扩展，只有官方预置的 `vector`、`embedding`、全文检索（含中文分词）、`parquet`、`http`、`uuid-ossp` 等（[Extensions](https://docs.pingcap.com/tidbcloud/pg-extensions-overview/)）。
- 索引只有 B-tree、GIN、HNSW；没有 GiST、BRIN、Hash，也没有 IVFFlat。
- `SMALLINT`、`REAL`、`CHAR(n)` 等类型语义不同；只支持一维数组。
- 当前只开放 AWS `us-east-1`，不支持私有端点，预览期免费、无 SLA（[PG FAQ](https://docs.pingcap.com/tidbcloud/pg-faq/)）。

结论：PG 兼容模式还不能拿来替代 Supabase 的 Postgres。Supabase 依赖的 RLS、逻辑复制（Realtime 基于它）和扩展，在这个模式下要么缺失要么未查证。其中 RLS 是否支持未在兼容性页面中找到说明，标记为**未查证**。

### 3. 架构

```mermaid
flowchart LR
  subgraph SB["Supabase 项目"]
    direction TB
    GW["API 网关"] --> AUTH["Auth"]
    GW --> REST["PostgREST / GraphQL"]
    GW --> RT["Realtime"]
    GW --> STO["Storage (S3)"]
    GW --> EF["Edge Functions"]
    REST --> PG[("Postgres 主库<br/>单实例")]
    RT -. 逻辑复制 .-> PG
    PG -. 异步复制 .-> RR[("只读副本<br/>可跨区域")]
  end

  subgraph TI["TiDB 集群"]
    direction TB
    APP["应用 (MySQL 协议)"] --> T1["TiDB 节点"]
    APP --> T2["TiDB 节点"]
    T1 & T2 <--> PD["PD<br/>调度 + 全局时间戳"]
    T1 & T2 --> KV[("TiKV<br/>行存 Region<br/>Raft 三副本")]
    T1 & T2 --> TF[("TiFlash<br/>列存 Raft Learner")]
    KV -. 异步复制 .-> TF
  end
```

- **Supabase：** 一个项目对应一个专属 Postgres 实例，周边服务都围绕它。只读副本通过异步复制同步，存在复制延迟，只能读（[Read Replicas](https://supabase.com/docs/guides/platform/read-replicas)）。
- **TiDB：** TiDB 节点是无状态 SQL 层，负责解析、优化和生成分布式执行计划；TiKV 把数据按 Key Range 切成 Region，每个 Region 默认三副本，用 Raft 保证一致；TiFlash 以 Raft Learner 身份异步接收列存副本；PD 负责调度和分配时间戳（[TiDB Cloud Architecture](https://docs.pingcap.com/tidbcloud/architecture-concepts/)、[TiFlash Overview](https://docs.pingcap.com/tidb/stable/tiflash-overview/)）。在 Starter、Essential、Premium 上，节点数量和规格由平台自动管理；在 Dedicated 上由用户自己配置。

### 4. 水平扩展与写入扩展

**Supabase** 的扩展路径是：先优化查询和索引，再升级算力实例，读多写少时加只读副本。官方文档明确说只读副本不帮写入，读写比低于约 80% 时应该升级算力（[Read Replicas](https://supabase.com/docs/guides/platform/read-replicas)）。算力最大公开规格为 16XL（64 vCPU / 256 GB），更大需要联系销售（[Pricing](https://supabase.com/pricing)）。

Supabase 正在做 **Multigres**（类似 Vitess 的 Postgres 方案）。托管版目前是 Private Alpha，只对付费组织开放，提供三节点跨可用区自动故障切换和连接池，但 Alpha 阶段不含分片，且 Realtime、PITR、跨区域副本、创建后改规格都不可用，也没有退回普通 Postgres 的托管路径（[Multigres](https://supabase.com/docs/guides/database/multigres)）。所以截至本文，Supabase 还没有可用于生产的写入横向扩展方案。

**TiDB** 的写入扩展是核心设计：数据自动按 Region 切分并由 PD 在 TiKV 节点间均衡，加 TiKV 节点就能提升写入和存储容量，加 TiDB 节点提升 SQL 处理能力，不需要应用层分片（[Scalability](https://docs.pingcap.com/tidbcloud/scalability-concepts/)）。PingCAP 官网给出的案例包括 Atlassian 用 16 个 TiDB 集群替换数百个分片的 PostgreSQL 集群（[pingcap.com](https://www.pingcap.com/)，厂商自述）。

代价是分布式事务的延迟：每次事务要向 PD 取时间戳，并走两阶段提交和 Raft 复制。小数据量、低并发场景下，单机 Postgres 的单条语句延迟通常更低。这一点是架构推论，本文没有做基准测试。

### 5. HTAP 与分析

**TiDB：** 对表执行 `ALTER TABLE t SET TIFLASH REPLICA 1` 后，TiFlash 会实时维护列存副本，并保证与 TiKV 相同的快照隔离一致性；优化器根据代价自动选择行存、列存或两者结合，还支持 MPP 并行计算（[TiFlash Overview](https://docs.pingcap.com/tidb/stable/tiflash-overview/)）。Starter 免费额度里单独包含 5 GiB 列存，列存单价 $0.05/GiB-月，是行存的四分之一（[Starter Pricing](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)）。更重的数仓需求 PingCAP 另有 TiDB Cloud Lake。

**Supabase：** Postgres 本身是行存，分析查询一般放在只读副本上跑，避免影响主库。要做真正的数仓，Supabase 提供 **Pipelines**（Public Alpha），基于逻辑复制做 CDC，目的地有 BigQuery、ClickHouse、DuckLake、Snowflake，托管管道固定运行在 `eu-central-1`（[Pipelines](https://supabase.com/docs/guides/database/replication/pipelines)）。**Analytics Buckets**（Apache Iceberg，Private Alpha）可以存分析数据，但官方已不再支持通过 Pipelines 写入，需要自带导入管道（[Create an analytics bucket](https://supabase.com/docs/guides/storage/analytics/creating-analytics-buckets)）。

结论：要在"刚写入的业务数据"上直接跑聚合报表，TiDB 是一个系统就能完成；Supabase 需要副本或外部数仓。

### 6. 事务与一致性

| | Supabase (Postgres) | TiDB |
|---|---|---|
| 默认隔离级别 | Read Committed | Snapshot Isolation，对外显示为 REPEATABLE-READ |
| 可选 | Repeatable Read、Serializable（SSI） | Read Committed；**不支持** SERIALIZABLE |
| 并发控制 | MVCC + 行锁 | 默认悲观事务（v3.0.8 起），可选乐观事务 |
| 写偏斜（write skew） | SERIALIZABLE 下可防止 | SI 下允许，需要显式加锁或约束 |
| 多副本一致性 | 主库强一致，只读副本异步（有延迟） | Raft 多数派提交，任意 TiDB 节点读到的都是强一致数据 |

来源：[TiDB Transaction Isolation Levels](https://docs.pingcap.com/tidb/stable/transaction-isolation-levels/)、[PostgreSQL Transaction Isolation](https://www.postgresql.org/docs/current/transaction-iso.html)。

要点：TiDB 的 REPEATABLE READ 和 MySQL 的同名级别行为不同（TiDB 乐观事务遇到冲突会回滚）。依赖 Postgres SERIALIZABLE 保证业务不变量的应用，迁到 TiDB 要重新设计锁。另一方面，TiDB 的高可用和一致性是内建的；Supabase 托管版的单主实例故障切换能力，要等 Multigres 成熟。

### 7. 向量检索

| | Supabase pgvector | TiDB Vector Search（MySQL 模式） |
|---|---|---|
| 类型 | `vector`、`halfvec`、`bit` | `VECTOR(n)`，单精度浮点，最多 16,383 维 |
| 索引 | HNSW（推荐）、IVFFlat；`vector` 可索引最多 2,000 维，`halfvec` 4,000 维 | HNSW；只能建在固定维度列上 |
| 距离 | L2、内积、余弦 | 仅余弦、L2（建索引时必须指定） |
| 依赖 | 普通 Postgres 扩展 | 依赖 TiFlash 副本，索引在 TiFlash 上异步构建 |
| 可用范围 | 所有计划 | Self-Managed 与 Dedicated 需 v8.4.0+；Starter、Essential |
| 成熟度 | GA | 限制文档标注为 beta |

来源：[Supabase Vector indexes](https://supabase.com/docs/guides/ai/vector-indexes)、[TiDB Vector Search Index](https://docs.pingcap.com/tidb/stable/vector-search-index/)、[TiDB Vector Search Limitations](https://github.com/pingcap/docs/blob/master/ai/reference/vector-search-limitations.md)。

注意：TiDB Cloud 的[功能对照表](https://docs.pingcap.com/tidbcloud/features/)只在 Starter 一列标注"向量存储和检索"可用（Public Preview），与向量检索文档里"Starter、Essential、Dedicated 都可用"的说法不一致。选型前请在目标档位上实测。PG 兼容模式下另有 pgvector 兼容的实现，只支持 HNSW（[PG Vector Search](https://docs.pingcap.com/tidbcloud/pg-vector-search/)）。

**实测（实验 3）**：TiDB Cloud Starter（us-east-1，v8.5.3-serverless，MySQL 模式）上向量检索可用：`VECTOR(1024)` + HNSW 索引，先建 TiFlash 副本（约 30 s 可用），`ADD VECTOR INDEX` 对 1 万行 DDL 23.8 s 返回且已全部建好。同一份 1 万条中文段落、同样的 embedding，ANN recall@10 TiDB 0.970、Supabase pgvector（`ef_search=40`）0.964 / （`ef_search=100`）0.990；同区域 p50 TiDB 12.3 ms、Supabase 3.7–4.9 ms。另外在该集群上重现了一个阻断问题：带向量索引的表执行 `DELETE` 后，走 TiFlash 向量索引的查询持续报 `read_block failed in columnar`，10 分钟内不恢复。见 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)。

TiDB 向量的优势在于向量和业务数据可以在同一个分布式库里横向扩展，并能直接和 TiFlash 分析查询组合；pgvector 的优势是成熟、生态大，单机内的 RAG 足够用。官方给出的参考数据是：768 维、500 MiB 的向量数据建索引最多可能需要约 20 分钟（[TiDB Vector Search Index](https://docs.pingcap.com/tidb/stable/vector-search-index/)）。

### 8. 全文检索

- **Supabase：** 标准 Postgres 全文检索（`tsvector`、`tsquery`、GIN 索引、`ts_rank`），中文分词需要额外扩展（[Full Text Search](https://supabase.com/docs/guides/database/full-text-search)）。**实测（实验 3）**：平台扩展列表里没有 zhparser / pg_jieba，有 PGroonga 3.2.5、pg_trgm、rum。默认 `tsvector`（`simple`）不能切中文，200 条中文查询 195 条 0 命中；PGroonga 可用，最好的组合（客户端 jieba 分词 + `scorer_tf_idf`）recall@10 0.558。见 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)。
- **TiDB（MySQL 模式）：** `FULLTEXT INDEX ... WITH PARSER STANDARD|MULTILINGUAL`，`MULTILINGUAL` 解析器支持中日韩混排，用 `FTS_MATCH_WORD()` 查询并按 BM25 排序。限制是：Public Preview，只在 Starter 和 Essential 的部分 AWS 区域可用；Self-Managed 和 Dedicated 只解析语法、不能使用索引；不支持短语精确匹配和前缀搜索；多词查询是 OR 语义（[Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/)、[MySQL Compatibility](https://docs.pingcap.com/tidb/stable/mysql-compatibility/)）。**实测（实验 3）**：us-east-1 的 Starter 上可用，MULTILINGUAL 解析器直接处理整句中文，同一数据集 recall@10 0.789、MRR@10 0.899，p50 11.2 ms，明显好于 Supabase 上的 PGroonga；向量 + 全文 RRF 混合 recall@10 0.885，比纯向量高约 3 个点。见 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)。
- **TiDB（PG 模式）：** 提供 PG 兼容的 `tsvector`/`tsquery` 和 GIN，并内置 zhparser 兼容的中文分词（[PG Full-Text Search](https://docs.pingcap.com/tidbcloud/pg-full-text-search/)）。

两边都能做"全文 + 向量"的混合检索（[TiDB Hybrid Search](https://docs.pingcap.com/ai/vector-search-hybrid-search/)）。

### 9. 数据库之外的后端能力

| 能力 | Supabase | TiDB Cloud |
|---|---|---|
| 终端用户认证 | Auth：邮箱、OAuth、MFA、SAML SSO、匿名登录、OAuth 2.1 Server；Pro 含 10 万 MAU | 无（TiDB Cloud 的 IAM/SSO 只管控制台用户） |
| 行级权限 | Postgres RLS，与 Auth JWT 集成 | 无 RLS；MySQL 权限模型，不支持列级权限 |
| 自动 API | PostgREST（REST）+ GraphQL | **Data Service**（Preview）：把 SQL 定义成 HTTPS 端点，API Key 鉴权；只在 AWS 上的 Starter 可用，Dedicated 需联系支持（[Data Service](https://docs.pingcap.com/tidbcloud/data-service-overview/)） |
| 对象存储 | Storage + CDN + 图片变换 | 无；TiDB Cloud Filesystem（Public Preview）是给应用和 Agent 用的共享文件系统，不是对象存储/CDN（[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)） |
| 实时订阅 | Realtime：Postgres Changes、Broadcast、Presence | 无；可用 TiCDC changefeed 推到 Kafka，但 Starter 不支持，Essential 为 Private Preview（[Features](https://docs.pingcap.com/tidbcloud/features/)） |
| 函数计算 | Edge Functions（Deno），Pro 含 200 万次调用 | 无；有 HTTP 协议的 Serverless Driver（Beta）方便在边缘函数里连库（[Serverless Driver](https://docs.pingcap.com/tidbcloud/serverless-driver/)） |
| AI 辅助 | Studio SQL 助手、MCP Server | SQL Editor 中的 AI 辅助（Chat2Query），有 v2/v3 API（[Chat2Query 会话](https://docs.pingcap.com/tidbcloud/use-chat2query-sessions/)） |

Supabase 能力来源：[Pricing - Feature comparison](https://supabase.com/pricing)、[Realtime](https://supabase.com/docs/guides/realtime)。

结论：用 TiDB 做应用后端时，Auth、文件存储、实时推送和业务 API 要自己搭或接第三方服务（例如 Cognito/Auth0 + S3 + 自建 API）。Data Service 适合给前端或报表开放少量只读接口，不能替代一套完整的后端。

### 10. 分支

| | Supabase Branching | TiDB Cloud Branching |
|---|---|---|
| 驱动方式 | GitHub 集成（每个 PR 一个 Preview 分支）或 Dashboard（beta） | 控制台 / CLI / API 手动创建 |
| 分支内容 | 完整的 Supabase 环境：配置、Edge Functions、按迁移重建 schema；**默认不带数据**，可用 seed 或 "Include data" | 数据库在某个时间点的 copy-on-write 副本，**带数据** |
| 合并 | 合并时自动对生产执行迁移和函数部署 | 不做 schema 合并，分支独立演化 |
| 配额 | $0.01344/分支/小时 | 默认每组织 5 个；免费实例分支 10 GiB、付费 100 GiB；源实例不能超过 100 GiB；分支不自动伸缩 |
| 可用档位 | Pro 及以上 | Starter、Essential；Dedicated 不可用 |

来源：[Supabase Branching](https://supabase.com/docs/guides/deployment/branching)、[TiDB Cloud Branching](https://docs.pingcap.com/tidbcloud/branch-overview/)、[Features](https://docs.pingcap.com/tidbcloud/features/)。

Supabase 的分支是"整套后端 + Git 工作流"；TiDB 的分支是"带真实数据的数据库快照"，适合在真实数据上试 SQL 和 schema 变更。

### 11. Serverless、缩到零与冷启动

- **TiDB Cloud Starter：** 计算空闲时缩到零，只按 RU 和存储付费，可设置月度消费上限。免费实例用完额度会拒绝新连接，已有连接被限流；付费实例只在达到消费上限时被限流（[Starter Pricing](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)）。官方没有公布从零恢复的冷启动时延。**实测（实验 3）**：同区域（us-east-1）客户端，空闲 5 分钟后新连接与热连接无明显差别；空闲 15 分钟后新连接 656–943 ms（热连接 58–71 ms），连上后 `SELECT 1` 即为 3 ms，首个向量查询约 60 ms（随后 10–11 ms）。每档 2 个样本，见 [实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)。PingCAP 的 Kimi 案例称其需求是"空闲时近乎零成本且不会变冷"（[Kimi 案例](https://www.pingcap.com/case-study/kimi-2-6-agent-hosting-platform-tidb-cloud/)，厂商自述）。
- **TiDB Cloud Essential / Premium：** 在设定的 RCU 范围内自动伸缩，但 Essential 有最低 RCU 计费，不会缩到零。
- **Supabase：** 没有缩到零。付费项目的算力实例按小时计费、永不暂停；Free 项目闲置 1 周会被暂停，需要手动恢复（[Pricing](https://supabase.com/pricing)）。

对"大量小租户、各自一个库、大多数时间空闲"的场景（如 AI 应用生成器给每个生成的应用一个库），Starter 的计费模型更省钱；Supabase 上每个项目至少要付一个 Micro 实例的钱（$10/月）。

### 12. 计费模型与算例

**TiDB Cloud Starter（RU）：** 1 RU 大致等于 3 ms SQL CPU，或 8 次存储读请求，或公网 1 KiB 出流量等，单次请求按各项资源折算后求和；写入会按副本数放大（行存无索引时为 3 份）。最低区域单价为 $0.10/百万 RU、行存 $0.20/GiB-月、列存 $0.05/GiB-月。MySQL 模式下每个组织前 5 个实例各有 5 GiB 行存、5 GiB 列存、5,000 万 RU 的月度免费额度（[Starter Pricing](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)）。

**TiDB Cloud Essential（RCU）：** 1 RCU 表示 1 RU/s 的持续容量（按 1 分钟窗口平均）。最低区域单价为单可用区 $0.20/RCU-月、多可用区 $0.26/RCU-月；每个实例最低 2,000 RCU。2026-08-01 起，最低 RCU 取"配置的最大 RCU × 0.1"与 2,000 中的较大值。2026-09-01 之后创建的实例，网络出流量单独计费（公网 $0.10/GB）。以上均为 Public Preview 价格（[Essential Pricing](https://www.pingcap.com/tidb-cloud-essential-pricing-details/)）。

**Supabase（实例）：** 计划费 + 每项目算力实例（Micro $10、Small $15、Medium $60、Large $110 / 2 vCPU 专用、XL $210 / 4 vCPU）+ 磁盘（8 GB 以上 $0.125/GB）+ 超额用量。Pro 含 $10 算力额度、250 GB 出流量、100 GB 文件存储、10 万 MAU（[Pricing](https://supabase.com/pricing)）。

#### 算例：一个中等 SaaS 的数据库成本

假设：单个生产库，20 GiB 业务数据，每月约 **10 亿 RU** 的负载（相当于平均约 386 RU/s），100 GB 公网出流量，选单可用区和最低价区域。**RU 用量随查询形态差异很大，10 亿 RU 只是假设值；实际应先在 Starter 上跑真实负载，从控制台读 RU 消耗再估算。**

| 方案 | 计算 | 月成本（约） |
|---|---|---|
| TiDB Cloud Starter | RU (1,000M − 50M 免费) × $0.10/M = $95；行存 (20 − 5) × $0.20 = $3；出流量已折算在 RU 内 | **≈ $98** |
| TiDB Cloud Essential（单可用区） | 2,000 RCU × $0.20 = $400（最低消费，可承载约 2,000 RU/s 持续负载，远高于假设）；存储 20 × $0.20 = $4；出流量 100 × $0.10 = $10 | **≈ $414** |
| Supabase Pro + Large（2 vCPU 专用） | $25 + $110 − $10 额度 = $125；磁盘 (20 − 8) × $0.125 = $1.5；出流量在 250 GB 内 | **≈ $127**（含 Auth、Storage、Realtime、Functions 额度） |
| Supabase Pro + Micro（共享 1 GB） | $25 + $10 − $10 = $25；磁盘 $1.5 | ≈ $27（能否扛住该负载需实测） |

读这张表的方式：

- 负载低、波动大时，Starter 按用量计费最便宜，空闲时几乎不花钱。负载变成持续高位后，RU 账单线性增长，这时 Essential 的预置容量或 Dedicated 更可控。
- Supabase 的成本主要由选择的实例规格决定，与请求量关系不大；同一笔钱里还包含了 Auth、Storage 等后端能力，用 TiDB 时这些要另外付费。
- Essential 的 $400 起步价只有在负载接近 2,000 RU/s 时才划算。

### 13. 自托管

- **Supabase：** 官方提供 Docker Compose，单台机器就能跑完整的一套（Postgres + Auth + Storage + Realtime + Studio 等）（[Self-Hosting with Docker](https://supabase.com/docs/guides/self-hosting/docker)）。高可用、备份、PITR、分支要自己实现。
- **TiDB：** 用 TiUP（物理机/虚拟机）或 TiDB Operator（Kubernetes）部署（[TiDB Operator](https://docs.pingcap.com/tidb/stable/tidb-operator-overview/)）。官方生产推荐最少 TiDB × 2（16 核/48 GB）、PD × 3、TiKV × 3（16 核/64 GB，SSD）；要用 HTAP 再加 TiFlash × 2（48 核/128 GB）。开发测试最少也要 3 个 TiKV（[Hardware Requirements](https://docs.pingcap.com/tidb/stable/hardware-and-software-requirements/)）。自托管门槛和运维复杂度明显高于 Supabase，但换来的是完整的分布式能力。向量检索在自托管上可用（v8.4.0+），全文索引不可用。

### 14. 生态与 ORM

- **Supabase：** 官方 SDK 覆盖 JS/TS、Flutter、Swift、Kotlin、Python 等；任何 Postgres ORM（Prisma、Drizzle、SQLAlchemy、TypeORM）都能直接用；Lovable 等 AI 应用生成器把它作为默认后端（[Lovable 案例](https://supabase.com/customers/lovable)）。
- **TiDB：** 走 MySQL 驱动和 ORM（Prisma、Drizzle、Django、Hibernate、GORM 等）。在 Vercel Edge、Cloudflare Workers 这类只支持 HTTP 的运行时里，可以用 `@tidbcloud/serverless`（Beta），Drizzle 和 Kysely 有对应适配（[Serverless Driver](https://docs.pingcap.com/tidbcloud/serverless-driver/)）。AI 框架方面有 LlamaIndex、LangChain 等向量存储集成。MySQL 生态里依赖存储过程、触发器的工具和应用无法直接迁移（见第 2 节）。

### 15. 典型客户（厂商官方案例，自述）

- **Supabase：** 偏向小团队和 AI 原生产品，如 Lovable、Udio、Chatbase、Resend、E2B、Mobbin 从 Firebase 迁移等（[Customer Stories](https://supabase.com/customers)）。
- **TiDB：** 偏向数据量大、写入并发高或多租户规模大的公司，官网列出 Manus（Agent 集群的上下文持久化）、Atlassian（Forge 平台，替换数百个分片 PostgreSQL 集群）、Kimi（Agent 托管平台）等（[pingcap.com](https://www.pingcap.com/)、[Kimi 案例](https://www.pingcap.com/case-study/kimi-2-6-agent-hosting-platform-tidb-cloud/)）。

## 组合使用

两者分工互补，常见组合是"Supabase 管用户和应用后端，TiDB 管规模化的核心数据"：

```mermaid
flowchart LR
  U["Web / 移动端"] -->|登录、文件、实时| SB["Supabase<br/>Auth · Storage · Realtime"]
  U -->|业务请求 + Supabase JWT| EF["Supabase Edge Functions"]
  EF -->|小表、用户资料、配置| PG[("Supabase Postgres")]
  EF -->|"@tidbcloud/serverless (HTTP)"| TI[("TiDB Cloud<br/>海量订单 / 事件 / 向量")]
  TI -->|TiFlash| BI["实时报表 / 分析"]
  TI -.->|TiCDC changefeed| K["Kafka 等下游"]
```

- **接入方式：** 在 Edge Functions 里校验 Supabase Auth 发的 JWT，再通过 HTTP Serverless Driver 访问 TiDB，适合 Starter/Essential（[Serverless Driver](https://docs.pingcap.com/tidbcloud/serverless-driver/)）。
- **数据边界：** 用户、权限、小配置表留在 Supabase Postgres（享受 RLS 和 Realtime）；写入量大或需要实时分析的表放 TiDB。
- **数据同步：** Supabase Pipelines 的托管目的地目前没有 TiDB（只有 BigQuery、ClickHouse、DuckLake、Snowflake），所以 Postgres 到 TiDB 的同步要自建（如 Debezium + Kafka → TiDB）或在应用层写两边。TiDB 到下游可以用 TiCDC changefeed，但 Starter 不支持。
- **代价：** 两个数据库之间没有跨库事务，RLS 不覆盖 TiDB 里的数据，权限要在函数层自己实现；运维、监控、账单都变成两套。只有在单个 Postgres 确实撑不住时才值得这么拆。

## 选型建议

```mermaid
flowchart TD
  A["新项目 / 新负载"] --> B{"需要 Auth、文件、实时推送<br/>等应用后端能力？"}
  B -->|是，且数据量单机能放下| S["Supabase"]
  B -->|否，只需要数据库| C{"技术栈 / 现有系统"}
  C -->|Postgres| D{"写入量会超过<br/>单机 16XL 吗？"}
  D -->|不会| S2["Supabase 或其他托管 Postgres"]
  D -->|会| T1["TiDB（MySQL 模式）<br/>或等 Supabase Multigres 分片成熟"]
  C -->|MySQL / 分库分表| T["TiDB"]
  B -->|是，但核心数据会很大| M["组合：Supabase 后端 + TiDB 核心库"]
  A --> E{"大量空闲的小租户库？"}
  E -->|是| T2["TiDB Cloud Starter（按 RU，可缩到零）"]
```

**选 Supabase：**

- 做 MVP、SaaS、移动应用或 AI 应用，想用一个平台同时拿到数据库、登录、文件、实时推送和函数。
- 团队熟悉 Postgres，需要 RLS、PostGIS、pg_cron 等扩展，或依赖 SERIALIZABLE 隔离。
- 数据量和写入量在单机 Postgres 可承载范围内（大部分应用都在这个范围）。
- 希望账单可预测，按实例规格付费。

**选 TiDB：**

- 预计写入量或数据量会超过单机，想避免将来手工分库分表；或者正在维护分片的 MySQL 集群。
- 需要在实时业务数据上直接跑分析（HTAP），不想维护 ETL 和单独的数仓。
- 现有技术栈是 MySQL，且不依赖存储过程和触发器。
- 有大量小租户库、负载稀疏，适合 Starter 按 RU 计费并缩到零（例如 Agent 平台给每个任务一个库）。
- 需要内建的多副本强一致和自动故障切换。

**暂时不要：**

- 不要把 TiDB Cloud Starter 的 PostgreSQL 兼容模式当成 Supabase 的生产替代：它目前是 Preview、只有一个区域、没有 SLA、扩展和复制受限。
- 不要只因为"以后可能要扩展"就在第一天上分布式库。Supabase 的纵向扩容加只读副本能覆盖很长一段增长；真正需要时再把热点表迁到 TiDB，或评估 Multigres 到时候的状态。

## 参考资料

TiDB / PingCAP：

- [Select a Plan（TiDB Cloud 档位）](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)
- [TiDB Cloud Features（各档功能对照）](https://docs.pingcap.com/tidbcloud/features/)
- [TiDB Cloud Architecture](https://docs.pingcap.com/tidbcloud/architecture-concepts/)
- [TiDB Cloud Scalability](https://docs.pingcap.com/tidbcloud/scalability-concepts/)
- [TiDB Pricing](https://www.pingcap.com/pricing/)
- [TiDB Cloud Starter Pricing Details](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)
- [TiDB Cloud Essential Pricing Details](https://www.pingcap.com/tidb-cloud-essential-pricing-details/)
- [PostgreSQL Compatibility（PG 兼容 Starter）](https://docs.pingcap.com/tidbcloud/postgresql-compatibility/)
- [PostgreSQL-Compatible TiDB Cloud Starter FAQs](https://docs.pingcap.com/tidbcloud/pg-faq/)
- [PostgreSQL Extensions（PG 兼容 Starter）](https://docs.pingcap.com/tidbcloud/pg-extensions-overview/)
- [PG Vector Search（PG 兼容 Starter）](https://docs.pingcap.com/tidbcloud/pg-vector-search/)
- [PG Full-Text Search（PG 兼容 Starter）](https://docs.pingcap.com/tidbcloud/pg-full-text-search/)
- [MySQL Compatibility](https://docs.pingcap.com/tidb/stable/mysql-compatibility/)
- [TiDB Transaction Isolation Levels](https://docs.pingcap.com/tidb/stable/transaction-isolation-levels/)
- [TiFlash Overview](https://docs.pingcap.com/tidb/stable/tiflash-overview/)
- [Vector Search Index](https://docs.pingcap.com/tidb/stable/vector-search-index/)
- [Vector Search Limitations（GitHub 源文件）](https://github.com/pingcap/docs/blob/master/ai/reference/vector-search-limitations.md)
- [Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/)
- [Hybrid Search](https://docs.pingcap.com/ai/vector-search-hybrid-search/)
- [TiDB Cloud Branching Overview](https://docs.pingcap.com/tidbcloud/branch-overview/)
- [TiDB Cloud Data Service Overview](https://docs.pingcap.com/tidbcloud/data-service-overview/)
- [Chat2Query 多轮会话](https://docs.pingcap.com/tidbcloud/use-chat2query-sessions/)
- [TiDB Cloud Serverless Driver](https://docs.pingcap.com/tidbcloud/serverless-driver/)
- [TiDB Hardware and Software Requirements](https://docs.pingcap.com/tidb/stable/hardware-and-software-requirements/)
- [TiDB Operator Overview](https://docs.pingcap.com/tidb/stable/tidb-operator-overview/)
- [TiDB Release Timeline](https://docs.pingcap.com/tidb/stable/release-timeline/)
- [TiDB Cloud Zero Public Preview（博客）](https://www.pingcap.com/blog/tidb-cloud-zero-public-preview/)
- [Kimi 案例](https://www.pingcap.com/case-study/kimi-2-6-agent-hosting-platform-tidb-cloud/)
- [PingCAP 官网（客户案例）](https://www.pingcap.com/)
- [pingcap/tidb（GitHub）](https://github.com/pingcap/tidb)

Supabase：

- [Supabase Pricing](https://supabase.com/pricing)
- [Read Replicas](https://supabase.com/docs/guides/platform/read-replicas)
- [Multigres](https://supabase.com/docs/guides/database/multigres)
- [Branching](https://supabase.com/docs/guides/deployment/branching)
- [Vector indexes（pgvector）](https://supabase.com/docs/guides/ai/vector-indexes)
- [Full Text Search](https://supabase.com/docs/guides/database/full-text-search)
- [Pipelines](https://supabase.com/docs/guides/database/replication/pipelines)
- [Create an analytics bucket](https://supabase.com/docs/guides/storage/analytics/creating-analytics-buckets)
- [Realtime](https://supabase.com/docs/guides/realtime)
- [Self-Hosting](https://supabase.com/docs/guides/self-hosting)、[Self-Hosting with Docker](https://supabase.com/docs/guides/self-hosting/docker)
- [Customer Stories](https://supabase.com/customers)
- [supabase/supabase（GitHub）](https://github.com/supabase/supabase)

其他：

- [PostgreSQL: Transaction Isolation](https://www.postgresql.org/docs/current/transaction-iso.html)
