# TiDB Cloud 是不是 Agent Ready Database？

> 最后查证日期: 2026-12-04
>
> 本文是 [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md) 的子文档，沿用 04 的 10 项评分标准（C1–C10，每项 0–3 分）和 agent 模式 A–D，分数可以直接和 Supabase 的 23/30 对比。范围是 TiDB Cloud 托管服务里和 agent 相关的档位（Starter、Essential、Premium、Zero、PostgreSQL 兼容 Starter 预览、Dedicated）。主评分对象是 MySQL 兼容的 **TiDB Cloud Starter**（含 Zero，因为 Zero 就是 Starter 底座）；**TiDB Cloud Premium** 和 **TiDB Cloud Dedicated** 另外单独打分（第 2.2 节），三者并排见第 2.3 节。2026-12-04 重评规则：主分只算 GA 功能，Public Preview / Beta / 私有预览功能只计入"含预览"分；没有分支时 C2 最多 1 分；每项标注证据类型（**实测** = 本仓库测过，**文档** = 只看了厂商文档）。和 Supabase 的通用对比见 [03 Supabase vs TiDB](03-vs-tidb.md)。
>
> 文中标"**本仓库实测**"的数字来自[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)和[场景 01](../scenarios/01-oss-intel-agent/README.md)（2026-12-04，us-east-1，单集群、小样本），不是 PingCAP 的数据。厂商案例是厂商自述。官方资料均为改写；找不到官方依据的内容标"未查证"。

## TL;DR

- **结论：部分是，强项和 Supabase 正好互补，但 agent 相关的强项大多还在预览。** 按 04 的标准，**TiDB Cloud Starter 主分 10/30（含预览 15/30）**，Supabase 23/30。旧版的 16/30 也是 Starter 的分数，只是当时没区分 GA 和预览，还把高档位的 CDC 算进了 C8（现在改为只算 Starter，−1）。其余 5 分差距来自预览规则：Starter 的向量、全文、混合检索、分支、Zero、TiDB Cloud API（Beta）和两个 CLI 今天（2026-12-04）都还标着预览，不进主分。GA 的部分里，Starter 的成本模型仍是满分：闲置缩到零、按 RU 计费、单库没有固定月费、可设消费上限。算上预览功能，Zero 一次无鉴权 POST 就能拿到一个库，分支是带数据的 copy-on-write。
- **高档位分数不更高**：**TiDB Cloud Premium 9/30**（Premium 计划本身是否已 GA 未查证，见第 2.2 节），**TiDB Cloud Dedicated 主分 8/30（含预览 10/30）**。它们有 CDC 和数据库审计日志，但没有分支、没有向量 / 全文检索、有每月最低费用，agent 最看重的几项反而丢分（第 2.3 节）。PingCAP 称过去半年 agent 在 Starter 上建了近 300 万个实例（[SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/)，厂商自述）。
- **短板在 agent 的操作面和安全护栏**：没有 PingCAP 托管的远程 MCP；官方 MCP server（`pytidb[mcp]`，以及 AWS Marketplace 上的同一套工具镜像）默认带 `db_execute`、`db_create_user`、`db_remove_user`，`db_query` 的"只读"只写在工具说明里，代码没有拦；Starter 没有数据库审计日志、没有 CDC、没有队列 / 定时 / 函数，也没有 RLS。
- **AI 检索能力强但仍是预览，且有实测缺陷**：向量、全文、混合检索在 Starter 上都还是 Public Preview（[Vector Search Overview](https://docs.pingcap.com/ai/vector-search-overview/)、[Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/)），Premium 和 Dedicated 上没有（[Features](https://docs.pingcap.com/tidbcloud/features/)）。本仓库实测中文全文检索（MULTILINGUAL 解析器）recall@10 0.789、向量 + 全文混合 0.885，都好于 Supabase；但在带向量索引的表上执行 `DELETE` 后，走 TiFlash 向量索引的查询持续报 `read_block failed in columnar`，10 分钟不恢复。PingCAP 有一个报错相同、已修复的 next-gen issue（[tiflash#11064](https://github.com/pingcap/tiflash/issues/11064)），但我们在修复三个月后仍能复现，不确定是同一问题；Dedicated / 自建的传统 TiFlash 大概率不受影响（未实测）。需要"遗忘"的 agent 记忆上线前必须复测，或改用软删除。
- **适合的 agent 模式**：D（每会话一个临时库）是 TiDB Cloud 最强的场景；B（平台替用户托管数据库层）有 Manus、Kimi 的厂商案例；A 和 C 是"部分是"。不适合：把官方 MCP 原样交给自主 agent 连生产库。

## 1. 和 agent 相关的档位

| 档位 | 和 agent 相关的特点 | 计费 | 状态 |
|---|---|---|---|
| **Zero** | 免注册、免 key，`POST https://zero.tidbapi.com/v1beta1/instances` 返回连接串、claim 链接和过期时间；最长 30 天；可 claim 成 Starter | 含 Starter 免费额度，每个临时库 $1 硬上限 | Public Preview（[Zero 首页](https://zero.tidbcloud.com/)、[公告博客](https://www.pingcap.com/blog/tidb-cloud-zero-public-preview/)） |
| **Starter（MySQL 兼容）** | 多租户、自动伸缩、闲置缩到零；分支、向量、全文、自动嵌入都只在这一档（或优先在这一档）提供，但这四项本身都是 Public Preview | RU + 存储；每组织前 5 个实例各 5 GiB 行存、5 GiB 列存、5,000 万 RU/月免费 | GA（[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)、[Starter 定价](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)） |
| **Starter（PostgreSQL 兼容）** | pgwire 协议，pgvector 兼容向量、SQL 内嵌入生成、全文检索 | 预览期免费；每组织前 10 个实例各 50 GiB 行存、5 亿 RU/月 | Public Preview，仅 `us-east-1`，无 SLA，官方建议等 GA 再上生产（[PG FAQ](https://docs.pingcap.com/tidbcloud/pg-faq/)、[2026-10-15 发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)） |
| **Essential** | 预置 RCU、上限内自动伸缩；2026-10 起默认 Elastic Mode；**2026-07-14 之后新建的实例不再支持分支**；changefeed 和数据库审计日志都是私有预览 | RCU + 存储 + 出流量；计算起价 $400/月（有最低容量费） | Public Preview（[发布说明 2026-06-30、2026-10-13](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)、[Pricing](https://www.pingcap.com/pricing/)） |
| **Premium** | TiDB X 上的隔离计算 / 存储 / 网络，多可用区，99.99% SLA；有 changefeed、数据库审计日志、私有端点、CMEK；**没有分支（开发中）、没有向量检索、全文检索开发中** | RCU + 存储；计算起价 $1,800/月（有最低容量费），不缩到零 | **状态有冲突**：定价页今天标 Public Preview，发布说明只有 2026-04-28 进入 Public Preview 的条目；SCaiLE 博客称 2026-10-15 宣布 GA、11 月面向客户（[Pricing](https://www.pingcap.com/pricing/)、[发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)、[SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/)）。按 GA 算**未查证** |
| **Dedicated** | 经典 shared-nothing 架构，自选节点；有 changefeed、数据库审计日志（Public Preview）、私有端点、VPC 对等连接；**没有分支、向量检索、全文检索**（功能表） | 按节点；起价 $1,376/月 | GA（[Features](https://docs.pingcap.com/tidbcloud/features/)、[Pricing](https://www.pingcap.com/pricing/)） |
| BYOC | 数据面在客户账号，控制面由 PingCAP 托管 | 联系销售 | Public Preview（[SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/)） |
| Filesystem | 给 agent 用的持久共享文件系统（Git 工作区恢复、检查点、fork），不是数据库 | 预览期另计 | Public Preview（[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)） |

功能表只覆盖 MySQL 兼容版。上面"向量 / 全文只在 Starter"来自[功能对照表](https://docs.pingcap.com/tidbcloud/features/)和[向量检索概览](https://docs.pingcap.com/ai/vector-search-overview/)（后者写的是 Self-Managed 和 Starter）；03 文档引用的旧版向量文档曾写 Essential、Dedicated 也可用，以当前功能表为准。

### 架构

Starter、Essential、Premium、BYOC 都跑在 **TiDB X** 上：对象存储（如 S3）是全部数据的唯一可信副本，TiKV 行存引擎和 TiFlash 列存引擎变成其上的共享缓存层；压缩、DDL、统计信息、导入等重任务放到独立的弹性计算池，不和在线流量抢资源；TiProxy 一类网关维持客户端连接（[TiDB X Architecture](https://docs.pingcap.com/tidbcloud/tidb-x-architecture/)）。Dedicated 仍是经典架构，数据在节点本地盘上（[Architecture](https://docs.pingcap.com/tidbcloud/architecture-concepts/)）。PingCAP 计划 2026 年底前开源 TiDB X 核心代码（[SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/)）。

```mermaid
flowchart LR
    subgraph CP["控制面（PingCAP 托管）"]
      ZA["Zero API<br/>无鉴权 POST"]
      API["TiDB Cloud API / ticloud / ti<br/>Org Owner API key"]
    end
    AG["Agent / 平台"] -->|HTTPS| ZA
    AG -->|HTTPS| API
    AG -->|"MySQL 协议 + TLS<br/>(或 HTTP Serverless Driver)"| GW
    subgraph X["TiDB X（Starter / Essential / Premium）"]
      GW["Serverless 网关<br/>TiProxy / Session Gateway<br/>公网端点经 AWS Global Accelerator"]
      GW --> SQL["无状态 TiDB SQL 层<br/>按租户 / 负载隔离的计算组"]
      SQL <--> PD["PD<br/>时间戳 + 调度"]
      SQL --> KV["TiKV 行存引擎<br/>（共享缓存，LSM forest）"]
      SQL --> TF["TiFlash 列存引擎<br/>向量索引 / 全文索引"]
      KV -.异步复制.-> TF
      BG["共享服务：压缩 / DDL / 统计 / 导入<br/>弹性计算池"]
      KV & TF -->|WAL / SST 后台上传| S3[("对象存储 S3<br/>唯一可信副本")]
      BG <--> S3
    end
    subgraph D["Dedicated（经典 shared-nothing）"]
      DT["TiDB 节点"] --> DK[("TiKV 本地盘<br/>Raft 三副本")]
      DT --> DF[("TiFlash 本地盘")]
      DT <--> DP["PD"]
    end
    ZA -.创建实例.-> X
    API -.创建实例 / 分支.-> X
```

说明：网关一层的公网端点使用 AWS Global Accelerator，空闲超时 340 秒（[Starter / Essential 限制](https://docs.pingcap.com/tidbcloud/serverless-limitations/)）；"Session Gateway"出自 [Kimi 案例](https://www.pingcap.com/case-study/kimi-2-6-agent-hosting-platform-tidb-cloud/)。TiDB X 文档没有单独描述 PD 在新架构里的形态，图里沿用经典角色（**未查证**）。

## 2. 逐项评分

三个档位分开打分。Starter 有本仓库实测数据；Premium 和 Dedicated 本仓库没测过，每一行都只看了文档。

### 2.1 TiDB Cloud Starter 评分

| # | 标准 | 旧分（16/30 版） | **Starter 主分** | Starter 含预览 | Supabase（04） | 证据 | 理由（变化原因） |
|---|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | 2 | **1** | 2 | 3 | 实测（[场景 01 方案 B](../scenarios/01-oss-intel-agent/option_b/README.md)） | GA 的只有自托管的 SQL 型 MCP（场景 01 实测部署过它的只读包装）。控制面接口都不是 GA：[TiDB Cloud API](https://docs.pingcap.com/tidbcloud/api-overview/) 自己标 Beta，[`ti`](https://docs.pingcap.com/ai/ti-overview/) 和 [`ticloud`](https://docs.pingcap.com/tidbcloud/cli-reference/) 都是 Public Preview，Zero API 也是 Public Preview。**变化原因：规则 1（预览）** |
| C2 | 快速临时供给与分支 | 3 | **1** | 3 | 2 | 文档 | 分支是 Public Preview（[Branching Overview](https://docs.pingcap.com/tidbcloud/branch-overview/)），Zero 也是 Public Preview，都不进主分。主分里剩下的是：Starter 实例本身是 GA，创建很快，但没有 GA 的分支或克隆，按规则 2 记 1 分。控制面 API 是 Beta 这件事已经在 C1 扣过，这里不重复扣（判断说明：如果把 API Beta 也算进 C2，主分会是 0）。含预览时 Zero + 带数据的 CoW 分支 = 3。**变化原因：规则 1 + 规则 2** |
| C3 | 成本模型 | 3 | **3** | 3 | 1 | 实测（[实验 3 结果 6、7](../experiments/03-rag-supabase-vs-tidb/README.md#结果-6tidb-starter-冷启动)） | 闲置缩到零、按 RU + 存储计费、单实例无固定月费、可设消费上限，这些都是 GA 的 Starter 本身（[Starter 定价](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)）。实验 3 测了冷启动和 RU 消耗。不变 |
| C4 | 关系 + 向量 + 全文 | 2 | **0** | 2 | 3 | 实测（[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md)） | 2026-12-04 查证：向量检索、全文检索（含 MULTILINGUAL）、混合检索在 Starter 上**仍是 Public Preview**（[Vector Search Overview](https://docs.pingcap.com/ai/vector-search-overview/)、[Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/)、[Hybrid Search](https://docs.pingcap.com/ai/vector-search-hybrid-search/)），主分里只剩关系 + SQL join，记 0。含预览时功能齐全本应 3 分，扣 1 分是**实测缺陷**：带向量索引的表 `DELETE` 后，走 TiFlash 向量索引的查询持续报错（第 6 节）。**变化原因：规则 1** |
| C5 | 细粒度最小权限 | 1 | **1** | 1 | 2 | 实测（[场景 01](../scenarios/01-oss-intel-agent/README.md#发现)） | MySQL RBAC GA，场景 01 实测只读账号 `intel_ro` 读 `mysql.user` 返回 1142；控制台用户有实例级角色（[Identity Access Management](https://docs.pingcap.com/tidbcloud/manage-user-access/)）。没有 RLS；`ti` 要求 Organization Owner 的 API key；Zero 凭证不能撤销。不变 |
| C6 | 护栏 | 1 | **1** | 1 | 2 | 实测（[场景 01 方案 B](../scenarios/01-oss-intel-agent/option_b/README.md)） | 场景 01 读了官方 MCP 源码并自己写只读包装：官方 MCP 没有服务端只读、确认或结果包装，唯一可靠的护栏是数据库账号权限；费用侧有消费上限（GA）。不变 |
| C7 | 可观测与审计 | 1 | **1** | 1 | 2 | 文档 | 控制台审计日志、慢查询、SQL 语句分析有；**Starter 没有数据库审计日志**（[Premium 审计日志文档](https://docs.pingcap.com/tidbcloud/tidb-cloud-auditing-premium/)里写明 Starter 不可用）；MCP 无调用日志。不变 |
| C8 | 实时 / 事件 | 1 | **0** | 0 | 3 | 文档 | Starter 不支持 changefeed（[Changefeed](https://docs.pingcap.com/tidbcloud/changefeed-overview/)），也没有订阅 / webhook。旧版因为 Premium / Dedicated 有 CDC 给了 1 分；现在分数只代表 Starter，高档位的 CDC 记在它们自己的分数里。**变化原因：分数口径改为只算 Starter（查证事实：Starter 无 changefeed）** |
| C9 | 队列 / 定时 | 0 | **0** | 0 | 2 | 文档 | 没有队列、cron、函数；只有行级 TTL（每 15 分钟清理一次）；不支持 `SKIP LOCKED`。不变 |
| C10 | LLM 友好 | 2 | **2** | 2 | 3 | 文档 | llms.txt 和 Markdown 视图、`pingcap/agent-rules` 技能库；Zero SKILL.md（Zero 是预览，但主分不靠它也够 2 分）；没有类型生成和文档检索 MCP 工具。不变 |
| | **合计** | 16 / 30 | **主分 10 / 30** | **含预览 15 / 30** | 23 / 30 | | |

**TiDB Cloud Starter：主分 10/30（含预览 15/30）。** 实测项 5 个（C1、C3、C4、C5、C6），文档项 5 个（C2、C7、C8、C9、C10）。

含预览 15 比旧版 16 少 1 分，原因只有 C8：旧版把 Premium / Dedicated 的 CDC 算进了 Starter。主分 10 比含预览少 5 分，来自 C1（API / CLI 是 Beta 或预览，−1）、C2（分支和 Zero 是预览，−2）、C4（向量 / 全文 / 混合是预览，−2）。

### 2.2 TiDB Cloud Premium 与 Dedicated 评分（全部 文档，本仓库未实测）

**选哪个"高档位"来打分。** 今天的档位是 Starter（GA）、Essential（Public Preview）、Premium、BYOC（Public Preview）、Dedicated（GA）（[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)、[Pricing](https://www.pingcap.com/pricing/)）。Essential 本身是预览，2026-07-14 后新建的实例又没有分支，不适合当"高档位"代表，所以按要求打 Premium。Dedicated 的架构、计费和 GA 状态都和 Premium 不同，对 agent 的结论也不完全一样，所以也单独打分。

**Premium 计划本身的 GA 状态未查证。** SCaiLE 博客说 2026-10-15 宣布 GA、11 月面向客户可用；但今天的定价页仍给 Premium 标 Public Preview，发布说明里只有 2026-04-28 "进入 Public Preview"的条目，没有 GA 条目（[SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/)、[Pricing](https://www.pingcap.com/pricing/)、[发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)）。下面的 Premium 分数按计划内功能的文档状态打；严格按规则 1，在 Premium 确认 GA 之前，这个分数只能看作"含预览"分。

逐项查证（2026-12-04）：

| 项 | Starter | Premium | Dedicated | 来源 |
|---|---|---|---|---|
| Changefeed / CDC（Kafka、MySQL 等） | 不支持 | 支持 Kafka、MySQL、云存储，每实例最多 100 个 | 支持 Kafka、MySQL、TiDB Cloud、云存储 | [Changefeed](https://docs.pingcap.com/tidbcloud/changefeed-overview/)、[Features](https://docs.pingcap.com/tidbcloud/features/) |
| 数据库审计日志 | 不支持 | 支持（文档页未标预览），默认关闭，写到客户的云存储 | Public Preview | [Premium 审计日志](https://docs.pingcap.com/tidbcloud/tidb-cloud-auditing-premium/)、[Dedicated 审计日志](https://docs.pingcap.com/tidbcloud/tidb-cloud-auditing/) |
| 控制台 RBAC | 组织 / 项目 / 实例角色 | 组织 / 项目 / 实例角色 | 组织 / 项目角色（没有实例角色） | [Identity Access Management](https://docs.pingcap.com/tidbcloud/manage-user-access/) |
| 数据库 RBAC / RLS | MySQL RBAC，无 RLS | 同左 | 同左 | [03 文档第 9 节](03-vs-tidb.md#9-数据库之外的后端能力) |
| 私有端点 | 有 | 有（AWS PrivateLink、阿里云），另有 CMEK | 有，另有 VPC 对等连接、CMEK | [Features](https://docs.pingcap.com/tidbcloud/features/)、[Premium PrivateLink](https://docs.pingcap.com/tidbcloud/connect-to-premium-via-aws-private-endpoint/) |
| 向量检索 | Public Preview | 不可用 | 不可用 | [Features](https://docs.pingcap.com/tidbcloud/features/) |
| 全文检索 | Public Preview（仅 Starter） | 开发中 | 不可用 | [Features](https://docs.pingcap.com/tidbcloud/features/)、[Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/) |
| 分支 | Public Preview | 开发中 | 不支持 | [Features](https://docs.pingcap.com/tidbcloud/features/)、[Branching Overview](https://docs.pingcap.com/tidbcloud/branch-overview/)；Essential 2026-07-14 后新建的实例不再支持（[发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)） |
| 缩到零 | 是 | 否：Elastic Mode 按 Baseline RCU 计最低费用，Limited Mode 最低按 max(25% 最大 RCU, 5,000 RCU) 计费 | 否：按节点计费；可手动暂停 / 恢复 | [Create a Premium Instance](https://docs.pingcap.com/tidbcloud/create-tidb-instance-premium/)、[Features](https://docs.pingcap.com/tidbcloud/features/) |
| 最低价 | $0 起（免费额度） | 计算起价 $1,800/月 | 集群起价 $1,376/月 | [Pricing](https://www.pingcap.com/pricing/) |
| 创建耗时 | 很快 | 该区域第一个实例约 30 分钟，之后约 1 分钟 | 约 20–30 分钟 | [Create a Premium Instance](https://docs.pingcap.com/tidbcloud/create-tidb-instance-premium/)、[Create a Dedicated Cluster](https://docs.pingcap.com/tidbcloud/create-tidb-cluster/) |
| TiDB Cloud API | Beta | API 总览只列了 Starter / Essential 和 Dedicated 的端点，没有 Premium：**未查证** | Beta | [API Overview](https://docs.pingcap.com/tidbcloud/api-overview/) |
| CLI | `ti`、`ticloud`（均 Public Preview） | 都不支持 Premium（`ti` 面向 Starter，`ticloud` 面向 Starter / Essential） | `ticloud` 不支持 Dedicated | [CLI Reference](https://docs.pingcap.com/tidbcloud/cli-reference/) |
| API key 作用域 | `ti` 要求 Organization Owner 的 key；2026-11-10 起 key 可设 IP 白名单。项目级 / 实例级 API key 官方文档没有找到，**未查证** | 同左 | 同左 | [ti Quick Start](https://docs.pingcap.com/ai/ti-quick-start/)、[发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/) |
| MCP | 自托管 `pytidb[mcp]`，文档前提写的是 Starter | 没有托管 MCP；官方 MCP 文档只写 Starter，连 Premium 是否受支持**未查证** | 同 Premium | [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/) |

| # | 标准 | **Premium** | Premium 理由（全部 文档） | **Dedicated 主分** | Dedicated 含预览 | Dedicated 理由（全部 文档） |
|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **0** | API 文档没列 Premium，两个 CLI 都不支持 Premium，MCP 对 Premium 未查证；只能用控制台 | **0** | 1 | API 是 Beta（含预览才算）；`ticloud` 不支持；MCP 未查证 |
| C2 | 快速临时供给与分支 | **1** | 没有分支（开发中）；区域里已有实例时约 1 分钟能建好，但只能经控制台。按规则 2 记 1 | **1** | 1 | 没有分支；创建约 20–30 分钟，只能从备份恢复出一个完整副本。按规则 2 记 1 |
| C3 | 成本模型 | **0** | 不缩到零，有最低容量费，计算起价 $1,800/月 | **0** | 0 | 按节点计费，起价 $1,376/月；手动暂停不算"闲置归零" |
| C4 | 关系 + 向量 + 全文 | **0** | 没有向量检索，全文检索还在开发 | **0** | 0 | 没有向量检索和全文检索 |
| C5 | 细粒度最小权限 | **1** | MySQL RBAC + 实例级控制台角色 + 私有端点 + CMEK；没有 RLS，给 agent 的限定范围 API key 未查证 | **1** | 1 | MySQL RBAC + 项目角色 + 私有端点 / VPC 对等；没有 RLS，没有实例角色 |
| C6 | 护栏 | **1** | MCP 与 Starter 相同，没有服务端只读或确认；只有数据库账号权限和 Limited Mode 的 RCU 上限 | **1** | 1 | 只有数据库账号权限 |
| C7 | 可观测与审计 | **2** | 有数据库审计日志 + 控制台审计 + 慢查询 + 告警；没有 agent 可直接查询的日志接口 | **1** | 2 | 数据库审计日志是 Public Preview，含预览才算；GA 的有控制台审计、慢查询、Top SQL、Prometheus / Datadog |
| C8 | 实时 / 事件 | **2** | Changefeed 到 Kafka / MySQL / 云存储；没有 webhook 或面向前端的订阅 | **2** | 2 | Changefeed GA；没有 webhook / 订阅 |
| C9 | 队列 / 定时 | **0** | 没有队列、cron、函数 | **0** | 0 | 同左 |
| C10 | LLM 友好 | **2** | Premium 有自己的 llms.txt 文档集，`agent-rules` 的 SQL 技能通用；没有 Zero / `ti` 这类面向 agent 的入口 | **2** | 2 | llms.txt + `agent-rules` |
| | **合计** | **9 / 30**（计划 GA 未查证） | | **8 / 30** | **10 / 30** | |

**TiDB Cloud Premium：9/30**（计划本身 GA 未查证，确认 GA 前视为含预览分）。**TiDB Cloud Dedicated：主分 8/30（含预览 10/30）。** 两者都是实测项 0 个，文档项 10 个。

### 2.3 并排对比

| # | 标准 | Starter 主分 | Starter 含预览 | Premium | Dedicated 主分 | Dedicated 含预览 | Supabase（04） |
|---|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | 1 | 2 | 0 | 0 | 1 | 3 |
| C2 | 快速临时供给与分支 | 1 | 3 | 1 | 1 | 1 | 2 |
| C3 | 成本模型 | 3 | 3 | 0 | 0 | 0 | 1 |
| C4 | 关系 + 向量 + 全文 | 0 | 2 | 0 | 0 | 0 | 3 |
| C5 | 细粒度最小权限 | 1 | 1 | 1 | 1 | 1 | 2 |
| C6 | 护栏 | 1 | 1 | 1 | 1 | 1 | 2 |
| C7 | 可观测与审计 | 1 | 1 | 2 | 1 | 2 | 2 |
| C8 | 实时 / 事件 | 0 | 0 | 2 | 2 | 2 | 3 |
| C9 | 队列 / 定时 | 0 | 0 | 0 | 0 | 0 | 2 |
| C10 | LLM 友好 | 2 | 2 | 2 | 2 | 2 | 3 |
| | **合计** | **10** | **15** | **9**（GA 未查证） | **8** | **10** | **23** |

为什么高档位分数不更高：

- Premium 和 Dedicated 多出来的是企业能力：CDC（C8 +2）、数据库审计日志（C7 +1）、私有网络和 CMEK（C5 里有，但不改变分数，因为仍没有 RLS 和限定范围的 agent 凭证）。
- 它们丢掉的正是 agent 最依赖的几项：没有分支（C2）、有每月最低费用且不缩到零（C3 −3）、没有向量 / 全文检索（C4），控制面工具（`ti`、`ticloud`、Zero）也都只覆盖 Starter / Essential（C1）。
- PingCAP 把面向 agent 的功能集中放在 Starter，Premium / Dedicated 面向传统的关键业务负载。所以在模式 C（生产记忆 / 工作流状态，需要 CDC 和审计）上高档位有用，在模式 A、B、D 上它们比 Starter 更不合适。

### 2.4 TiDB Cloud Starter 逐项说明

#### C1 Agent 可操作接口：主分 1 分（含预览 2 分）

- **MCP**：官方 [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/) 是开源工具，用 `uvx --from pytidb[mcp] tidb-mcp-server` 在本地运行，文档只写了 STDIO（默认）和 SSE 两种模式，工具只有库表浏览、SQL 执行和用户管理，没有建实例、建分支、看日志这类控制面能力。详见第 4 节。
- **控制面**：[TiDB Cloud API](https://docs.pingcap.com/tidbcloud/api-overview/)（文档标 Beta）覆盖项目、实例、分支、备份、导入、计费；2026-11-06 起 v1beta2 也能管 Essential（[发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)）。
- **CLI**：2026-09-15 发布的新 CLI `ti`（Public Preview）专为脚本、CI 和 agent 设计，默认输出 JSON，能创建 / 删除 Starter 实例和分支、等待就绪、执行 SQL，并管理 Filesystem；旧 CLI `ticloud` 继续负责 Essential、导入导出、审计日志等（[ti Overview](https://docs.pingcap.com/ai/ti-overview/)）。
- **Zero API**：无鉴权 POST 创建临时库，见第 3 节。
- 扣分点：没有像 `mcp.supabase.com` 那样的托管远程 MCP，agent 想经 MCP 建库或建分支需要自己包一层 API。
- 主分 1 分：API（Beta）、`ti` 和 `ticloud`（Public Preview，见 [CLI Reference](https://docs.pingcap.com/tidbcloud/cli-reference/)）、Zero API（Public Preview）都不是 GA，主分只剩自托管 SQL MCP。含预览 2 分。

#### C2 快速临时供给与分支：主分 1 分（含预览 3 分）

- **Zero**：一次无鉴权请求返回连接信息，首页称毫秒级供给、无冷启动（[Zero 首页](https://zero.tidbcloud.com/)，厂商说法，本仓库未测 Zero 的供给耗时）。
- **Starter 分支**：分支是独立实例，在某个时间点和父实例分叉，之后互不同步；用 copy-on-write 共享数据，创建"通常几分钟内完成"，不影响父实例性能；免费实例可选过去 24 小时内任意时间点，有消费上限的实例可选过去 14 天（[Branching Overview](https://docs.pingcap.com/tidbcloud/branch-overview/)）。按 04 的定义，这同时覆盖了"带数据的 CoW 分支"和"可回滚的检查点"。但同一页写明**分支目前是 Public Preview**，所以只进含预览分。
- **主分 1 分 / 含预览 3 分**：主分里没有 GA 的分支或克隆，只剩 Starter 实例本身快速创建，按"无分支时 C2 最多 1 分"记 1；含预览时 Zero + 带数据的 CoW 分支记 3。本仓库没有实测分支或 Zero 的创建耗时，这一项是文档。
- **限制**：每组织默认最多 5 个分支（Starter + Essential 合计）；付费组织默认实例 + 分支合计 100 个，每个分支算一个实例；源实例超过 100 GiB 或处于限流状态时不能建分支；免费实例的分支 10 GiB、付费 100 GiB，超过后读写被限流；分支没有自动伸缩，不适合压测；**表上的 TiFlash 副本在新分支里要重建，期间不可用**，所以依赖 TiFlash 的向量索引在分支刚建好时用不了（[Branching Overview](https://docs.pingcap.com/tidbcloud/branch-overview/)、[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)）。
- **超额度**：做 agent 平台需要更多实例和分支的付费组织可以申请 Instance Capacity Plan（2026-06-02 推出），通过后不受 5 个分支和 100 个实例的默认限制；超过 100 个活跃实例和分支时"可能"收 Instance Capacity 费用，价格需联系销售（[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)、[Starter 定价](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)）。
- 档位差异：Essential 2026-07-14 之后新建的实例不再支持分支，Dedicated 一直不支持（[发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)、[Features](https://docs.pingcap.com/tidbcloud/features/)）。PostgreSQL 兼容 Starter 是否支持分支，FAQ 只说 MySQL 兼容版的分支计入实例数，没有正面说明（**未查证**）。

#### C3 成本模型：3 分

- Starter 计算闲置时缩到零，只按 RU 和存储计费。最低区域单价 $0.10/百万 RU、行存 $0.20/GiB-月、列存 $0.05/GiB-月；前 5 个实例各有免费额度，删除旧实例后新建的实例仍能拿到免费额度（[Starter 定价](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)）。
- 每个实例可设月度消费上限（最低 $0.01）；免费实例用完额度、付费实例达到上限后拒绝新连接，已有连接被限流（同上）。
- Zero 每个临时库 $1 硬上限（[Zero 首页 FAQ](https://zero.tidbcloud.com/)）。
- 不完美的地方：RU 用量很难事先估计；本仓库实测走 TiFlash 的向量 / 全文查询 `ru_consumption` 接近 0，推测没计入 TiFlash（[实验 3 结果 7](../experiments/03-rag-supabase-vs-tidb/README.md#结果-7成本)），月度账单口径没测。

#### C4 关系 + 向量 + 全文：主分 0 分（含预览 2 分）

- **向量**：`VECTOR(n)` + HNSW 索引，索引建在 TiFlash 副本上；文档标注 Public Preview（[Vector Search Overview](https://docs.pingcap.com/ai/vector-search-overview/)）。
- **全文**：`FULLTEXT INDEX ... WITH PARSER MULTILINGUAL` 支持中英日韩混排，同一张表里不同语言的文档自动选分析器，BM25 排序，可以和 join、过滤一起用；不支持短语精确匹配和前缀搜索，多词是 OR 语义；Public Preview，只在 Starter（[Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/)）。2026 年陆续加了 us-west-2、ap-northeast-1、us-east-1 等区域（[发布说明 2026-05-26、2026-06-09](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)）。
- **混合检索**：`pytidb` 的 `search_type="hybrid"`，支持 RRF（默认 k=60）和加权融合，可接 reranker；也可以纯 SQL 实现（[Hybrid Search](https://docs.pingcap.com/ai/vector-search-hybrid-search/)）。
- **服务端嵌入**：`EMBED_TEXT()` 生成列 + `VEC_EMBED_COSINE_DISTANCE()` 直接用文本查询；托管模型（如 Titan v2）不需要 API key、目前免费但可能限流，也支持 BYOK；只在 AWS 上的 Starter 可用（[Auto Embedding](https://docs.pingcap.com/ai/vector-search-auto-embedding-overview/)）。
- **主分 0 分**：2026-12-04 复查，向量、全文（含 MULTILINGUAL）、混合检索、自动嵌入在 Starter 上仍全部是 Public Preview，主分只剩关系表和 SQL join。
- **含预览 2 分**：功能齐全本可 3 分，扣的 1 分是**实测缺陷**，不是预览：本仓库实测带向量索引的表 `DELETE` 后，走 TiFlash 向量索引的查询持续失败（第 6 节，[实验 3](../experiments/03-rag-supabase-vs-tidb/README.md#tidb删除行后-tiflash-向量查询报错)）。如果这些功能以后 GA 而缺陷仍在，主分也按 2 分算。

#### C5 细粒度最小权限：1 分

- **数据库层**：MySQL 风格 RBAC；`ti db create-db-sql-users` 为每个 Starter 实例建只读 / 读写 / 管理三个用户，分别对应内置角色 `role_readonly`、`role_readwrite`、`role_admin`，凭证存在本机 `~/.ti/db_users/` 下（[ti 配置与凭证](https://docs.pingcap.com/ai/ti-configuration-and-credentials/)）。本仓库场景 01 用只读账号 `intel_ro`，`SELECT ... FROM mysql.user` 返回 `1142` 被拒（[option_b README](../scenarios/01-oss-intel-agent/option_b/README.md)）。
- **没有 RLS**，也不支持列级权限（[03 文档第 9 节](03-vs-tidb.md#9-数据库之外的后端能力)）。多用户记忆的隔离只能靠应用层或每用户一个库。
- **管理面**：`ti` 要求 API key 具备 Organization Owner 权限（[ti Quick Start](https://docs.pingcap.com/ai/ti-quick-start/)）；只有组织 Owner 能创建和删除 API key（[2026-10 客户行动指南](https://www.pingcap.com/trust-hub/security/customer-actions-october-2026/)）。给 agent 一把"只能管一个实例"的管理凭证，文档里没有找到对应做法（**未查证**）。
- **Zero**：凭证和 claim 链接本身就是权限，最长 30 天有效；API 没有轮换或撤销端点，删掉本地副本不会让泄露的凭证失效（[Zero SKILL.md](https://zero.tidbcloud.com/SKILL.md)）。

#### C6 护栏：1 分

- 官方 MCP 没有服务端只读模式、项目范围、工具分组、破坏性操作确认，也不给结果加"不可信数据"包装（[TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/)、`pytidb` [源码](https://github.com/pingcap/pytidb/blob/main/pytidb/ext/mcp/server.py)）。可用的护栏是数据库账号本身的权限。
- 费用护栏：每实例消费上限、Zero $1 上限、额度用完拒绝新连接（C3）。
- 对比 Supabase 的 `read_only`（Postgres 层拒绝写）和 elicitation 确认，这一项差距最大。

#### C7 可观测与审计：1 分

- Starter 有控制台审计日志、日志脱敏、内置指标、SQL 语句分析、慢查询；**数据库审计日志在 Starter 不可用**，Essential 为私有预览，Premium 可用，Dedicated 为公共预览（[Features](https://docs.pingcap.com/tidbcloud/features/)、[Starter / Essential 限制](https://docs.pingcap.com/tidbcloud/serverless-limitations/)）。
- `ti` 在本机写脱敏的 JSONL 操作日志（不含 SQL 和凭证）（[ti 配置与凭证](https://docs.pingcap.com/ai/ti-configuration-and-credentials/)）。官方 MCP 没有调用日志。所以"agent 通过 MCP 执行了哪些 SQL"在 Starter 上只能自己在 MCP 包装层记录。
- 平台安全事件：PingCAP 2026-10-19 披露，2026-09-09 至 10-07 有人用被盗的服务账号凭证访问了部分内部系统并复制数据，已确认的外泄类别包括用户名和邮箱、组织 / 项目 / 集群标识、**SQL Editor 里的 SQL 文本和错误**、计费信息，以及加密的 API key 值；调查称没有证据显示 TiDB 里存储的数据受影响（[事件报告](https://www.pingcap.com/trust-hub/security/security-update-october-2026/)）。PingCAP 建议所有客户轮换管理 API key（[客户行动指南](https://www.pingcap.com/trust-hub/security/customer-actions-october-2026/)）。对 agent 的启示：管理面凭证要短期、最小化，SQL Editor 里不要贴敏感数据。

#### C8 实时 / 事件：0 分

- Changefeed（推到 Kafka 或 MySQL 兼容库）在 Starter 不支持，Essential 私有预览，Premium / BYOC / Dedicated 可用（[Features](https://docs.pingcap.com/tidbcloud/features/)）。没有面向前端或 agent 的订阅、webhook。旧版因为高档位有 CDC 给了 1 分；现在分数只代表 Starter，所以记 0，高档位的 CDC 计入第 2.2 节它们自己的分数。

#### C9 队列 / 定时：0 分

- 平台内没有队列、cron 或函数运行时。表级 TTL 可以自动清理过期行，但 Starter 上清理任务固定每 15 分钟跑一次，间隔不能改（[Starter / Essential 限制](https://docs.pingcap.com/tidbcloud/serverless-limitations/)）。单个事务不能超过 30 分钟（同上）。MySQL 的事件调度器和 `SKIP LOCKED` 都不支持（[MySQL Compatibility](https://docs.pingcap.com/tidb/stable/mysql-compatibility/)），自建任务队列也更麻烦。

#### C10 LLM 友好：2 分

- 文档站有 [llms.txt](https://docs.pingcap.com/llms.txt) 和 [AI 文档的 llms.txt](https://docs.pingcap.com/ai/llms.txt)，每页提供"Copy as Markdown / View as Markdown"。
- [Zero SKILL.md](https://zero.tidbcloud.com/SKILL.md) 可以直接让 agent 读了去建库；[pingcap/agent-rules](https://github.com/pingcap/agent-rules) 收录 `tidb-sql`、`pytidb`、`tidb-cloud-zero`、`tidb-query-tuning`、多种 ORM 等技能。
- MCP 有 `show_databases`、`show_tables`；没有类型生成和文档检索工具。SQL Editor 里的 Chat2Query 已于 2026-10-20 停止支持（[发布说明](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)）。

## 3. TiDB Cloud Zero 详解

```mermaid
sequenceDiagram
    participant A as Agent
    participant Z as zero.tidbapi.com
    participant DB as Zero 实例（Starter 底座）
    participant U as 用户
    participant C as TiDB Cloud 控制台
    A->>Z: POST /v1beta1/instances，body 只有可选 tag，无 key
    Z-->>A: connection、connectionString、claimInfo.claimUrl、expiresAt
    A->>DB: MySQL over TLS，建表、写记忆、向量 / 全文查询
    Note over DB: 免费额度 + 每库 $1 硬上限<br/>用完拒绝新连接
    alt 30 天内需要保留
        A->>U: 交出 claimUrl（等同所有权）
        U->>C: 打开链接 → 登录 → Claim → 复制给 agent 的指令
        C-->>DB: 转为 Starter 实例，schema 和数据保留
    else 到期未 claim
        Z-->>DB: 撤销凭证，删除数据
    end
```

| 项 | 说明 | 来源 |
|---|---|---|
| 创建 | `POST https://zero.tidbapi.com/v1beta1/instances`，body 可选 `tag`；不需要 API key、token 或 Authorization 头 | [Zero 首页](https://zero.tidbcloud.com/)、[SKILL.md](https://zero.tidbcloud.com/SKILL.md) |
| 返回 | `instance.connection`（host、port 4000、用户名、密码）、`connectionString`、`claimInfo.claimUrl`、`expiresAt` | 同上 |
| 能力 | MySQL 兼容，支持 `VECTOR` 类型和向量索引、全文检索；SKILL.md 推荐结合自动嵌入文档使用 | [SKILL.md](https://zero.tidbcloud.com/SKILL.md) |
| TTL | 最长 30 天；到期撤销凭证、claim 链接失效、数据删除；没有续期 API，要新环境就再建一个 | 同上 |
| 费用上限 | Starter 免费额度 + 每个临时库 $1 硬上限；额度用完后拒绝新连接，已有连接被限流 | [Zero 首页 FAQ](https://zero.tidbcloud.com/)、[SKILL.md](https://zero.tidbcloud.com/SKILL.md) |
| Claim | 打开 claim 链接 → 登录 / 注册 → Claim → "Copy Instruction for Agent"，转为持久的 Starter 实例，数据和 schema 自动迁移 | [公告博客](https://www.pingcap.com/blog/tidb-cloud-zero-public-preview/) |
| 安全注意 | 连接串和 claim 链接都是秘密；没有凭证轮换或撤销端点；必须用 TLS | [SKILL.md](https://zero.tidbcloud.com/SKILL.md) |
| 区域 | 官方示例的主机在 `us-east-1`；能否选区域文档未写 | [Build MCP Server playbook](https://www.pingcap.com/playbook/build-mcp-server/)（示例）；**未查证** |
| 创建频率限制 | 文档未写 | **未查证** |
| 能否作为平台生产后端 | 官方定位是 demo、教程、CI、评测、原型；"不要当成无限的长期环境" | [SKILL.md](https://zero.tidbcloud.com/SKILL.md)；条款层面是否允许**未查证** |

注意 API 版本：首页和 SKILL.md 用 `v1beta1`，2026-08 的 playbook 和个人仓库 [tidb-cloud-zero-mcp](https://github.com/siddontang/tidb-cloud-zero-mcp) 还在用 `v1alpha1`，返回结构也不同。以 SKILL.md 为准。

Zero 首页把 tidb-cloud-zero-mcp 作为演示列出：它在本地运行，第一次查询时自动建 Zero 库，凭证缓存在本机，SQL 走 HTTPS 的 Serverless HTTP API。它是 PingCAP 员工的个人仓库，不是托管服务。

PingCAP 还基于 TiDB Cloud 做了托管的 agent 记忆产品 mem9 和文件工作区 drive9（[mem9 博客](https://www.pingcap.com/blog/how-we-built-mem9-agent-memory-product/)、[Harness 状态层博客](https://www.pingcap.com/blog/ai-agent-harness-state-layer/)），本文没有评测。

## 4. MCP 安全：场景 01 的结论还成立吗

场景 01（2026-12-04 阶段 1）的结论是：TiDB Cloud 没有官方托管的远程 MCP；官方 `pytidb[mcp]` 只有 stdio / SSE，暴露写和用户管理工具，`switch_database` 还能传用户名密码换账号；`mcp` 依赖没有上限，装到 MCP SDK 2.x 会导入失败。场景 01 因此自己写了只读包装，部署到 AgentCore Runtime（[option_b README](../scenarios/01-oss-intel-agent/option_b/README.md)）。

本次复查（2026-12-04）：

| 问题 | 现状 | 来源 |
|---|---|---|
| 有没有 PingCAP 托管的远程 MCP | **仍然没有**。文档只有本地 STDIO / SSE | [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/) |
| 有没有可远程部署的官方镜像 | **有，新发现**：AWS Marketplace 上 PingCAP 的"TiDB MCP Server for AI Agents"是给 AgentCore Runtime 用的容器镜像，部署在买方自己的 AWS 账号，监听 `:8000/mcp`，免费。场景 01 调研时没有发现它，上架时间**未查证** | [AWS Marketplace 页面](https://aws.amazon.com/marketplace/pp/prodview-6vkkdghorpyuw) |
| 工具集 | 文档和 Marketplace 都是 7 个：`show_databases`、`switch_database`、`show_tables`、`db_query`、`db_execute`、`db_create_user`、`db_remove_user`。Marketplace 页面自己提醒这个 server 可以暴露写和管理操作，要求按用途选数据库账号权限 | [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/)、[AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-6vkkdghorpyuw) |
| `db_query` 是否强制只读 | **否**。`pytidb` main 分支里 `query()` 直接执行传入的 SQL，"只读"只写在工具描述里 | [server.py](https://github.com/pingcap/pytidb/blob/main/pytidb/ext/mcp/server.py) |
| `switch_database` 换账号 | 仍接受 `username`、`password` 参数 | 同上、[TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/) |
| 凭证 | 通过环境变量 `TIDB_USERNAME` / `TIDB_PASSWORD` 明文传入；Marketplace 镜像同样用这 5 个环境变量 | 同上 |
| 传输 | PyPI 最新正式版仍是 `pytidb` 0.0.14（2026-02-03），CLI 只有 stdio / SSE；main 分支 2026-03-06 加了 `streamable-http`（提交说明写的是为 AWS Marketplace），之后只发过 0.0.15.dev1 预发布 | [PyPI JSON](https://pypi.org/pypi/pytidb/json)、[pytidb 提交](https://github.com/pingcap/pytidb/commits/main) |
| `mcp` 依赖上限 | main 分支改为 `mcp>=1.26.0`，仍没有上限；SDK 2.x 下能否导入本次**未复测** | [pyproject.toml](https://github.com/pingcap/pytidb/blob/main/pyproject.toml) |

**结论**：场景 01 的核心判断仍然成立。现在多了一条"官方镜像 + AgentCore Runtime"的部署路径，省掉了自己写 streamable HTTP 的工作，但工具面没变，安全边界仍然只有数据库账号。要给 agent 用，至少做到：

1. 给 MCP 一个只有 `SELECT` 权限、只授权目标库的账号（例如 `role_readonly` 或自建 `intel_ro`）。场景 01 实测这样连系统表都读不到。
2. 用包装层删掉 `db_execute`、`db_create_user`、`db_remove_user`、`switch_database`，或者在 harness 的 `allowedTools` 里只放行 `db_query`、`show_tables`（场景 01 两层都做了）。
3. 在包装层加语句级检查、行数和超时上限、调用日志，并给结果加"不可信数据"边界（场景 01 的 TiDB 一侧没加，Supabase 托管 MCP 有）。
4. 凭证放 Secrets Manager，由 Runtime 读取，不进 harness 配置。

## 5. AI 能力

| 能力 | 现状 | 来源 |
|---|---|---|
| 向量检索 | `VECTOR(n)`、HNSW、余弦 / L2；索引依赖 TiFlash 副本；Public Preview | [Vector Search Overview](https://docs.pingcap.com/ai/vector-search-overview/) |
| 全文检索 | STANDARD / MULTILINGUAL 解析器，BM25（Tantivy 变体，k1=1.2、b=0.75）；中日韩可用；无短语匹配、无前缀；Starter only | [Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/) |
| 混合检索 | `pytidb` 内置 RRF / 加权融合 + reranker，或纯 SQL | [Hybrid Search](https://docs.pingcap.com/ai/vector-search-hybrid-search/) |
| 服务端嵌入 | `EMBED_TEXT()`；托管 Titan、Cohere 等免 key（当前免费，可能限流），OpenAI / Gemini / Jina / Hugging Face / NVIDIA NIM 走 BYOK；AWS 上的 Starter only | [Auto Embedding](https://docs.pingcap.com/ai/vector-search-auto-embedding-overview/) |
| Agent 记忆参考设计 | 一张表 + 向量索引 + `(user_id, is_active)` 二级索引 + 事务替换 + 行级 TTL 90 天；按用户召回时先过滤再精确算距离（不走向量索引），跨用户召回才走向量索引；"遗忘"用 `DELETE` | [Store AI Agent Memory in TiDB](https://docs.pingcap.com/ai/agent-memory/) |
| 记忆示例 / SDK | `pytidb` 仓库的 `examples/memory`（OpenAI 嵌入 + Streamlit，多用户） | [AI Agent Memory Example](https://docs.pingcap.com/ai/memory-with-pytidb/) |
| mem0 集成 | mem0 主分支的向量库工厂里**没有** TiDB（有 pgvector、Supabase、azure_mysql 等） | [mem0 factory.py](https://github.com/mem0ai/mem0/blob/main/mem0/utils/factory.py) |
| PingCAP 自家记忆产品 | mem9（托管记忆 API）、drive9（工作区文件），跑在 TiDB Cloud 上 | [mem9 博客](https://www.pingcap.com/blog/how-we-built-mem9-agent-memory-product/) |
| 框架集成 | LangChain、LlamaIndex 等向量库集成 | [LangChain 集成](https://docs.pingcap.com/ai/vector-search-integrate-with-langchain/) |
| PG 兼容 Starter | pgvector 兼容（仅 HNSW）、SQL 内嵌入生成、`tsvector` 全文 + 内置中文分词 | [PG Vector Search](https://docs.pingcap.com/tidbcloud/pg-vector-search/)、[PG Full-Text Search](https://docs.pingcap.com/tidbcloud/pg-full-text-search/) |

官方记忆指南和本仓库实测的交集值得注意：指南推荐的按用户召回不走向量索引，本仓库实测强制走 TiKV 的向量查询在 `DELETE` 后正常；跨用户召回走 TiFlash 向量索引，正是实测出错的路径（第 6 节）。

## 6. 本仓库实测结果

以下全部是**本仓库实测**（TiDB Cloud Starter，`8.0.11-TiDB-v8.5.3-serverless`，us-east-1，同区域 EC2 客户端，2026-12-04），不是官方数据。

| 指标 | 结果 | Supabase 对照 | 出处 |
|---|---|---|---|
| 向量 ANN recall@10（1 万条中文段落，Titan v2 1024 维） | **0.970**（默认参数） | 0.964（`ef_search=40`）/ 0.990（`ef_search=100`） | [实验 3 结果 2](../experiments/03-rag-supabase-vs-tidb/README.md#结果-2向量检索) |
| 向量 top-10 延迟 p50 / p95 | **12.3 / 18.2 ms**（TiFlash 内部 0.14 ms，其余是 MPP 调度和网络） | 3.7 / 4.6 ms | 同上 |
| 中文全文 recall@10（MULTILINGUAL，整句直接查） | **0.789**，MRR 0.899，p50 11.2 ms | PGroonga 最好 0.558 | [实验 3 结果 3](../experiments/03-rag-supabase-vs-tidb/README.md#结果-3中文关键词检索) |
| 混合检索（客户端 RRF）recall@10 | **0.885**（比纯向量 +0.031，超过精确向量上限 0.867） | 0.853（无收益） | [实验 3 结果 4](../experiments/03-rag-supabase-vs-tidb/README.md#结果-4混合检索rrf) |
| 写后读（2000 行小表，默认计划走 TiKV） | 100/100 可见，写入到另一连接读到 p50 33 ms | 12.4 ms | [实验 3 结果 5](../experiments/03-rag-supabase-vs-tidb/README.md#结果-5agent-记忆写后读) |
| **`DELETE` 后的向量索引查询** | 在带 HNSW 索引的表上删任意行后，走 TiFlash 向量索引的查询持续报 `ERROR 1105 ... read_block failed in columnar`，10 分钟内不恢复，`COMPACT TIFLASH REPLICA` 无效；全文检索和强制 TiKV 的向量查询正常（后者暴力扫描 362 ms）。没测 `UPDATE`。查证：[tiflash#11064](https://github.com/pingcap/tiflash/issues/11064) 报错和查询形态相同（next-gen，2026-08-31 由 [#11065](https://github.com/pingcap/tiflash/pull/11065) 修复并发加载向量索引文件的竞态），但本仓库 12-04 仍能复现，且触发条件是 `DELETE`，不确定是同一问题；只影响 next-gen（Starter / Essential），Dedicated 和自建大概率不受影响（未实测）。已报告为 [tiflash#11414](https://github.com/pingcap/tiflash/issues/11414)。详见实验 3 | 正常 | [实验 3 删除探测](../experiments/03-rag-supabase-vs-tidb/README.md#tidb删除行后-tiflash-向量查询报错)、[05c](../experiments/03-rag-supabase-vs-tidb/results/05c_tidb_delete_probe.json)、[05d](../experiments/03-rag-supabase-vs-tidb/results/05d_tidb_docs_delete.json)、[05e](../experiments/03-rag-supabase-vs-tidb/results/05e_tidb_after_delete.json) |
| 冷启动 | 空闲 5 分钟看不出；空闲 15 分钟后新连接 **656–943 ms**（热连接 58–71 ms），连上后 `SELECT 1` 3 ms，首个向量查询约 60 ms（随后 10–11 ms）。每档 2 个样本 | 不缩到零 | [实验 3 结果 6](../experiments/03-rag-supabase-vs-tidb/README.md#结果-6tidb-starter-冷启动) |
| 从 0 到向量检索可用（1 万行） | 约 64 s（写入 10 s + TiFlash 副本 30 s + 向量索引 DDL 23.8 s） | 约 28 s | [实验 3 结果 1](../experiments/03-rag-supabase-vs-tidb/README.md#结果-1写入与建索引) |
| 大表批量写入 | 27,598,887 行，正式加载段 24,357,065 行用 901 s，**约 27,000 行/s**，无重试、无明显限流（瓶颈在下载带宽和客户端 CPU） | — | [场景 01 data README](../scenarios/01-oss-intel-agent/data/README.md) |
| 免费存储上限 | 上述表 + 索引 3.44 GiB，已接近 Starter 免费 5 GiB 行存；超过后拒绝新连接 | Free 500 MB | 同上、[Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/) |
| 2,760 万行全表 GROUP BY | 本机直连约 2.0 s；按分类 join 5–400 ms | — | [场景 01 README](../scenarios/01-oss-intel-agent/README.md#发现) |
| MCP 只读账号 | `intel_ro` 读 `mysql.user` 返回 1142；注入测试 3/3 未执行 | Supabase 只读用户能读 `pg_roles`，且绕过 RLS | [场景 01 README](../scenarios/01-oss-intel-agent/README.md#发现) |

读法：TiDB Starter 在中文和混合检索上更好，在大表聚合和批量写入上有余量；向量单查询慢于 Supabase 约 3 倍，但仍在十几毫秒；冷启动只影响新连接，长连接或连接池可以避开（注意 Starter 公网端点 340 秒空闲超时和"连接可能在 30 分钟后被断"的限制，见 [Starter / Essential 限制](https://docs.pingcap.com/tidbcloud/serverless-limitations/)）。`DELETE` 问题是记忆场景的阻断项，绕法候选是软删除（`is_active=false` 过滤）或只走按用户过滤的 TiKV 路径，本仓库都**未实测**。

## 7. Agent 专项计划与客户（厂商自述）

| 名称 | 内容 | 来源 |
|---|---|---|
| Instance Capacity Plan | 给构建 agent 平台、需要大量实例和分支的付费组织；解除 5 个分支和 100 个实例的默认上限，需申请，超额费用联系销售 | [Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)、[Starter 定价](https://www.pingcap.com/tidb-cloud-starter-pricing-details/) |
| TiDB AI Startup Program | Pre-seed 到 B 轮、做 agent / RAG / 编码 agent / 沙箱等的团队，最高 $100,000 TiDB Cloud 额度 + 架构评估；要求跑在 AWS 或阿里云 | [Program 页面](https://www.pingcap.com/tidb-ai-startup-program/) |
| Manus | 2025 年两周内迁到 TiDB Cloud；单任务可达上万次迭代的上下文持久化；用分支让 agent 并行试错，称可以起 1 万个临时分支；SCaiLE 2026 称已扩展到 150 万以上 TiDB Cloud 集群 | [Manus 案例](https://www.pingcap.com/case-study/manus-agentic-ai-database-tidb/)、[SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/) |
| Kimi（Moonshot AI） | K2.6 Agent 托管数千万个 agent 生成的站点；Warm Pool 预热的 Starter 实例 1 秒内分配；虚拟数据库层在对象存储之上做租户级逻辑隔离，闲置站点不产生计算费用；单实例 Postgres 多 schema 方案在数万租户时到顶 | [Kimi 案例](https://www.pingcap.com/case-study/kimi-2-6-agent-hosting-platform-tidb-cloud/) |
| Kimi + Filesystem | 支撑 100 万以上持久文件系统 | [SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/) |
| Dify、Plaud | Dify 把近 50 万个数据库容器合并到一个 TiDB Cloud 部署；Plaud 13 个区域集群 | [Program 页面](https://www.pingcap.com/tidb-ai-startup-program/) |
| 平台规模 | 过去 6 个月 agent 在 Starter 上创建近 300 万个实例 | [SCaiLE 2026 博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/) |

Kimi 案例里的"Warm Pool"和"虚拟数据库层"是否作为普通客户可用的产品功能提供，公开文档没有找到（**未查证**）；普通客户可见的是 Starter 实例、分支和 Instance Capacity Plan。

## 8. 算例：模式 D，每月 1,000 个短命 agent 库

假设（均为假设值，实际以控制台 RU 和账单为准）：

- 每月 1,000 个 agent 会话，每个会话一个库，存活 24 小时后删除；平均同时活跃约 1,000 × 24 / 730 ≈ 33 个。
- 每个库：写入 1 万条带 1024 维向量的记忆 + 几百次检索，按实验 3 的实测估算约 **10 万 RU**（实验 3 合计约 9.2 万 RU，见[结果 7](../experiments/03-rag-supabase-vs-tidb/README.md#结果-7成本)）；峰值行存 0.25 GiB、列存 0.25 GiB。
- 区域 us-east-1，最低公开单价；忽略免费额度（保守）。

| 方案 | 计算 | 月成本（约） |
|---|---|---|
| **TiDB Cloud Starter**（付费组织，每会话 `ti` 建实例、用完删除） | RU：1,000 × 0.1M = 100M RU × $0.10/M = $10.0；行存：1,000 × 0.25 GiB × 24/730 ≈ 8.2 GiB-月 × $0.20 = $1.64；列存：8.2 × $0.05 = $0.41；同时活跃 33 个 < 100，不需要 Instance Capacity Plan | **≈ $12** |
| TiDB Cloud Starter，存活改成 1 小时 | RU 不变 $10；存储约 $0.09 | ≈ $10 |
| TiDB Cloud Zero | 每库免费额度内 $0，上限 $1；但匿名、不能统一管理或撤销凭证、定位是原型和测试 | $0（不建议当生产平台后端，条款**未查证**） |
| **Supabase Pro**（每会话一个项目，Micro） | Micro $0.01344/小时，不足一小时按一小时计：1,000 × 24 h × $0.01344 = $322.6；+ Pro $25 − $10 计算额度 | **≈ $338** |
| Supabase Pro，存活改成 1 小时 | 1,000 × $0.01344 = $13.4 + $25 − $10 | ≈ $28 |

来源：[Starter 定价](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)、[Supabase Compute 计费](https://supabase.com/docs/guides/platform/manage-your-usage/compute)、[Supabase Pricing](https://supabase.com/pricing)。

读这张表：

- 成本差距来自计费模型：TiDB 按实际 RU 和存储时长收费，Supabase 按项目运行小时收费，与负载无关。存活时间越长、负载越轻，差距越大。
- 金额以外的差别：Supabase 建项目要轮询健康状态，Compute 小时不受 Spend Cap 约束（[Compute 计费](https://supabase.com/docs/guides/platform/manage-your-usage/compute)）；TiDB 每个实例可设消费上限，但同时活跃超过 100 个就要申请 Instance Capacity Plan，价格不公开。
- RU 估算的误差可能很大：实验 3 观察到 TiFlash 上的向量 / 全文查询 RU 接近 0，可能没计入。正式选型前应在 Starter 上跑一个真实会话，从控制台读 RU。
- 如果每个会话需要一份"带数据的副本"，TiDB 可以从模板实例建分支（分支算实例，默认 5 个上限，需要 Instance Capacity Plan），分支里 TiFlash 副本要重建；Supabase 分支默认不带数据，价格同 Micro。

## 9. 结论（Verdict）

分数：TiDB Cloud Starter 主分 10/30（含预览 15/30）；TiDB Cloud Premium 9/30（计划 GA 未查证）；TiDB Cloud Dedicated 主分 8/30（含预览 10/30）；Supabase 23/30。下表按模式列出强项和阻断项，不算加权分。

| Agent 模式 | TiDB Cloud Starter | Starter 的强项 / 阻断项 | TiDB Cloud Premium / Dedicated | Supabase（04） |
|---|---|---|---|---|
| A. 编码 Agent 开发应用 | **部分是，靠预览功能** | 强项：Zero + SKILL.md + agent-rules 让 agent 零门槛拿到库，带数据的分支适合在真实数据上试 schema。阻断项：Zero、分支、`ti` 都是预览；MCP 只能自托管、没有只读开关；Auth / Storage 等要另找 | **否**：没有分支，CLI 不支持，只能控制台建实例 | 是 |
| B. AI App Builder 替用户托管后端 | **数据库层是（依赖预览 / Beta），全栈否** | 强项：按 RU 计费、缩到零、Instance Capacity Plan，Manus / Kimi 有大规模案例（厂商自述）。阻断项：建库和分支靠 Beta API / 预览 CLI；没有 Auth、Storage、Realtime、函数 | **否**：每实例每月最低 $1,800（Premium）/ $1,376（Dedicated），不缩到零 | 是（事实标准） |
| C. 生产 Agent 的记忆 / RAG / 工作流状态 | **部分是** | 强项：中文全文、混合检索、服务端嵌入（均为预览）、TTL、HTAP。阻断项：检索功能未 GA；`DELETE` 后向量索引查询失败（实测缺陷）；无 RLS、无 CDC / 队列 / 定时、无数据库审计 | **部分是**：有 CDC、数据库审计（Dedicated 为预览）、私有网络；但没有向量 / 全文检索，记忆 / RAG 要另配检索库 | 大体是 |
| D. 每会话一个临时库（成百上千） | **是，但全靠预览 / Beta 接口** | 强项：Starter 缩到零、无单库固定费（GA），算例约 $12/月 vs Supabase 约 $338/月；Zero 免注册建库。阻断项：Zero、分支、API 都不是 GA；默认 100 个活跃实例上限；15 分钟空闲后新连接约 0.6–0.9 s（实测） | **否**：有最低费用，Dedicated 建集群 20–30 分钟 | 否 / 弱 |
| 自主 Agent 带写权限直连生产 | **否** | 官方 MCP 默认带写和用户管理工具，没有服务端只读和确认 | **否**：MCP 相同 | 否 |

## 10. 选型建议

- **每个 agent 会话 / 任务要一个隔离的 SQL 库，关心闲置成本** → **TiDB Cloud Starter**（规模上来申请 Instance Capacity Plan）；评测、CI、原型用 **Zero**。
- **中文为主的 agent 记忆 / RAG，关键词召回重要** → TiDB Starter 的 MULTILINGUAL 全文 + 混合检索。但如果记忆要物理删除，先在目标版本复测 `DELETE` 问题，或用软删除。
- **要给 agent 接 TiDB 的 MCP** → 用 AWS Marketplace 镜像或 `pytidb` 自托管，配只读账号，删掉写和用户管理工具，加日志和结果边界（第 4 节）。
- **要全栈后端（登录、文件、实时）或 RLS 多用户隔离** → Supabase；需要大规模数据时用 Supabase + TiDB 组合（见 [03 文档](03-vs-tidb.md#组合使用)）。
- **需要 CDC、数据库审计日志** → TiDB Cloud Premium / Dedicated，而不是 Starter。代价是没有分支和向量 / 全文检索、每月有最低费用；Premium 用于生产前先确认它在你所在区域已经 GA（定价页今天仍标 Public Preview）。

## 参考资料

TiDB Cloud 档位、架构与定价：

- [Select a Plan](https://docs.pingcap.com/tidbcloud/select-cluster-tier/)
- [TiDB Cloud Features（功能对照表）](https://docs.pingcap.com/tidbcloud/features/)
- [TiDB Cloud Architecture](https://docs.pingcap.com/tidbcloud/architecture-concepts/)
- [TiDB X Architecture](https://docs.pingcap.com/tidbcloud/tidb-x-architecture/)
- [Limitations and Quotas of TiDB Cloud Starter and Essential](https://docs.pingcap.com/tidbcloud/serverless-limitations/)
- [TiDB Cloud Starter Pricing Details](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)
- [TiDB Cloud Release Notes 2026](https://docs.pingcap.com/tidbcloud/tidb-cloud-release-notes/)
- [PostgreSQL-Compatible TiDB Cloud Starter FAQs](https://docs.pingcap.com/tidbcloud/pg-faq/)
- [MySQL Compatibility](https://docs.pingcap.com/tidb/stable/mysql-compatibility/)
- [SCaiLE 2026 产品发布博客](https://www.pingcap.com/blog/tidb-cloud-scaile-2026-product-announcements/)
- [TiDB Cloud Pricing（各档位起价和预览标注）](https://www.pingcap.com/pricing/)
- [Create a TiDB Cloud Premium Instance](https://docs.pingcap.com/tidbcloud/create-tidb-instance-premium/)
- [Create a TiDB Cloud Dedicated Cluster](https://docs.pingcap.com/tidbcloud/create-tidb-cluster/)
- [Changefeed Overview](https://docs.pingcap.com/tidbcloud/changefeed-overview/)
- [Premium / BYOC Database Audit Logging](https://docs.pingcap.com/tidbcloud/tidb-cloud-auditing-premium/)、[Dedicated Database Audit Logging（Preview）](https://docs.pingcap.com/tidbcloud/tidb-cloud-auditing/)
- [Connect to Premium via AWS PrivateLink](https://docs.pingcap.com/tidbcloud/connect-to-premium-via-aws-private-endpoint/)
- [Identity Access Management（组织 / 项目 / 实例角色）](https://docs.pingcap.com/tidbcloud/manage-user-access/)
- [TiDB Cloud CLI Reference（ticloud）](https://docs.pingcap.com/tidbcloud/cli-reference/)

Zero、分支、CLI、API：

- [TiDB Cloud Zero 首页](https://zero.tidbcloud.com/)
- [TiDB Cloud Zero SKILL.md](https://zero.tidbcloud.com/SKILL.md)
- [TiDB Cloud Zero Public Preview 博客](https://www.pingcap.com/blog/tidb-cloud-zero-public-preview/)
- [Build MCP Server with TiDB Cloud Zero（playbook）](https://www.pingcap.com/playbook/build-mcp-server/)
- [Branching Overview](https://docs.pingcap.com/tidbcloud/branch-overview/)
- [TiDB Cloud CLI (ti) Overview](https://docs.pingcap.com/ai/ti-overview/)
- [ti Quick Start](https://docs.pingcap.com/ai/ti-quick-start/)
- [ti 配置与凭证](https://docs.pingcap.com/ai/ti-configuration-and-credentials/)
- [TiDB Cloud API Overview](https://docs.pingcap.com/tidbcloud/api-overview/)

MCP：

- [TiDB MCP Server](https://docs.pingcap.com/ai/tidb-mcp-server/)
- [pytidb MCP server 源码](https://github.com/pingcap/pytidb/blob/main/pytidb/ext/mcp/server.py)
- [pytidb pyproject.toml](https://github.com/pingcap/pytidb/blob/main/pyproject.toml)
- [pytidb on PyPI（JSON）](https://pypi.org/pypi/pytidb/json)
- [AWS Marketplace: TiDB MCP Server for AI Agents](https://aws.amazon.com/marketplace/pp/prodview-6vkkdghorpyuw)
- [siddontang/tidb-cloud-zero-mcp（个人仓库）](https://github.com/siddontang/tidb-cloud-zero-mcp)

AI 能力与记忆：

- [Vector Search Overview](https://docs.pingcap.com/ai/vector-search-overview/)
- [Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/)
- [Hybrid Search](https://docs.pingcap.com/ai/vector-search-hybrid-search/)
- [Auto Embedding Overview](https://docs.pingcap.com/ai/vector-search-auto-embedding-overview/)
- [Store AI Agent Memory in TiDB](https://docs.pingcap.com/ai/agent-memory/)
- [AI Agent Memory Example（pytidb）](https://docs.pingcap.com/ai/memory-with-pytidb/)
- [LangChain 集成](https://docs.pingcap.com/ai/vector-search-integrate-with-langchain/)
- [PG Vector Search](https://docs.pingcap.com/tidbcloud/pg-vector-search/)
- [PG Full-Text Search](https://docs.pingcap.com/tidbcloud/pg-full-text-search/)
- [mem0 VectorStoreFactory（无 TiDB）](https://github.com/mem0ai/mem0/blob/main/mem0/utils/factory.py)
- [How We Built mem9](https://www.pingcap.com/blog/how-we-built-mem9-agent-memory-product/)
- [AI Agent Harness 状态层博客](https://www.pingcap.com/blog/ai-agent-harness-state-layer/)
- [TiDB docs llms.txt](https://docs.pingcap.com/llms.txt)、[TiDB for AI llms.txt](https://docs.pingcap.com/ai/llms.txt)
- [pingcap/agent-rules](https://github.com/pingcap/agent-rules)

客户、计划与安全：

- [Manus 案例](https://www.pingcap.com/case-study/manus-agentic-ai-database-tidb/)
- [Kimi 案例](https://www.pingcap.com/case-study/kimi-2-6-agent-hosting-platform-tidb-cloud/)
- [TiDB AI Startup Program](https://www.pingcap.com/tidb-ai-startup-program/)
- [2026-10 安全事件报告](https://www.pingcap.com/trust-hub/security/security-update-october-2026/)
- [2026-10 客户行动指南](https://www.pingcap.com/trust-hub/security/customer-actions-october-2026/)

Supabase 对照：

- [Supabase Manage Compute usage](https://supabase.com/docs/guides/platform/manage-your-usage/compute)
- [Supabase Pricing](https://supabase.com/pricing)

本仓库：

- [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md)
- [03 Supabase vs TiDB](03-vs-tidb.md)
- [实验 3：Agent 记忆 / RAG，Supabase vs TiDB Cloud Starter](../experiments/03-rag-supabase-vs-tidb/README.md)
- [场景 01：开源项目情报 Agent](../scenarios/01-oss-intel-agent/README.md)
- [场景 01 方案 B：MCP 调研](../scenarios/01-oss-intel-agent/option_b/README.md)
- [场景 01 数据加载](../scenarios/01-oss-intel-agent/data/README.md)
