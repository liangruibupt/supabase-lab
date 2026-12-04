# Supabase 概览：架构、模块、定价、常见坑

> 最后查证日期: 2026-12-03
>
> 价格、配额、功能状态变化很快，以文中链接的官方页面为准。下文对官方资料做了改写和归纳，不是原文翻译。

## 1. 一句话定位

Supabase 是一个以 **Postgres 为核心**的开源后端平台（官方自称 "Postgres development platform"）。每个项目是一个独立的 Postgres 数据库，外加一组围绕它的服务：自动生成的 REST/GraphQL API、Auth、Realtime、Storage、Edge Functions、连接池和 Web 控制台 Studio。它常被拿来当 Firebase 的开源替代，但官方明确说自己不是 Firebase 的 1:1 复刻：底层用的是关系型 Postgres，不是 NoSQL，而且尽量复用现有开源工具而不是自研（[Architecture](https://supabase.com/docs/guides/getting-started/architecture)）。

几个关键设计原则（[Architecture › Product principles](https://supabase.com/docs/guides/getting-started/architecture)）：

- **不抽象 Postgres**：你拿到的是带完整权限的 Postgres，可以直接用 psql、Prisma、Drizzle 等任何客户端连接。
- **每个组件可单独使用**：检验标准是"只靠一个 Postgres 能不能跑起来"。
- **可移植**：云版与自托管版兼容，用 `pg_dump`、CSV 等标准格式迁入迁出。
- **不维护 Postgres 私有分叉**，缺的能力尽量推动上游。

## 2. 发展历程

| 时间 | 事件 | 来源 |
|---|---|---|
| 2020 | Paul Copplestone（CEO）与 Ant Wilson（CTO）创立，参加 Y Combinator | [YC 公司页](https://www.ycombinator.com/companies/supabase)、[TechCrunch](https://techcrunch.com/2025/10/03/supabase-nabs-5b-valuation-four-months-after-hitting-2b/) |
| 2024-04-15 | 平台宣布 GA；Branching 公开可用；收购 OrioleDB 团队；AWS Marketplace 上架；Swift SDK 转为官方支持 | [Supabase GA](https://supabase.com/ga) |
| 2025-04 | Series D，$200M，投后估值 $2B | [TechCrunch](https://techcrunch.com/2025/04/22/vibe-coding-helps-supabase-nab-200m-at-2b-valuation-just-seven-months-after-its-last-raise/) |
| 2025-10 | 估值 $5B | [TechCrunch](https://techcrunch.com/2025/10/03/supabase-nabs-5b-valuation-four-months-after-hitting-2b/) |
| 2026-06 | Series F，$500M，投前估值 $10B，GIC 领投；同时发布开源的 **Multigres v0.1 alpha**（Postgres 高可用/后续水平扩展层）。官方称约 1000 万开发者在用，新建数据库中超过 60% 由 AI 工具创建 | [Supabase Series F](https://supabase.com/blog/series-f) |
| 2026-10-02 | 宣布收购 **Turso**（用 Rust 重写 SQLite、单机可托管海量小库），面向"每个 Agent 一个数据库"的场景；Turso 继续运营。同日公布 GIC 领投的 $150M 新融资 | [Supabase is acquiring Turso](https://supabase.com/blog/supabase-is-acquiring-turso)、[PR Newswire 新闻稿](https://www.morningstar.com/news/pr-newswire/20261002ne62458/supabase-announces-150m-in-new-funding-and-turso-acquisition) |

截至查证日，主仓库 [supabase/supabase](https://github.com/supabase/supabase) 约 11.6 万 star，Apache-2.0 许可（通过 GitHub API 读取）。托管平台使用的 Postgres 镜像已到 17.x（[supabase/postgres releases](https://github.com/supabase/postgres/releases)）。

近两年的叙事重心明显转向 **AI / Agent 基础设施**：官方 MCP Server、Agent Skills、Vector Buckets、Turso 收购都在这条线上。这部分在 [04-agent-ready.md](04-agent-ready.md) 展开。

## 3. 架构

官方架构图里，一个 API 网关挡在所有 HTTP 服务前面，各服务都连向同一个 Postgres 实例（[Architecture](https://supabase.com/docs/guides/getting-started/architecture)、[Self-Hosting with Docker › Architecture](https://supabase.com/docs/guides/self-hosting/docker#architecture)）。

> **关于 Kong**：早期资料和很多第三方文章写的网关是 Kong。截至查证日，官方架构文档写的网关是 **Envoy**，自托管 Docker 默认也是 Envoy，Kong 只作为可选 override 保留（[Self-Hosting with Docker](https://supabase.com/docs/guides/self-hosting/docker#architecture)）。

```mermaid
flowchart TB
    subgraph Clients["客户端"]
        Web["Web / 移动端<br/>supabase-js 等 SDK"]
        Server["后端服务 / Serverless"]
        Agent["AI 工具 / Agent<br/>（MCP）"]
    end

    subgraph Edge["接入层"]
        GW["API 网关<br/>Envoy（自托管可选 Kong）"]
        CDN["Smart CDN<br/>（Storage 缓存）"]
        LB["API 负载均衡<br/>（有只读副本时）"]
    end

    subgraph Services["服务层（各自独立进程）"]
        REST["PostgREST<br/>/rest/v1"]
        GQL["pg_graphql<br/>/graphql/v1"]
        Auth["Auth（GoTrue 分叉）<br/>/auth/v1"]
        RT["Realtime（Elixir）<br/>/realtime/v1"]
        ST["Storage API<br/>/storage/v1"]
        IMG["imgproxy<br/>图片变换"]
        FN["Edge Functions<br/>Edge Runtime（Deno）"]
        META["postgres-meta"]
        Studio["Studio 控制台"]
    end

    subgraph Pooling["连接池"]
        SV["Supavisor<br/>共享池，多租户，IPv4"]
        PGB["PgBouncer<br/>专用池（Pro+）"]
    end

    subgraph DB["Postgres（每项目一个主库）"]
        PG[("Postgres 17<br/>RLS / Roles")]
        EXT["扩展：pgvector · pg_cron（Cron）<br/>pgmq（Queues）· pg_net · Vault · Wrappers"]
        RR[("只读副本<br/>可跨区域")]
    end

    subgraph Obj["对象存储"]
        S3["S3 兼容后端<br/>Files / Analytics(Iceberg) / Vector 桶"]
    end

    Web --> GW
    Web --> CDN --> ST
    Server --> GW
    Server --> SV
    Server --> PGB
    Agent --> MCP["Supabase MCP Server"] --> GW

    GW --> REST & Auth & RT & ST & FN & Studio
    Web -.-> LB
    LB -. "GET 就近路由" .-> RR
    LB -. "写请求" .-> REST
    REST --> GQL
    REST --> PG
    GQL --> PG
    Auth --> PG
    RT --> PG
    ST --> PG
    ST --> S3
    ST --> IMG
    FN --> SV
    Studio --> META --> PG
    SV --> PG
    PGB --> PG
    PG --> EXT
    PG -- 异步复制 --> RR
```

要点：

- **安全边界在 Postgres 里**。PostgREST、GraphQL、Storage、Realtime 都把请求映射成 Postgres 角色（`anon` / `authenticated` / `service_role`）再执行，访问控制靠 GRANT + RLS，而不是靠每个服务自己写一套 ACL（[API keys](https://supabase.com/docs/guides/api/api-keys)）。
- **很多"产品"其实是 Postgres 扩展**：Cron = `pg_cron`，Queues = `pgmq`，向量 = `pgvector`，GraphQL = `pg_graphql`。所以它们和数据库共享算力与连接数。
- 托管平台全部跑在 **AWS** 上（见第 6 节）。

## 4. 各模块：是什么、怎么用、限制

### 4.1 Database（Postgres）

- **是什么**：每个项目一个专属 Postgres，完整权限，支持扩展。
- **怎么连**：官方按运行环境推荐不同连接方式（[Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres)）：

| 场景 | 推荐方式 | 端口 | 网络 |
|---|---|---|---|
| 前端 | Data API（REST/GraphQL）+ RLS | 443 | — |
| Serverless / Edge 函数 | 共享池 Supavisor，transaction 模式 | 6543 | 仅 IPv4 |
| 常驻后端（有 IPv6 或买了 IPv4 add-on） | 直连 | 5432 | IPv6（或 IPv4 add-on） |
| 常驻后端（只有 IPv4） | 共享池，session 模式 | 5432 | 仅 IPv4 |
| 高负载（Pro 及以上） | 专用池 PgBouncer（只支持 transaction 模式） | 6543 | IPv6（或 IPv4 add-on） |
| 迁移、`pg_dump`、复制 | 直连 | 5432 | 同上 |

- **限制**：
  - 直连默认只有 **IPv6**；IPv4 需要付费 add-on，而且开启后是把 AAAA 记录换成 A 记录，不是双栈。
  - 共享池 transaction 模式**不支持 prepared statement 和 pipelining**，也会丢失 `SET`、advisory lock、`LISTEN/NOTIFY`、临时表等会话状态。官方特别提醒 `postgres.js` 默认开启 pipelining，配合 transaction 模式可能挂起或返回错位结果。
  - 连接数随算力规格变化（见第 5.2 节表格）。Serverless 场景下官方建议应用侧连接池设为 1、模块级复用客户端。

### 4.2 Data API：PostgREST 与 pg_graphql

- **是什么**：[PostgREST](https://postgrest.org/)（Haskell）把数据库 schema 直接暴露为 REST API；[pg_graphql](https://supabase.com/docs/guides/graphql) 扩展把 schema 反射成 GraphQL，端点 `/graphql/v1`，单次往返解析。
- **怎么用**：SDK 调 `supabase.from('table').select()`，或直接 HTTP 带 `apikey` 头。
- **限制 / 注意**：
  - `public` schema 的新表**默认对 `anon`、`authenticated` 授予增删改查权限**，所以新表一建就能通过 API 访问到（RLS 决定能看到哪些行）。可在 Data API 设置里关掉 "Automatically expose new tables"。官方已宣布要把平台默认改成"显式开放"（[Securing your API](https://supabase.com/docs/guides/api/securing-your-api)、[讨论 #45329](https://github.com/orgs/supabase/discussions/45329)）。
    - **实测（实验 1）**：官方时间表见 [changelog](https://supabase.com/changelog/45329-breaking-change-tables-not-exposed-to-data-and-graphql-api-automatically)（5-30 起新项目默认、10-30 起所有项目）。但 2026-12-03 新建的测试项目里，`postgres` 在 `public` 的默认权限仍给 `anon`/`authenticated`/`service_role` 全部表权限，新表一建就可被 API 访问（原因未查证，可能是建项目时勾选了自动暴露）。不要依赖平台默认，自己查 `pg_default_acl`。见 [实验 1](../experiments/01-rls-baseline/README.md#t2新表的-rls-和-grant)。
  - pg_graphql 1.6.0 起默认关闭 introspection，需要按 schema 手动开启（[GraphQL](https://supabase.com/docs/guides/graphql)）。
  - 只读副本只接受 REST 的 `GET` 请求（[Read Replicas](https://supabase.com/docs/guides/platform/read-replicas)）。

### 4.3 Auth

- **是什么**：基于 JWT 的用户与令牌服务，源自 Netlify 的 GoTrue，Supabase 维护的分叉仓库现名 [supabase/auth](https://github.com/supabase/auth)（Go）。用户数据存在项目自己的 `auth` schema 里。
- **能力**（[Pricing › Auth](https://supabase.com/pricing)）：邮箱/密码、Magic Link、OTP、社交 OAuth、匿名登录、MFA（TOTP 免费；短信 MFA 为付费 add-on）、SAML SSO（付费）、**OAuth 2.1 Server**（所有套餐）、Auth Hooks、第三方 Auth（如 Clerk、Auth0 等签发的 JWT）。
- **配额**：Free 5 万 MAU，Pro/Team 含 10 万 MAU，超出 $0.00325/MAU。
- **限制**：泄露密码检测、单会话、会话超时需 Pro 及以上；Free 计划自带邮件发送有严格频率限制，生产需配置自定义 SMTP（[Pricing](https://supabase.com/pricing) 列出 Custom SMTP 全套餐可用；具体频率数字未在本次查证）。

### 4.4 Realtime

- **是什么**：Elixir 写的 WebSocket 服务，提供三类能力：**Broadcast**（客户端间消息）、**Presence**（在线状态）、**Postgres Changes**（监听表变更）（[Architecture](https://supabase.com/docs/guides/getting-started/architecture)）。
- **限制**（[Realtime Limits](https://supabase.com/docs/guides/realtime/limits)）：

| | Free | Pro | Pro（关闭 spend cap）/ Team |
|---|---|---|---|
| 并发连接 | 200 | 500 | 10,000 |
| 每秒消息 | 100 | 500 | 2,500 |
| Broadcast 负载 | 256 KB | 3,000 KB | 3,000 KB |
| Postgres Changes 负载 | 1,024 KB | 1,024 KB | 1,024 KB |

  - 计费：Free 含 200 峰值并发、200 万条/月消息；Pro 含 500 并发、500 万条/月，超出 $10/千并发、$2.5/百万条（[Pricing](https://supabase.com/pricing)）。
  - Postgres Changes 超过负载上限时，只保留不超过 64 字节的字段。
  - 仅用 publishable key 的公开连接最长 24 小时，除非升级为用户级认证（[API keys › Known limitations](https://supabase.com/docs/guides/api/api-keys#known-limitations)）。
  - Postgres Changes 走数据库复制流，大量订阅会给主库加压；高吞吐场景官方更推荐 Broadcast（此为常见实践，本次未逐字查证官方原文）。

### 4.5 Storage

- **是什么**：S3 兼容的对象存储服务，元数据和权限放在 Postgres，用 RLS 控制访问（[Storage](https://supabase.com/docs/guides/storage)）。
- **协议**：S3 协议、REST API、TUS 断点续传；签名 URL；内置图片变换（imgproxy）；全球 CDN（官方称 285+ 城市）。
- **三种桶**：
  - **Files buckets**：常规文件。
  - **Analytics buckets**：Apache Iceberg 表，可在 Postgres 里用外部表查询。
  - **Vector buckets**：存 embedding 并做相似度搜索。官方标注为早期阶段，可能有破坏性变更（[Vector Buckets](https://supabase.com/docs/guides/storage/vector/introduction)）。
- **配额**：Free 1 GB、单文件 50 MB；Pro 含 100 GB（超出 $0.0213/GB），单文件最高 500 GB；图片变换 Pro 含 100 张原图，之后 $5/千张（[Pricing](https://supabase.com/pricing)）。

### 4.6 Edge Functions

- **是什么**：基于 Deno 的开源 [Edge Runtime](https://github.com/supabase/edge-runtime)，跑 TypeScript/JavaScript/WASM，全球分布执行。
- **限制**（[Edge Functions limits](https://supabase.com/docs/guides/functions/limits)）：

| 项目 | 限制 |
|---|---|
| 内存 | 256 MB |
| 墙钟时长（worker 存活） | Free 150 s，付费 400 s |
| CPU 时间 | 每 worker 2 s（不含异步 I/O 等待） |
| 请求空闲超时 | 150 s，超时返回 504 |
| 函数包大小 | CLI 本地打包 20 MB；服务端打包 5 MB |
| 函数数量 | Free 100 / Pro 1,000 / Team 2,000 |
| Secrets | 每项目 100 个，单个 ≤ 48 KiB |

  - 不能连 25、587 端口（不能直接发 SMTP）；不支持 Web Worker / Node `vm`；依赖多线程的 Node 库（如 sharp）不可用；不绑自定义域名时，返回 `text/html` 会被改写成 `text/plain`。
  - 计费：Free 50 万次/月，Pro 含 200 万次，超出 $2/百万次（[Pricing](https://supabase.com/pricing)）。
  - 新版 API key 不是 JWT，平台的 `verify_jwt` 检查**不能**单独完成鉴权，官方要求用 `@supabase/server` SDK 在代码里校验（[API keys](https://supabase.com/docs/guides/api/api-keys#known-limitations)）。

### 4.7 Supavisor 与 PgBouncer（连接池）

- **Supavisor**：Supabase 自研的 Elixir 多租户连接池，所有项目都有，只走 IPv4；session 模式 5432，transaction 模式 6543（[Connection pooling and limits](https://supabase.com/docs/guides/database/connecting-to-postgres/pooling-and-limits)）。
- **专用 PgBouncer**：Pro 及以上，与数据库同机，延迟更低但占用项目算力；只支持 transaction 模式，PgBouncer 1.21+ 支持 prepared statement。
- 两个池读取同一个 pool size 设置但各自独立生效；同时使用两者会更容易打满小规格实例的最大连接数。

### 4.8 Studio 与 postgres-meta

- **Studio**：开源 Web 控制台（TypeScript，位于主仓库 `apps/studio`），提供表编辑器、SQL 编辑器、RLS 策略编辑、日志、Advisors（安全/性能建议）等。
- **postgres-meta**：Studio 背后用来读写库结构的 REST 服务（[Architecture](https://supabase.com/docs/guides/getting-started/architecture)）。
- 自托管时 Studio 只支持单项目、无多组织（[Self-Hosting](https://supabase.com/docs/guides/self-hosting#how-self-hosted-supabase-differs)）。

### 4.9 AI 与向量

- **pgvector**：在 Postgres 里存向量列、建索引，支持语义搜索、关键词搜索、混合搜索；官方提供 Python 客户端 `vecs`，并给出 OpenAI、Hugging Face、LangChain、LlamaIndex、Amazon Bedrock 等集成示例（[AI & Vectors](https://supabase.com/docs/guides/ai)）。GA 时官方称 15% 的新项目使用 pgvector（[Supabase GA](https://supabase.com/ga)）。
- **Vector buckets**：见 4.5。官方建议：要低延迟、面向用户的检索用 pgvector；大规模、对速度不敏感的后台处理用 Vector buckets。
- **MCP Server**：托管端点 `https://mcp.supabase.com/mcp`，支持 Claude Code、Codex、Gemini CLI、Copilot 等，可用 `project_ref`、`read_only=true`、`features` 参数限定范围；官方文档开头就提示连接 LLM 有安全风险（[Supabase MCP Server](https://supabase.com/docs/guides/getting-started/mcp)）。

### 4.10 Cron 与 Queues

两者都已有正式文档页，且未标 beta（[Cron](https://supabase.com/docs/guides/cron)、[Queues](https://supabase.com/docs/guides/queues)）。

- **Cron**：基于 `pg_cron`，任务存在 `cron.job`，运行记录在 `cron.job_run_details`；可跑 SQL、数据库函数，或发 HTTP 请求（比如调 Edge Function）；最小粒度到秒。官方建议同时运行不超过 8 个任务、单任务不超过 10 分钟。
- **Queues**：基于 `pgmq`，消息持久化在 Postgres，保证投递，可见性窗口内恰好一次交付，可归档，可用 RLS 控制客户端消费权限。
- 注意：这两者都占用主库的 CPU 和连接，不是独立托管的队列/调度服务。

### 4.11 Branching

- **是什么**：为每个 PR（或手动）创建独立的 Supabase 环境，有自己的实例和 API 凭据（[Branching](https://supabase.com/docs/guides/deployment/branching)）。
- **两类分支**：Preview 分支（PR 合并或关闭时自动删除）；Persistent 分支（长期存在，适合 staging/QA）。
- **工作方式**：复制基础项目的配置和已部署的 Edge Functions；**schema 不直接克隆**，而是从仓库里的 migrations（GitHub 集成）或基础项目的迁移历史（Dashboard 创建）重建；**默认不带数据**，需要 seed 文件或在 Dashboard 选 "Include data"。OAuth secret、SMTP 密码等会被替换成占位值。
- 合并时按 Clone → Pull → Health → Configure → Migrate → Seed → Deploy 的 DAG 部署到生产。
- **价格**：Pro 及以上，$0.01344/分支/小时（约 $9.8/月，按 730 小时折算）（[Pricing](https://supabase.com/pricing)）。

### 4.12 Read Replicas

- **是什么**：异步复制的只读副本，可以放在其他区域；每个副本有独立的数据库端点、API 端点和共享池（[Read Replicas](https://supabase.com/docs/guides/platform/read-replicas)）。
- **路由**：有副本时会多一个 API 负载均衡端点，2025-04-04 起改为按地理就近路由 `GET` 请求；非 `GET` 自动发往主库。Auth 请求始终由主库处理；Auth、Storage、Realtime 暂不能读副本。使用自定义域名时不经过负载均衡。
- **计费**（[Manage Read Replica usage](https://supabase.com/docs/guides/platform/manage-your-usage/read-replicas)）：副本与主库**同算力规格**，按小时计费；磁盘按主库的 1.25 倍计（留给 WAL）；继承主库额外购买的 IOPS/吞吐/IPv4；**不受 spend cap 约束**，也不能抵扣 compute credits。
- 官方建议：CPU 持续超过 70%、查询已优化、读占比 80%+ 时再考虑副本；否则先升规格。
- 选"General region"（如 "Americas"）创建的项目暂不支持副本（[Regions](https://supabase.com/docs/guides/platform/regions)）。

### 4.13 其他值得知道的

- **Database Pipelines / ETL**：把数据从 Postgres 复制到外部目标，按管道小时 + 处理量计费（$0.053/管道/小时，持续复制 $3/GB，初始同步 $0.60/GB），Pro 及以上（[Pricing](https://supabase.com/pricing)）。细节文档本次未逐页查证。
- **OrioleDB**：Supabase 收购的 Postgres 新存储引擎，目标解决膨胀等问题，Series F 公告称目标是今年达到生产可用（[Series F](https://supabase.com/blog/series-f)）。查证日时是否已 GA：未查证。
- **Multigres**：v0.1 alpha，开源，尚非生产可用，出 alpha 后上平台（同上）。

## 5. 定价（截至 2026-12-03）

来源：[Supabase Pricing](https://supabase.com/pricing)。计费以**组织（organization）**为单位：组织订阅一个套餐，组织下每个项目各自跑在独立算力实例上，**算力按项目单独计费**。

### 5.1 套餐

| 项目 | Free | Pro | Team | Enterprise |
|---|---|---|---|---|
| 月费 | $0 | 起 $25 | 起 $599 | 定制 |
| 活跃项目 | 2 个 | 不限（每项目另付算力） | 同 Pro | 定制 |
| 数据库容量 | 500 MB（共享 CPU，500 MB RAM） | 每项目含 8 GB 磁盘，超出 $0.125/GB | 同 Pro | 定制 |
| MAU | 5 万 | 10 万，超出 $0.00325/MAU | 同 Pro | 定制 |
| 出口流量（egress） | 5 GB + 5 GB 缓存 | 250 GB（超出 $0.09/GB）+ 250 GB 缓存（超出 $0.03/GB） | 同 Pro | 定制 |
| 文件存储 | 1 GB | 100 GB，超出 $0.0213/GB | 同 Pro | 定制 |
| 自动备份 | 无 | 每日，保留 7 天 | 每日，保留 14 天 | 定制 |
| 日志保留 | 1 天 | 7 天 | 28 天 | 90 天 |
| 闲置暂停 | **7 天无活动即暂停** | 不暂停 | 不暂停 | 不暂停 |
| 合规 | — | — | SOC2、ISO 27001；HIPAA 付费 add-on | 同 Team |
| AWS PrivateLink | — | — | 支持 | 支持 |
| 支持 | 社区 | 邮件 | 优先邮件 + SLA | 7×24、TAM、Uptime SLA |

- Pro 和 Team 每月含 **$10 compute credits**，正好抵一个 Micro 实例。官方示例：Pro 组织下 2 个 Micro 项目 = $25 + $10 + $10 − $10 = **$35/月**。
- **Spend cap** 在 Pro 上默认开启，超出配额的用量会被限制而不是计费；关掉后才是按量付费。只读副本等部分项目不受 spend cap 约束。
- 可以通过 **AWS Marketplace** 购买 Pro/Team，计入 AWS 承诺消费（PPA/EDP），但此时不能用 spend cap（[Pricing FAQ](https://supabase.com/pricing)、[Marketplace listing](https://aws.amazon.com/marketplace/pp/prodview-zjciuce2qsb3q)）。

### 5.2 算力规格（Compute add-ons）

按小时计费，每个项目一个实例（[Pricing › Compute](https://supabase.com/pricing)）：

| 规格 | $/月 | CPU | 内存 | 直连上限 | 连接池上限 |
|---|---|---|---|---|---|
| Micro | 10 | 共享 | 1 GB | 60 | 200 |
| Small | 15 | 共享 | 2 GB | 90 | 400 |
| Medium | 60 | 共享 | 4 GB | 120 | 600 |
| Large | 110 | 2 vCPU 独占 | 8 GB | 160 | 800 |
| XL | 210 | 4 vCPU 独占 | 16 GB | 240 | 1,000 |
| 2XL | 410 | 8 vCPU 独占 | 32 GB | 380 | 1,500 |
| 4XL | 960 | 16 vCPU 独占 | 64 GB | 480 | 3,000 |
| 8XL | 1,870 | 32 vCPU 独占 | 128 GB | 490 | 6,000 |
| 12XL | 2,800 | 48 vCPU 独占 | 192 GB | 500 | 9,000 |
| 16XL | 3,730 | 64 vCPU 独占 | 256 GB | 500 | 12,000 |
| >16XL | 联系销售 | 定制 | 定制 | 定制 | 定制 |

> 实测（实验 4）：在 Free 项目上（文档对应 Nano，连接数与 Micro 相同）验证了 `max_connections=60`、共享池客户端上限 200（第 201 个报 `EMAXCONN`）、session 模式上限 = pool size 15（第 16 个报 `EMAXCONNSESSION`）。平台服务自己占约 10–12 个连接，另有 3 个 superuser 保留位，所以应用能开的直连约 47 个（[实验 4](../experiments/04-coldstart-pooling/README.md)）。
>
> 实测（实验 4c）：在 us-east-1 的第二个 Free 项目上，200 / 15 两个池上限复现；直连这次只开到 41 个，因为 Supavisor 自己在库里挂着 9 个空闲后端，直连和池会互相挤占同一个 60。同区域时经 Supavisor 每次查询 p50 约 2 ms，Data API 主键查询 p50 约 20 ms（[实验 4c](../experiments/04c-useast1-retest/README.md)）。

Medium 及以下是**共享 CPU**，性能有波动；要稳定性能至少选 Large。

### 5.3 磁盘

| 类型 | 最大 | 价格 | 持久性 |
|---|---|---|---|
| General Purpose | 64 TB | 含 8 GB，之后 $0.125/GB；含 3,000 IOPS、125 MB/s，额外 $0.024/IOPS、$0.095/(MB/s) | 99.9% |
| High Performance | 60 TB | $0.195/GB，$0.119/IOPS，吞吐随 IOPS 自动扩展 | 99.999% |

### 5.4 常用 add-on

| Add-on | 价格 |
|---|---|
| PITR（时间点恢复） | $100/月，每 7 天保留期 |
| 自定义域名 | $10/域名/月/项目 |
| Branching | $0.01344/分支/小时 |
| 短信 MFA | 首个项目 $75/月，之后每项目 $10/月 |
| SAML SSO | 含 50 MAU，之后 $0.015/MAU |
| Log Drains | $60/个/月 + $0.20/百万事件 + $0.09/GB 出口 |
| 图片变换 | 含 100 张原图，之后 $5/千张 |
| IPv4 地址 | 按小时计费，具体单价见 [IPv4 add-on](https://supabase.com/docs/guides/platform/ipv4-address)（官方账单示例为 $4/月/实例，[来源](https://supabase.com/docs/guides/platform/manage-your-usage/read-replicas)） |

### 5.5 Free 计划暂停规则

- 7 天内数据库用户活动太少就会被暂停；暂停前约一周发警告邮件。每天有少量真实请求通常就足够（[Project Pausing](https://supabase.com/docs/guides/platform/free-project-pausing)）。
- 暂停后 **1 年内**可在 Studio 一键恢复，数据和配置都在。2024 年官方曾把恢复期定为 90 天（[Changelog](https://supabase.com/changelog/27497-paused-free-plan-projects-are-restorable-for-90-days)），当前文档写的是 1 年，以当前文档为准。
- Free 计划下只有数据库 ≤ 1 GB 的项目能自助恢复，更大的要先转到付费组织（[Pause a project](https://supabase.com/docs/guides/platform/project-transfer/pause-project)）。
- 暂停的项目不占 2 个活跃项目名额。

## 6. 区域与 AWS 托管

托管平台跑在 **AWS** 上，每个项目部署在一个主区域，**创建后不能改区域**，只能迁到新项目（[Available regions](https://supabase.com/docs/guides/platform/regions)）。

- **General region**（推荐默认）：Americas（默认 us-east-1）、Europe（默认 eu-central-1）、APAC（默认 ap-southeast-1）。Supabase 按容量挑区域内某个 AWS Region，所以不一定落在特定司法辖区（例如 "Europe" 可能落到伦敦或苏黎世，不在欧盟）。General region 暂不支持只读副本和 Management API 管理。
- **Specific region**（17 个 AWS Region）：

| 区域 | AWS Region |
|---|---|
| 美西（北加州 / 俄勒冈） | us-west-1 / us-west-2 |
| 美东（弗吉尼亚 / 俄亥俄） | us-east-1 / us-east-2 |
| 加拿大中部 | ca-central-1 |
| 欧洲（爱尔兰 / 伦敦 / 巴黎 / 法兰克福 / 苏黎世 / 斯德哥尔摩） | eu-west-1 / eu-west-2 / eu-west-3 / eu-central-1 / eu-central-2 / eu-north-1 |
| 亚太（孟买 / 新加坡 / 东京 / 首尔 / 悉尼） | ap-south-1 / ap-southeast-1 / ap-northeast-1 / ap-northeast-2 / ap-southeast-2 |
| 南美（圣保罗） | sa-east-1 |

- **没有中国大陆区域**，也没有香港区域。国内用户访问需走公网到新加坡/东京/首尔等。
- 与 AWS 的集成点：Team 及以上支持 **AWS PrivateLink**；可走 **AWS Marketplace** 采购；共享池主机名形如 `aws-<index>-<region>.pooler.supabase.com`（[Connect](https://supabase.com/docs/guides/database/connecting-to-postgres#endpoints-and-ip-versions)）。
- 与 AWS 原生方案的详细对比见 [02-vs-aws.md](02-vs-aws.md)。

## 7. 自托管（Docker）

官方推荐用 Docker Compose 自托管，配置在主仓库 [`docker/`](https://github.com/supabase/supabase/tree/master/docker) 目录，按月发布经过联调的稳定快照（tag 形如 `self-hosted/v0.8.6`），可用 `update.sh` 做三方合并升级（[Self-Hosting with Docker](https://supabase.com/docs/guides/self-hosting/docker)）。Kubernetes（Helm/Operator）是社区项目，不是官方维护（[Self-Hosting](https://supabase.com/docs/guides/self-hosting)）。

- **最低配置**：4 GB RAM / 2 核 / 40 GB SSD；推荐 8 GB+ / 4 核+ / 80 GB+。
- **快速安装**（Linux）：`curl -fsSL https://supabase.link/setup.sh | sh`，会装 Docker、生成全部密钥和 Studio 密码；也可手动 clone。
- 默认**不含**日志分析（Logflare + Vector），需 `sh run.sh config add logs` 叠加。
- Studio 用 HTTP Basic Auth 保护；Storage 默认存本地文件系统，可接 S3/R2/MinIO 等。
- 自托管**不回传任何遥测**；CLI 会收集使用遥测，可关闭。

### 云版 vs 自托管差异

| 维度 | 托管云 | 自托管 |
|---|---|---|
| 项目/组织 | 多组织多项目 | **单项目**，Studio 无组织概念 |
| 配置方式 | Dashboard / Management API | 主要靠 `.env` 环境变量 |
| Branching | 有 | **无** |
| 托管备份 / PITR | 有 | **无**，需自建 |
| 高级指标 | 有 | 只有日志，指标需自建（社区 observability 项目） |
| Analytics / Vector buckets | 有 | **无** |
| ETL | 有 | **无** |
| Management API | 有 | **无** |
| 只读副本、Supavisor 多租户运维 | 平台管理 | 自己搭（自托管默认带 Supavisor，可选 PgBouncer） |
| 高可用、升级、安全加固 | 平台负责 | **全部自己负责** |
| 支持 | 按套餐 | 社区支持 |

来源：[Self-Hosting › How self-hosted Supabase differs](https://supabase.com/docs/guides/self-hosting#how-self-hosted-supabase-differs)。

注意：`supabase start`（CLI 本地栈）只用于开发测试，官方明确说它没有做生产加固，不能暴露到外网，**不等于自托管**。

## 8. 安全模型

### 8.1 API key

截至查证日，Supabase 有两套 key 并存（[API keys](https://supabase.com/docs/guides/api/api-keys)）：

| Key | 格式 | 映射的 Postgres 角色 | 用在哪 |
|---|---|---|---|
| Publishable key | `sb_publishable_...` | 未登录 `anon`；用户登录后 `authenticated` | 可公开：浏览器、App、CLI |
| Secret key | `sb_secret_...` | `service_role`（带 `BYPASSRLS`） | 只放后端、Edge Function、定时任务 |
| `anon`（旧） | 长期 JWT | `anon` | 旧版 publishable |
| `service_role`（旧） | 长期 JWT | `service_role` | 旧版 secret |

- **旧的 `anon` / `service_role` key 计划在 2027 年初弃用**，官方建议迁移到新 key（[迁移指南](https://supabase.com/docs/guides/getting-started/migrating-to-new-api-keys)、[公告讨论 #29260](https://github.com/orgs/supabase/discussions/29260)）。
- 新 secret key 在浏览器里用会被拒（按 User-Agent 判断，返回 401），可以给每个后端组件单独发一个、单独轮换。
- API key 只回答"**哪个应用**在调用"；"**哪个用户**"由 Auth 签发的用户 JWT 决定。

### 8.2 GRANT + RLS 两层控制

1. **GRANT** 决定角色能不能碰这张表/函数；缺权限返回权限错误。
2. **RLS 策略** 决定能看/改哪些行；策略不匹配返回空结果。
3. `service_role` 绕过 RLS，但仍受 GRANT 约束。

排查时先看 GRANT 再看策略（[Securing your API](https://supabase.com/docs/guides/api/securing-your-api)）。Dashboard 的 **Security Advisor** 会提示常见问题，比如表没开 RLS。

> **实测（实验 1）**：第 3 条成立，secret key 读到 RLS 表的全部行，但对没有 GRANT 的表仍返回 403 `42501`。Security Advisor 报出了 RLS 关闭、默认（definer）view、anon 可执行的 `SECURITY DEFINER` 函数和物化视图，**没有报 `using (true)` 策略**。建项目时勾选的 "Enable RLS on new tables automatically" 只对 `public` 里的 `CREATE TABLE` / `CREATE TABLE AS` / `SELECT INTO` 生效，管不到事后关 RLS、`SET SCHEMA` 搬进来的表、view、函数和物化视图。见 [实验 1](../experiments/01-rls-baseline/README.md)。

## 9. 常见坑

| 坑 | 后果 | 怎么避免 |
|---|---|---|
| **表没开 RLS** | `public` 下新表默认对 `anon` 授予读写权限，publishable key 又是公开的，等于全表对外开放 | 每张暴露的表开 RLS 并写策略；关掉 "Automatically expose new tables"；看 Security Advisor（[Securing your API](https://supabase.com/docs/guides/api/securing-your-api)） |
| **开了 RLS 但没写策略** | 所有请求返回空，看起来像"没数据" | RLS 无策略即全拒；先查 GRANT 再查策略 |
| **secret / service_role key 进了前端或仓库** | 绕过全部 RLS，全库泄露 | 只在服务端用；泄露立即轮换（[轮换指南](https://supabase.com/docs/guides/security/rotate-leaked-api-keys)） |
| **Serverless 打满连接** | `too many connections` | 走 Supavisor transaction 模式（6543），应用侧池 = 1，关 prepared statement（[Connect](https://supabase.com/docs/guides/database/connecting-to-postgres#configure-your-client)） |
| **transaction 模式 + 会话特性** | prepared statement 报错、`LISTEN/NOTIFY` 失效、postgres.js pipelining 挂起或结果错位 | 按驱动关闭 prepared statement；需要会话状态就用直连或 session 模式 |
| **IPv4-only 网络直连失败** | 连不上 `db.<ref>.supabase.co` | 用共享池，或买 IPv4 add-on |
| **Free 项目被暂停** | Demo 突然不可用，冷启动恢复要时间 | 生产用 Pro；或保持每天有真实请求（官方不保证"保活脚本"一定有效） |
| **Edge Functions 冷启动与限额** | 首次请求延迟；2 s CPU、256 MB 内存限制下重计算失败 | 重 CPU 任务放别处；官方没给统一冷启动数字。实测（同区域，两地对比）：空闲 ≤20–30 s 基本仍热，60 s 起大多变冷，≥5 分钟必冷；isolate 启动只有 22–55 ms，冷成本主要在函数里第一次查库。首尔（实验 4b，同区探针）：trivial 函数冷 p50 约 100 ms / 热 30 ms，查库函数冷 p50 约 525 ms / 热 64 ms（[实验 4b](../experiments/04b-seoul-coldstart/README.md)）。us-east-1（实验 4c，同区客户端）：trivial 函数冷 118–359 ms（p50 333）/ 热 30 ms，查库函数冷 0.36–0.75 s（p50 436）/ 热 69 ms，空闲越久冷启动越贵；us-east-1 的 trivial 冷启动约为首尔的 3 倍，原因未查明（[实验 4c](../experiments/04c-useast1-retest/README.md)）。实测（实验 4）：函数不在数据库所在区域执行时，跨区域调用比冷启动更慢（[实验 4](../experiments/04-coldstart-pooling/README.md)） |
| **Egress 费用** | 数据库、Auth、Storage、函数、Realtime、Log Drain 出口都计费；Pro 超出 250 GB 后 $0.09/GB | 能走 CDN 缓存的走缓存（$0.03/GB）；避免大结果集直出客户端；看 Usage 页（[Manage Egress](https://supabase.com/docs/guides/platform/manage-your-usage/egress)） |
| **多项目成本** | 每个项目都要独立算力费，只有一个 Micro 被 credits 抵掉 | 规划项目数；开发环境优先用 Branching 或本地 CLI |
| **共享 CPU 规格性能抖动** | Micro/Small/Medium 是共享 CPU | 生产稳定负载用 Large 以上 |
| **区域选错** | 创建后不能改 | 一开始选 Specific region；数据驻留要求不要用 General region |
| **只读副本账单** | 不受 spend cap 限制，同规格计费 | 加副本前先评估，见 4.12 |
| **Realtime 配额** | 超限断连（`too_many_connections`、`tenant_events`） | 按 Realtime Limits 规划，高并发关闭 spend cap 或升 Team |
| **把 CLI 本地栈当自托管** | 未加固就暴露公网 | 生产自托管用 Docker 方案并做好 TLS、密钥管理 |

## 10. 生态与 SDK

- **官方文档列出的客户端库**：JavaScript/TypeScript（`supabase-js`）、Flutter/Dart、Swift、Python、C#、Kotlin（[Connect › Data APIs and client libraries](https://supabase.com/docs/guides/database/connecting-to-postgres#data-apis-and-client-libraries)）。各语言 SDK 的维护归属（官方 vs 社区）以 [Reference](https://supabase.com/docs/reference) 为准，本次未逐个核对。
- **CLI**：[supabase/cli](https://github.com/supabase/cli)，本地开发栈、迁移、类型生成、函数部署。
- **ORM / 工具**：因为就是 Postgres，Prisma、Drizzle、Kysely、pgAdmin、DBeaver、Metabase 都能直接用（[Connect › Quickstarts](https://supabase.com/docs/guides/database/connecting-to-postgres#quickstarts)）。
- **平台集成**：Vercel、Cloudflare Workers/Hyperdrive、Fly、Flutterflow 等（[Supabase GA](https://supabase.com/ga)）。
- **AI 工具链**：MCP Server、Agent Skills（[supabase/agent-skills](https://github.com/supabase/agent-skills)）；Lovable、Bolt 等 AI 应用生成器常把 Supabase 作默认后端（Series F 公告称新数据库超 60% 由 AI 工具创建）。
- **Supabase for Platforms**：给在 Supabase 之上再做平台的厂商用，官方称是过去一年增长最快的产品（[Series F](https://supabase.com/blog/series-f)）。

## 11. 什么时候用，什么时候不用

### 适合

- 想要**关系型数据库 + 一站式后端**，快速出 MVP，同时不想被 NoSQL 锁死。
- 前端直连数据库的应用（Web/移动），愿意把权限写进 RLS。
- 需要 Auth、文件、实时、向量检索一起用，且规模在单个 Postgres 主库可承载范围内。
- 在意可迁移性：标准 Postgres，可以 `pg_dump` 走人，也能自托管。
- AI 应用 / Agent 场景：pgvector + MCP + 程序化建库。

### 不太适合

- **写入量超出单个 Postgres 主库**、需要原生分片或多主写入的场景。只读副本只扩读；Multigres 仍在 alpha。这类需求可看 [03-vs-tidb.md](03-vs-tidb.md)。
- 必须部署在**中国大陆**或 Supabase 没覆盖的区域。
- 需要深度绑定 AWS 原生能力（IAM 细粒度授权、VPC 内私有部署、统一账单与合规审计）且团队已熟悉 AWS 全家桶。Team 以下没有 PrivateLink，见 [02-vs-aws.md](02-vs-aws.md)。
- 重 CPU/长时运行的后端逻辑（Edge Functions 2 s CPU、400 s 墙钟上限）。
- 团队不想写/维护 RLS 策略，又要让前端直连数据库。这种情况要么全走后端 + secret key，要么换方案。
- 自托管但需要 Branching、托管 PITR、Analytics/Vector buckets 等平台独有功能。

## 参考资料

官方文档与页面：

- [Supabase Pricing](https://supabase.com/pricing)
- [Architecture](https://supabase.com/docs/guides/getting-started/architecture)
- [Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres)
- [Connection pooling and limits](https://supabase.com/docs/guides/database/connecting-to-postgres/pooling-and-limits)
- [API keys](https://supabase.com/docs/guides/api/api-keys)
- [Securing your API](https://supabase.com/docs/guides/api/securing-your-api)
- [GraphQL](https://supabase.com/docs/guides/graphql)
- [Realtime Limits](https://supabase.com/docs/guides/realtime/limits)
- [Storage](https://supabase.com/docs/guides/storage)
- [Vector Buckets](https://supabase.com/docs/guides/storage/vector/introduction)
- [Edge Functions limits](https://supabase.com/docs/guides/functions/limits)
- [AI & Vectors](https://supabase.com/docs/guides/ai)
- [Supabase MCP Server](https://supabase.com/docs/guides/getting-started/mcp)
- [Cron](https://supabase.com/docs/guides/cron)
- [Queues](https://supabase.com/docs/guides/queues)
- [Branching](https://supabase.com/docs/guides/deployment/branching)
- [Read Replicas](https://supabase.com/docs/guides/platform/read-replicas)
- [Manage Read Replica usage](https://supabase.com/docs/guides/platform/manage-your-usage/read-replicas)
- [Manage Egress usage](https://supabase.com/docs/guides/platform/manage-your-usage/egress)
- [Available regions](https://supabase.com/docs/guides/platform/regions)
- [Project Pausing](https://supabase.com/docs/guides/platform/free-project-pausing)
- [Pause a project](https://supabase.com/docs/guides/platform/project-transfer/pause-project)
- [Changelog: Paused Free Plan projects are restorable for 90 days（2024，已被 1 年替代）](https://supabase.com/changelog/27497-paused-free-plan-projects-are-restorable-for-90-days)
- [Self-Hosting](https://supabase.com/docs/guides/self-hosting)
- [Self-Hosting with Docker](https://supabase.com/docs/guides/self-hosting/docker)
- [IPv4 add-on](https://supabase.com/docs/guides/platform/ipv4-address)

官方博客 / 公告：

- [Supabase General Availability（2024-04-15）](https://supabase.com/ga)
- [Supabase Series F（2026-06）](https://supabase.com/blog/series-f)
- [Supabase is acquiring Turso（2026-10-02）](https://supabase.com/blog/supabase-is-acquiring-turso)
- [新 API key 公告讨论 #29260](https://github.com/orgs/supabase/discussions/29260)
- [平台默认权限变更讨论 #45329](https://github.com/orgs/supabase/discussions/45329)

GitHub：

- [supabase/supabase](https://github.com/supabase/supabase)
- [supabase/auth](https://github.com/supabase/auth)
- [supabase/realtime](https://github.com/supabase/realtime)
- [supabase/storage](https://github.com/supabase/storage)
- [supabase/supavisor](https://github.com/supabase/supavisor)
- [supabase/edge-runtime](https://github.com/supabase/edge-runtime)
- [supabase/postgres](https://github.com/supabase/postgres)
- [supabase/cli](https://github.com/supabase/cli)

第三方（融资与历史）：

- [Y Combinator: Supabase](https://www.ycombinator.com/companies/supabase)
- [TechCrunch: Series D $2B（2025-04）](https://techcrunch.com/2025/04/22/vibe-coding-helps-supabase-nab-200m-at-2b-valuation-just-seven-months-after-its-last-raise/)
- [TechCrunch: $5B 估值（2025-10）](https://techcrunch.com/2025/10/03/supabase-nabs-5b-valuation-four-months-after-hitting-2b/)
- [PR Newswire: $150M 融资与收购 Turso（2026-10-02）](https://www.morningstar.com/news/pr-newswire/20261002ne62458/supabase-announces-150m-in-new-funding-and-turso-acquisition)
