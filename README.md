# supabase-lab

围绕 [Supabase](https://supabase.com) 的研究与讨论仓库：它是什么、和 AWS 原生方案及 TiDB 怎么比、是否适合作为 Agent 的数据库。

## 内容

| # | 主题 | 文档 | 一句话结论 | 状态 |
|---|---|---|---|---|
| 01 | Supabase 概览：架构、模块、定价、常见坑 | [docs/01-overview.md](docs/01-overview.md) | 托管 Postgres + Auth/Storage/Realtime/Functions 一体化；托管版只跑在 AWS（无中国大陆/香港 Region），最大的坑是 RLS 未开启 | ✅ 2026-12-03 |
| 02 | Supabase vs AWS 方案（Aurora/RDS + Cognito + AppSync/Lambda + S3 等） | [docs/02-vs-aws.md](docs/02-vs-aws.md) | Supabase 开发体验好、成本低（~100k MAU 约 $151/月 vs AWS $793+，主要差在 Cognito 按 MAU 计费）；AWS 在高可用/容灾上明显领先 | ✅ 2026-12-03 |
| 03 | Supabase vs TiDB（TiDB Cloud Starter/Essential/Dedicated） | [docs/03-vs-tidb.md](docs/03-vs-tidb.md) | 不是同类产品：Postgres BaaS vs 分布式 MySQL 兼容 HTAP；要写扩展/实时分析选 TiDB，要完整后端选 Supabase | ✅ 2026-12-03 |
| 04 | Supabase 是不是 Agent Ready Database？ | [docs/04-agent-ready.md](docs/04-agent-ready.md) | 部分是（23/30）：适合 coding agent 与 AI app builder；"每会话一个临时库"偏弱；不建议让自主 agent 写生产库 | ✅ 2026-12-03 |

## 实验

在真实的 Supabase 云项目（Free 计划，ap-northeast-2 首尔，Postgres 17）上实测，结果回填到上面的文档。

| # | 实验 | 目录 | 主要结论 | 回填文档 | 状态 |
|---|---|---|---|---|---|
| 1 | RLS 安全基线 | [experiments/01-rls-baseline](experiments/01-rls-baseline/README.md) | 自动开启 RLS 的触发器只管 `public` 里 `CREATE TABLE` 新建的表；默认视图、`SECURITY DEFINER` 函数、物化视图、`using (true)` 策略仍会泄露数据；安全检查（advisor）不报 `using (true)` | 01、04 | ✅ 2026-12-03 |
| 2 | MCP + 提示注入 | — | 对比宽权限令牌与只读令牌下，被注入的 agent 能造成多大破坏 | 04 | 🚧 进行中 |
| 3 | Agent 记忆 / RAG：Supabase vs TiDB | — | — | 03、04 | ⏳ 待补充（等 TiDB 凭证） |
| 4 | 冷启动与连接池 | [experiments/04-coldstart-pooling](experiments/04-coldstart-pooling/README.md) | 空闲 60 秒即冷启动，冷 119–413 ms / 热 p50 25 ms；直连约 47 个可用、session 池 15、transaction 池 200；serverless 突发请走 6543 端口并关闭 prepared statement | 01 | ✅ 2026-12-03（首尔同区重测 🚧） |

## 约定

见 [AGENTS.md](AGENTS.md)：每篇文档注明信息来源与查证日期，价格、配额等易变数据以官方页面为准。
