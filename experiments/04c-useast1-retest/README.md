# 实验 4c：冷启动与连接池，在 us-east-1 同区域重测

> 实验日期 / 最后查证日期: 2026-12-04
>
> [实验 4](../04-coldstart-pooling/README.md) 的项目在首尔（ap-northeast-2），客户端在 us-east-1，跨太平洋 RTT 约 179 ms，把大部分客户端数字淹没了。本次用一个新建在 **us-east-1** 的 Free 项目、从同一可用区附近的 EC2 重跑同一套测量，客户端数字因此主要反映 Supabase 本身。所有数字来自一次真实运行，原始数据在 [`results/`](results/)。样本量小（冷启动每个时点 n=3，热调用 n=50，查询 n=100），按"数量级 + 分布形状"读，不要当 SLA。官方资料均为改写。

## 结论

| 问题 | 实测结论（客户端与项目同在 us-east-1） |
|---|---|
| Edge Functions 冷启动 | isolate `boot_time` 19–33 ms，和实验 4 一样小。trivial 函数冷调用客户端 **118–359 ms**（n=8，p50 333 ms），热调用 p50 **30 ms**；带 supabase-js 查一次库的函数冷调用 **360–754 ms**（n=9，p50 436 ms），热调用 p50 **69 ms**。 |
| 空闲多久变冷 | 30 s：**0/6** 冷；60 s：**5/6** 冷；5 min、15 min：**12/12** 冷。冷热分界在 30–60 s 之间。 |
| 冷启动和空闲时长有关 | trivial 函数空闲 60 s 后的冷调用约 150 ms，空闲 15 min 后约 320–360 ms（服务端 278–308 ms）；查库函数 60 s 后约 365 ms，15 min 后约 560–750 ms。 |
| 查询延迟 | EC2 → Supavisor 每次查询 p50 **1.8–2.3 ms**（transaction）、**1.9–2.0 ms**（session），已低于一次 TCP connect（2.4 ms）。直连（只能从 Edge Function 内测）p50 **2.5–2.7 ms**。Data API 读一张真实表（主键查找）p50 **19.9 ms**、p95 46 ms。 |
| 连接上限 | session 模式第 16 个、transaction 模式第 201 个连接被拒，和实验 4、文档一致。直连这次只开到 **41** 个（实验 4 是 47），因为 Supavisor 自己在库里挂着 9 个空闲后端。 |
| 突发 100 个短连接 | transaction 池 **100%**（EC2 发起 p50 约 200 ms）；session 池从 EC2 发起也是 **100%**（实验 4 跨区域只有 30%）；直连 **47–64%**。 |
| prepared statement | transaction 模式开 psycopg 自动 prepare，**240 次失败 121 次**；session 模式 30/30 正常。结论同实验 4：transaction 模式必须关。 |

一句话：同区域时 Supavisor 的查询开销小到可以忽略（约 2 ms 一次），Edge Functions 热调用 30–70 ms；但空闲 1 分钟以上几乎一定是冷启动，而且空闲越久冷启动越贵，查库函数要多付 0.3–0.7 s。实验 4 里那些几百毫秒到几秒的数字，主要来自跨区域。

## 环境

| 项 | 值 | 来源 |
|---|---|---|
| 客户端 | AWS EC2 `r8g.xlarge`，`us-east-1a`，只有 IPv4 | 同实验 4；`ip -6 addr` 没有全局地址 |
| Supabase 项目 | ref `<useast1-project-ref>`（`supabase-lab-exp`），`us-east-1`，Free plan，Postgres 17.12，2026-12-03 23:49 UTC 创建 | Management API `GET /v1/projects/{ref}` |
| 算力规格 | API 读不到：`GET /billing/addons` 返回 **HTTP 403**，`missing_permissions: ["infra_add_ons_read"]`。按文档 Free = Nano（[Compute and Disk](https://supabase.com/docs/guides/platform/compute-and-disk)）。实测 `max_connections=60`、`superuser_reserved_connections=3`、`shared_buffers=224 MB`、`max_worker_processes=6`，和实验 4 的首尔项目完全相同 | `pg_settings` |
| 其它 403 | `GET /config/database/postgres` 也返回 403（实验 4 未单独记录） | Management API |
| 连接池配置 | host `aws-2-us-east-1.pooler.supabase.com`，`pool_mode=transaction`，`default_pool_size`、`max_client_conn` 均为 `null`（平台默认） | `GET /config/database/pooler` |
| 直连主机 | `db.<ref>.supabase.co` 只解析到一个 IPv6 地址，没有 A 记录；连接报 `[Errno 101] Network is unreachable`。所以直连仍只能从 Edge Function 里测 | `getaddrinfo` |
| Edge Functions 执行区域 | 所有调用的响应头 `x-sb-edge-region` 和函数内 `SB_REGION` 都是 `us-east-1`（不带 `x-region` 头也一样） | 响应头、函数返回体 |
| 运行时间 | 冷启动序列 2026-12-04 00:51:38 – 01:56:28 UTC；其它测量 00:51–00:58 UTC | `results/02_edge_cold.json`、`results/04_window.txt` |

### 网络基线（n=20，单位 ms）

| 目标 | TCP connect p50 / p95 / p99 | TCP + TLS 握手 p50 / p95 / p99 | 说明 |
|---|---|---|---|
| API 主机 `:443` | 2.2 / 3.3 / 3.8 | 8.4 / 10.0 / 13.9 | Cloudflare（`cf-ray` 后缀 `IAD`） |
| Supavisor `:6543` | 2.4 / 3.1 / 3.3 | 7.5 / 9.4 / 9.6 | 先发 Postgres `SSLRequest` 再握手，不认证 |
| Supavisor `:5432` | 2.4 / 3.5 / 4.4 | 8.4 / 10.3 / 16.8 | 同上 |
| 直连 `:5432` | — | — | IPv6-only，不可达 |

实验 4 里 Supavisor 的 TCP connect 是 178.8 ms，这次是 2.4 ms。TCP 数字取自第二次运行 [`00_env.py`](00_env.py)（第一次没有 TLS 测量，数字几乎一样）。Supavisor 的证书链到 Supabase 自己的根 CA，不在系统信任库里，所以 TLS 计时关了证书校验（只计时，不发凭据）。

## 方法

脚本是实验 4 的拷贝，改动只有三类：项目参数（[`common.py`](common.py) 读 `USEAST1*` 凭据，ref 从项目 URL 推出，`POOLER_HOST`、`PROJECT_REGION` 改成 us-east-1），对象名 `exp4` → `exp4c`，以及下面列出的测量改进。

1. 所有对象只建在 `exp4c` schema、`public.exp4c_items` 表、`exp4c-*` 函数和 `EXP4C_PROBE_TOKEN` 函数 secret 里，没有改任何项目级设置（pooler、Data API、Auth）。
2. 凭据从 key=value 文件读入 Python，不打印；落盘结果经 `common.redact()` 处理，提交前扫过凭据值，没有命中。
3. 同一项目上没有其它实验在跑。本实验自己的连接上限和突发测试（00:52:58–00:57:42 UTC）落在冷启动序列第 1 轮的 300 s 空闲期内，结束约 1 分钟后才取那个冷样本；查询延迟测试（00:51–00:53）和第 1 轮的 30 s、60 s 点重叠。

### 1. Edge Functions 冷启动 vs 热调用（[`02_edge_cold.py`](02_edge_cold.py)、[`06_edge_report.py`](06_edge_report.py)）

- 函数：`exp4c-hello`（trivial）、`exp4c-db`（`npm:@supabase/supabase-js@2`，每次请求对内置存根 `graphql_public.graphql` 做一次 RPC，理由同实验 4），`verify_jwt=false`。
- 顺序：部署 → 部署后首次调用 → 背靠背热调用 **n=50**（同一 keep-alive 连接）→ 空闲 30、60、300、900 s 三轮，每轮的顺序轮换（30/60/300/900，60/300/900/30，300/900/30/60）。每个时点两个函数都调，各调两次：第一次是"空闲后首次"，紧接的第二次作配对样本。"实际空闲"按同一函数上一次调用结束算。
- 每个空闲时点用新的 HTTP 连接，所以这一次的客户端时间**含一次 TCP+TLS 握手**（约 8 ms，见基线）；配对样本复用该连接。
- 冷/热判定：函数模块作用域生成 `isolate_id` 并计数，`invocations==1` 即新 isolate；日志 Boot 事件的 `boot_time` 佐证。
- 服务端时间：`function_edge_logs.execution_time_ms`（按 `sb-request-id` 关联），是网关记录的时长；函数内查询耗时单列为 `query_ms`。

### 2. 查询延迟（[`03_query_latency.py`](03_query_latency.py)，n=100）

- 表：`exp4c.items(id int primary key, payload text)`，1000 行；`simple` = `select 1`，`indexed` = 主键查找。
- EC2 → Supavisor transaction（6543）和 session（5432）：psycopg，`prepare_threshold=None`，单连接串行。
- 直连：EC2 不可达，改用 Edge Function `exp4c-probe`（us-east-1 执行）里的 postgres.js，同时也从那里测了两种池作对照。
- Data API：新增一张真实表 `public.exp4c_items`（同样 1000 行），开 RLS，只给 `anon` `SELECT` 权限和一条 `for select to anon using (true)` 策略，`GET /rest/v1/exp4c_items?id=eq.N`。另保留实验 4 的 `graphql_public.graphql` 存根 RPC 作对照。

### 3. 连接上限（[`04_conn_limits.py`](04_conn_limits.py)）与突发（[`05_burst.py`](05_burst.py)）

- 连接上限：同实验 4。直连由 `exp4c-probe` 同时开 N 个连接、各跑 `pg_sleep(4)`；session / transaction 由 EC2 上 psycopg 多线程各开一个连接跑 `select 1` 后空闲 4 s。出现错误的那一级就停，每级约 4–8 s。
- 突发：100 个并发短连接（连接 → `select 1` → 关），每条路径跑 **3 次**、间隔 5 s（实验 4 每条只跑 1 次）。比实验 4 多了"Edge Function → session 池"。

### 4. prepared statement

同实验 4：psycopg `prepare_threshold=0`，8 线程 × 30 次，走 6543；SQL `PREPARE` + 10 次 `EXECUTE`；session 模式对照。

## 命令

```bash
cd experiments/04c-useast1-retest
python3 -m venv ../../.venv && ../../.venv/bin/pip install -r requirements.txt
PY=../../.venv/bin/python

# 凭据文件默认 ~/.config/supabase-lab/supabase_pat（可用 SUPABASE_LAB_CRED 覆盖），只读 USEAST1* 键
CLIENT_REGION=us-east-1 CLIENT_AZ=us-east-1a CLIENT_INSTANCE=r8g.xlarge $PY 00_env.py
$PY 01_setup.py db secret deploy exp4c-probe   # exp4c schema、public.exp4c_items、probe token、probe 函数
nohup $PY -u 02_edge_cold.py > results/02_edge_cold.log 2>&1 &   # 约 65 分钟
$PY 03_query_latency.py
$PY 04_conn_limits.py direct session tx
$PY 05_burst.py 100 3
$PY 06_edge_report.py                          # 02 跑完、日志入库后
$PY 99_teardown.py                             # api / db / check 三步，见"清理"
```

## 结果

### 1. Edge Functions 冷启动

汇总（冷 = 空闲后首次调用且落在新 isolate；单位 ms）：

| 函数 | 类型 | n | 客户端 p50 / p95 / p99 | 服务端 p50 / p95 / p99 | boot p50 | 函数内查询 p50 / p95 / p99 |
|---|---|---|---|---|---|---|
| exp4c-hello | 冷（各空闲时点合计） | 8 | 332.9 / 358.7 / 359.2 | 288.5 / 309.3 / 309.9 | 30 | - |
| exp4c-hello | 热（背靠背） | 50 | 30.0 / 57.7 / 62.1 | 16.0 / 25.6 / 36.1 | - | - |
| exp4c-db | 冷（各空闲时点合计） | 9 | 436.0 / 679.6 / 739.0 | 382.0 / 572.6 / 596.9 | 32 | 124.7 / 305.8 / 309.7 |
| exp4c-db | 热（背靠背） | 50 | 69.2 / 146.7 / 295.1 | 54.5 / 134.7 / 273.4 | - | 38.2 / 93.1 / 155.2 |

冷样本 n≤9，p95/p99 就是最大的一两个值，只作范围参考。热调用里 `exp4c-db` 有 1 次落到新 isolate（`boot_time` 32 ms），`exp4c-hello` 50 次全在同一个 isolate。

部署后首次调用（不进上表）：`exp4c-hello` 客户端 334.6 ms（服务端 227），`exp4c-db` 1646.1 ms（服务端 1631，函数内查询 1472）。

逐时点分布（每格 3 个值按轮次排列，**粗体**=新 isolate；单位 ms）：

| 函数 | 名义空闲 | 冷/样本 | 实际空闲 (s) | 客户端 | 服务端 | boot | 函数内查询 | 紧接一次客户端 |
|---|---|---|---|---|---|---|---|---|
| exp4c-hello | 30 s | 0/3 | 34.0, 30.7, 30.8 | 94.3, 100.0, 117.7 | 47, 54, 60 | -, -, - | - | 40.6, 53.8, 45.2 |
| exp4c-hello | 60 s | 2/3 | 60.5, 61.1, 60.4 | **158.4**, 98.0, **151.1** | 108, 48, 103 | 30, -, 29 | - | 30.9, 36.7, 39.4 |
| exp4c-hello | 300 s | 3/3 | 300.6, 300.5, 300.3 | **118.3**, **357.6**, **344.8** | 70, 310, 299 | 19, 31, 30 | - | 39.0, 143.3, 36.8 |
| exp4c-hello | 900 s | 3/3 | 900.6, 900.5, 900.7 | **359.3**, **321.0**, **350.1** | 308, 278, 302 | 30, 29, 30 | - | 35.9, 33.6, 41.6 |
| exp4c-db | 30 s | 0/3 | 30.1, 30.2, 30.2 | 361.4, 223.8, 270.7 | 320, 180, 206 | -, -, - | 237.7, 71.4, 66.7 | 162.4, 103.8, 95.5 |
| exp4c-db | 60 s | 3/3 | 60.2, 60.1, 60.2 | **360.4**, **365.1**, **425.4** | 299, 325, 361 | 30, 31, 32 | 124.7, 119.7, 87.4 | 235.6, 89.9, 91.4 |
| exp4c-db | 300 s | 3/3 | 300.2, 300.5, 300.4 | **530.5**, **436.0**, **360.3** | 485, 382, 320 | 31, 33, 32 | 265.8, 110.2, 93.6 | 82.3, 96.8, 289.2 |
| exp4c-db | 900 s | 3/3 | 900.4, 900.4, 900.4 | **753.8**, **568.2**, **556.3** | 603, 527, 514 | 33, 31, 33 | 310.7, 298.4, 282.4 | 362.2, 82.8, 194.3 |

逐条数据：[`results/06_edge_report.json`](results/06_edge_report.json) 的 `points` 和 `per_gap`。

读法：

- **boot 很小，冷启动的大头在别处**：`boot_time` 一律 19–33 ms，但冷调用的服务端时间是 70–603 ms。多出来的部分在 Boot 日志里看不到（调度、加载代码、模块初始化）。
- **冷热分界在 30–60 s**：空闲 30 s 的 6 次全部落回旧 isolate；60 s 时 6 次里 5 次是新 isolate；5 分钟以上全是冷。
- **空闲越久越贵**：trivial 函数 60 s 后的冷调用服务端约 105 ms，15 min 后约 300 ms；300 s 档三个样本里有一个 70 ms、两个约 300 ms，像是两种不同的冷启动路径（推测是代码包是否还在本机缓存里，**未查证**）。查库函数同理，15 min 后服务端 514–603 ms，函数内首次查询 282–311 ms（热 38 ms），首个出站连接要重建。
- **"温"调用也不是热的**：空闲 30 s 落回旧 isolate 的调用，trivial 函数服务端 47–60 ms（背靠背热 16 ms），查库函数 180–320 ms（热 55 ms）。
- **紧接的那一次不保证热**：空闲时点的 24 个配对样本里有 4 次落在了又一个新 isolate 上（例如 `exp4c-db` 900 s 第 1 轮紧接一次 362 ms），同一函数可以同时有多个 isolate。

### 2. 查询延迟（n=100，单位 ms）

EC2 → Supavisor（psycopg；TCP connect 基线 p50 2.4 ms）：

| 路径 | 查询 | 连接耗时 | p50 | p95 | p99 |
|---|---|---|---|---|---|
| transaction 6543 | simple | 91.6（首次，含 DNS） | 1.8 | 2.0 | 2.3 |
| transaction 6543 | indexed | 24.5 | 2.3 | 2.8 | 3.2 |
| session 5432 | simple | 24.3 | 1.9 | 2.2 | 2.2 |
| session 5432 | indexed | 16.9 | 2.0 | 2.1 | 2.8 |
| 直连 | — | — | — | — | — |

查询 p50 比 TCP connect 还低。已建立的连接上一次查询只要一个往返，TCP connect 的计时里还有 socket 创建和握手处理，这是推测，未逐项拆分。

Edge Function `exp4c-probe` 内（us-east-1，postgres.js）：

| 路径 | 查询 | 连接耗时 | p50 | p95 | p99 |
|---|---|---|---|---|---|
| 直连 5432 | simple | 138.1 | 2.5 | 2.6 | 2.8 |
| 直连 5432 | indexed | 119.8 | 2.7 | 2.8 | 3.2 |
| transaction 6543 | simple | 77.7 | 3.3 | 3.6 | 4.4 |
| transaction 6543 | indexed | 71.4 | 6.7 | 7.3 | 7.8 |
| session 5432 | simple | 79.6 | 3.3 | 3.4 | 3.5 |
| session 5432 | indexed | 75.7 | 3.4 | 3.7 | 4.3 |

Edge Function 里经 Supavisor 每次查询比直连多约 1 ms（transaction 模式 indexed 多 4 ms，原因未查证：postgres.js 在 `prepare: false` 时对带参数的查询走 unnamed statement 的 Parse/Bind/Execute，可能多一次往返）。建连仍是池更快（71–80 ms vs 直连 120–138 ms），和实验 4 一样，原因未查证。

Data API（EC2 → `https://<ref>.supabase.co`，复用 keep-alive 连接）：

| 请求 | 状态 | p50 | p95 | p99 | max |
|---|---|---|---|---|---|
| `GET /rest/v1/exp4c_items?id=eq.N`（真实表，主键，RLS 开） | 200 ×100 | 19.9 | 46.3 | 76.6 | 108.2 |
| `POST /rest/v1/rpc/graphql`（`graphql_public` 存根） | 200 ×100 | 31.2 | 54.0 | 89.5 | 119.3 |
| `GET /rest/v1/items`（`Accept-Profile: exp4c`） | 406 | — | — | — | — |

406 的报错原文：`{"code":"PGRST106","hint":"Only the following schemas are exposed: public, graphql_public","message":"Invalid schema: exp4c"}`。Data API 一次主键查询 p50 约 20 ms，比直接走池（2 ms）多约 18 ms，是 Cloudflare → API 网关 → PostgREST 这几跳加 RLS 的开销。

### 3. 连接上限

| 模式 | 最后一个全成功的级 | 第一个出错的级 | 结果 | 准确报错 |
|---|---|---|---|---|
| 直连 5432（Edge Function 内） | 40 | 45 | 41 成功 / 4 失败 | `remaining connection slots are reserved for roles with the SUPERUSER attribute` |
| Supavisor session 5432（EC2） | 15 | 16 | 15 成功 / 1 失败 | `FATAL:  (EMAXCONNSESSION) max clients reached in session mode - max clients are limited to pool_size: 15` |
| Supavisor transaction 6543（EC2） | 200 | 210 | 200 成功 / 10 失败 | `FATAL:  (EMAXCONN) max client connections reached, limit: 200` |

- **直连为什么只有 41**：开始前 `pg_stat_activity` 共 26 行，其中 Supavisor 的空闲后端（`application_name=Supavisor`）就有 **9 个**，是前面查询延迟测试留下的池连接；另有 6 个后台进程（不占 `max_connections`）、PostgREST 2、Supavisor auth_query 2、Storage、pg_cron、pg_net、postgres_exporter、Management API 等各 1。n=40 时总数 66 = 6 个后台进程 + 60，正好打满。实验 4 里 Supavisor 后端没有这么多，所以多开了 6 个。也就是说**直连能用的数量取决于池当时挂着多少后端**，同时用直连和池会互相挤占。
- 打满时，Management API 的 SQL 端点自己也连不上：`SQL HTTP 400: {"message":"Failed to run sql query: FATAL:  53300: remaining connection slots are reserved for roles with the SUPERUSER attribute"}`，所以 n=45 那一级没有 `pg_stat_activity` 样本。Studio 的 SQL 编辑器走的是同一条路（推测，未查证），打满直连时在控制台也查不了库。
- EC2 → 池的建连 p50 34–43 ms（实验 4 跨区域约 1.25 s）。
- transaction 模式 200 个空闲客户端时，Postgres 端总连接只有 22。
- 报错文本里还带着 psycopg 对 pooler 主机另外两个 IP 的重试记录（`Multiple connection attempts failed`），pooler 主机解析出 3 个 IPv4 地址，psycopg 会逐个尝试。

和文档对比（[Compute and Disk › connections](https://supabase.com/docs/guides/platform/compute-and-disk#postgres-replication-slots-wal-senders-and-connections)）：Nano / Micro 的 Database Max Connections 60、Pooler Max Clients 200、Default Pool Size 15，三项吻合。

### 4. Serverless 式突发（100 个并发短连接 × 3 次，单位 ms）

| 发起方 / 路径 | 成功数（3 次） | p50（3 次） | p95（3 次） | p99（3 次） | 总耗时（3 次） | 报错 |
|---|---|---|---|---|---|---|
| Edge Function / 直连 5432 | **64, 47, 49** | 844.8, 958.9, 1003.6 | 973.0, 1103.5, 1076.4 | 984.4, 1106.9, 1085.2 | 1013, 1130, 1109 | 每次 36–53 个失败：`remaining connection slots are reserved for roles with the SUPERUSER attribute` 18–25 次，`sorry, too many clients already` 18–30 次 |
| Edge Function / transaction 6543 | 100, 100, 100 | 549.6, 491.3, 507.4 | 566.3, 515.2, 528.1 | 568.6, 529.2, 529.8 | 578, 711, 534 | 无 |
| Edge Function / session 5432 | 100, 100, 100 | 599.7, 656.2, 608.0 | 726.4, 895.4, 740.0 | 989.2, 959.2, 880.7 | 1075, 986, 993 | 无 |
| EC2 / transaction 6543 | 100, 100, 100 | 211.1, 212.2, 187.7 | 241.4, 231.6, 220.1 | 242.9, 234.6, 221.2 | 250, 243, 240 | 无 |
| EC2 / session 5432 | 100, 100, 100 | 198.2, 217.6, 273.5 | 493.0, 519.0, 520.6 | 569.3, 540.7, 541.8 | 600, 581, 561 | 无 |

另有一次早先的单次运行（脚本改成 3 次之前，未计入上表）：直连 55/100，其余全部 100/100，数字落在上表范围内。

- **session 模式这次没有被拒**：实验 4 从 us-east-1 跨区域打首尔，每个连接要占住约 1.8 s，100 个里只成了 30 个；这次一个短连接从建立到关闭只要几十到几百毫秒，15 个位置周转得过来，p95 比 transaction 模式高出一倍多，像是在排队（Supavisor 是否在 session 模式下等待空位而不是立即拒绝，**未查证**；连接上限测试里"持有不放"的第 16 个是立即被拒的）。
- 直连在突发下仍然只成功约一半，报错和连接上限测试一致。
- Edge Function 内的突发比 EC2 慢（transaction p50 约 500 ms vs 200 ms），postgres.js 在单个 isolate 里同时发起 100 个 TLS 握手，受 isolate CPU 限制（推测，未查证）。

### 5. prepared statement（transaction 模式）

| 测试 | 结果 |
|---|---|
| psycopg `prepare_threshold=0`，8 线程 × 30 次，6543 | **119 成功 / 121 失败**：`InvalidSqlStatementName: prepared statement "_pg3_N" does not exist` 119 次（`_pg3_0` 72、`_pg3_1` 25、`_pg3_2` 22），`DuplicatePreparedStatement: prepared statement "_pg3_0" already exists` 2 次 |
| SQL `PREPARE` 一次，再 10 次 `EXECUTE`，单客户端，6543 | 10/10 成功（低并发下一直拿到同一个后端，不能当作"支持"） |
| 对照：psycopg `prepare_threshold=0`，30 次，session 5432 | 30/30 成功 |

失败率比实验 4（55/240）高一倍多，推测是同区域时查询更快、事务切换更频繁，更容易落到别的后端；机制见实验 4。官方说明见 [Connect › Transaction mode limitations](https://supabase.com/docs/guides/database/connecting-to-postgres#transaction-mode-limitations)。

## 与实验 4 / 4b 对比

实验 4b（[PR #10](https://github.com/liangruibupt/supabase-lab/pull/10)，写作时尚未合并，数字取自其分支 `exp/04b-seoul-coldstart` 的 README）在首尔项目内用一个 Edge Function 作客户端重测了冷启动，只测 Edge Functions，没有测连接池。

| 指标 | 实验 4（首尔项目，客户端 us-east-1） | 实验 4b（首尔项目，客户端首尔 Edge Function） | 实验 4c（us-east-1 项目，客户端 us-east-1 EC2） |
|---|---|---|---|
| 客户端 → 池 TCP RTT p50 | 178.8 ms | — | 2.4 ms |
| `boot_time` | 22–34 ms | 22–55 ms | 19–33 ms |
| trivial 函数冷调用，客户端 | 119–413 ms（每时点 n=1） | p50 99.6 ms（87–107，n=10） | p50 332.9 ms（118–359，n=8） |
| trivial 函数热调用，客户端 p50 | 25.4 ms | 29.7 ms | 30.0 ms |
| 查库函数冷调用，客户端 | 0.82–2.7 s | p50 525 ms（0.26–0.71 s） | p50 436 ms（0.36–0.75 s） |
| 查库函数热调用，客户端 p50 | 653.8 ms（us-east-1 执行查首尔） | 63.7 ms | 69.2 ms |
| 空闲 30 s / 60 s / ≥5 min 冷的比例 | 60 s 起全冷（n=1/点） | 2/6、3/6、12/12（≤20 s 为 0/12） | 0/6、5/6、12/12 |
| 池查询 p50（客户端） | 176–184 ms | — | 1.8–2.3 ms |
| 直连查询 p50（Edge Function 内） | 2.6 ms | — | 2.5–2.7 ms |
| 池查询 p50（Edge Function 内） | 4.7–8.9 ms | — | 3.3–6.7 ms |
| Data API p50 | 249.5 ms（存根 RPC） | — | 31.2 ms（存根 RPC），19.9 ms（真实表） |
| 直连上限 | 47 | — | 41（池挂着 9 个后端） |
| session / transaction 上限 | 15 / 200 | — | 15 / 200 |
| 突发：直连 / tx / session 成功率 | 68% / 100% / 30% | — | 47–64% / 100% / 100% |
| prepared statement（tx 模式）失败 | 55 / 240 | — | 121 / 240 |

读法：

- 实验 4 的"区域比冷启动更要命"成立：查库函数热调用从 654 ms 降到 69 ms，池查询从 179 ms 降到 2 ms，都是跨区域 RTT 去掉后的结果。
- 4b 和 4c 的查库函数冷启动量级一致（p50 约 0.4–0.5 s），热调用也一致（64–69 ms）。
- trivial 函数冷调用 4c 比 4b 慢约 3 倍（服务端 p50 289 vs 83 ms），差在网关记录的服务端时间里，不在客户端网络（4c 的 TLS 握手只有约 8 ms）。可能的原因有两个，都**未查证**：一是 4b 的调用方是同项目的 Edge Function，请求可能走了不同的内部路径；二是两个区域的 Edge Runtime 部署不同。4c 的 60 s 冷样本（服务端约 105 ms）和 4b 接近，差异主要出在空闲 5 分钟以上。
- 冷热分界：4b 测到 20 s 内 0/12 冷、30–60 s 部分冷；4c 30 s 0/6、60 s 5/6，两者都指向"30–60 s 后开始回收"。

## 局限

- 冷启动每个时点只有 3 个样本，p95/p99 是最大值附近的一两个点。
- 冷启动只测了从 EC2 发起、经 Cloudflare 的外部调用；没有测从同区域 Edge Function 内发起（4b 的方式），所以 4b/4c 的 trivial 冷启动差异没法在本实验内拆开。
- 连接上限和突发测试落在冷启动序列第 1 轮的 300 s 空闲期内，查询延迟测试和第 1 轮 30/60 s 点重叠；第 1 轮的样本和后两轮没有看出系统差异，但没有单独隔离。
- `exp4c-db` 的查询仍是对存根函数的 RPC（为了和实验 4 可比）；真实表的 Data API 延迟单独测在查询延迟一节。
- 算力规格没有从 API 读到（403），按 Free plan 和 `pg_settings` 推断为 Nano。
- 直连只能从 Edge Function 里用 postgres.js 测，和 EC2 上的 psycopg 驱动不同。
- Edge Runtime 版本这次没有记录。

## 清理

| 对象 | 状态 | 核对 |
|---|---|---|
| Edge Functions `exp4c-hello`、`exp4c-db`、`exp4c-probe` | 已删除（HTTP 200） | `GET /functions` 里没有 `exp4c-*` |
| 函数 secret `EXP4C_PROBE_TOKEN` | 已删除（HTTP 200） | `GET /secrets` 里没有 `EXP4C*` |
| 本地 `.env`（probe token） | 已删除 | — |
| `public.exp4c_items` 的 `anon` / `authenticated` 权限 | 已 `REVOKE ALL`，Data API 读不到 | `information_schema.role_table_grants` 为空 |
| schema `exp4c`、表 `public.exp4c_items` | **未删除，待项目所有者执行** | `99_teardown.py check` 显示两者仍在 |

Kiro Crew 的安全策略禁止 agent 执行删表语句（规则 `sql-drop-table`），所以数据库对象这一步留给项目所有者。在本目录运行 `python 99_teardown.py db check`（它执行的语句在脚本的 `DB_TEARDOWN` 常量里），或在 Studio 的 SQL 编辑器里删除 `exp4c` schema 和 `public.exp4c_items`。原始输出见 [`results/99_teardown.log`](results/99_teardown.log)。

## 参考资料

- [Compute and Disk](https://supabase.com/docs/guides/platform/compute-and-disk)
- [Connection pooling and limits](https://supabase.com/docs/guides/database/connecting-to-postgres/pooling-and-limits)
- [Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres)
- [Edge Functions › Routing](https://supabase.com/docs/guides/functions/routing)
- [Management API 参考](https://api.supabase.com/api/v1)
- [实验 4](../04-coldstart-pooling/README.md)；实验 4b：[PR #10](https://github.com/liangruibupt/supabase-lab/pull/10)
