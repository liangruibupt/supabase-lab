# Amazon Aurora 是不是 Agent Ready Database？

> 最后查证日期: 2026-12-04
>
> 2026-12-04 重新评分：主分只算 GA 功能，预览功能只进"含预览"分数；没有分支也没有克隆时 C2 最多 1 分；每项标注证据类型（实测 / 文档）。变动：Aurora PostgreSQL 主分改为 24/30（含预览 25/30）；Aurora DSQL 的 C2 从 2 降到 1，主分从 19/30 降到 18/30。
>
> 本文是 [04 Supabase 是不是 Agent Ready Database？](04-agent-ready.md) 的子文档。沿用 04 第 1 节的 10 项标准（C1–C10，每项 0–3 分）和 4 种 agent 模式（A 编码 Agent、B AI App Builder、C 记忆 / RAG、D 每会话一个临时库），分数可以和 Supabase 23/30、[Neon](04a-neon.md) 24/30、[TiDB Cloud](04b-tidb-cloud.md) 16/30 直接比较。
>
> 范围：**Aurora PostgreSQL**（含 Serverless v2、pgvector，以及 re:Invent 2026 发布的 4 项预览：database branching、data groups、S3 Tables / Iceberg 复制、Aurora MySQL 的 database cluster groups）和 **Aurora DSQL** 两个产品，分开评分，因为它们在 agent 相关能力上差别很大。Aurora 与 Supabase 的通用对比见 [02 Supabase vs AWS](02-vs-aws.md)。
>
> 来源以 docs.aws.amazon.com、AWS What's New、AWS News Blog、定价页和 AWS Price List API 为主，全部改写。本文**没有创建任何 AWS 资源，也没有做实测**；需要实测才能确认的地方标"未实测"，查不到官方说法的标"未查证"。本机 AWS CLI 为 2.36.37，`aws rds help` 里还没有 `create-branch` 等分支命令，所以分支 API 名称以用户指南为准。

## TL;DR

- **Aurora PostgreSQL：是，主分 24/30（含预览 25/30）。** 主分只算 GA 功能。它在权限（C5）和审计（C7）上是这几家里最强的：IAM 数据库认证用 15 分钟过期的令牌，CloudTrail 记录控制面调用，托管 AWS MCP Server 的调用在 CloudWatch 里和人的调用分开统计，库内有 pgAudit 和动态脱敏。GA 的 fast clone 是带数据的 copy-on-write，但要分两步建集群和实例，官方没有给出秒级的说法，所以 C2 主分 2 分。2026-12 预览的 **database branching**（copy-on-write、带真实数据、强制 TTL、继承脱敏策略和数据库角色、每个分支一套可缩到 0 的 serverless 计算）只计入含预览分数。短板是没有平台内的队列和实时推送（C8 2 分、C9 1 分），以及"每会话一个库"仍受配额限制。
- **Aurora DSQL：部分是，主分 18/30（没有用到预览功能，含预览分数相同）。** 闲置不收 DPU、秒级建集群、审计日志投递到 S3、CDC 已 GA，适合当 agent 的事务状态库。但它**没有 pgvector 和全文检索**（C4 1 分），**没有分支也没有克隆**（按"无分支则 C2 ≤ 1"的规则，C2 从 2 降到 1），官方 MCP 的只读模式是客户端尽力拦截，没有定时任务（C9 0 分）。2026-11 起已支持 PL/pgSQL（但不支持 `EXCEPTION` 块和游标）。单事务最多改 3,000 行、事务最长 5 分钟、每库最多 1,000 张表这些限制仍在。
- **证据类型**：本仓库没有在 Aurora 或 DSQL 上做过任何实验，本文所有评分都只依据厂商文档（每项标"文档"）。
- **两个"未查证"会影响结论**：官方没有给出分支创建耗时；每账户 2,000 个分支的上限是指"同时存在"还是"累计创建"，用户指南措辞不明确。04 第 6.1 节写的分支"约 1 分钟"，本文在官方资料里没有找到出处。
- **data groups 与 agent 的关系是间接的**：它服务于"一个集群承载很多租户"的平台（模式 B），新文档里出现了一个硬于 RLS 的边界：`DATAGROUP_CONSTRAINED` 角色不能连接自己 data group 以外的库。但它目前只在 PG 19 beta 4 的 Preview 环境里可用，集群 60 天后会被删除，预览期每集群上限是 100 个（AWS News Blog 写的是"上千个"）。本文评分不计入 data groups。
- **模式 D 成本**（1,000 个短命库 / 月）：Aurora 分支约 **$35–48/月**（按 0.5 ACU 假设，I/O 另计），DSQL 按 DPU 假设在 **$7–167/月** 之间，Neon 约 $16–41，Supabase Pro 短命约 $38、保留 7 天约 $2,283。Aurora 和 DSQL 的瓶颈不在价格，而在配额：每集群 50 个分支，每区域默认 40 个 Aurora 集群、20 个 DSQL 集群（见第 9 节）。

## 1. 定位

- **AWS 的说法**：re:Invent 2026 上 AWS 把 agent 分成"建造型"（像开发者一样建库、改 schema、用完丢掉）和"运行型"（需要同时访问实时交易和历史数据），并宣布要让 Aurora "agent-ready"。为此发布了 4 项预览：Aurora PostgreSQL 的 database branching、data groups、Aurora MySQL 的 database cluster groups（PostgreSQL 版"即将推出"），以及 Aurora PostgreSQL 到 S3 Tables 的 Iceberg 持续复制。见 [AWS News Blog](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/)。
- **Aurora PostgreSQL** 是标准 PostgreSQL 引擎跑在 AWS 自研的分布式共享存储上，有预置实例和 Serverless v2 两种计算，见 [Aurora 存储](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Overview.StorageReliability.html)。它是生产 OLTP 库，扩展生态和 PostgreSQL 基本一致。
- **Aurora DSQL** 是另一个产品：serverless 分布式 SQL，主打多区域 active-active 和强一致，兼容 PostgreSQL 16 的协议和大部分 SQL，但功能有明显裁剪，见 [What is Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/what-is-aurora-dsql.html)。
- **和 Supabase / Neon 的根本区别**：Aurora 和 DSQL 都只是数据库。Auth、Storage、函数、实时推送要用 Cognito、S3、Lambda、AppSync 等其他 AWS 服务拼出来，见 [02 第 1 节](02-vs-aws.md)。换来的是 IAM、CloudTrail、KMS、VPC 这一整套企业治理。

## 2. 架构

```mermaid
flowchart TB
  subgraph APG["Aurora PostgreSQL 集群"]
    W["Writer<br/>预置或 Serverless v2（0–N ACU）"]
    R["Readers ×0–15"]
    subgraph VOL["共享分布式存储卷（跨 3 AZ 复制）"]
      P1[页 1]
      P2[页 2]
      P3[页 3]
      DG1["data group: tenant42<br/>自有 KMS 密钥（预览）"]
      DG2["data group: tenant43（预览）"]
    end
    W --> VOL
    R --> VOL
  end
  B1["分支 br-pr-1423（预览）<br/>独立 serverless 计算 + 读写端点<br/>TTL 1 h–90 d，闲置缩到 0"] -->|"共享父集群页，只写改动页（CoW）"| VOL
  C1["fast clone（GA）<br/>独立集群，自配实例，无 TTL"] -->|"CoW，每个源最多 15 个"| VOL
  DG1 -. "move：只改元数据，秒级" .-> APG2["另一个 Aurora 集群（同一 data group domain）"]
  APG -->|"zero-ETL（GA）/ S3 Tables Iceberg 复制（预览）"| LAKE[(Redshift / S3 Tables)]

  subgraph DSQL["Aurora DSQL（多租户组件，每个组件跨 3 AZ）"]
    RC[Relay 与连接层] --> CQ["Compute（基于 PostgreSQL）"]
    CQ --> TX["事务日志 / 并发控制 / 隔离<br/>乐观并发，提交时检测冲突"]
    TX --> ST[(Storage)]
    CTL[控制面] -.-> RC & CQ & TX & ST
  end
  TX -->|CDC（GA）| KDS[(Kinesis Data Streams)]
```

- **共享存储**：Aurora 的数据在一个跨 3 个 AZ 复制的集群卷里，复制份数与实例数量无关；加实例不复制表数据，直接挂到同一个卷上，见 [Aurora 存储](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Overview.StorageReliability.html)。这是 fast clone 和新分支都能做成 copy-on-write 的基础。
- **fast clone（GA）**：在存储层用 copy-on-write 协议，建克隆时不复制数据页，只有任一方改了某页才写新页；每个源集群最多 15 个 CoW 克隆，之后的克隆变成全量拷贝；源集群必须至少有一个实例；克隆数量受区域集群配额限制。见 [Aurora 克隆](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Managing.Clone.html)。
- **database branching（预览）**：分支起初共享父集群的数据页，只存分支上改过的数据；每个分支有自己的 serverless 计算和读写端点，端点沿用父集群的 VPC 和安全组；继承静态 / 传输加密、数据库用户和角色、动态脱敏策略；必须设 TTL，到期自动删除；可以从分支再开一层子分支。见 [How database branches work](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-how-it-works.html)。
- **Serverless v2 缩到 0**：最小容量设为 0 ACU 即开启自动暂停，闲置时实例费为 0，存储照收；闲置判定最短 300 秒、最长 1 天；恢复通常约 15 秒，暂停超过 24 小时可能要 30 秒以上；开了逻辑复制、RDS Proxy、zero-ETL 或作为 Global Database 主集群时不会暂停。见 [Serverless v2 自动暂停](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)。
- **data groups（预览）**：一个 data group 是装一个或多个库的容器，在 PostgreSQL 上对应一个同名表空间；迁到另一个集群时数据留在分布式存储原处、只改元数据，被迁库通常只有个位数秒不可用。见 [Overview of Aurora data groups](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-overview.html)。
- **DSQL**：由多租户的连接层、计算层、事务日志 / 并发控制 / 隔离层和存储层组成，控制面协调，每个组件都跨 3 个 AZ 冗余；单区域 99.99%、多区域 99.999% 可用性，见 [What is Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/what-is-aurora-dsql.html)。并发控制是乐观的：不加锁，提交时发现冲突就返回序列化错误，应用必须重试，见 [DSQL 迁移指南](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html)。

## 3. 逐项评分

| # | 标准 | Aurora PostgreSQL 主分（仅 GA） | Aurora PostgreSQL 含预览 | Aurora DSQL 主分 | 证据 | Supabase（04） | Neon（04a） | TiDB Cloud（04b） |
|---|---|---|---|---|---|---|---|---|
| C1 | Agent 可操作接口 | **3** | 3 | **2** | 文档 | 3 | 3 | 2 |
| C2 | 快速临时供给与分支 | **2** | 3（分支预览） | **1**（原 2） | 文档 | 2 | 3 | 3 |
| C3 | 成本模型 | **2** | 2 | **3** | 文档 | 1 | 3 | 3 |
| C4 | 关系 + 向量 + 全文 | **3** | 3 | **1** | 文档 | 3 | 3 | 2 |
| C5 | 细粒度最小权限 | **3** | 3 | **2** | 文档 | 2 | 2 | 1 |
| C6 | 护栏 | **2** | 2 | **1** | 文档 | 2 | 2 | 1 |
| C7 | 可观测与审计 | **3** | 3 | **3** | 文档 | 2 | 1 | 1 |
| C8 | 实时 / 事件 | **2** | 2 | **2** | 文档 | 3 | 2 | 1 |
| C9 | 队列 / 定时 | **1** | 1 | **0** | 文档 | 2 | 2 | 0 |
| C10 | LLM 友好 | **3** | 3 | **3** | 文档 | 3 | 3 | 2 |
| | **合计** | **24 / 30** | 25 / 30 | **18 / 30** | | 23 / 30 | 24 / 30 | 16 / 30 |

实测项 0 个，文档项 10 个（Aurora PostgreSQL 和 Aurora DSQL 各 10 项，全部只依据厂商文档；本仓库的实验 1–4、4b、4c 和场景 01 都没有在 Aurora 或 DSQL 上运行）。

写法：Aurora PostgreSQL 为 `主分 24/30（含预览 25/30）`；Aurora DSQL 为 `主分 18/30`，没有用到预览功能，所以没有单独的含预览分数。右边三列是各子文档在 2026-12-04 之前的分数，以各自文档的最新版本为准。

**预览怎么计分**（2026-12-04 按厂商文档重新核对）：

- **Aurora PostgreSQL**：只有 C2 受预览影响。database branching 是预览，见 [What's New：branching](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)，所以只进含预览分数（C2 从 2 到 3）。data groups、S3 Tables 复制、Glue Data Catalog 的 schema 元数据也是预览，但没有改变任何一项分数。
- **Aurora DSQL**：给分用到的功能都已 GA，或者文档里没有预览标记：
  - CDC 到 Kinesis：2026-07-08 发布说明写明"now generally available"（2026-05 时还是预览），见 [DSQL 发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)。
  - SQL 审计日志投递到 S3：2026-11-18 作为正式功能发布，[审计日志](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/audit-logging.html)页面没有预览字样。
  - PL/pgSQL：2026-11-19 发布，[PL/pgSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-plpgsql.html) 页面没有预览字样。它没有让任何一项加分。
  - 托管 AWS MCP Server：已 GA，见 [AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)。
  - awslabs Aurora DSQL MCP Server：开源的本地工具，不是托管服务，没有 GA / 预览之分；[用户指南页面](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)没有预览字样。
  - Skills / plugin / Kiro power：[steering 页面](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-steering.html)没有预览字样。
  - 秒级建集群：2025-12-11 发布，见 [DSQL 发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)。

### Aurora PostgreSQL

#### C1 Agent 可操作接口：3 分 · 证据：文档

- **托管 AWS MCP Server（2026 GA）**：远程托管，用 IAM SigV4 认证，通过本地开源代理桥接到 MCP 的 OAuth；`call_aws` 可以调用 15,000 多个 AWS API，新 API 发布后几天内可用；另有文档检索、服务端沙箱 `run_script`（继承 IAM 权限、没有网络）和 Skills；本身不收费。见 [AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)。What's New 明确说分支可以通过 AWS MCP Server 创建和管理，见 [What's New：branching](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)。
- **SQL 层**：awslabs 的 PostgreSQL MCP 只能和 LLM 客户端跑在同一台机器上，工具有 `run_query`、`get_table_schema`、`connect_to_database`、`create_cluster` 等，支持三种连接方式：直连、IAM 认证直连、RDS Data API。见 [awslabs postgres-mcp-server](https://github.com/awslabs/mcp/tree/main/src/postgres-mcp-server)。
- **RDS Data API**：通过 HTTPS 端点执行 SQL，不需要持久连接，凭证放在 Secrets Manager 里，调用方不用传密码，见 [RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)。因为 Data API 是普通 AWS API，理论上托管 AWS MCP 的 `call_aws` 也能直接跑 SQL（**推断**，AWS 文档没有给出这个用法的示例）。
- **控制面**：RDS API / CLI / SDK / CloudFormation 覆盖建集群、克隆、分支、快照、参数等全部操作。分支 API 是 `CreateBranch`、`DescribeBranches`、`DeleteBranch`，见 [Getting started with branches](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-getting-started.html)。
- GA 也是 3 分：托管 MCP、完整 API、CLI 和 Data API 都是 GA。

#### C2 快速临时供给与分支：主分 2 分（含预览 3 分）· 证据：文档

- **主分（仅 GA）按"无分支则 C2 ≤ 1"的规则重新核对，结论仍是 2 分**：GA 的 fast clone 是带数据的 copy-on-write，建克隆时不复制数据页，见 [Aurora 克隆](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Managing.Clone.html)。但它不算快速供给：用户指南只说克隆"设计得快"、比恢复快照快，没有给出耗时；用 CLI 时要先 `restore-db-cluster-to-point-in-time --restore-type copy-on-write` 建出一个没有实例的集群，等它变成 available，再 `create-db-instance` 加 writer，实例 available 后才能连（同一页面）。新建集群同样要建实例，官方也没有给出秒级的说法（**未查证**具体耗时）。规则里"CoW 分支、但供给慢"对应 2 分。
- **分支（预览）**：带父集群的真实数据、copy-on-write、独立 serverless 计算（0 ACU 起，默认上限 16 ACU，最高 64 ACU，Free Tier 最高 4 ACU）、必须设 1 小时到 90 天的 TTL、到期自动删除；每集群最多 50 个分支（Free Tier 10 个），每账户 2,000 个，只能嵌套一层。见 [Branch limitations and quotas](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-limitations.html)。
- **含预览给 3 分的理由和保留**：它满足"带数据的 copy-on-write 分支"这一核心要求，一个 `create-branch` 调用就拿到带端点的分支，不用另建实例，见 [Getting started with branches](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-getting-started.html)；强制 TTL 和继承脱敏比 Neon 默认更安全。但官方**没有给出创建耗时**（**未查证**），而 3 分要求快速供给，所以这一项只在含预览分数里给 3；也**没有** Neon 那种"打检查点、原地回滚、连接串不变"的能力，分支不能合并回父集群，不能从分支建克隆，见 [Builder Center 介绍](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)（AWS 员工撰写）。如果实测发现创建要几分钟，这一项应降到 2 分。
- **GA 的其他限制**：fast clone 得到的是一个完整集群，没有 TTL；每个源最多 15 个 CoW 克隆，之后变全量拷贝；每区域默认 40 个集群，见 [Aurora 克隆](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Managing.Clone.html) 和 [Aurora 配额](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/CHAP_Limits.html)。可以用 API 自动化，但做不到"每个 agent 任务随手一个"。

#### C3 成本模型：2 分 · 证据：文档

- Serverless v2 在 US East (Ohio) 是 $0.12/ACU-hour（I/O-Optimized $0.16），存储 $0.10/GB-month 加 I/O $0.20/百万次（I/O-Optimized 存储 $0.225/GB-month、I/O 不另计）。数字来自 AWS Price List API（`aws pricing get-products`，2026-12-04 读取），对应 [Aurora 定价页](https://aws.amazon.com/rds/aurora/pricing/)（定价页表格在抓取时没有渲染出数字，页面上的算例同样用 $0.12）。
- **能归零**：最小容量 0 ACU 时闲置不收实例费，见 [自动暂停](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)。分支本身不另收费，只按分支用掉的 serverless 计算和分支里改过的数据计费，见 [What's New：branching](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)。
- **不给 3 分的原因**：闲置至少 5 分钟才暂停，恢复约 15 秒；存储始终计费；没有每月免费的库额度（新客户只有 AWS 通用抵扣金，见 [定价页](https://aws.amazon.com/rds/aurora/pricing/)）；"每会话一个库"会撞到每区域 40 个集群或每集群 50 个分支的上限。
- data groups 把许多租户装进一个共享集群，按标准 Aurora 价格计费，但要求 I/O-Optimized 存储，见 [data groups billing](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-overview.html)。预览期没有公布额外价格，所以不影响评分。

#### C4 关系 + 向量 + 全文：3 分 · 证据：文档

- **向量**：Aurora PostgreSQL 16.14+、17.10+、18.4+ 带 pgvector 0.8.2，更早的小版本是 0.8.0 或 0.8.1，见 [Aurora PostgreSQL 扩展列表](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)。
- **全文**：PostgreSQL 自带 `tsvector`；扩展列表里有 `pg_trgm` 和按二元组切分、能用于中日韩文本的 `pg_bigm`，但没有 zhparser、PGroonga、pg_jieba（同一扩展列表）。04 实验 3 发现 Supabase 的短板正是中文全文，`pg_bigm` 可能是 Aurora 上的替代方案，召回率**未实测**。混合检索要自己用 SQL 组合（RRF 等），没有托管的混合检索函数。
- **在 SQL 里生成 embedding**：Aurora 机器学习扩展 `aws_ml` 提供 `aws_bedrock.invoke_model` 和 `aws_bedrock.invoke_model_get_embeddings`，embedding 以 `float8[]` 返回；不支持批量或并行调用，扩展本身不提供向量接口；Bedrock 必须和集群同区域。见 [Aurora ML with Aurora PostgreSQL](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/postgresql-ml.html)。
- 结论：记忆 / RAG 能在一个库里完成向量、全文、事务和 join，与 Supabase、Neon 同档。

#### C5 细粒度最小权限：3 分 · 证据：文档

- **会过期的凭证**：IAM 数据库认证用 SigV4 生成令牌，有效期 15 分钟，数据库里不用存密码，见 [IAM database authentication](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/UsingWithRDS.IAMDBAuth.html)。agent 本身用 STS 临时凭证，天然会过期。
- **按资源和标签授权**：分支的官方 IAM 示例用 `branch-owner` 标签等于 `${aws:userid}`，让每个 agent 只能创建、删除、连接自己的分支，并且只能以 `br-` 开头的分支数据库用户登录，见 [Controlling access to branches with IAM](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-iam.html)。
- **数据层**：PostgreSQL 角色、RLS；`pg_columnmask` 动态脱敏按角色在查询时遮盖列值，存储里的数据不变，16.10+ / 17.6+ 可用且免费，见 [Dynamic masking](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.Security.DynamicMasking.html)。
- **托管 MCP 与人分权**：可以用 IAM 策略或 SCP 规定某个用户能做写操作、而经由 MCP Server 的调用只能读，见 [AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)。
- **data groups（预览，未计分）**：`DATAGROUP_CONSTRAINED` 角色不能连接自己 data group 以外的库，不能拥有组外对象，也不能被授予 `rds_superuser`，见 [Managing roles for data groups](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-users.html)。这回答了 04 第 6.2 节留下的"未查证"问题：data group 确实带一个数据库层面的访问边界。
- 注意：IAM 数据库认证有几个限制，包括 CloudTrail 不记录 `generate-db-auth-token`、不支持 `aws:SourceIp` 等部分全局条件键，同一文档。

#### C6 护栏：2 分 · 证据：文档

- **服务端强制的**：IAM / SCP 把经由 AWS MCP 的调用限制为只读（见 C5）；数据库角色可以 `SET default_transaction_read_only = on`，awslabs MCP 的 README 给了一个只读角色模板，见 [awslabs postgres-mcp-server](https://github.com/awslabs/mcp/tree/main/src/postgres-mcp-server)。
- **沙箱**：分支让 agent 在带脱敏数据的隔离副本上试 DDL 和迁移，生产不受影响（见第 4 节）。
- **客户端尽力的**：awslabs PostgreSQL MCP 不加 `--allow_write_query` 时，用 PostgreSQL 自己的解析器（pglast）判断语句是否只读，并始终拒绝 `COPY ... PROGRAM`、`dblink`、`aws_lambda.invoke`、关闭 `row_security` 等危险操作；但 README 明确说这是纵深防御，不是安全边界。`--privilege_check` 默认只告警，生产建议设为 `enforce`，拒绝 superuser、`rds_superuser` 成员和带 `BYPASSRLS` 的角色。同一 README。
- **扣分点**：没有类似 Supabase elicitation 的"服务端识别破坏性 SQL 并要求确认"；MCP 返回的 SQL 结果是否做了防提示注入的包装，文档没写（**未查证**）。

#### C7 可观测与审计：3 分 · 证据：文档

- **控制面**：CloudTrail 记录所有 API 调用；AWS MCP Server 在 CloudWatch 的 `AWS-MCP` 命名空间下发指标，可以把 agent 经 MCP 的调用和人直接调用分开看，见 [AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)。Data API 调用也进 CloudTrail，见 [RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)。
- **SQL 层**：扩展列表里有 pgAudit，见 [扩展列表](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)。Database Activity Streams 把数据库活动近实时推到 KMS 加密的 Kinesis 流，DBA 无法接触，PostgreSQL 支持同步模式，功能本身免费、Kinesis 另计，见 [Database Activity Streams](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/DBActivityStreams.html)。
- **性能**：CloudWatch Database Insights 默认开启 Standard 模式，可以按等待事件、SQL、主机、用户拆分负载，见 [Database Insights](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/USER_DatabaseInsights.html)；每个分支有自己的 Database Insights 指标，见 [Branch limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-limitations.html)。
- **要注意**：Activity Streams 支持的实例类型列表里只有 r 系列和 x2g，没有 `db.serverless`（同一文档），所以分支和 Serverless v2 实例上要靠 pgAudit；IAM 数据库认证的令牌生成不进 CloudTrail（见 C5）。

#### C8 实时 / 事件：2 分 · 证据：文档

- 有：PostgreSQL 逻辑复制；`aws_lambda` 扩展（可从 SQL 或触发器调用 Lambda，见 [扩展列表](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)）；到 Redshift / SageMaker 的 zero-ETL，见 [Aurora zero-ETL](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/zero-etl.html)；到 S3 Tables 的 Iceberg 持续复制（预览，16.4+ / 17.4+ / 18.3+，支持列级过滤排除 PII），见 [What's New：S3 Tables](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-s3-tables-preview/)。
- 没有：Supabase Realtime 那种"表变更直接推给前端、按 RLS 过滤"的托管服务，要用 AppSync Events 等自己搭，见 [02 第 1 节](02-vs-aws.md)。
- 冲突：开了逻辑复制或 zero-ETL 的集群，writer 不会自动暂停，见 [自动暂停](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)。

#### C9 队列 / 定时：1 分 · 证据：文档

- `pg_cron` 1.6.7 可用（[扩展列表](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)），但 Aurora **不会为 `pg_cron` 唤醒暂停的实例**，暂停期间到点的任务直接跳过，见 [自动暂停](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)。
- 扩展列表里没有 pgmq，库内没有持久化队列；异步任务要用 SQS、EventBridge Scheduler、Step Functions、Lambda 在库外完成。

#### C10 LLM 友好：3 分 · 证据：文档

- Aurora 用户指南和 DSQL 用户指南都提供 `llms.txt`，每页有 `.md` 版本（2026-12-04 访问 `https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/llms.txt` 返回 200）。
- AWS MCP Server 的文档检索 / 阅读工具不需要认证，Skills 由各服务团队维护，见 [AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)；Builder Center 文章给出了 `aws configure agent-toolkit` 一键连接 MCP 和安装 Skills 的方式，见 [Builder Center 介绍](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)。
- 自省：awslabs MCP 的 `get_table_schema`；预览中（不计入主分）还可以把 Aurora PostgreSQL 的库、schema、表、列元数据自动放进 Glue Data Catalog，供 agent 从业务问题找到对应的表，见 [Glue Data Catalog 元数据](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.GlueDataCatalog.html)。
- 没有 Supabase 那样的 TypeScript 类型生成工具，不影响满分档。

### Aurora DSQL

#### C1 Agent 可操作接口：2 分 · 证据：文档

- **SQL 层只有本地 MCP**：awslabs Aurora DSQL MCP 只能和 LLM 客户端跑在同一台机器上，工具有 `readonly_query`、`transact`（需 `--allow-writes`）、`get_schema`、文档检索和 `dsql_lint`，见 [DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)。
- **控制面**：托管 AWS MCP Server 可以调用 DSQL 的全部 API；CLI 有 `create-cluster`、`create-stream`、`put-cluster-policy`、`generate-db-connect-auth-token` 等（本机 `aws dsql help` 确认）。
- **为什么比 Aurora PostgreSQL 低一分**：DSQL 没有 Data API 这样的 HTTPS SQL 接口，托管 MCP 的 `run_script` 沙箱又没有网络（见 [AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)），所以 agent 执行 SQL 只能走本地 MCP 或自己的驱动。这和 TiDB Cloud（无托管远程 MCP）是同一档。

#### C2 快速临时供给与分支：1 分（原 2 分）· 证据：文档

- **快速供给：有**。2025-12-11 起支持秒级建集群，是 GA 功能，见 [DSQL 发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)；2026-02 起有免 AWS 账号的浏览器 Playground（同一页面）。
- **分支和克隆：都没有**。只能用 AWS Backup 恢复成新集群，这是全量恢复，不是快速副本，并发恢复任务最多 4 个，见 [DSQL 配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html)。每区域默认 20 个单区域集群（可调），同一页面。
- **为什么降分**：规则是"有快速供给、但没有分支也没有克隆"给 1 分。原来给 2 分是因为秒级拿到空库，但空库只满足"快速供给"一半，2 分要求至少有某种分支，所以降到 1 分。

#### C3 成本模型：3 分 · 证据：文档

- 按 DPU 计费，Ohio $8/百万 DPU，存储 $0.33/GB-month；闲置自动归零、不收 DPU；每月前 100,000 DPU 和 1 GB 存储免费（AWS Organizations 下按管理账户算）；没有实例费，见 [DSQL 定价](https://aws.amazon.com/rds/aurora/dsql/pricing/)（价格同时用 Price List API 核对）。
- 注意：失败或中止的事务也计 DPU，多区域集群的复制写入再收一倍 DPU，同一页面。

#### C4 关系 + 向量 + 全文：1 分 · 证据：文档

- 支持的数据类型里没有 `vector`，也没有可以存储的 `tsvector`；数组只存在于查询运行时，不能作为列类型；支持 `json` / `jsonb`（带压缩），见 [DSQL 支持的数据类型](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-data-types.html)。
- 支持的 DDL 列表里没有 `CREATE EXTENSION`，见 [DSQL 支持的 SQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-sql-features.html)（该页说明列表"不完整"）。第三方 Mastra 文档也称 DSQL 不支持扩展，见 [Mastra DSQL](https://mastra.ai/reference/storage/dsql)。
- 可以做关系查询和 JSON 记忆，向量要放在 Aurora PostgreSQL、OpenSearch 或 S3 Vectors。

#### C5 细粒度最小权限：2 分 · 证据：文档

- 连接用 IAM 生成的临时令牌；`dsql:DbConnectAdmin` 和 `dsql:DbConnect` 两个动作把 `admin` 和自定义角色分开；用 `AWS IAM GRANT` 把数据库角色绑定到 IAM 角色，连接授权最长 1 小时，见 [DSQL 认证与授权](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/authentication-authorization.html)。2025-10 起支持集群级资源策略，见 [发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)。
- 库内权限按 schema 授权，`admin` 可以给自己授予任意角色，见 [DSQL considerations](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/considerations.html)；每库最多 10 个 schema，见 [配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html)。
- **没有 RLS**：支持的 SQL 列表里没有 `CREATE POLICY`；第三方 Classmethod 2026-01 实测称不支持，见 [Classmethod](https://dev.classmethod.jp/articles/dsql-rls-unsupport/)。也没有动态脱敏（没有扩展）。所以多租户隔离只能靠"每租户一个集群"或应用层。

#### C6 护栏：1 分 · 证据：文档

- DSQL MCP 默认只读，但文档写明只读模式是**客户端尽力拦截**，建议同时用只读数据库角色，见 [DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)。文档示例和前置条件都以 `admin` 用户和 `dsql:DbConnectAdmin` 为主，最小权限要自己搭。
- 没有分支或克隆当沙箱，没有脱敏，没有破坏性操作确认。能用的服务端手段是 IAM 只给 `dsql:DbConnect` 加一个只有 `SELECT` 的自定义角色，以及 `BEGIN READ ONLY`（[支持的 SQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-sql-features.html)）。

#### C7 可观测与审计：3 分 · 证据：文档

- CloudTrail 记录 DSQL API 调用和连接尝试；2026-11 起审计日志把执行过的 SQL 以 gzip JSON 投递到自己的 S3 桶，可按数据库角色选择 `ddl`、`role`、`write` 等语句类别，见 [DSQL 审计日志](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/audit-logging.html)。投递价格 $0.05/GB，另计 DPU 和 S3，见 [DSQL 定价](https://aws.amazon.com/rds/aurora/dsql/pricing/)。
- Database Insights（2026-08）、语句级统计（2026-11）、CloudWatch 中按 Compute / Read / Write / Stream DPU 拆分的指标，见 [发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html) 和 [定价页](https://aws.amazon.com/rds/aurora/dsql/pricing/)。
- 要回答"agent 做了什么"，CloudTrail（谁连的）加审计日志（跑了什么 SQL）就够了，这一点比 Supabase 和 Neon 都完整。

#### C8 实时 / 事件：2 分 · 证据：文档

- CDC 2026-07 GA：把插入、更新、删除作为变更事件推到 Kinesis Data Streams，可以接 Lambda 或 Firehose，见 [What's New：CDC GA](https://aws.amazon.com/about-aws/whats-new/2026/07/amazon-aurora-dsql-cdc-ga/)；每集群最多 5 个流，见 [配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html)。
- 没有触发器，官方建议把触发器逻辑移到应用层或 EventBridge，见 [迁移指南](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html)。也没有直接推给前端的实时订阅。

#### C9 队列 / 定时：0 分 · 证据：文档

- 没有扩展，所以没有 `pg_cron` 或 pgmq；单个事务最长 5 分钟，连接最长 60 分钟，见 [配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html)。队列和定时全部要在库外实现。

#### C10 LLM 友好：3 分（重新核对后不变）· 证据：文档

按 Supabase 拿 3 分的五项逐一对照（Supabase 的依据见 [04 第 2 节 C10](04-agent-ready.md)）：

| Supabase 的依据 | DSQL 的对应物 | 结论 |
|---|---|---|
| `list_tables` | DSQL MCP 的 `get_schema` 取表结构，见 [DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)；没有单独列出所有表的工具，要用 `readonly_query` 查系统目录（**推断**） | 有，略弱 |
| 类型生成（`generate_typescript_types`） | 没有。有 Drizzle ORM 适配器（[发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)），但它不从库生成类型 | 没有 |
| `search_docs` | DSQL MCP 的 `dsql_search_documentation`、`dsql_read_documentation`、`dsql_recommend`；托管 AWS MCP Server 的 `search_documentation`（不需认证），见 [AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/) | 有 |
| llms.txt | [DSQL 用户指南 llms.txt](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/llms.txt)（2026-12-04 访问返回 200） | 有 |
| Agent Skills / 一键插件 | `databases-on-aws` 插件里的 `dsql` skill（Claude Code、Codex、Cursor）、独立 skill、Kiro power，见 [DSQL steering](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-steering.html) | 有 |

- **为什么不降分**：五项里缺类型生成、`list_tables` 的对应物稍弱，其余三项齐全。Aurora PostgreSQL 的 C10 也缺类型生成，同样给 3 分；按同一把尺子，DSQL 不该比它低。DSQL 还多一个 Supabase 没有的 `dsql_lint`（见下）。所以证据不比 Aurora PostgreSQL 弱，维持 3 分。如果主文档决定"没有类型生成就不能拿 3 分"，Aurora PostgreSQL 和 DSQL 应同时降到 2 分。
- DSQL MCP 自带文档检索、阅读、最佳实践推荐和 `dsql_lint`（检查 SQL 是否兼容 DSQL 并可自动修正），见 [DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)。对一个 SQL 方言和 PostgreSQL 有差异的库来说，`dsql_lint` 很实用：agent 训练数据里的 PostgreSQL 写法很多在 DSQL 上跑不通。
- Kiro power 和 agent skills（2026-02），Playground 里的 DSQL Assist（自然语言生成和修复 SQL、设计 schema 和索引，2026-07），见 [发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)。

## 4. Database branching 深入

### 4.1 分支、fast clone、Blue/Green 怎么选

| | Database branch（预览） | Aurora fast clone（GA） | Blue/Green Deployment（GA） |
|---|---|---|---|
| 用途 | CI/CD 和 agent 工作流里测试应用和 schema 改动 | 长期的开发、QA、分析环境 | 生产变更（如大版本升级），验证后切流量 |
| 数据 | CoW，带父集群真实数据 | CoW，带数据；每源超过 15 个后变全量拷贝 | 完整的 green 环境 |
| 计算 | 只能 serverless，闲置缩到 0，不能选实例类型 | 自选预置或 serverless，可加读副本 | 镜像生产 |
| 生命周期 | 必须设 TTL（1 h–90 d），到期自动删除 | 手动删除 | 切换后替换生产 |
| 配置 | 继承父集群参数（包括之后的修改），不能改引擎版本和参数 | 可独立改参数、独立备份和升级 | 镜像生产 |
| 能否合并回生产 | 不能，改动按常规流程上线 | 不能 | 切换即上线 |

来源：[Choosing between clones, Blue/Green and branches](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-choosing.html)、[Branch limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-limitations.html)、[Aurora 克隆](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Managing.Clone.html)。Builder Center 文章补充：可以从克隆建分支，但不能从分支建克隆；Blue/Green 的 blue 或 green 里都能建分支，但切换时分支不会跟过去，见 [Builder Center 介绍](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)。

### 4.2 事实清单

| 问题 | 答案 | 来源 |
|---|---|---|
| 带不带数据 | 带，起初共享父集群数据页，只存分支改动 | [How it works](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-how-it-works.html) |
| 继承什么 | 静态加密（AES-256）和传输加密、数据库用户和角色、动态脱敏策略、VPC 和安全组 | 同上 |
| 脱敏会不会自动做 | 不会。分支只复制父集群已有的规则；想遮盖 PII，要先在生产上配 `pg_columnmask` | [Builder Center](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)、[Dynamic masking](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.Security.DynamicMasking.html) |
| 版本与区域 | Aurora PostgreSQL 17+；US East (Ohio)、Europe (Frankfurt)、Asia Pacific (Mumbai) | [Using database branches](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching.html) |
| 父集群类型 | 预置或 serverless 都可以，分支一律跑在 serverless 上 | [Limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-limitations.html) |
| 数量 | 每集群 50 个（Free Tier 10 个），每账户 2,000 个，一层子分支 | 同上 |
| 计算 | 0 ACU 起，上限默认 16 ACU，最高 64 ACU（0.5 递增），Free Tier 4 ACU | 同上 |
| TTL | 必填，1 小时到 90 天；子分支 TTL 不能超过源的剩余 TTL；不能关闭 | 同上；[Builder Center](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql) |
| 高可用 | 单个计算实例，无 Multi-AZ 故障转移，无自动备份，无 SLA | [Limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-limitations.html) |
| 改设置 | 预览期建好后不能改 | 同上 |
| 费用 | 分支本身免费；按分支的 serverless 计算和分支内改动的数据，以现有 serverless 价格计费 | [What's New](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/) |
| 怎么操作 | 控制台、CLI（`create-branch` / `describe-branches` / `delete-branch`）、SDK、AWS MCP Server；可用 EventBridge 在 PR 打开 / 关闭时建 / 删分支 | [Getting started](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-getting-started.html) |
| 权限 | `rds:CreateBranch`、`rds:DeleteBranch`、`rds:DescribeBranches`；已有 Aurora 全权限的角色自动获得；连接用 `rds-db:connect` | 同上；[IAM](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-iam.html) |
| 性能测试 | 不要用，分支计算可能和生产不同 | [Choosing](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-choosing.html) |
| 创建耗时 | **未查证**（官方资料没有数字；04 第 6.1 节写的"约 1 分钟"本文没有找到官方出处） | — |
| 建分支是否唤醒暂停的父集群 | **未查证**（克隆会唤醒源集群 writer，见 [自动暂停](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)） | — |
| 2,000 个是同时存在还是累计 | **未查证**（原文写的是"在账户中最多可创建 2,000 个"） | [Limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-limitations.html) |
| 分支是否按 Standard 还是 I/O-Optimized 价格、是否另收 I/O | **未查证** | — |

### 4.3 给 agent 用的推荐流程

```mermaid
sequenceDiagram
    participant Admin as 管理员（一次性）
    participant P as 生产集群（PG 17+）
    participant Ag as 编码 agent（IAM 角色）
    participant AM as AWS MCP Server / RDS API
    participant Br as 分支 br-xxx
    Admin->>P: 配 pg_columnmask 脱敏策略；建无管理权限的 agent 数据库用户
    Admin->>Admin: IAM：rds:CreateBranch 等 + branch-owner=${aws:userid} 标签条件；拒绝 rds-db:connect 到生产
    Ag->>AM: CreateBranch（ttl-seconds、MaxCapacity、SecondsUntilAutoPause、tag branch-owner）
    AM-->>Ag: 分支端点
    Ag->>AM: generate-db-auth-token（15 分钟有效）
    Ag->>Br: 以 br- 用户连接，跑迁移和测试（看到的是脱敏数据）
    alt 通过
      Ag->>Ag: 提 PR，由流水线用 Flyway / Alembic 等迁移生产
    else 失败
      Ag->>AM: DeleteBranch（或等 TTL 到期）
    end
```

依据：[Getting started](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-getting-started.html)、[IAM 示例策略](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-iam.html)、[Builder Center](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)。要点：

- 脱敏只对查询时的角色生效，agent 的数据库用户不能是脱敏策略豁免的管理员角色；IAM 策略要同时拒绝 agent 以管理员身份登录、拒绝连接生产（Builder Center 文章的建议）。
- 分支里仍然是生产数据的完整副本，只是被遮盖。没有配置脱敏的列会原样暴露。
- 分支只隔离库内数据。agent 在分支里触发的外部副作用（`aws_lambda` 调用、写 S3、发邮件）不会被隔离，见 04 第 6.1 节"要注意的几点"。

## 5. Data groups 与 agent

| 问题 | 答案 | 来源 |
|---|---|---|
| 是什么 | 装一个或多个库的容器；PostgreSQL 上是同名表空间，`CREATE DATABASE` 时指定表空间即进入该组 | [Overview](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-overview.html) |
| 每组能做什么 | 单独 KMS 密钥（创建时选定，之后不能换）、单独看负载、单独迁到另一集群（只改元数据，通常个位数秒不可用）、单独从备份恢复 | 同上；[Encrypting](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-encrypting.html) |
| 每集群多少个 | 用户指南：预览期最多 100 个，可找 Support 提高；AWS News Blog：一个集群能装上千个 | [Requirements](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-reqs-limits.html)、[News Blog](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/) |
| 访问边界 | `DATAGROUP_CONSTRAINED` 角色只能连接本组的库、不能拥有组外对象、不能被授予 `rds_superuser` | [Managing roles](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-users.html) |
| 应用要不要改 | 走 data group 端点时，迁移后主机名不变；走集群端点则要自己记录每组在哪个集群 | [Overview](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-overview.html) |
| 条件 | Aurora PostgreSQL 19 Beta 4、I/O-Optimized 存储、有 writer 实例；不能开 Babelfish 和增强逻辑复制 | [Requirements](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-reqs-limits.html) |
| 预览期不支持 | Blue/Green、zero-ETL、Standard 存储、Limitless、cluster groups、复制 / 共享 / 导出含 data group 的快照、改名等 | 同上 |
| 在哪能用 | 只在 US East (Ohio) 的 RDS Database Preview 环境；该环境里的集群和备份 60 天后删除，快照不能拷到生产，不能用于生产 | [What's New](https://aws.amazon.com/about-aws/whats-new/2026/12/amazon-aurora-data-groups/)、[Preview 环境](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/working-with-the-apg-database-preview-environment.html) |
| 价格 | 预览期按标准 Aurora 价格（I/O-Optimized） | [Overview](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-overview.html) |

**和 agent 的关系**（延续 04 第 6.2 节）：

- **模式 B（AI App Builder）**：平台给每个终端用户应用一个库，上千个装进少数集群，每个仍可单独恢复、单独加密，长大了再秒级迁到独立集群。这和 Supabase "每用户一个项目"、Neon "每用户一个项目 + scale-to-zero" 解决的是同一个问题，但 Aurora 的方式是共享计算，不是每个库各自归零。
- **按用户隔离的记忆**：04 的[场景 01](../scenarios/01-oss-intel-agent/README.md) 发现托管 MCP 的数据库用户绕过 RLS，一条 SQL 就读到所有用户的记忆。按 data group 放记忆并用 `DATAGROUP_CONSTRAINED` 角色连接，能把这条路堵在数据库层；用户自己持有 KMS 密钥时还可以撤销密钥锁住数据（[Overview](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-overview.html)）。**未实测**。
- **不解决的**：它不是"复制一份用完就扔"，那是分支的事；它也不让单个租户闲置时归零，因为计算属于整个集群。
- **cluster groups（Aurora MySQL 预览）**：把多个集群当一组管理，带一个 serverless 路由层（按 schema、哈希、取模、前缀等路由）和在线搬表，预览期不另收费，支持 Aurora MySQL 8.4 的 9 个区域，见 [What's New：cluster groups](https://aws.amazon.com/about-aws/whats-new/2026/12/announcing-database-cluster-groups-amazon-aurora-mysql-preview/)。它面向分片扩展，对 agent 没有直接帮助。

## 6. MCP 与安全模型

| 层 | Aurora PostgreSQL | Aurora DSQL |
|---|---|---|
| 控制面 MCP | 托管 AWS MCP Server（IAM SigV4，经开源代理接 OAuth；US East (N. Virginia) 和 Frankfurt 两个端点，可调用任意区域） | 同左 |
| SQL MCP | awslabs PostgreSQL MCP，本地运行，直连 / IAM / Data API | awslabs DSQL MCP，本地运行 |
| 只读 | 服务端：IAM/SCP 限制 MCP 只读、数据库只读角色；客户端：不加 `--allow_write_query` 时解析器拦截（尽力） | 客户端：不加 `--allow-writes` 时尽力拦截；服务端：只读自定义角色 |
| 凭证 | IAM 数据库令牌（15 分钟）、Secrets Manager（Data API 必需）、STS 临时凭证 | IAM 连接令牌，连接授权最长 1 小时 |
| 范围 | 资源 ARN 和标签条件（分支 `branch-owner`），`rds-db:connect` 到具体数据库用户 | 集群 ARN、资源策略、`DbConnect` vs `DbConnectAdmin` |
| 数据层 | 角色、RLS、`pg_columnmask`、data group 受限角色（预览） | 按 schema 授权；无 RLS、无脱敏 |
| 审计 | CloudTrail、`AWS-MCP` CloudWatch 指标、pgAudit、Activity Streams（预置 r 系列）、Database Insights | CloudTrail（含连接尝试）、SQL 审计日志到 S3、Database Insights |

来源：[AWS MCP Server GA](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)、[awslabs postgres-mcp-server](https://github.com/awslabs/mcp/tree/main/src/postgres-mcp-server)、[DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)、[IAM DB auth](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/UsingWithRDS.IAMDBAuth.html)、[DSQL 认证](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/authentication-authorization.html)、[DSQL 审计](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/audit-logging.html)。

**推荐配置（Aurora PostgreSQL）**：

1. agent 用自己的 IAM 角色，不用人的凭证；用 SCP 或 IAM 条件让经由 MCP 的调用只能读生产，写操作只允许针对 agent 自己标签的分支。
2. SQL 走 IAM 数据库认证或 Data API，数据库用户只授予需要的表；生产上配 `pg_columnmask`，agent 用户不在豁免角色里。
3. awslabs MCP 加 `--privilege_check enforce`，不开 `--allow_write_query`（只在分支上开）。
4. 开 pgAudit 记录 DDL 和写操作；在 CloudWatch 里对 `AWS-MCP` 命名空间的写调用设告警。
5. 分支 `--ttl-seconds` 设得尽量短，`SecondsUntilAutoPause` 设 300，`MaxCapacity` 设低值控制费用。

**DSQL** 的做法类似：agent 只拿 `dsql:DbConnect`，绑定一个只有 `SELECT`（或只有必要写权限）的自定义角色，不要按文档示例用 `admin`；审计日志至少开 `ddl`、`role`、`write` 三类（官方推荐，见 [DSQL 审计](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/audit-logging.html)）。

和 Supabase、Neon 一样，AWS 的 MCP 文档也把只读拦截定位为纵深防御而不是安全边界。提示注入的 "lethal trifecta"（04 第 4.1 节）在 Aurora 上同样成立：IAM 再细，agent 只要能读不可信内容、又能访问敏感表和外发渠道，就仍有风险。

## 7. pgvector 与全文检索（Aurora PostgreSQL）

- **版本**：pgvector 0.8.2（16.14+ / 17.10+ / 18.4+），更早的小版本是 0.8.0 或 0.8.1，见 [扩展列表](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)。分支要求 PG 17+，所以分支上能用到 0.8.x。
- **全文**：内置 `tsvector`；`pg_trgm` 1.6；`pg_bigm`（二元组索引，常用于中日文模糊检索）；无中文分词器扩展。同一列表。
- **混合检索**：没有官方托管的混合检索函数，要自己用 SQL 合并 pgvector 和 `ts_rank` / `pg_bigm` 的结果（**未查证**是否有 AWS 官方 Aurora 混合检索指南）。
- **embedding 生成**：`aws_bedrock.invoke_model_get_embeddings` 可以在 SQL 里调用 Bedrock 生成 embedding，但逐行同步调用、不支持批量，大批量写入应在库外生成，见 [Aurora ML](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/postgresql-ml.html)。
- **Data groups 预览环境不能用扩展**：Preview 环境不支持任何扩展，也不支持 Bedrock，见 [Preview 环境](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/working-with-the-apg-database-preview-environment.html)。所以目前无法在 data group 里测试 pgvector 记忆（用户指南的 data group 页面没有单独说明，此处按 Preview 环境的通用限制推断）。
- 本仓库没有在 Aurora 上跑实验 3 的中文 RAG 基准，召回率和延迟**未实测**。

## 8. DSQL 对 agent 的限制（2026-12 状态）

| 限制 | 当前状态 | 对 agent 的影响 | 来源 |
|---|---|---|---|
| 扩展（含 pgvector） | 支持的 DDL 中没有 `CREATE EXTENSION` | 记忆 / RAG 的向量部分要放别处 | [支持的 SQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-sql-features.html) |
| PL/pgSQL | **2026-11 起支持**函数、过程、`CALL`、`DO`；不支持 `EXCEPTION` 块、显式游标、`RAISE LOG/DEBUG` | 02 文档和 DSQL 迁移指南里"不支持 PL/pgSQL"的说法已过时 | [What's New](https://aws.amazon.com/about-aws/whats-new/2026/11/aurora-dsql-plpgsql-support/)、[PL/pgSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-plpgsql.html) |
| 触发器 | 不支持，官方建议移到应用层或 EventBridge | agent 写的"建表 + 触发器审计"套路跑不通 | [迁移指南](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html) |
| 临时表、`TRUNCATE` | 不支持，用 CTE 或普通表、`DELETE` 代替 | 同上 | 同上 |
| 单事务写入 | 最多 3,000 行、10 MiB | 批量导入要分批；agent 一次 `UPDATE` 全表会失败 | [配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html) |
| DDL | 与 DML 不能同事务，一个事务只能有 1 条 DDL；索引用 `CREATE INDEX ASYNC` | 迁移脚本要拆开 | [迁移指南](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html) |
| 事务 / 连接时长 | 事务 5 分钟，连接 60 分钟 | 长事务的 agent 循环要重连、拆事务 | [配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html) |
| 隔离与并发 | 固定 Repeatable Read，乐观并发，冲突返回错误需重试 | agent 生成的代码必须带幂等重试 | [迁移指南](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html) |
| 库与对象数量 | 每集群 1 个库，每库 10 个 schema、1,000 张表、每表 24 个索引 | 不适合"一个集群装很多租户 schema" | [配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html) |
| 外键 | 2026-08 起支持 | 以前的"无外键"说法已过时 | [发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html) |
| `CREATE TYPE` | 不支持 | 自定义复合类型要改写 | [数据类型](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-data-types.html) |
| 集群数量 | 每区域默认 20 个单区域、5 个多区域集群（可调） | 模式 D 需要先提配额 | [配额](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html) |

DSQL 迁移指南页面在 2026-12-04 仍写着"支持 SQL 函数但不支持 PL/pgSQL 等过程语言"，与 2026-11 的 What's New 和 PL/pgSQL 页面矛盾，以后两者为准。

## 9. 模式 D 成本示例：每月 1,000 个短命 agent 库

**假设**（与 [04a 第 7 节](04a-neon.md) 相同）：每月 1,000 个 agent 会话，每会话一个独立库或分支；模板约 100 MB；会话实际活跃 30 分钟；会话内新写入约 10 MB；不计出流量。

- **D1**：会话结束即删，库存在约 1 小时。
- **D2**：保留 7 天，平均同时存在约 1,000 × 168 / 730 ≈ 230 个。

单价：Ohio Serverless v2 $0.12/ACU-h（I/O-Optimized $0.16），存储 $0.10/GB-month（I/O-Optimized $0.225），Standard I/O $0.20/百万次；DSQL $8/百万 DPU、$0.33/GB-month、每月免费 100k DPU + 1 GB。来源见第 3 节 C3。

### Aurora PostgreSQL + 分支（预览）

计算：假设分支活跃时平均 0.5 ACU（**假设**，官方没有给出分支运行时的最低容量），活跃 30 分钟 + 最短 5 分钟闲置后暂停 = 35 分钟 × 0.5 ACU ≈ 0.29 ACU-h；1,000 个 ≈ **292 ACU-h**。闲置分支已暂停、不计算费，所以 D2 的计算量和 D1 一样。

| 方案 | 计算 | 存储（分支改动 10 MB） | 其他 | 月合计 |
|---|---|---|---|---|
| D1 每会话一个分支，TTL 1 h（最小值） | 292 × $0.12 ≈ $35.0（I/O-Optimized ≈ $46.7） | 0.01 GB × 1 h × 1,000 ÷ 730 ≈ 0.014 GB-month，不到 $0.01 | 父集群模板 0.1 GB ≈ $0.01–0.02；父集群是否被唤醒**未查证**（若每次唤醒 5 分钟 × 0.5 ACU，约 +$5） | **≈ $35–52** |
| D2 每会话一个分支，TTL 168 h | 同上 ≈ $35.0–46.7 | 0.01 × 168 × 1,000 ÷ 730 ≈ 2.3 GB-month ≈ $0.2–0.5 | 同时约 230 个分支 > 每集群 50 个，需要至少 5 个父集群（各放一份模板） | **≈ $35–53** |

I/O 没有算进去：如果分支按 Standard 计 I/O，每会话每 10 万次 I/O 会多出 $20/月，是否计 I/O **未查证**。另外 2,000 个/账户的上限如果是累计值，每月 1,000 个分支两个月就会用完（**未查证**）。只有 3 个区域可用。

### Aurora PostgreSQL（仅 GA）

每会话从模板集群做一个 fast clone 并加一个 Serverless v2 实例：计算和上表同量级（约 $35）；D2 存储按每个克隆只算改动页，约 $0.2。真正的问题不是钱：每个源最多 15 个 CoW 克隆，之后变全量拷贝；每区域默认 40 个集群，D2 同时 230 个要提配额；克隆和实例创建耗时**未查证**（分钟级）。见 [Aurora 克隆](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Managing.Clone.html) 和 [配额](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/CHAP_quotas.html)。

### Aurora DSQL

DSQL 没有克隆，每个会话要建空集群并重新导入 100 MB 模板（受单事务 3,000 行限制，要分批）。导入加会话工作量要多少 DPU 没有官方换算，给两个假设：低 1,000 DPU / 会话，高 20,000 DPU / 会话（官方基准里 100k DPU 约等于 70 万个 TPC-C 事务，见 [DSQL 定价](https://aws.amazon.com/rds/aurora/dsql/pricing/)）。

| 方案 | DPU | 存储 | 月合计 |
|---|---|---|---|
| D1 低 | 1M − 0.1M 免费 = 0.9M × $8 ≈ $7.2 | 0.11 GB × 1 h × 1,000 ÷ 730 ≈ 0.15 GB-month，在 1 GB 免费额度内 | **≈ $7** |
| D1 高 | 19.9M × $8 ≈ $159 | 同上 | **≈ $159** |
| D2 低 | ≈ $7.2 | 0.11 × 168 × 1,000 ÷ 730 ≈ 25 GB-month，扣 1 GB 后 × $0.33 ≈ $8.0 | **≈ $15** |
| D2 高 | ≈ $159 | ≈ $8.0 | **≈ $167** |

D2 同时约 230 个集群，超过默认 20 个的配额，要先申请提高。实际 DPU 可以用 DSQL Playground 的 Cost Estimator 估算（[发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)），本文**未实测**。

### 对比

| | D1（1 小时） | D2（保留 7 天） | 开库要等多久 | 是否带模板数据 | 主要上限 |
|---|---|---|---|---|---|
| Aurora PostgreSQL 分支（预览） | ≈ $35–52 | ≈ $35–53 | **未查证** | 是（CoW） | 50 个/集群、2,000 个/账户、3 个区域、TTL ≥ 1 h |
| Aurora PostgreSQL clone（GA） | ≈ $35 | ≈ $35 | 分钟级（**未查证**） | 是（CoW，前 15 个） | 40 个集群/区域 |
| Aurora DSQL | ≈ $7–159 | ≈ $15–167 | 秒级 | 否，要导入 | 20 个集群/区域 |
| Neon Launch / Scale（04a） | ≈ $16–18 | ≈ $24–41（按项目）/ $361（按分支） | 官方称秒级 | 是（CoW） | API 700 次/分钟 |
| Supabase Pro（04a） | ≈ $38 | ≈ $2,283 | 分钟级 | 否，要 seed | 按实例小时计费 |
| TiDB Cloud Starter（04b，保留 24 小时） | ≈ $12（另一套假设） | — | 秒级 | 是（分支） | — |

解读：

- Aurora 分支的计算价（$0.12/ACU-h × 0.5 ACU ≈ $0.06/小时）比 Neon Launch 最小规格（$0.106/CU-h × 0.25 CU ≈ $0.027/小时）高一倍多，所以 D1 贵一倍左右；但闲置分支不收计算费，D2 不会像 Supabase 那样涨到上千美元。
- DSQL 的成本完全取决于 DPU，跨度大；它不能直接给每个会话一份带数据的副本，模板导入本身也要花 DPU。
- 对模式 D，Aurora 和 DSQL 的瓶颈都是配额和速度，不是单价。

## 10. 结论（按 agent 模式）

判断以 GA 功能为准，预览功能单独注明。

| Agent 模式 | Aurora PostgreSQL | Aurora DSQL | Supabase（04） | Neon（04a） |
|---|---|---|---|---|
| A. 编码 Agent 开发应用 | **部分是（GA）**：优势是托管 AWS MCP + 完整 RDS API、IAM 和审计；阻碍是 GA 只有 fast clone，要分两步建集群和实例、没有 TTL。预览的 database branching 能补上，含预览为"是" | **部分是**：优势是秒级空库、`dsql_lint` 帮 agent 适配方言；阻碍是没有分支也没有克隆，只能在空库上试，触发器、临时表、扩展都不支持 | 是 | 是 |
| B. AI App Builder 替用户托管后端 | **部分是**：只有数据库，每用户一个集群受配额和最低容量限制；data groups 是方向但还只在 Preview 环境 | **部分是**：每用户一个集群、闲置归零，v0 / Vercel Marketplace 可一键开通（[发布说明](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html)）；但每区域默认 20 个集群，没有 Auth / Storage | 是（事实标准） | 是 |
| C. 生产 Agent 的记忆 / RAG / 工作流状态 | **是**：pgvector + 全文 + 事务 + IAM + 审计 + 跨 AZ 存储；队列、定时、实时推送要靠其他 AWS 服务 | **部分是**：适合多区域强一致的状态和事务日志，向量要放别处 | 大体是 | 大体是 |
| D. 每会话一个临时库（成百上千） | **弱（GA）**：fast clone 带数据，但每源 15 个 CoW、每区域默认 40 个集群、建库耗时未查证；预览分支便宜且带数据，但 50 个/集群、3 个区域、TTL ≥ 1 h | **部分是**：优势是闲置归零、秒级建集群；阻碍是不带数据要重新导入模板、默认 20 个集群/区域 | 否 / 弱 | 是 |
| 自主 Agent 带写权限直连生产 | **否** | **否** | 否 | 否 |

Aurora PostgreSQL 按同一标准得主分 24/30（含预览 25/30），与 Neon（24/30）持平，比 Supabase（23/30）高 1 分。分数集中在权限和审计，这正是企业让 agent 碰真实数据前最在意的两项。它弱在"平台感"：没有一套给 agent 用的全栈后端，GA 只有要分两步建集群和实例的 fast clone，海量短命库也不是它的设计目标。DSQL 主分 18/30（原 19/30，C2 因为没有分支和克隆降到 1 分），适合当 agent 系统里的事务状态库，不适合当记忆 / RAG 库。所有分数都只依据厂商文档，本仓库没有在 Aurora 或 DSQL 上实测。Supabase、Neon、TiDB Cloud 的分数以各自文档的最新版本为准。

## 11. 什么时候选 Aurora PostgreSQL、DSQL、Supabase 或 Neon

- **生产库已经在 Aurora PostgreSQL 上，想让编码 agent 在真实但脱敏的数据上试迁移** → 选 **Aurora PostgreSQL database branching**。前提是 PG 17+、在 Ohio / Frankfurt / Mumbai，并先在生产上配好 `pg_columnmask` 和标签化 IAM。预览期不要依赖它做发布门禁的唯一环节。
- **企业要求 agent 的每次数据访问都有 IAM 身份、CloudTrail 和 SQL 审计** → 选 **Aurora PostgreSQL**（pgAudit、Activity Streams、`AWS-MCP` 指标）或 **DSQL**（审计日志到 S3）。
- **agent 的记忆 / RAG 要和业务数据放在一起，并且部署在 AWS VPC 内** → 选 **Aurora PostgreSQL + pgvector**；中文全文先实测 `pg_bigm`。
- **agent 工作流需要多区域 active-active、强一致的状态存储，数据模型简单、没有向量** → 选 **Aurora DSQL**，代码里要处理乐观并发重试和 3,000 行事务上限。
- **每个 agent 会话一个带数据的临时库，数量上千，要秒级** → 选 **Neon**（或 TiDB Cloud Zero / Starter）。Aurora 分支的上限和区域目前不够。
- **做 AI App Builder，需要 DB + Auth + Storage + Functions + Realtime 一整套** → 选 **Supabase**（或 Neon）。在 AWS 上用 Aurora 拼出同等能力的工作量见 [02](02-vs-aws.md)。
- **多租户 SaaS 想在一个集群里装很多租户并保留单租户恢复和密钥** → 关注 **Aurora data groups**，现在只能在 Preview 环境做实验（60 天后删除）。
- **无论选谁**：agent 不碰生产数据或只读；凭证最小化并会过期；保留人工审批；迁移在分支或副本上验证后再由流水线上线。

## 参考资料

AWS 公告与博客：

- [AWS helps agents do more with your data（AWS News Blog，re:Invent 2026）](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/)
- [What's New：database branching for Aurora PostgreSQL（Preview）](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-branching-preview/)
- [What's New：data groups for Amazon Aurora（Preview）](https://aws.amazon.com/about-aws/whats-new/2026/12/amazon-aurora-data-groups/)
- [What's New：database cluster groups for Aurora MySQL（Preview）](https://aws.amazon.com/about-aws/whats-new/2026/12/announcing-database-cluster-groups-amazon-aurora-mysql-preview/)
- [What's New：Aurora PostgreSQL integration with S3 Tables（Preview）](https://aws.amazon.com/about-aws/whats-new/2026/12/aurora-postgresql-s3-tables-preview/)
- [The AWS MCP Server is now generally available](https://aws.amazon.com/blogs/aws/the-aws-mcp-server-is-now-generally-available/)
- [What's New：Aurora DSQL PL/pgSQL support（2026-11）](https://aws.amazon.com/about-aws/whats-new/2026/11/aurora-dsql-plpgsql-support/)
- [What's New：Aurora DSQL CDC GA（2026-07）](https://aws.amazon.com/about-aws/whats-new/2026/07/amazon-aurora-dsql-cdc-ga/)
- [Introducing database branching for Amazon Aurora PostgreSQL（AWS Builder Center，AWS 员工撰写）](https://builder.aws.com/content/3MISi36HkFzQjTRWcLL8kPvDAOf/introducing-database-branching-for-amazon-aurora-postgresql)

Aurora 用户指南：

- [Using database branches](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching.html) · [How branches work](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-how-it-works.html) · [Getting started](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-getting-started.html) · [IAM](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-iam.html) · [Clones vs Blue/Green vs branches](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-choosing.html) · [Limitations and quotas](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-branching-limitations.html)
- [Working with Aurora data groups](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups.html) · [Overview](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-overview.html) · [Requirements and considerations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-reqs-limits.html) · [Managing roles](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-users.html) · [Encrypting](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-data-groups-encrypting.html)
- [Working with the database preview environment](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/working-with-the-apg-database-preview-environment.html)
- [Amazon Aurora storage](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Overview.StorageReliability.html) · [Cloning a volume](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.Managing.Clone.html) · [Serverless v2 auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html) · [Quotas](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/CHAP_Limits.html)
- [RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html) · [IAM database authentication](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/UsingWithRDS.IAMDBAuth.html) · [Dynamic masking（pg_columnmask）](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.Security.DynamicMasking.html)
- [Database Activity Streams](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/DBActivityStreams.html) · [CloudWatch Database Insights](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/USER_DatabaseInsights.html)
- [Aurora ML with Aurora PostgreSQL（Bedrock）](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/postgresql-ml.html) · [Aurora zero-ETL integrations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/zero-etl.html) · [Glue Data Catalog metadata](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Aurora.GlueDataCatalog.html)
- [Aurora PostgreSQL extensions](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)
- [Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/)（数字经 AWS Price List API 读取）

Aurora DSQL 用户指南与定价：

- [What is Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/what-is-aurora-dsql.html) · [Release notes](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/release-notes.html) · [Considerations](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/considerations.html)
- [Migrating from PostgreSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html) · [Supported SQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-sql-features.html) · [Supported data types](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-supported-data-types.html) · [PL/pgSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-plpgsql.html)
- [Quotas and limits](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/CHAP_quotas.html) · [Authentication and authorization](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/authentication-authorization.html) · [Audit logging](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/audit-logging.html)
- [AWS Labs Aurora DSQL MCP Server](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/SECTION_aurora-dsql-mcp-server.html)
- [Aurora DSQL pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/)

MCP 源码：

- [awslabs/mcp：postgres-mcp-server](https://github.com/awslabs/mcp/tree/main/src/postgres-mcp-server)

第三方（未经 AWS 确认）：

- [Mastra: Aurora DSQL storage reference](https://mastra.ai/reference/storage/dsql)（DSQL 不支持扩展）
- [Classmethod: DSQL RLS 未支持（2026-01）](https://dev.classmethod.jp/articles/dsql-rls-unsupport/)

本仓库：

- [04 Supabase 是不是 Agent Ready](04-agent-ready.md) · [04a Neon](04a-neon.md) · [04b TiDB Cloud](04b-tidb-cloud.md) · [02 Supabase vs AWS](02-vs-aws.md)
