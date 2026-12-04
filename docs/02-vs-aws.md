# Supabase vs AWS 原生方案

> 最后查证日期: 2026-12-03
>
> 价格均为 us-east-1 按需（On-Demand）公开价，不含税、不含 Savings Plans / 预留实例 / 企业折扣。AWS 价格来自 [AWS Price List API](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html)（`aws pricing get-products`，2026-12-03 拉取）与各服务官方定价页；Supabase 价格来自 [Supabase Pricing](https://supabase.com/pricing)（2026-12-03 查阅）。价格会变，以官方页面为准。

## TL;DR

- Supabase 是"一个 Postgres + 一组围绕它的服务"的打包产品；在 AWS 上要拼出同等能力，需要 RDS/Aurora + Cognito + API Gateway/Lambda 或 AppSync + AppSync Events + S3/CloudFront 五六个服务，外加 IAM、VPC、IaC 的胶水。
- **Supabase 本身就跑在 AWS 上**：项目部署在你选的 AWS Region 里（[Data Residency FAQ](https://supabase.com/legal/privacy-resources/data-residency-and-transfers-faq)），也可以通过 [AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-zjciuce2qsb3q) 购买并抵扣 AWS 承诺消费。二者并不完全是竞争关系。
- 成本上，本文的测算显示：小规模（hobby）两边都接近 0；**中等规模（~100k MAU）Supabase 明显便宜**，最大差距来自认证按 MAU 计费（Supabase Pro 含 10 万 MAU，Cognito Lite 超出 1 万后 $0.0055/MAU，Essentials $0.015/MAU）；生产规模下两边差距缩小，AWS 在 HA/DR 和合规范围上更强。
- 选型一句话：**要速度、要 Postgres 全家桶、团队小 → Supabase；要 Multi-AZ 自动故障转移、跨 Region DR、企业合规、与现有 AWS 体系深度集成 → AWS 原生**；也可以混用（Supabase + Cognito 第三方认证，或 Supabase 通过 PrivateLink 接入 VPC）。

## 1. 模块映射

```mermaid
flowchart LR
  subgraph SB[Supabase 项目]
    PG[(Postgres)]
    REST[Data API<br/>PostgREST / pg_graphql]
    AUTH[Auth<br/>GoTrue]
    RLS[RLS 策略]
    RT[Realtime]
    ST[Storage]
    EF[Edge Functions<br/>Deno]
    VEC[pgvector]
  end
  subgraph AWS[AWS 原生拼装]
    RDS[(RDS for PostgreSQL<br/>Aurora PostgreSQL<br/>Aurora Serverless v2 / DSQL)]
    API[API Gateway + Lambda<br/>AppSync GraphQL<br/>RDS Data API]
    COG[Cognito User Pools]
    IAM[Postgres RLS + IAM]
    EV[AppSync Events / Subscriptions<br/>API Gateway WebSocket<br/>IoT Core]
    S3[S3 + CloudFront]
    LAM[Lambda / Lambda@Edge<br/>CloudFront Functions]
    VS[pgvector on Aurora<br/>OpenSearch / S3 Vectors]
  end
  PG --> RDS
  REST --> API
  AUTH --> COG
  RLS --> IAM
  RT --> EV
  ST --> S3
  EF --> LAM
  VEC --> VS
```

| Supabase 模块 | AWS 对应方案 | 差异要点 |
|---|---|---|
| Postgres 数据库 | [RDS for PostgreSQL](https://aws.amazon.com/rds/postgresql/)、[Aurora PostgreSQL](https://aws.amazon.com/rds/aurora/)（含 [Serverless v2](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2.html)）、[Aurora DSQL](https://aws.amazon.com/rds/aurora/dsql/) | RDS/Aurora 是标准 Postgres（Aurora 存储层为 AWS 自研）；DSQL 是分布式引擎，SQL 能力有明显裁剪（见 §1.1） |
| 自动 REST / GraphQL（PostgREST、pg_graphql） | [API Gateway](https://aws.amazon.com/api-gateway/) + [Lambda](https://aws.amazon.com/lambda/)；[AppSync](https://aws.amazon.com/appsync/) 的 [RDS introspection](https://docs.aws.amazon.com/appsync/latest/devguide/rds-introspection.html) 可从 Aurora 表结构生成 GraphQL API；[RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)（HTTPS 执行 SQL，仅 Aurora） | Supabase 改表即得 API；AWS 需要写 resolver/handler，或用 AppSync 一次性生成后自己维护 |
| Auth | [Cognito User Pools](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools.html)（Lite / Essentials / Plus 三档） | 功能接近；Cognito 的 passkey、无密码 OTP、托管登录页、access token 定制需 Essentials 及以上（[功能矩阵](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-sign-in-feature-plans.html)） |
| RLS（基于 JWT 的行级权限） | RDS/Aurora 上原生 [Postgres RLS](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) + 应用层把 JWT claims 写入会话变量；AWS 侧用 IAM 控制服务/资源访问 | Supabase 自动把 JWT 透传为 `auth.uid()` 等；AWS 需自己实现这一层（参考 [RLS 多租户隔离](https://aws.amazon.com/blogs/database/multi-tenant-data-isolation-with-postgresql-row-level-security/)、[用 Data API 强制 RLS](https://aws.amazon.com/blogs/database/enforce-row-level-security-with-the-rds-data-api/)） |
| Realtime（Postgres Changes / Broadcast / Presence） | [AppSync GraphQL subscriptions](https://docs.aws.amazon.com/appsync/latest/devguide/aws-appsync-real-time-data.html)、[AppSync Events](https://docs.aws.amazon.com/appsync/latest/eventapi/event-api-welcome.html)（纯 WebSocket pub/sub）、[API Gateway WebSocket API](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-websocket-api.html)、[IoT Core](https://aws.amazon.com/iot-core/)（MQTT） | AWS 没有"订阅某张表的变更"开箱能力，需 CDC 链路（如逻辑复制 → Lambda → 推送），或只推送经由 API 的写操作 |
| Storage | [S3](https://aws.amazon.com/s3/) + [CloudFront](https://aws.amazon.com/cloudfront/) | Supabase Storage 的权限用 RLS 表达；AWS 用 IAM / 预签名 URL / CloudFront 签名 |
| Edge Functions（Deno） | [Lambda](https://aws.amazon.com/lambda/)（Region 内）、[Lambda@Edge](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/lambda-at-the-edge.html)、[CloudFront Functions](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cloudfront-functions.html) | Lambda 运行时更多、上限更高；CloudFront Functions 只适合轻量请求改写 |
| pgvector | Aurora/RDS 上的 [pgvector](https://aws.amazon.com/about-aws/whats-new/2025/04/pgvector-0-8-0-aurora-postgresql/)（Aurora 已支持 0.8.0）、[OpenSearch Service](https://aws.amazon.com/opensearch-service/) 向量检索、[S3 Vectors](https://aws.amazon.com/s3/features/vectors/)（2025-12 [GA](https://aws.amazon.com/blogs/aws/amazon-s3-vectors-now-generally-available-with-increased-scale-and-performance/)） | pgvector 迁移零改动；S3 Vectors 适合大规模、低频查询、低成本；OpenSearch 适合高 QPS |
| "全家桶"体验 | [Amplify Gen 2](https://docs.amplify.aws/react/build-a-backend/) | 最接近 Supabase 的 AWS 产品，但默认数据层是 AppSync + DynamoDB，Postgres 需 [连接已有库](https://docs.amplify.aws/react/build-a-backend/data/connect-to-existing-data-sources/connect-postgres-mysql-database/) |

### 1.1 数据库选项细节

| 选项 | 计费单位（us-east-1） | 适合 | 需要注意 |
|---|---|---|---|
| RDS for PostgreSQL | 实例小时：db.t4g.micro $0.016/h，db.t4g.medium $0.065/h，db.m7g.large $0.168/h（Multi-AZ $0.337/h），db.m7g.2xlarge Multi-AZ $1.348/h；gp3 $0.115/GB-月（Multi-AZ $0.23） | 和 Supabase 最像的"一台 Postgres"；扩展基本齐 | 连接数受实例限制，Lambda 场景常配 [RDS Proxy](https://aws.amazon.com/rds/proxy/pricing/)（$0.015/vCPU-h） |
| Aurora PostgreSQL（预置） | db.r7g.large $0.276/h；存储 $0.10/GB-月 + I/O $0.20/百万次（Standard）；I/O-Optimized 存储 $0.225/GB-月、实例价更高、I/O 不另计 | 读多、需要快速故障转移和 [Global Database](https://aws.amazon.com/rds/aurora/global-database/) | I/O 计费在 Standard 模式下可能成为大头 |
| Aurora Serverless v2 | $0.12/ACU-h（I/O-Optimized $0.16），1 ACU ≈ 2 GiB 内存 | 负载起伏大、开发测试 | 自 2024-11 起可 [缩到 0 ACU 并自动暂停](https://aws.amazon.com/about-aws/whats-new/2024/11/amazon-aurora-serverless-v2-scaling-zero-capacity/)，恢复首个连接要等待；上限见 [官方文档](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2.requirements.html) |
| Aurora DSQL | $8/百万 DPU（$0.000008/DPU），存储 $0.33/GB-月；每月免费 100k DPU + 1 GB（[定价页](https://aws.amazon.com/rds/aurora/dsql/pricing/)） | 多 Region 主动-主动、强一致、免运维 | 2025-05 [GA](https://aws.amazon.com/about-aws/whats-new/2025/05/amazon-aurora-dsql-generally-available/)。与 Postgres 差异大：不支持触发器、临时表、`TRUNCATE`（PL/pgSQL 原来也不支持，2026-11 起已支持，见 [04c](04c-aurora.md)；DSQL 自己的迁移指南页面仍写着不支持）；单事务最多改 3,000 行、DDL 与 DML 不能同事务；隔离级别固定 Repeatable Read、乐观并发需重试（[迁移指南](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html)）。扩展（含 pgvector）与 RLS 不支持的说法来自第三方（[Mastra 文档](https://mastra.ai/reference/storage/dsql)、[Classmethod 2026-01 实测](https://dev.classmethod.jp/articles/dsql-rls-unsupport/)），官方未查证，使用前请实测。**结论：DSQL 不能当 Supabase 的直接替身** |

## 2. Supabase 与 AWS 的关系（已查证）

- **托管在 AWS 上**：创建项目时在 AWS Region 中选择部署位置，数据库、Auth、Storage 对象和备份都在该 Region（[Data Residency FAQ](https://supabase.com/legal/privacy-resources/data-residency-and-transfers-faq)、[可用 Region](https://supabase.com/docs/guides/platform/regions)）。
- **AWS Marketplace**：Pro 和 Team 可在 [公开 listing](https://aws.amazon.com/marketplace/pp/prodview-zjciuce2qsb3q) 自助订阅，Enterprise 走 Private Offer；有 PPA/EDP 等承诺的客户可以抵扣。走 Marketplace 后计费由 AWS 管理，Spend Cap 不可用（[Supabase AWS Marketplace 页](https://supabase.com/aws-marketplace)、[文档](https://supabase.com/docs/guides/platform/aws-marketplace)）。Supabase 最早在 2024-04 GA 时上架（[博客](https://supabase.com/blog/supabase-aws-marketplace)）。
- **AWS PrivateLink**：Team 和 Enterprise 计划支持通过 PrivateLink 从你的 VPC 私网访问（[Pricing](https://supabase.com/pricing)）。
- **AWS Activate**：AWS Startups 页面有 Supabase 额度优惠（[AWS Activate Supabase Offer](https://aws.amazon.com/startups/offers/supabase?lang=en-US)，具体额度以页面为准）。
- **Cognito 互通**：Supabase 支持把 Cognito User Pool 作为 [第三方认证](https://supabase.com/docs/guides/auth/third-party/aws-cognito) 来源，此时 Supabase 信任 Cognito 签发的 JWT，按"第三方 MAU"计费。
- **自托管**：Supabase 可用 Docker 自托管（[文档](https://supabase.com/docs/guides/self-hosting/docker)）；AWS Marketplace 上另有第三方打包的 Supabase AMI（[listing](https://aws.amazon.com/marketplace/pp/prodview-qg3lale77sic4)，非 Supabase 官方，未评估）。
- 未查证：是否存在 AWS 与 Supabase 的正式"战略合作协议（SCA）"。公开可查的是 Marketplace 上架和第三方新闻稿提到的 co-sell 增长（[PR Newswire](https://www.prnewswire.com/news-releases/supabase-drives-350-yoy-aws-co-sell-growth-and-cuts-marketplace-ops-effort-by-80-with-clazar-302770855.html)，第三方来源）。

## 3. 维度对比

| 维度 | Supabase | AWS 原生 | 结论 |
|---|---|---|---|
| 开发体验 | 一个 Dashboard + CLI + 客户端 SDK；改表即有 REST/GraphQL；本地 `supabase start` 起全套 | 服务多、各有控制台；靠 CDK/Amplify/SAM 收拢；Amplify Gen 2 用 TypeScript 定义后端，体验最接近 | Supabase 胜 |
| 首个应用耗时 | 建项目 → 建表 → 写 RLS → 前端 SDK 直连，通常以小时计 | Amplify Gen 2 + DynamoDB 可在同量级完成；若坚持 Postgres，要再加 VPC、RDS、Proxy、Lambda、Cognito 授权，通常以天计 | Supabase 胜（Postgres 前提下） |
| 可运维性 | 托管；可观测性靠 Dashboard、日志保留按计划（Pro 7 天，Team 28 天）、Log Drain $60/个 | CloudWatch、CloudTrail、Performance Insights、Config 等完整体系，但要自己配告警和 runbook | AWS 更深，Supabase 更省事 |
| 扩展性 | 纵向换 compute 规格（最大 16XL 64 vCPU/256 GB，更大需联系）；加读副本；Realtime 有并发连接与消息配额 | RDS/Aurora 规格更多、Aurora 最多 15 个读副本、Serverless v2 自动伸缩、DSQL 横向扩展；Lambda/AppSync/S3 近乎无上限 | AWS 胜 |
| HA | 标准项目是单实例 Postgres；读副本是异步复制，不提供自动故障转移。多节点自动故障转移的 [Multigres](https://supabase.com/changelog/multigres-private-alpha) 2026-10 进入私有 Alpha，不在 SLA 内 | RDS Multi-AZ 同步备库自动切换；Aurora 存储跨 3 AZ，读副本可提升为写节点 | **AWS 明显胜** |
| DR / 备份 | 每日备份（Pro 7 天、Team 14 天）；PITR $100/月/7 天；跨 Region 需新建项目迁移 | 自动备份 + PITR（最长 35 天，含在价内，备份存储超出 DB 大小部分另计）；AWS Backup 跨账户/跨 Region 复制；Aurora Global Database | **AWS 胜** |
| 合规 | SOC 2、ISO 27001 报告需 Team 及以上；HIPAA 为 Team/Enterprise 付费附加；Uptime SLA 仅 Enterprise（[Pricing](https://supabase.com/pricing)） | 各服务按 [合规范围](https://aws.amazon.com/compliance/services-in-scope/) 覆盖 SOC、ISO、PCI DSS、HIPAA 等，报告在 AWS Artifact 获取；各服务有公开 SLA | AWS 覆盖面更广 |
| 锁定与可移植性 | 开源、可自托管；数据是标准 Postgres，`pg_dump` 即可带走；`auth.users` 在库内，密码哈希可随库迁移；Storage 元数据在库内、对象可经 S3 兼容接口导出 | RDS/Aurora 可 `pg_dump`；但 Cognito 不支持导出密码哈希，迁出只能强制重置或按登录逐步迁移（[re:Post](https://repost.aws/questions/QUZhB4in9rQMmL9z8KNbdibg/cognito-user-pool-for-disaster-recovery)）；AppSync resolver、IAM、Lambda 代码与 AWS 绑定 | Supabase 可移植性更好 |
| 网络与安全边界 | 公网端点 + API Key/JWT；Team 起支持 PrivateLink | 默认 VPC 私网，安全组、WAF、Shield、KMS CMK 全套 | AWS 更细粒度 |

### 3.1 RLS 在 AWS 上怎么落地

Supabase 的关键便利是"前端拿 JWT 直接查库，RLS 兜底权限"。在 AWS 上没有现成的 PostgREST 层，常见做法是：

```mermaid
sequenceDiagram
  participant C as 客户端
  participant G as API Gateway<br/>(JWT authorizer, Cognito)
  participant L as Lambda
  participant P as RDS Proxy
  participant D as RDS/Aurora Postgres
  C->>G: 请求 + Cognito ID/Access Token
  G->>G: 校验 JWT 签名与过期
  G->>L: 透传 claims (sub, groups, tenant)
  L->>P: BEGIN 后 SET LOCAL app.user_id = sub
  P->>D: 查询
  D->>D: RLS 策略 USING (owner = current_setting('app.user_id'))
  D-->>L: 仅可见行
  L-->>C: 响应
```

要点：

- 必须用 `SET LOCAL`（事务级），否则连接复用时会串号；RDS Proxy 在会话状态变化时可能"钉住"连接（pinning），影响复用率。
- Lambda 连接数据库所用角色不能是表 owner 或带 `BYPASSRLS`，否则 RLS 不生效。
- IAM 管"谁能调用哪个 API / 访问哪个 S3 前缀"，RLS 管"能看到哪些行"，两者互补而非替代。
- 也可以在 AWS 上自托管 PostgREST（ECS/Fargate）获得接近 Supabase 的体验，但这是你自己运维的组件。

## 4. 成本测算

### 4.1 共同假设

- Region：us-east-1；按需价；30 天 = 730 小时；1 GB = 1,000 MB 估算口径，结果四舍五入到美元。
- 价格日期：AWS 2026-12-03 Price List API；Supabase 2026-12-03 [Pricing](https://supabase.com/pricing)。
- 不计：税、AWS Support 计划（Business 及以上另收费，未查证当前费率）、AWS 新账户 Free Tier/$200 额度（[说明](https://aws.amazon.com/appsync/pricing/)）、Supabase 支持升级、开发人力。
- Lambda 按 x86、512 MB、平均 100 ms 计（$0.20/百万请求，$0.0000166667/GB-s）；API 用 API Gateway HTTP API（$1.00/百万，前 3 亿）。
- 实时：AppSync Events $1.00/百万操作 + $0.08/百万连接分钟（[定价](https://aws.amazon.com/appsync/pricing/)）。
- CDN：CloudFront [flat-rate 计划](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/flat-rate-pricing-plan.html)（Free $0：1M 请求/100 GB；Pro $15：10M 请求/50 TB；Business $200：125M 请求/50 TB，不收超额费），附带 S3 存储抵扣额度（5 GB/50 GB/1 TB）。
- 互联网出流量 $0.09/GB（不在 CloudFront 计划内的部分，保守起见不扣 100 GB 全局免费额度）。
- Cognito：同时给出 Lite（10k 内免费；10k–100k $0.0055；100k–1M $0.0046）和 Essentials（10k 内免费，之后 $0.015）两种口径。**与 Supabase Auth 功能对齐（magic link/OTP、托管登录页）应看 Essentials 口径**；只需账号密码 + 社交登录可看 Lite。

### 4.2 规模定义

| | Hobby | Startup | Production |
|---|---|---|---|
| MAU | 1,000 | 100,000 | 500,000 |
| DB 大小 / 算力 | 1 GB / 很轻 | 20 GB / 2 vCPU 8 GB | 200 GB / 8 vCPU 32 GB，需 HA |
| API 请求/月 | 0.3M | 50M | 300M |
| 函数调用/月 | 极少 | 3M | 20M |
| 文件存储 | 2 GB | 100 GB | 1 TB |
| 出流量 | 10 GB | 500 GB（静态/文件 400 + API 100） | 5 TB（静态/文件 4 TB + API 1 TB） |
| Realtime | 无 | 峰值 500 并发、平均 200、5M 消息 | 峰值 5,000、平均 2,000、50M 消息 |
| 备份 | 无要求 | 7 天 | 7 天 PITR、SOC 2 报告 |

### 4.3 Hobby

| 方案 | 明细 | 月费 |
|---|---|---|
| Supabase Free | 全部在免费额度内（500 MB DB、50k MAU、5 GB 出流量）；**1 周不活跃会暂停**，最多 2 个活跃项目 | **$0** |
| Supabase Pro | $25（含 Micro 计算额度 $10、8 GB 盘、100k MAU） | **$25** |
| AWS A：Aurora Serverless v2（min 0 ACU） | 假设每天活跃 2 小时、均值 0.5 ACU：30 ACU-h × $0.12 = $3.6；存储 1 GB $0.1；I/O 5M 次 $1；Cognito $0；API GW $0.3；Lambda ≈ $0.3；S3 被 CloudFront Free 抵扣；CloudFront Free $0；Secrets Manager 1 个约 $0.4 | **≈ $6** |
| AWS B：Aurora DSQL | 在 100k DPU + 1 GB 免费额度内则 DB 为 $0；其余同上 | **≈ $1–2**（但受 §1.1 限制） |
| AWS C：RDS db.t4g.micro 单 AZ | $0.016 × 730 = $11.7；gp3 20 GB $2.3；其余同上 | **≈ $15** |

结论：hobby 规模两边都便宜。Supabase Free 的代价是暂停；AWS 的代价是搭建时间，以及 Aurora 从 0 ACU 恢复时首个请求变慢。

### 4.4 Startup（~100k MAU）

| Supabase Pro | 计算 | 月费 |
|---|---|---|
| 计划 | Pro | $25 |
| Compute | Large（2 vCPU 专用 / 8 GB）$110 − $10 额度 | $100 |
| 磁盘 | (20 − 8) GB × $0.125 | $1.5 |
| MAU | 100k 含在计划内 | $0 |
| 出流量 | (500 − 250) GB × $0.09（按未缓存保守计） | $22.5 |
| 文件存储 | 100 GB 含在计划内 | $0 |
| Edge Functions | (3M − 2M) × $2/百万 | $2 |
| Realtime | 500 峰值并发、5M 消息均在计划内 | $0 |
| **合计** | | **≈ $151** |

| AWS 原生 | 计算 | 月费 |
|---|---|---|
| RDS PostgreSQL db.m7g.large 单 AZ | $0.168 × 730 | $122.6 |
| gp3 存储 | 20 GB × $0.115 | $2.3 |
| RDS Proxy | 2 vCPU × 730 × $0.015 | $21.9 |
| Cognito | Lite：90k × $0.0055 = **$495**；Essentials：90k × $0.015 = **$1,350** | $495 / $1,350 |
| API Gateway HTTP API | 50M × $1/百万 | $50 |
| Lambda | 53M 请求 $10.6 + 2.65M GB-s × $0.0000166667 = $44.2 | $54.8 |
| AppSync Events | 约 5.6M 操作 $5.6 + 8.76M 连接分钟 $0.7 | $6.3 |
| S3 | 100 GB × $0.023 − 50 GB 抵扣 | $1.2 |
| CloudFront Pro | 静态 ≤10M 请求 | $15 |
| API 出流量 | 100 GB × $0.09 | $9 |
| CloudWatch Logs/指标等 | 估算 | $15 |
| **合计** | | **≈ $793（Lite）/ ≈ $1,648（Essentials）** |

观察：

- 去掉认证后 AWS 约 $298，是 Supabase 的 2 倍左右，主要差在 Lambda + API Gateway 按请求计费，而 Supabase 的 Data API 不按请求收费（"Unlimited API requests"）。
- 认证是最大变量：Supabase Pro 含 10 万 MAU，Cognito 每个 MAU 都要付费。若用 Aurora Serverless v2 代替 RDS（平均 2 ACU ≈ $175 + I/O），DB 成本还会更高。

### 4.5 Production（~500k MAU，需 HA 与 SOC 2）

| Supabase Team | 计算 | 月费 |
|---|---|---|
| 计划 | Team（SOC 2 / ISO 27001 报告） | $599 |
| Compute 主库 | 2XL（8 vCPU / 32 GB）$410 − $10 | $400 |
| 读副本 | 2XL $410 + 磁盘 200 GB × $0.125（假设副本磁盘按同价计，未逐项查证） | $435 |
| 主库磁盘 | (200 − 8) × $0.125 | $24 |
| MAU | (500k − 100k) × $0.00325 | $1,300 |
| 出流量 | (5,000 − 250) GB × $0.09（保守按未缓存；若 4 TB 走缓存出流量 $0.03/GB 可再省约 $200） | $427.5 |
| 文件存储 | (1,000 − 100) GB × $0.0213 | $19.2 |
| PITR 7 天 | | $100 |
| Realtime | 峰值超出 4,500 → $45；消息超出 45M × $2.5/百万 → $112.5 | $157.5 |
| Edge Functions | 18M × $2/百万 | $36 |
| **合计** | | **≈ $3,498** |

注意：这套 Supabase 配置**没有自动故障转移**（读副本异步、手动处理），Uptime SLA 需要 Enterprise（定制价）。

| AWS 原生 | 计算 | 月费 |
|---|---|---|
| RDS PostgreSQL db.m7g.2xlarge Multi-AZ | $1.348 × 730 | $984 |
| gp3 Multi-AZ | 200 GB × $0.23；自动备份 + PITR 在 DB 大小内不另收 | $46 |
| RDS Proxy | 8 vCPU × 730 × $0.015 | $87.6 |
| Cognito | Lite：90k × $0.0055 + 400k × $0.0046 = **$2,335**；Essentials：490k × $0.015 = **$7,350** | $2,335 / $7,350 |
| API Gateway HTTP API | 300M × $1/百万 | $300 |
| Lambda | 320M 请求 $64 + 16M GB-s $266.7 | $330.7 |
| AppSync Events | 约 55M 操作 $55 + 87.6M 连接分钟 $7 | $62 |
| S3 | 1 TB 被 Business 计划 1 TB 抵扣；请求费估算 | $5 |
| CloudFront Business | 静态 ≤125M 请求、含 WAF | $200 |
| API 出流量 | 1,024 GB × $0.09 | $92 |
| CloudWatch、Secrets Manager 等 | 估算 | $100 |
| **合计** | | **≈ $4,542（Lite）/ ≈ $9,557（Essentials）** |

观察：

- 去掉认证后 AWS 约 $2,207，Supabase 去掉 MAU 费约 $2,198，两者接近；但 AWS 这一份带同步备库自动故障转移、35 天内 PITR 和各服务 SLA。
- 若用 Aurora（writer + reader 各 db.r7g.xlarge）替代 RDS Multi-AZ，实例费约为 2 × $0.552 × 730 ≈ $806，再加存储和 I/O，量级相同，故障转移更快。
- 认证仍是最大变量。MAU 很高的 C 端应用如果选 AWS，可以考虑 Cognito Lite（接受功能少）、自托管开源认证（成本与运维未在本文评估），或保留 Supabase Auth。

### 4.6 汇总

| 规模 | Supabase | AWS（Cognito Lite） | AWS（Cognito Essentials） |
|---|---|---|---|
| Hobby | $0（Free）/ $25（Pro） | ≈ $6（Aurora SV2 0 ACU） | 同左 |
| Startup ~100k MAU | ≈ $151 | ≈ $793 | ≈ $1,648 |
| Production ~500k MAU | ≈ $3,498（无自动故障转移） | ≈ $4,542（Multi-AZ） | ≈ $9,557 |

这些数字对假设敏感：API 请求量、平均 Lambda 时长、出流量是否可缓存、是否需要 Cognito Essentials 功能，都会让结果变化数倍。请用 [AWS Pricing Calculator](https://calculator.aws/) 和 Supabase Dashboard 的用量页按自己的流量重算。

## 5. 迁移路径

```mermaid
flowchart TB
  subgraph S2A[Supabase → AWS]
    A1[pg_dump schema+data<br/>或逻辑复制 / AWS DMS] --> A2[RDS / Aurora PostgreSQL<br/>启用同版本扩展]
    A3[auth.users 导出] --> A4[Cognito 用户导入<br/>密码：迁移 Lambda 触发器或强制重置]
    A5[Storage 对象] --> A6[S3 同步 + CloudFront]
    A7[RLS 策略] --> A8[保留；auth.uid 改为<br/>current_setting 读取会话变量]
    A9[PostgREST 调用] --> A10[API Gateway+Lambda / AppSync<br/>或自托管 PostgREST]
    A11[Edge Functions Deno] --> A12[Lambda Node.js 改写]
    A13[Realtime] --> A14[AppSync Events + CDC]
  end
  subgraph A2S[AWS → Supabase]
    B1[RDS/Aurora pg_dump] --> B2[Supabase 项目<br/>官方 RDS 迁移指南]
    B3[Cognito] --> B4[先作为第三方认证接入<br/>再按需迁到 Supabase Auth]
    B5[S3 对象] --> B6[Supabase Storage<br/>S3 兼容接口上传]
  end
```

**Supabase → AWS**

1. 数据库：小库用 `pg_dump`/`pg_restore`；大库或要求低停机，用逻辑复制或 [AWS DMS](https://aws.amazon.com/dms/)。先确认 RDS/Aurora 支持你用到的扩展（[Aurora 扩展列表](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)）。Supabase 专有 schema（`auth`、`storage`、`realtime`）可以只迁数据、不迁功能。
2. 认证：Cognito 不接受导入密码哈希。两种做法：在 Cognito 配 [用户迁移 Lambda 触发器](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-import-using-lambda.html)，用户首次登录时去旧系统校验密码后落地；或批量导入后强制重置密码。过渡期可以反过来让 Supabase 信任 Cognito JWT（第三方认证），先切认证、后切数据。
3. RLS：策略本身是 Postgres 原生语法，可原样保留；把 `auth.uid()`、`auth.jwt()` 换成读取 `SET LOCAL` 写入的会话变量（§3.1）。
4. API / 函数 / Realtime：这是工作量最大的部分，Supabase 客户端 SDK 调用要改成调用自建 API。
5. Storage：用 Supabase Storage 的 S3 兼容接口或 SDK 导出对象，写入 S3；访问控制改为预签名 URL 或 CloudFront 签名。

**AWS → Supabase**

1. 数据库：按官方 [Migrate from Amazon RDS](https://supabase.com/kb/guides/migrate-from-amazon-rds) 指南用 `pg_dump` 导入。
2. 认证：先用 [Cognito 第三方认证](https://supabase.com/docs/guides/auth/third-party/aws-cognito) 让现有用户直接可用，再决定是否迁到 Supabase Auth（同样受 Cognito 不导出密码哈希限制）。
3. 业务 API：把简单 CRUD 交给 Data API + RLS，复杂逻辑保留在 Lambda 或改写成 Edge Functions。

## 6. 选型建议

| 场景 | 推荐 | 理由 |
|---|---|---|
| 个人项目、黑客松、MVP | Supabase Free/Pro | 最快上线；成本接近 0 |
| 初创公司、B2C，MAU 在 10 万量级，团队无专职运维 | Supabase Pro | 认证和 API 不按量计费，测算成本约为 AWS 拼装的 1/5–1/10 |
| 已深度使用 AWS（VPC、IAM、组织级审计），数据库只是其中一部分 | AWS 原生（RDS/Aurora + Cognito + Lambda），或 Supabase Team + PrivateLink + Marketplace 计费 | 统一治理；Supabase 可走 Marketplace 抵扣承诺消费 |
| 需要 Multi-AZ 自动故障转移、跨 Region DR、明确 SLA | AWS 原生（RDS Multi-AZ / Aurora / Aurora Global Database） | Supabase 的自动故障转移仍在私有 Alpha；SLA 需 Enterprise |
| 强合规（HIPAA、PCI、政府类） | AWS 原生，或 Supabase Enterprise 逐项确认 | AWS 合规覆盖面更广；Supabase HIPAA 是付费附加 |
| 多 Region 主动-主动写入 | Aurora DSQL | 但要接受 SQL 能力裁剪，不能直接套用 Supabase 的 schema |
| 前端团队想要"全家桶"、不执着 Postgres | Amplify Gen 2 | 最接近 Supabase 的 AWS 体验，默认 DynamoDB |
| 大规模向量检索、成本优先 | S3 Vectors（或 pgvector + S3 Vectors 分层） | 存储 $0.06/GB-月，按查询计费 |
| 担心锁定 | Supabase（可自托管）或 RDS + 自托管 PostgREST | 都是标准 Postgres；避免把用户体系放进不可导出的 Cognito |

混合方案也很常见：Supabase 做业务库和 API，Cognito 做企业 SSO（第三方认证），S3 做大文件，Lambda 做重计算。

## 参考资料

Supabase

- [Supabase Pricing](https://supabase.com/pricing)（2026-12-03 查阅）
- [Supabase on AWS Marketplace](https://supabase.com/aws-marketplace) · [Marketplace 文档](https://supabase.com/docs/guides/platform/aws-marketplace) · [AWS Marketplace listing](https://aws.amazon.com/marketplace/pp/prodview-zjciuce2qsb3q) · [2024 上架博客](https://supabase.com/blog/supabase-aws-marketplace)
- [Data Residency and Transfers FAQ](https://supabase.com/legal/privacy-resources/data-residency-and-transfers-faq) · [Available regions](https://supabase.com/docs/guides/platform/regions)
- [Read Replicas](https://supabase.com/docs/guides/platform/read-replicas) · [Database Backups](https://supabase.com/docs/guides/platform/backups) · [Multigres Private Alpha](https://supabase.com/changelog/multigres-private-alpha)
- [Third-party auth: Amazon Cognito](https://supabase.com/docs/guides/auth/third-party/aws-cognito)
- [Migrate from Amazon RDS](https://supabase.com/kb/guides/migrate-from-amazon-rds) · [Self-hosting with Docker](https://supabase.com/docs/guides/self-hosting/docker)
- [AWS Activate Supabase Offer](https://aws.amazon.com/startups/offers/supabase?lang=en-US)

AWS 定价

- [Aurora Pricing](https://aws.amazon.com/rds/aurora/pricing/) · [Aurora DSQL Pricing](https://aws.amazon.com/rds/aurora/dsql/pricing/) · [RDS for PostgreSQL Pricing](https://aws.amazon.com/rds/postgresql/pricing/) · [RDS Proxy Pricing](https://aws.amazon.com/rds/proxy/pricing/)
- [Cognito Pricing](https://aws.amazon.com/cognito/pricing/) · [Cognito feature plans](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-sign-in-feature-plans.html)
- [AppSync Pricing](https://aws.amazon.com/appsync/pricing/) · [API Gateway Pricing](https://aws.amazon.com/api-gateway/pricing/) · [Lambda Pricing](https://aws.amazon.com/lambda/pricing/)
- [S3 Pricing](https://aws.amazon.com/s3/pricing/) · [CloudFront Pricing](https://aws.amazon.com/cloudfront/pricing/) · [CloudFront flat-rate plans](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/flat-rate-pricing-plan.html) · [Flat-rate 计划更新博客](https://aws.amazon.com/blogs/networking-and-content-delivery/amazon-cloudfront-flat-rate-pricing-plans-new-features-and-expanded-capabilities/)
- [OpenSearch Service Pricing](https://aws.amazon.com/opensearch-service/pricing/)
- [AWS Pricing Calculator](https://calculator.aws/)

AWS 功能与文档

- [Aurora Serverless v2](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2.html) · [Scale to 0 ACU 公告](https://aws.amazon.com/about-aws/whats-new/2024/11/amazon-aurora-serverless-v2-scaling-zero-capacity/) · [自动暂停文档](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html) · [容量范围](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2.requirements.html)
- [Aurora DSQL GA 公告](https://aws.amazon.com/about-aws/whats-new/2025/05/amazon-aurora-dsql-generally-available/) · [DSQL 迁移与兼容性](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility-unsupported-features.html) · [DSQL SQL 方言博客](https://aws.amazon.com/blogs/database/dsql-sql-dialect-how-amazon-aurora-dsql-differs-from-single-instance-postgresql/)
- [RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html) · [AppSync RDS introspection](https://docs.aws.amazon.com/appsync/latest/devguide/rds-introspection.html) · [AppSync Events](https://docs.aws.amazon.com/appsync/latest/eventapi/event-api-welcome.html) · [AppSync Events WebSocket 发布](https://aws.amazon.com/about-aws/whats-new/2025/03/appsync-events-publishing-websocket-real-time-pub-sub/)
- [Multi-tenant data isolation with PostgreSQL RLS](https://aws.amazon.com/blogs/database/multi-tenant-data-isolation-with-postgresql-row-level-security/) · [Enforce RLS with the RDS Data API](https://aws.amazon.com/blogs/database/enforce-row-level-security-with-the-rds-data-api/)
- [pgvector 0.8.0 on Aurora](https://aws.amazon.com/about-aws/whats-new/2025/04/pgvector-0-8-0-aurora-postgresql/) · [S3 Vectors](https://aws.amazon.com/s3/features/vectors/) · [S3 Vectors GA 博客](https://aws.amazon.com/blogs/aws/amazon-s3-vectors-now-generally-available-with-increased-scale-and-performance/)
- [Amplify Gen 2 Data](https://docs.amplify.aws/react/build-a-backend/data/set-up-data/) · [Amplify 连接已有 Postgres](https://docs.amplify.aws/react/build-a-backend/data/connect-to-existing-data-sources/connect-postgres-mysql-database/)
- [Cognito 用户迁移 Lambda 触发器](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-import-using-lambda.html) · [Cognito 不支持导入密码哈希（re:Post）](https://repost.aws/questions/QUZhB4in9rQMmL9z8KNbdibg/cognito-user-pool-for-disaster-recovery)
- [AWS Services in Scope by Compliance Program](https://aws.amazon.com/compliance/services-in-scope/)

第三方（仅作佐证，未当作官方事实）

- [Mastra: Aurora DSQL storage reference](https://mastra.ai/reference/storage/dsql)（DSQL 不支持扩展/pgvector）
- [Classmethod: DSQL RLS 未支持（2026-01）](https://dev.classmethod.jp/articles/dsql-rls-unsupport/)
- [PR Newswire: Supabase AWS co-sell growth](https://www.prnewswire.com/news-releases/supabase-drives-350-yoy-aws-co-sell-growth-and-cuts-marketplace-ops-effort-by-80-with-clazar-302770855.html)

> 内容经改写以符合引用规范，未大段照抄原文。
