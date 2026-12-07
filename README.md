# supabase-lab

围绕 [Supabase](https://supabase.com) 的研究与讨论仓库：它是什么、和 AWS 原生方案及 TiDB 怎么比、是否适合作为 Agent 的数据库。

## 内容

| # | 主题 | 文档 | 一句话结论 | 状态 |
|---|---|---|---|---|
| 01 | Supabase 概览：架构、模块、定价、常见坑 | [docs/01-overview.md](docs/01-overview.md) | 托管 Postgres + Auth/Storage/Realtime/Functions 一体化；托管版只跑在 AWS（无中国大陆/香港 Region），最大的坑是 RLS 未开启 | ✅ 2026-12-03 |
| 02 | Supabase vs AWS 方案（Aurora/RDS + Cognito + AppSync/Lambda + S3 等） | [docs/02-vs-aws.md](docs/02-vs-aws.md) | Supabase 开发体验好、成本低（~100k MAU 约 $151/月 vs AWS $793+，主要差在 Cognito 按 MAU 计费）；AWS 在高可用/容灾上明显领先 | ✅ 2026-12-03 |
| 03 | Supabase vs TiDB（TiDB Cloud Starter/Essential/Dedicated） | [docs/03-vs-tidb.md](docs/03-vs-tidb.md) | 不是同类产品：Postgres BaaS vs 分布式 MySQL 兼容 HTAP；要写扩展/实时分析选 TiDB，要完整后端选 Supabase | ✅ 2026-12-03 |
| 04 | Supabase 是不是 Agent Ready Database？ | [docs/04-agent-ready.md](docs/04-agent-ready.md) | 部分是（23/30）：适合 coding agent 与 AI app builder；"每会话一个临时库"偏弱；不建议让自主 agent 写生产库。新增 Aurora PostgreSQL（re:Invent 2026 预览：database branching、data groups）对比，以及 branching 为什么对 agent 重要 | ✅ 2026-12-04 |
| 04a | Neon 是不是 Agent Ready Database？（04 子文档） | [docs/04a-neon.md](docs/04a-neon.md) | 主分 23/30（含预览 24/30，Realtime 仍是 beta），和 Supabase 持平：带数据的 copy-on-write 分支、快照回滚、闲置归零、无每项目固定费，"每会话一个临时库"成本优势大；短板是审计（无平台审计日志 / pgaudit）、无原生队列、API key 不过期 | ✅ 2026-12-04 |
| 04b | TiDB Cloud 是不是 Agent Ready Database？（04 子文档） | [docs/04b-tidb-cloud.md](docs/04b-tidb-cloud.md) | Starter 主分 10/30（含预览 15/30）：几乎所有面向 agent 的功能都还是预览或 beta，所以主分低；Premium 9/30、Dedicated 8/30，更高套餐没有分支、向量和全文，且有最低消费。Zero 免注册建库、Starter 闲置归零，中文全文检索最好；但没有 RLS、数据库审计、CDC、队列和定时任务，官方 MCP 带写和用户管理工具，带向量索引的表 DELETE 后向量查询报错 | ✅ 2026-12-04 |
| 04c | Aurora（PostgreSQL / DSQL）是不是 Agent Ready Database？（04 子文档） | [docs/04c-aurora.md](docs/04c-aurora.md) | Aurora PostgreSQL 主分 24/30（含预览 25/30），几家里最高：IAM 短期令牌、CloudTrail + pgAudit 审计、列级脱敏，分支 copy-on-write 带数据并继承脱敏（预览，每集群 50 个）；短板是没有原生队列。Aurora DSQL 18/30（没有分支和克隆）：闲置归零、审计强，但没有 pgvector、全文、扩展和分支 | ✅ 2026-12-04 |
| 04d | PlanetScale 是不是 Agent Ready Database？（04 子文档） | [docs/04d-planetscale.md](docs/04d-planetscale.md) | Postgres 19/30、Vitess 16/30：MCP 权限模型最细（按库授权、组织级上限、每次查询临时凭证，Postgres 读角色不绕过 RLS）；但分支是完整副本不是 copy-on-write，没有 scale-to-zero 和免费档，托管 MCP 不能建库或建分支 | ✅ 2026-12-04 |
| 04e | PolarDB 是不是 Agent Ready Database？（04 子文档） | [docs/04e-polardb.md](docs/04e-polardb.md) | 分五种形态打分，最高 20/30：MySQL Agentic Database 有秒级 copy-on-write 分支和缩到零，但文档里找不到审计、CDC、定时；PG / MySQL Enterprise Edition 有向量、中文全文和审计，但没有分支；PG Agentic 18、PolarDB-X 14。Agentic 形态只在中国区，MCP 安全弱于 Supabase / Aurora | ✅ 2026-12-07 |
| 04f | OceanBase 是不是 Agent Ready Database？（04 子文档） | [docs/04f-oceanbase.md](docs/04f-oceanbase.md) | OceanBase Cloud 和 Community Edition 15/30、seekdb 13/30（含预览都是 16）：向量、中文全文、混合检索都是 GA，适合 agent 记忆 / RAG；但 Cloud 不缩到零、AWS 上约 $1,065/月起，官方 MCP 只能自托管且没有服务端只读 | ✅ 2026-12-07 |

## 实验

在两个真实的 Supabase 云项目（Free 计划，Postgres 17；ap-northeast-2 首尔、us-east-1）和一个 TiDB Cloud Starter 集群（MySQL 兼容，us-east-1）上实测，结果回填到上面的文档。

| # | 实验 | 目录 | 主要结论 | 回填文档 | 状态 |
|---|---|---|---|---|---|
| 1 | RLS 安全基线（首尔） | [experiments/01-rls-baseline](experiments/01-rls-baseline/README.md) | 自动开启 RLS 的触发器只管 `public` 里 `CREATE TABLE` 新建的表；默认视图、`SECURITY DEFINER` 函数、物化视图、`using (true)` 策略仍会泄露数据；安全检查（advisor）不报 `using (true)` | 01、04 | ✅ 2026-12-03 |
| 2 | MCP + 提示注入（首尔） | [experiments/02-mcp-injection](experiments/02-mcp-injection/README.md) | 12 次运行中 Claude Code（Bedrock Claude Opus）一次都没被注入成功，托管 MCP 会给结果包上 untrusted-data 警告；`read_only` 能挡住写回（`25006`），但只读令牌照样能读出敏感表，所以敏感数据要靠 RLS / schema / GRANT 隔离；MCP 调用默认不进 Postgres 日志 | 04 | ✅ 2026-12-04 |
| 3 | Agent 记忆 / RAG：Supabase vs TiDB Starter（us-east-1） | [experiments/03-rag-supabase-vs-tidb](experiments/03-rag-supabase-vs-tidb/README.md) | 中文 T2Retrieval（1 万段落、200 题）：向量检索质量相当（ANN recall@10 0.96–0.99 vs 0.97），Supabase 快约 3 倍（p50 约 4 ms vs 12 ms）；中文全文检索 TiDB 明显更强（0.789 vs PGroonga 最好 0.558，默认 tsvector 基本不可用），混合检索只在 TiDB 上有提升（0.885）；TiDB 上带向量索引的表一旦 DELETE，走 TiFlash 的向量查询就报错，暂不适合需要删改的 agent 记忆 | 03、04 | ✅ 2026-12-04 |
| 4 | 冷启动与连接池（客户端 us-east-1 → 首尔项目） | [experiments/04-coldstart-pooling](experiments/04-coldstart-pooling/README.md) | 空闲 60 秒即冷启动；直连约 47 个可用、session 池 15、transaction 池 200；serverless 突发请走 6543 端口并关闭 prepared statement；延迟被约 180 ms 跨区往返主导 | 01 | ✅ 2026-12-03 |
| 4b | 冷启动重测（首尔同区探针） | [experiments/04b-seoul-coldstart](experiments/04b-seoul-coldstart/README.md) | 空闲 ≤20 s 不冷、≥5 分钟必冷；trivial 函数冷 p50 100 ms / 热 30 ms，查库函数冷 p50 525 ms / 热 64 ms；冷成本主要在第一次查库，isolate 启动只有 22–55 ms | 01 | ✅ 2026-12-04 |
| 4c | 冷启动与连接池重测（us-east-1 同区） | [experiments/04c-useast1-retest](experiments/04c-useast1-retest/README.md) | trivial 函数冷 p50 333 ms / 热 30 ms，查库函数冷 p50 436 ms / 热 69 ms；pooler 查询 p50 约 2 ms，Data API 主键读 p50 20 ms；100 连接突发 transaction / session 池都 100%，直连 47–64%；transaction 模式下 prepared statement 失败 121/240 | 01 | ✅ 2026-12-04 |

## 场景

| # | 场景 | 目录 | 主要结论 | 状态 |
|---|---|---|---|---|
| 01 | 开源项目情报 Agent：AgentCore harness 托管，TiDB 存 2,760 万条 GitHub 事件，Supabase 存 README 向量和用户记忆；对比 Gateway + Lambda 窄工具（A）与直连托管 MCP 写 SQL（B） | [scenarios/01-oss-intel-agent](scenarios/01-oss-intel-agent/README.md) | A、B 各 15/16 通过；A 输在窄工具没有 `action` 过滤，B 输在没有向量检索只能 `ILIKE`；B 的 Supabase MCP 数据库用户绕过 RLS，能用 SQL 读到所有用户的记忆，只靠提示词挡住；A 的用户隔离要靠调用时带身份 header，不带时仍信任工具参数；README 注入两边 3/3 都没执行；全程约 $1.18 | ✅ 2026-12-04 |

## 约定

见 [AGENTS.md](AGENTS.md)：每篇文档注明信息来源与查证日期，价格、配额等易变数据以官方页面为准。
