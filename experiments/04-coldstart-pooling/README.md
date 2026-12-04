# 实验 4：Supabase 冷启动与连接池

> 实验日期 / 最后查证日期: 2026-12-03
>
> 所有数字都来自一次真实运行，原始数据在 [`results/`](results/)。样本量不大（每项 n=30 或 n=100），结论按"数量级"读，不要当 SLA。官方资料均为改写，不是原文翻译。
>
> **重测**：Edge Functions 冷启动部分已从项目所在区域（首尔）、每个空闲时点 3 个样本重测，见[实验 4b](../04b-seoul-coldstart/README.md)。同区域下 trivial 函数冷调用约 87–107 ms，冷热分界在空闲 20–30 s 之后，本页第 1 节的冷启动数字偏高。

## 结论

| 问题 | 实测结论 |
|---|---|
| Edge Functions 冷启动有多慢？ | isolate 本身启动（日志里的 `boot_time`）只有 **22–34 ms**；但空闲 **≥1 分钟**后再调用就已经是新 isolate。trivial 函数冷调用客户端延迟 **119–413 ms**，热调用 p50 **25 ms**。引入 supabase-js 并查一次库的函数，冷调用比紧随其后的热调用多 **约 160 ms 到 1 s**。 |
| Free 项目的连接上限 | `max_connections=60` 属实，但扣掉 3 个 superuser 保留位和平台服务自己占的连接，**直连实际只能再开约 47 个**，第 48 个起报错。Supavisor session 模式上限 = pool size **15**，transaction 模式客户端上限 **200**，都和文档一致，第 16 / 201 个连接被拒。 |
| 查询延迟 | 同区域（ap-northeast-2）直连 `select 1` p50 **2.6 ms**，经 Supavisor 约 **5–9 ms**（多 3–6 ms）。从 us-east-1 跨太平洋访问时，网络 RTT（≈179 ms）占绝大部分，池本身的开销几乎看不出来。 |
| prepared statement | transaction 模式下开着 psycopg 自动 prepare，**240 次查询失败 55 次**（`_pg3_N` already exists / does not exist）；session 模式 30/30 正常。transaction 模式必须关 prepared statement。 |
| Serverless 式突发（100 个短连接并发） | 直连成功率 **68%**；transaction 池 **100%**（同区域 p50 534 ms）；session 池 **30%**。 |

一句话：Serverless 场景走 transaction 池（6543）、关 prepared statement，是在 Free/小规格上唯一扛得住突发的方式；Edge Functions 的冷启动成本主要不在 isolate 启动，而在模块初始化、首个出站连接和跨区域调用。

## 环境

| 项 | 值 | 来源 |
|---|---|---|
| 客户端 | AWS EC2 `r8g.xlarge`，`us-east-1a` | `aws ec2 describe-instances`（Kiro Crew 沙箱禁止访问 IMDS，改用 EC2 API 查本机实例） |
| 客户端网络 | 只有 IPv4（无全局 IPv6 地址） | `ip -6 addr` |
| Supabase 项目 | ref `<seoul-project-ref>`，区域 `ap-northeast-2`（首尔），Free plan，Postgres 17.12（aarch64） | Management API `GET /v1/projects/{ref}`、`select version()` |
| 算力规格 | API 读不到：`GET /billing/addons` 返回 **HTTP 403** `Missing required permission(s): infra_add_ons_read`（PAT 没有这个权限）。按文档 Free plan 对应 **Nano**（[Compute and Disk](https://supabase.com/docs/guides/platform/compute-and-disk)）。实测 `max_connections=60`、`shared_buffers=224 MB`、`effective_cache_size=384 MB`、`max_worker_processes=6` | `pg_settings` |
| 连接池配置 | `GET /config/database/pooler`：host `aws-1-ap-northeast-2.pooler.supabase.com`，`pool_mode=transaction`，`default_pool_size` 和 `max_client_conn` 均为 `null`（即平台默认值） | Management API |
| 直连主机 | `db.<ref>.supabase.co` 只有 AAAA 记录（IPv6），客户端连接报 `Network is unreachable` | `getaddrinfo` |
| Edge Runtime | `supabase-edge-runtime-1.79.1 (compatible with Deno v2.1.4)` | 函数日志 |

### 网络基线（TCP connect 时间，n=20）

| 目标 | p50 | p95 | p99 | 说明 |
|---|---|---|---|---|
| Supavisor `:6543` | 178.8 ms | 184.6 ms | 184.7 ms | us-east-1 → 首尔，真实跨区域 RTT |
| Supavisor `:5432` | 179.8 ms | 184.1 ms | 184.9 ms | 同上 |
| API 主机 `:443` | 2.1 ms | 2.7 ms | 2.7 ms | Cloudflare anycast，在 IAD 就近终结 TCP，不代表到首尔源站的 RTT |
| 直连 `:5432` | — | — | — | IPv6-only，客户端不可达 |

因为客户端在 us-east-1、数据库在首尔，下文把测量分成两组：

- **客户端组**：从 EC2 发起，结果里含约 179 ms 的跨区域 RTT，表里给出"减去基线"的列。
- **同区域组**：通过一个只给本实验用的 Edge Function `exp4-probe`，带 `x-region: ap-northeast-2` 头，让它在首尔的 Edge Runtime 里跑，再从那里连直连主机和 Supavisor。直连只能这样测（见上表），这一组也更接近"应用和数据库同区域"的真实部署。

## 方法

1. 所有对象只建在 `exp4` schema 和 `exp4-*` 函数里；没有改任何项目级设置（pooler、Data API、Auth）。实验结束后删除函数、函数 secret 和 `exp4` schema。
2. 同一项目上实验 1 在并行运行，连接数测试里的"基线连接"包括平台服务和其它会话。
3. 负载控制：连接数逐级加，出现错误的那一级就停；每级只保持约 4 秒，没有超过 2 分钟的持续负载。
4. 凭据从 key=value 文件读入 Python，不打印；所有落盘结果都经过 `common.redact()`，并在提交前扫过一遍（没有命中）。

### 1. Edge Functions 冷启动 vs 热调用

- `exp4-hello`：trivial Deno 函数，只返回 JSON。
- `exp4-db`：`import { createClient } from "npm:@supabase/supabase-js@2"`，每次请求做一次 Data API 调用。**限制**：`exp4` schema 没有暴露给 Data API，而本实验不能改 Data API 配置，所以这次查询是对内置存根函数 `graphql_public.graphql` 的 RPC（`.schema("graphql_public").rpc("graphql")`）。它在 Postgres 里执行 `select version()` 后返回一个 JSON 错误对象（本项目没装 pg_graphql），是一次真实的 PostgREST → Postgres 往返，但不是对表的查询。
- 两个函数用 `verify_jwt=false` 部署，请求只带 publishable key。
- 时点：部署后第一次调用；随后空闲 60 s、300 s、900 s 后各调用一次。每个时点后面紧跟一次调用作为配对的热样本。最后每个函数背靠背调用 30 次（热）。`exp4-db` 的热调用再用 `x-region: ap-northeast-2` 测 30 次。
- 判定冷/热：函数在模块作用域生成 `isolate_id` 并计数，`invocations==1` 就是新 isolate；日志里的 Boot 事件（`booted (time: N ms)`）佐证。
- 服务端时间：`function_edge_logs` 的 `execution_time_ms`（按 `sb-request-id` 关联），是网关记录的时长，**包含网关到 Edge Runtime 的转发**；函数内自测的查询耗时在 `query_ms`。

Edge Functions 默认在离调用方最近的区域执行（这里是 `us-east-1`，见响应头 `x-sb-edge-region`），所以不带 `x-region` 时 `exp4-db` 是从弗吉尼亚跨太平洋去查首尔的库。

### 2. 连接上限

- 直连 5432：`exp4-probe` 里用 postgres.js 同时开 N 个连接，每个跑 `select pg_sleep(4)` 占住后端。步长 10, 20, 30, 40, 45, 50, …
- session 5432 / transaction 6543：客户端用 psycopg 多线程同时开 N 个连接，每个跑一次 `select 1` 后保持空闲 4 s（空闲客户端连接也计入客户端上限）。session 步长 5, 10, 14, 15, 16, 20；transaction 步长 25, 50, 100, 150, 190, 200, 210, 250。
- 每一级保持期间，用 Management API 的 SQL 端点抽样 `pg_stat_activity`。

### 3. 查询延迟

- 表：`exp4.items(id int primary key, payload text)`，1000 行。
- `simple` = `select 1`；`indexed` = `select id, payload from exp4.items where id = $1`（主键查找）。
- 每种 n=100，单连接串行执行，连接时间单列。客户端组用 psycopg（`prepare_threshold=None`）；同区域组用 postgres.js（transaction 模式 `prepare: false`，`max: 1`、逐条 await，不触发 pipelining）。
- Data API：`POST /rest/v1/rpc/graphql`（`Content-Profile: graphql_public`），n=100。直接读 `exp4.items` 会被拒，见结果。

### 4. Serverless 式突发

同时发起 100 个短连接：连接 → `select 1` → 关闭。同区域组测直连和 transaction 池，客户端组测 transaction 池和 session 池。延迟 = 连接 + 查询。

## 命令

```bash
cd experiments/04-coldstart-pooling
python3 -m venv ../../.venv && ../../.venv/bin/pip install -r requirements.txt
PY=../../.venv/bin/python

# 凭据文件默认 ~/.config/supabase-lab/supabase_pat（可用 SUPABASE_LAB_CRED 覆盖）
CLIENT_REGION=us-east-1 CLIENT_AZ=us-east-1a CLIENT_INSTANCE=r8g.xlarge $PY 00_env.py
$PY 01_setup.py db secret             # 建 exp4 schema/表，生成 probe token（存本地 .env，已 gitignore）
nohup $PY -u 02_edge_cold.py > results/02_edge_cold.log 2>&1 &   # 部署 exp4-hello/exp4-db，约 22 分钟
$PY 01_setup.py deploy exp4-probe
$PY 03_query_latency.py
$PY 04_conn_limits.py direct session tx
$PY 05_burst.py 100
$PY 06_edge_report.py                 # 等 02 跑完、日志入库后（约 1–2 分钟）
$PY 99_teardown.py                    # 删函数、secret、exp4 schema
```

文件：

| 文件 | 作用 |
|---|---|
| [`common.py`](common.py) | 读凭据、脱敏、Management API、统计 |
| [`functions/`](functions/) | `exp4-hello`、`exp4-db`、`exp4-probe` 源码 |
| [`probe_client.py`](probe_client.py) | 调用 `exp4-probe` |
| `00_env.py` … `06_edge_report.py`、`99_teardown.py` | 各步骤 |
| [`results/`](results/) | 原始 JSON 结果（已脱敏） |

## 结果

### 1. Edge Functions 冷启动

逐个时点（"新 isolate"=该次请求触发了 Boot；服务端 = 网关 `execution_time_ms`）：

| 函数 | 时点 | 新 isolate | boot (ms) | 服务端 (ms) | 客户端 (ms) | 函数内查询 (ms) |
|---|---|---|---|---|---|---|
| exp4-hello | 部署后首次 | 是 | 24 | 81 | 128.2 | - |
| exp4-hello | ↳ 紧接一次 | 否 | - | 16 | 51.5 | - |
| exp4-hello | 空闲 60 s | 是 | 24 | 96 | 119.1 | - |
| exp4-hello | ↳ 紧接一次 | 否 | - | 19 | 37.6 | - |
| exp4-hello | 空闲 300 s | 是 | 22 | 162 | 181.5 | - |
| exp4-hello | ↳ 紧接一次 | 是 | 23 | 72 | 88.4 | - |
| exp4-hello | 空闲 900 s | 是 | 23 | 366 | 413.3 | - |
| exp4-hello | ↳ 紧接一次 | 否 | - | 16 | 29.2 | - |
| exp4-db | 部署后首次 | 是 | 32 | 811 | 821.6 | 637.3 |
| exp4-db | ↳ 紧接一次 | 否 | - | 644 | 657.5 | 626.9 |
| exp4-db | 空闲 60 s | 是 | 34 | 860 | 878.3 | 640.1 |
| exp4-db | ↳ 紧接一次 | 否 | - | 330 | 344.6 | 240.9 |
| exp4-db | 空闲 300 s | 是 | 33 | 2686 | 2698.8 | 736.2 |
| exp4-db | ↳ 紧接一次 | 否 | - | 1641 | 1651.8 | 225.1 |
| exp4-db | 空闲 900 s | 是 | 32 | 1085 | 1095.7 | 837.6 |
| exp4-db | ↳ 紧接一次 | 否 | - | 704 | 717.4 | 622.5 |

热调用（背靠背 n=30）：

| 函数 | 执行区域 | 客户端 p50 / p95 / p99 (ms) | 服务端 p50 / p95 / p99 (ms) | 函数内查询 p50 / p95 / p99 (ms) | 新 isolate |
|---|---|---|---|---|---|
| exp4-hello | us-east-1 | 25.4 / 53.6 / 92.3 | 13.0 / 23.1 / 37.5 | - | 0 / 30 |
| exp4-db | us-east-1 | 653.8 / 782.2 / 855.9 | 640.5 / 773.3 / 844.2 | 610.8 / 689.4 / 757.2 | 1 / 30 |
| exp4-db | ap-northeast-2（`x-region`） | 263.1 / 510.3 / 2126.9 | 251.5 / 497.5 / 2117.1 | 37.9 / 77.2 / 448.2 | 1 / 30 |

读法：

- **isolate 启动很快，但回收也快**：Boot 事件一律 22–34 ms；可空闲 60 s 后就已经是新 isolate，所以本实验的 1 / 5 / 15 分钟三个点**全是冷启动**，冷热分界在 1 分钟以内（具体回收时间未测）。300 s 那次连紧接的第二次也落在了新 isolate 上，说明同一函数可能同时有多个 isolate，请求不保证落回热的那个。
- **trivial 函数**：冷调用客户端 119–413 ms，热调用 p50 25 ms。冷调用的服务端时间（81–366 ms）远大于 boot（约 23 ms），多出的部分是 isolate 调度/加载代码，Boot 日志里看不到。
- **supabase-js + 一次查询**：冷调用比紧随其后的热调用多 160–1050 ms（300 s 那次多约 1 s）。函数内查询在冷 isolate 里多 0–500 ms，主要是首个出站 HTTPS 连接的建立。
- **区域比冷启动更要命**：同一函数在 us-east-1 执行时查首尔的库，热调用查询 p50 611 ms；放到首尔执行（`x-region`）降到 38 ms。网关时间（251 ms）比函数内查询多约 210 ms，是请求从 IAD 的 Cloudflare 入口转发到首尔 Runtime 的那段（≈1 个跨区域 RTT）。
- 官方只定性地说 Edge Functions 有冷启动、低频调用的函数更容易遇到（[Routing](https://supabase.com/docs/guides/functions/routing)），并在 2025 年称冷启动最多加快 97%（[博客](https://supabase.com/blog/persistent-storage-for-faster-edge-functions)），没有给统一时延数字。

### 2. 连接上限

| 模式 | 最后一个全成功的级 | 第一个出错的级 | 结果 | 准确报错 |
|---|---|---|---|---|
| 直连 5432（同区域） | 45 | 50 | 47 成功 / 3 失败 | `remaining connection slots are reserved for roles with the SUPERUSER attribute` |
| Supavisor session 5432（客户端） | 15 | 16 | 15 成功 / 1 失败 | `FATAL: (EMAXCONNSESSION) max clients reached in session mode - max clients are limited to pool_size: 15` |
| Supavisor transaction 6543（客户端） | 200 | 210 | 200 成功 / 10 失败 | `FATAL: (EMAXCONN) max client connections reached, limit: 200` |

细节：

- **直连**：打满时 `pg_stat_activity` 共 65 行，其中 6 个后台进程、本实验 47 个，其余是平台服务（PostgREST、Supavisor、pg_net、pg_cron、postgres_exporter、Auth、Management API 等）。`postgres` 角色不是 superuser（`rolsuper=false`），所以 `superuser_reserved_connections=3` 这 3 个位置用不到。基线时平台服务就占了约 12 个连接，留给应用的直连大约 **60 − 3 − 10 ≈ 47**。
- **session 模式**：每个客户端独占一个后端连接，客户端上限就是 pool size（15）。抽样看到 Supavisor 到 Postgres 的后端数与客户端数一一对应（5→7、10→12、15→15，前两级含池里原有的 2 个）。
- **transaction 模式**：200 个空闲客户端连接时，Postgres 端总连接只有 43，Supavisor 后端 18→27 个。pool size 是 15，多出来的推测是 session 模式池里还没回收的空闲后端（文档说池按 user + db + mode 组合分别计算，[Supavisor FAQ](https://supabase.com/kb/troubleshooting/supavisor-faq-YyP5tI)），这一点未逐一核实。
- 客户端组的连接建立时间 p50 约 1.25 s（≈7 个跨区域 RTT：TCP + TLS + SCRAM 认证 + 启动参数）。

与文档对比（[Compute and Disk › connections](https://supabase.com/docs/guides/platform/compute-and-disk#postgres-replication-slots-wal-senders-and-connections)）：Nano（Free）和 Micro 一样，Database Max Connections 60、Pooler Max Clients 200、Default Pool Size 15。三个数字全部吻合。文档也提醒平台服务会占用同一个总数（[Connection pooling and limits](https://supabase.com/docs/guides/database/connecting-to-postgres/pooling-and-limits)），实测这部分约 10–12 个。

#### Supavisor session 模式和 transaction 模式有什么区别

Supavisor 是 Supabase 的连接池，夹在客户端和 Postgres 之间。两种模式的区别在于**一个后端连接借给客户端多久**：

| | session 模式（5432） | transaction 模式（6543） |
|---|---|---|
| 后端连接归还时机 | 客户端断开时才归还，整个会话独占一个后端 | 每个事务结束就归还，下一个事务可能用另一个后端 |
| 客户端上限 | = pool size（本项目 15），第 16 个直接被拒 | = max client connections（本项目 200），后端只有 15 个，客户端轮流用 |
| 会话级状态 | 都能用：prepared statement、`SET`（非 `SET LOCAL`）、临时表、`LISTEN/NOTIFY`、会话级 advisory lock | 不能跨事务依赖：这些状态留在原来那个后端上，下一个事务未必还在那里 |
| 适合 | 长连接、连接数可控的服务：常驻的应用服务器、后台 worker、需要会话状态的工具（迁移脚本、`pg_dump` 一类），以及只有 IPv4 又想要完整 Postgres 语义的客户端 | 短连接、连接数忽高忽低的场景：Serverless（Lambda、Edge Functions、Vercel 函数）、大量 agent 并发调用、每次请求新开连接的代码 |

本实验的结果正好对应这张表：session 模式第 16 个连接报 `EMAXCONNSESSION`，transaction 模式到第 201 个才报 `EMAXCONN`，而 200 个客户端在 Postgres 端只用了 43 个连接。官方说明见 [Connecting to Postgres › Shared pooler](https://supabase.com/docs/guides/database/connecting-to-postgres#shared-pooler) 和 [Supavisor FAQ](https://supabase.com/kb/troubleshooting/supavisor-faq-YyP5tI)。

### 3. 查询延迟（n=100，单位 ms）

客户端组（us-east-1 → 首尔，基线 TCP RTT p50 178.8 ms）：

| 路径 | 查询 | 连接耗时 | p50 | p95 | p99 | p50 减基线 |
|---|---|---|---|---|---|---|
| transaction 6543 | simple | 1131.3 | 179.1 | 179.3 | 179.5 | 0.3 |
| transaction 6543 | indexed | 1105.0 | 183.8 | 184.0 | 184.6 | 5.0 |
| session 5432 | simple | 1077.1 | 176.2 | 176.4 | 176.5 | −2.6 |
| session 5432 | indexed | 1075.2 | 180.1 | 180.4 | 181.0 | 1.3 |
| Data API（RPC 存根，HTTP 200 ×100） | simple | — | 249.5 | 641.8 | 650.8 | — |
| 直连 | — | — | — | — | — | IPv6 不可达 |

（"减基线"出现负数，是因为基线是另一时刻的 TCP connect 抽样，误差在几毫秒内；结论是池在跨区域场景下的开销淹没在 RTT 里。）

Data API 的分布是双峰：多数在 200–260 ms，约三成在 640 ms 左右，推测是 Cloudflare 到源站的连接复用不稳定，未深究。直接读 `exp4.items`：

```text
HTTP 406 {"code":"PGRST106","hint":"Only the following schemas are exposed: public, graphql_public","message":"Invalid schema: exp4"}
```

同区域组（`exp4-probe`，ap-northeast-2，postgres.js）：

| 路径 | 查询 | 连接耗时 | p50 | p95 | p99 |
|---|---|---|---|---|---|
| 直连 5432 | simple | 154.4 | 2.6 | 2.9 | 3.1 |
| 直连 5432 | indexed | 133.6 | 2.6 | 3.1 | 4.3 |
| transaction 6543 | simple | 91.5 | 5.4 | 5.8 | 6.4 |
| transaction 6543 | indexed | 80.0 | 8.9 | 10.1 | 10.8 |
| session 5432 | simple | 101.0 | 5.6 | 6.6 | 7.5 |
| session 5432 | indexed | 105.4 | 4.7 | 5.5 | 10.4 |

同区域时 Supavisor 每次查询多 2–6 ms（多一跳到独立的池服务器）。建连反而是池更快（80–105 ms vs 直连 134–154 ms），原因未查证。

#### 查询 simple 和查询 indexed 的场景差异

- **simple = `select 1`**：不读任何表，也没有参数，数据库几乎不做事。它测的是**路径本身的开销**：网络往返、连接池转发、协议处理。不同路径之间的差，主要就是这一列的差。
- **indexed = `select id, payload from exp4.items where id = $1`**：一次带参数的主键查找，接近应用里"按 id 取一行"的真实请求。它在 simple 的基础上多了两样：参数绑定（扩展查询协议多发几条消息），以及一次真正的 B-tree 索引查找和取行。

两列的差就是"真正干活"的成本。本实验里这个差很小：表只有几行、全在内存里，一次主键查找远小于 1 ms。同区域 transaction 模式下 indexed 比 simple 多约 3.5 ms，主要来自关掉 prepared statement 后参数化查询每次都要重新解析和规划，以及池转发多出的协议消息。session 模式 indexed 反而比 simple 快 0.9 ms，属于单次运行的抖动。所以这两列只能说明"在小表上路径开销占主导"，不能拿来估计大表或复杂查询的耗时。

### prepared statement（transaction 模式）

| 测试 | 结果 |
|---|---|
| psycopg `prepare_threshold=0`（每条都用服务端 prepared statement），8 线程 × 30 次，6543 | **185 成功 / 55 失败**：`InvalidSqlStatementName: prepared statement "_pg3_N" does not exist` 38 次，`DuplicatePreparedStatement: prepared statement "_pg3_N" already exists` 17 次 |
| SQL `PREPARE` 一次，再在 10 个独立事务里 `EXECUTE`，单客户端，6543 | 10/10 成功（低并发下刚好一直拿到同一个后端，不能当作"支持"） |
| 对照：psycopg `prepare_threshold=0`，30 次，session 5432 | 30/30 成功 |

机制：transaction 模式每个事务结束就把后端还回池，prepared statement 留在原来那个后端上。下一次落到别的后端就"不存在"；落到一个已被别的客户端用同名（psycopg 的 `_pg3_0`、`_pg3_1`…）prepare 过的后端就"已存在"。官方说明共享池在 transaction 模式下不支持 prepared statement，要在驱动里关掉（[Connect › Transaction mode limitations](https://supabase.com/docs/guides/database/connecting-to-postgres#transaction-mode-limitations)）。psycopg 用 `prepare_threshold=None` 关闭，本实验其它所有 psycopg 连接都这么设。

#### prepared statement 有什么价值

普通查询每次都要经过"解析 SQL → 生成执行计划 → 执行"。prepared statement 把前两步做一次，存在后端连接里，之后只发参数、直接执行：

- **省 CPU 和延迟**：重复执行同一条 SQL 时省掉解析和规划。对 `where id = $1` 这种简单查询，省下的通常是零点几毫秒；对 join 多、规划贵的复杂查询，收益更明显。
- **少传数据**：之后每次只发语句名和参数，不再发整条 SQL。
- **参数和 SQL 分开**：参数不会被当成 SQL 解析，防注入。不过这一点来自参数化查询本身，关掉 prepared statement 后用普通的参数化查询（扩展协议的匿名语句）照样有，安全性不受影响。

所以在 transaction 模式下关掉 prepared statement，损失的主要是性能（每次多一次解析和规划），不是正确性或安全性。高频、复杂、对延迟敏感的查询如果确实需要它，有两种做法：走 session 模式或直连（受连接数上限限制），或者用支持在 transaction 模式下跟踪 prepared statement 的连接池（Supabase 的共享池目前不支持，见上面的官方说明）。

### 4. Serverless 式突发（100 个并发短连接，单位 ms）

| 发起方 / 路径 | 成功率 | p50 | p95 | p99 | 总耗时 | 报错 |
|---|---|---|---|---|---|---|
| 同区域 / 直连 5432 | **68%**（68/100） | 882.8 | 5283.7 | 5289.2 | 5316 | 21× `remaining connection slots are reserved for roles with the SUPERUSER attribute`，11× `sorry, too many clients already` |
| 同区域 / transaction 6543 | **100%** | 533.9 | 545.6 | 547.4 | 562 | 无 |
| 客户端 / transaction 6543 | **100%** | 1366.7 | 1396.5 | 1399.9 | 1405 | 无 |
| 客户端 / session 5432 | **30%**（30/100） | 1807.8 | 2392.4 | 2399.0 | 2413 | 70× `(EMAXCONNSESSION) max clients reached in session mode - max clients are limited to pool_size: 15` |

session 模式成功了 30 个而不是 15 个，是因为先完成的连接关闭后腾出了位置。

#### 为什么不同路径的成功率差这么多

100 个连接同时到达，成功率取决于**每个客户端连接要不要独占一个 Postgres 后端**，以及**满了之后是排队还是拒绝**：

- **直连 68%**：每个客户端连接就是一个 Postgres 后端进程。`max_connections=60`，去掉保留位和平台服务，应用只能用约 47 个（见[结果 2](#2-连接上限-1)）。超出的连接立刻被 Postgres 拒绝，没有排队：先是 `remaining connection slots are reserved ...`（只剩超级用户保留位时），然后是 `sorry, too many clients already`（全部占满时）。成功了 68 个而不是 47 个，是因为每个连接只跑一条 `select 1` 就断开，先完成的腾出了位置。p95 高达 5.3 s，推测是连接槽满时新连接在建立阶段等待或重试后才被拒（本实验没有逐个连接拆分耗时，**未查证**）。
- **transaction 池 100%**：Supavisor 最多接 200 个客户端连接，100 个全部接住；后端只有 15 个，但每个客户端只在事务执行的几毫秒里占用后端，其余时间排队等待。所以全部成功，代价是排队：同区域 p50 534 ms，比单个连接慢得多，但没有失败。
- **session 池 30%**：每个客户端从连上到断开都独占一个后端，客户端上限等于 pool size 15，超出的立刻报 `EMAXCONNSESSION`，也不排队。先完成的断开后又放进来一些，最终 30 个成功。
- **客户端组比同区域组慢**（transaction 池 p50 1367 ms vs 534 ms）：成功率一样，但跨区域每次建连要约 7 个往返（TCP、TLS、SCRAM 认证、启动参数），每个往返约 179 ms。

结论：Serverless 和 agent 这类连接数忽高忽低、每次请求都新建连接的负载，要走 transaction 池（6543），并在驱动里关掉 prepared statement。直连和 session 池都是"超了就拒"，只适合连接数可控的常驻服务。

## 局限

- 每个时点只有 1 个冷样本，冷启动数字的离散度没有统计意义上的刻画；isolate 的确切回收时间（< 60 s）未测。
- 冷启动是在默认路由（us-east-1 执行）下测的，没有在 `x-region: ap-northeast-2` 下重复冷启动序列。
- 冷启动期间同一项目上还在跑本实验的连接测试和实验 1，`exp4-db` 300 s 那个点（2.7 s）可能受到干扰。
- Data API 测的是对内置存根函数的 RPC，不是对 `exp4` 表的索引查询（不能改 Data API 配置）。
- 算力规格没有从 API 直接读到（403），按 Free plan 和 `max_connections` 推断为 Nano。
- 直连只能从 Edge Function 内测，驱动是 postgres.js，和客户端组的 psycopg 不同。

## TiDB Starter 冷启动 ⏳ 待补充

计划用同样的方法测 TiDB Cloud Starter 从缩到零恢复的首个查询延迟（空闲 1 / 5 / 15 分钟）、以及经 Serverless Driver（HTTP）与 MySQL 协议的查询延迟和突发连接成功率，与上面的 Supabase 数字并列对比。**目前还没有 TiDB Cloud 凭据，这一节等拿到凭据后补测。**

## 参考资料

- [Compute and Disk](https://supabase.com/docs/guides/platform/compute-and-disk)
- [Connection pooling and limits](https://supabase.com/docs/guides/database/connecting-to-postgres/pooling-and-limits)
- [Connect to your database](https://supabase.com/docs/guides/database/connecting-to-postgres)
- [Supavisor FAQ](https://supabase.com/kb/troubleshooting/supavisor-faq-YyP5tI)
- [Edge Functions › Routing（冷启动说明）](https://supabase.com/docs/guides/functions/routing)
- [Persistent Storage and 97% Faster Cold Starts for Edge Functions](https://supabase.com/blog/persistent-storage-for-faster-edge-functions)
- [Management API 参考](https://api.supabase.com/api/v1)
