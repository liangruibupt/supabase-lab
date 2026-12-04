# 实验 4b：Edge Functions 冷启动，从项目所在区域（首尔）重测

> 实验日期 / 最后查证日期: 2026-12-04
>
> 这是[实验 4](../04-coldstart-pooling/README.md) 第 1 部分（Edge Functions 冷启动）的重测。实验 4 的客户端在 us-east-1、每个空闲时点只有 1 个冷样本，而且和实验 1 同时跑。本次把客户端放进项目区域 ap-northeast-2，每个空闲时点 3 个样本，并补了 10–45 s 几个点找冷热分界。所有数字来自一次真实运行，原始数据在 [`results/`](results/)。样本量仍然小（每个时点 n=3，热调用 n≈50），按"数量级 + 分布形状"读，不要当 SLA。

## 结论

| 问题 | 实测结论（客户端与函数同在首尔） |
|---|---|
| trivial 函数冷调用多慢？ | 客户端 p50 **99.6 ms**（p95 106.4，n=10），服务端 p50 **83 ms**；热调用客户端 p50 **29.7 ms**、服务端 p50 **15 ms**。冷启动净增约 **70 ms**，其中 isolate `boot_time` 只有 22–28 ms。10 个冷样本全部落在 87–107 ms，和空闲 30 s 还是 15 min 无关。 |
| 带 supabase-js 查一次库的函数？ | 冷调用客户端 p50 **525 ms**（p95 704，n=11），热调用 p50 **63.7 ms**。冷启动净增约 **460 ms**，主要花在函数内第一次查询（冷 p50 296 ms vs 热 31 ms），`boot_time` 只有 31–55 ms。空闲 5–15 min 后比空闲 30–60 s 后更慢（p50 约 586 vs 318 ms）。 |
| 空闲多久变冷？ | **≤20 s：0/12 冷**；30 s：2/6；45 s：4/6；60 s：3/6；**≥5 min：12/12 冷**。回收从 20–30 s 开始，但到 5 分钟之前都不确定。 |
| "温"的 isolate 也有代价 | 空闲 20–60 s 后落回旧 isolate 的调用，也比背靠背热调用慢：trivial 函数服务端 p50 50 ms（热 15 ms），查库函数 168 ms（热 52 ms）。 |
| 和实验 4 比 | 实验 4 的 trivial 冷调用 119–413 ms 在首尔收窄到 87–107 ms；查库函数冷调用从 0.8–2.7 s 降到 0.26–0.71 s，热调用从 654 ms（us-east-1 执行）降到 64 ms。实验 4"区域比冷启动更要命"的结论成立；查库函数的冷启动数字主要是被跨区域访问放大的，trivial 函数的高值来自单样本的偶发抖动。 |
| 网关地板 | 首尔内到网关 TCP 建连 p50 **2.3–2.7 ms**，一次不跑函数的网关往返（未知函数名返回 404）p50 **24–30 ms**。trivial 函数热调用（29.7 ms）基本就是这块地板。 |

一句话：在同区域，Supabase Edge Functions 的冷启动对 trivial 函数只多约 70 ms；真正的成本在冷 isolate 里的第一次出站请求（查库函数多约 0.3–0.6 s），而且空闲超过 20–30 s 就可能遇到。对延迟敏感的路径，别指望"刚调过就一直热"。

## 环境

| 项 | 值 | 来源 |
|---|---|---|
| 驱动脚本 | AWS EC2 `r8g.xlarge`，us-east-1（只负责发起 probe 请求，不进入测量值） | 同实验 4 |
| 测量客户端 | Edge Function `exp4b-probe`，带 `x-region: ap-northeast-2` 调用 | 本实验 |
| probe 实际执行位置 | `SB_REGION=ap-northeast-2`；出站经过 Cloudflare `colo=ICN`（`loc=KR`） | 函数环境变量；`https://www.cloudflare.com/cdn-cgi/trace`（[`results/01_info.json`](results/01_info.json)） |
| probe → 目标函数是否留在首尔 | 是。不带 `x-region` 和带 `x-region` 两种调用，响应头 `x-sb-edge-region` 全部是 `ap-northeast-2`，`cf-ray` 后缀全是 `ICN`；目标函数里的 `SB_REGION`、日志 Boot 事件的 `region` 也都是 `ap-northeast-2`（187 次成功调用、28 个 Boot 事件，没有例外） | 响应头、函数返回体、`function_logs` |
| Supabase 项目 | ref `<seoul-project-ref>`，ap-northeast-2，Free plan | Management API |
| Edge Runtime | `supabase-edge-runtime-1.79.1 (compatible with Deno v2.1.4)` | probe 里的 `Deno.version` |
| 运行时间 | 2026-12-04 00:45:32 – 01:55:13 UTC（约 70 分钟） | [`results/02_cold.json`](results/02_cold.json) |
| 并行负载 | 实验 2 在同一项目上跑（`exp2_*` 表、MCP 查询）。按其工作目录的文件时间，活动窗口约 **00:39–00:58 UTC**，和第 1 轮（00:45–01:09）重叠，第 2、3 轮没有重叠。每轮之间抽样 `pg_stat_activity`：客户端连接始终只有 5–6 个（PostgREST、Storage、postgres_exporter、Management API），`exp2_*` 表在 00:45 有 2 张、01:09 起为 0。第 1 轮和后两轮的冷样本没有看出系统差异（见下文） | `results/02_cold.json` 的 `activity` |

### 网络基线（probe → 网关，n=20）

| 测量 | 时刻 | 路由 | p50 | p95 | p99 |
|---|---|---|---|---|---|
| TCP connect `:443` | 开始 | 默认 | 2.7 | 3.3 | 8.7 |
| TCP connect `:443` | 开始 | `x-region` | 2.7 | 2.8 | 3.0 |
| TCP connect `:443` | 结束 | 默认 | 2.4 | 7.6 | 10.9 |
| TCP connect `:443` | 结束 | `x-region` | 2.3 | 2.6 | 2.8 |
| 网关 404 往返（复用连接，n=19） | 开始 | 默认 / `x-region` | 26.1 / 24.4 | 36.4 / 38.8 | 52.7 / 41.8 |
| 网关 404 往返（复用连接，n=19） | 结束 | 默认 / `x-region` | 30.3 / 29.2 | 49.9 / 63.1 | 72.2 / 79.3 |

单位 ms。原始数据：[`01_baseline_start.json`](results/01_baseline_start.json)、[`01_baseline_end.json`](results/01_baseline_end.json)。404 由 `x-served-by: supabase-edge-runtime` 返回，也就是请求已经走完 Cloudflare → Supabase 网关 → Edge Runtime 主进程，只是没有启动用户函数；所以它是"调用一个函数"的固定开销下限。

## 方法

```mermaid
flowchart LR
  D[驱动脚本<br/>EC2 us-east-1] -- "x-region: ap-northeast-2<br/>(不计时)" --> P[exp4b-probe<br/>首尔 Edge Runtime]
  P -- "fetch，计时<br/>Cloudflare ICN" --> H[exp4b-hello]
  P -- "fetch，计时" --> B[exp4b-db]
  B -- "supabase-js RPC" --> R[PostgREST → Postgres]
```

1. **只建本实验的对象**：Edge Functions `exp4b-hello`、`exp4b-db`、`exp4b-probe`，函数 secret `EXP4B_PROBE_TOKEN`（probe 的随机访问令牌，只存在本地 gitignore 的 `.env` 和函数 secret 里）。没有改任何项目级设置。结束后全部删除并核对（见"清理"）。
2. **目标函数**：`exp4b-hello`、`exp4b-db` 是实验 4 的 `exp4-hello`、`exp4-db` 改名后的原样拷贝（`exp4b-db` 也是对内置存根 `graphql_public.graphql` 的 RPC，理由同实验 4）。都用 `verify_jwt=false` 部署（Management API `POST /functions/deploy`）。
3. **客户端在首尔**：`exp4b-probe` 在首尔 Edge Runtime 里用 `fetch()` 调目标函数，用 `performance.now()` 计时，返回原始样本。驱动脚本到 probe 的那一跳不计时。每次采样先打一次网关 404 预热连接，所以目标调用的计时**不含** TCP/TLS 建连。
4. **时点**：部署后首次调用；然后背靠背热调用 n=50；然后空闲 10、20、30、45、60、300、900 s 各一次，按这个顺序跑 3 轮。每个时点两个函数都调（轮流谁先），各调两次：第一次是"空闲后首次"，紧接的第二次作配对热样本。"实际空闲"按上一次调用同一函数的结束时刻算，比名义值多 0.3–3 s（10 s 那档在每轮开头，上一次调用是另一个函数的批次，实际 13–16 s）。
5. **冷/热判定**：函数在模块作用域生成 `isolate_id` 并计数，`invocations==1` 就是新 isolate；日志的 Boot 事件（`boot_time`）佐证，两者完全一致。
6. **服务端时间**：`function_edge_logs.execution_time_ms`（按 `sb-request-id` 关联），是网关记录的时长，含网关到 Edge Runtime 的转发；函数内的查询耗时单列为 `query_ms`。
7. **负载**：全程是单线程串行调用，约 190 次目标调用，加 probe 自身约 30 次。

### 函数间调用的限流（踩到的坑）

第一次正式运行时，热调用阶段 50 次里有 21 次在 probe 内直接抛 `RateLimitError: Rate limit exceeded for trace … Retry after 59121ms`，没有发出请求（[`results/aborted_ratelimit_02_cold.json`](results/aborted_ratelimit_02_cold.json)）。官方文档写明：Edge Function 调用同项目其它 Edge Function 的 `fetch()`，每条调用链（trace）在 60 秒窗口内只有 **30 次**额度，外部请求不受影响（[Recursive / Nested Function Calls](https://supabase.com/docs/guides/functions/recursive-functions)）。实测正好是 1 次预热 + 29 次成功。这一轮作废，改成每个 probe 请求最多 11 次内部调用后重跑；下文全部是重跑的数据。

### 第二个观测点（AWS Lambda）：未做

按简报尝试在 ap-northeast-2 用现有执行角色 `basic-execution-role` 建 Lambda（[`04_lambda.py`](04_lambda.py)、[`lambda/handler.py`](lambda/handler.py)），被拒：

```text
AccessDeniedException ... is not authorized to perform: iam:PassRole on resource:
arn:aws:iam::<aws-account-id>:role/basic-execution-role because no identity-based policy allows the iam:PassRole action
```

本机实例角色没有 `iam:PassRole`，所以跳过，没有改 IAM、没有开 EC2。脚本保留，有权限时可按"命令"一节补测。

## 命令

```bash
cd experiments/04b-seoul-coldstart
python3 -m venv ../../.venv && ../../.venv/bin/pip install -r requirements.txt
PY=../../.venv/bin/python

# 凭据文件默认 ~/.config/supabase-lab/supabase_pat（可用 SUPABASE_LAB_CRED 覆盖），读取逻辑复用实验 4 的 common.py
$PY 01_setup.py secret deploy info baseline tag=start   # 设 EXP4B_PROBE_TOKEN、部署 probe、记录执行位置和网关基线
nohup $PY -u 02_cold.py > results/02_cold.log 2>&1 &     # 部署 exp4b-hello/db，约 70 分钟
$PY 01_setup.py baseline tag=end
$PY 03_report.py                                         # 等 1–2 分钟日志入库后，关联服务端时间，打印表格
# 可选（需要 iam:PassRole）：$PY 04_lambda.py create && $PY 04_lambda.py run && $PY 04_lambda.py delete
$PY 99_teardown.py                                       # 删 exp4b-* 函数和 EXP4B_PROBE_TOKEN，并核对
```

| 文件 | 作用 |
|---|---|
| [`lib.py`](lib.py) | 复用实验 4 的 `common.py`（凭据、脱敏、Management API、统计），加部署、probe 令牌和 probe 客户端 |
| [`functions/`](functions/) | `exp4b-hello`、`exp4b-db`、`exp4b-probe` 源码 |
| `01_setup.py` … `03_report.py`、`99_teardown.py` | 各步骤 |
| [`04_lambda.py`](04_lambda.py)、[`lambda/`](lambda/) | 可选 Lambda 观测点（本次因权限未运行） |
| [`results/`](results/) | 原始 JSON（已脱敏，提交前扫过凭据值，无命中） |

## 结果

### 1. 汇总（冷 = 空闲后首次调用且落在新 isolate；热 = 背靠背批次）

| 函数 | 类型 | n | 客户端 p50 / p95 / p99 (ms) | 服务端 p50 / p95 / p99 (ms) | boot p50 (ms) | 函数内查询 p50 / p95 / p99 (ms) |
|---|---|---|---|---|---|---|
| exp4b-hello | 冷 | 10 | 99.6 / 106.4 / 106.8 | 83.0 / 87.5 / 87.9 | 22.5 | - |
| exp4b-hello | 热 | 49 | 29.7 / 42.7 / 64.2 | 15.0 / 21.6 / 36.0 | - | - |
| exp4b-db | 冷 | 11 | 525.4 / 704.1 / 709.1 | 514.0 / 689.5 / 695.5 | 37.0 | 295.5 / 449.6 / 493.6 |
| exp4b-db | 热 | 49 | 63.7 / 121.1 / 179.1 | 52.0 / 106.4 / 166.6 | - | 31.2 / 51.3 / 58.7 |

- 热调用：`exp4b-hello` 50 次中 1 次 probe 侧 30 s 超时（`TimeoutError: Signal timed out.`），已剔除；49 次都落在同一个 isolate。`exp4b-db` 50 次全部成功，但分布在 3 个 isolate 上（第 1 次是新 isolate，`boot_time` 76 ms，已从热统计里剔除），说明背靠背串行调用也不保证落回同一个 isolate。
- 冷调用的 p95/p99 在 n=10/11 时就是最大的一两个值，只作分布范围参考。
- 部署后首次调用另算（不进上表）：`exp4b-hello` 客户端 860.8 ms（服务端 841），`exp4b-db` 1927.0 ms（服务端 1917），紧接的第二次是 29.3 / 54.9 ms。新版本的第一次调用要多约 0.8–1.9 s。

### 2. 逐时点分布（每格是 3 轮的 3 个值，按轮次排列）

| 函数 | 名义空闲 | 冷/样本 | 实际空闲 (s) | 客户端 (ms) | 服务端 (ms) | boot (ms) | 函数内查询 (ms) | 紧接一次客户端 (ms) |
|---|---|---|---|---|---|---|---|---|
| exp4b-hello | 10 s | 0/3 | 15.8, 14.5, 13.3 | 45.8, 27.2, 57.9 | 20, 13, 43 | -, -, - | - | 22.2, 32.4, 25.4 |
| exp4b-hello | 20 s | 0/3 | 20.6, 20.3, 21.5 | 64.2, 76.1, 60.7 | 51, 60, 49 | -, -, - | - | 26.5, 45.2, 20.7 |
| exp4b-hello | 30 s | 1/3 | 31.1, 31.5, 30.8 | **100.2**, 67.4, 69 | 84, 52, 45 | 27, -, - | - | 41.3, 28.5, 35.5 |
| exp4b-hello | 45 s | 2/3 | 46.5, 45.8, 46.1 | 68.8, **105.8**, **98.9** | 44, 87, 84 | -, 22, 24 | - | 34.9, 32, 32.3 |
| exp4b-hello | 60 s | 1/3 | 60.3, 61.3, 60.3 | **86.9**, 84.4, 55.4 | 73, 66, 42 | 22, -, - | - | 29.2, 25.2, 30.1 |
| exp4b-hello | 300 s | 3/3 | 302.5, 301.2, 302.4 | **106.9**, **90.8**, **102.6** | 82, 77, 88 | 22, 22, 28 | - | 34.3, 31.6, 24.1 |
| exp4b-hello | 900 s | 3/3 | 901.3, 903, 901.9 | **94.7**, **100.2**, **95.4** | 76, 86, 69 | 23, 23, 22 | - | 35.8, 31.9, 39 |
| exp4b-db | 10 s | 0/3 | 10.4, 13.6, 13.6 | 104.5, 88.5, 215.7 | 94, 70, 202 | -, -, - | 25, 44.3, 34.1 | 66.9, 71.8, 239.7 |
| exp4b-db | 20 s | 0/3 | 20.3, 20.5, 20.7 | 139.4, 208.6, 186 | 128, 182, 168 | -, -, - | 26.1, 39.7, 57.8 | 50.6, 51.3, 147.4 |
| exp4b-db | 30 s | 1/3 | 31.4, 30.7, 31 | **259.4**, 252.2, 151.1 | 245, 239, 137 | 35, -, - | 67.3, 53, 52.7 | 74.8, 301, 247.4 |
| exp4b-db | 45 s | 2/3 | 45.7, 46, 45.4 | **318**, **370.4**, 184.6 | 304, 357, 167 | 41, 55, - | 141, 89.7, 68.2 | 56.3, 280.6, 75.7 |
| exp4b-db | 60 s | 2/3 | 60.5, 60.4, 60.5 | **268.1**, 239.5, **697.8** | 249, 225, 682 | 39, -, 37 | 68.1, 66.9, 504.6 | 83.4, 86.2, 75.1 |
| exp4b-db | 300 s | 3/3 | 301.5, 301.4, 301.2 | **561.6**, **628.6**, **394** | 545, 611, 379 | 34, 39, 31 | 362.1, 336.2, 124.6 | 76.3, 104, 102.4 |
| exp4b-db | 900 s | 3/3 | 901.6, 901.6, 902.2 | **710.4**, **609.6**, **525.4** | 697, 598, 514 | 34, 45, 33 | 394.6, 295.5, 310.2 | 86.9, 58.8, 80.3 |

粗体 = 新 isolate（冷）。原始逐条数据：[`results/03_report.json`](results/03_report.json) 的 `rows`。

### 3. 落回旧 isolate 但空闲过的调用

| 函数 | 名义空闲 | n | 客户端 p50 (ms) | 服务端 p50 (ms) | 对照：背靠背热调用服务端 p50 |
|---|---|---|---|---|---|
| exp4b-hello | 10 s | 3 | 45.8 | 20 | 15 |
| exp4b-hello | 20–60 s | 8 | 68.1 | 50 | 15 |
| exp4b-db | 10 s | 3 | 104.5 | 94 | 52 |
| exp4b-db | 20–60 s | 7 | 186.0 | 168 | 52 |

### 4. 与实验 4 对比

| 指标 | 实验 4（客户端 us-east-1） | 实验 4b（客户端首尔） |
|---|---|---|
| 客户端到网关 | TCP 2.1 ms（Cloudflare IAD 就近终结），函数默认在 us-east-1 执行 | TCP 2.3–2.7 ms（Cloudflare ICN），函数在 ap-northeast-2 执行 |
| 每个空闲时点的冷样本 | 1 | 3（另加 10–45 s 四档） |
| 并行负载 | 实验 1 + 本实验的连接压测 | 实验 2（只和第 1 轮重叠） |
| isolate `boot_time` | 22–34 ms | hello 22–28 ms，db 31–55 ms |
| 冷热分界 | "空闲 60 s 已冷，分界在 1 分钟以内" | ≤20 s 从未变冷；30–60 s 约一半；≥5 min 全冷 |
| exp-hello 冷调用客户端 | 119.1–413.3 ms（n=4，含部署后首次） | 86.9–106.9 ms，p50 99.6（n=10） |
| exp-hello 冷调用服务端 | 81–366 ms | 69–88 ms，p50 83 |
| exp-hello 热调用客户端 p50 / p95 / p99 | 25.4 / 53.6 / 92.3 | 29.7 / 42.7 / 64.2 |
| exp-hello 热调用服务端 p50 | 13.0 | 15.0 |
| exp-db 冷调用客户端 | 821.6–2698.8 ms（n=4，函数在 us-east-1 执行，查首尔库） | 259.4–710.4 ms（冷样本 p50 525.4） |
| exp-db 热调用客户端 p50 | 653.8（us-east-1 执行）/ 263.1（`x-region` 首尔执行，但客户端在 us-east-1） | 63.7 |
| exp-db 热调用函数内查询 p50 | 610.8（us-east-1）/ 37.9（`x-region`） | 31.2 |
| 部署后首次调用 | hello 128 ms，db 822 ms | hello 861 ms，db 1927 ms |

读法：

- **trivial 函数**：实验 4 的 hello 本来就在 us-east-1 就近执行，客户端也在 us-east-1，所以两次测的都是"同区域客户端"。区别在样本数和干扰：实验 4 的 300 s、900 s 两个点（181、413 ms）是单样本，这次 6 个同档样本全在 91–107 ms。实验 4 的高值更像是被并行负载或偶发抖动放大，不是冷启动的常态。
- **查库函数**：实验 4 的 0.8–2.7 s 主要是区域错配（函数在弗吉尼亚，库在首尔，每次查询跨太平洋）。同区域下冷调用 0.26–0.71 s，热调用 64 ms，热调用比实验 4 带 `x-region` 的 263 ms 还少约 200 ms，正好是实验 4 里那段从 IAD 入口转发到首尔的跨区域 RTT。
- **冷热分界**：实验 4 只测了 60 s 一个短点，得出"1 分钟内就冷"。这次 10/20 s 共 12 次都是旧 isolate，30–60 s 是概率性的，5 分钟以上必冷。
- **部署后首次调用**这次比实验 4 慢（861 vs 128 ms、1927 vs 822 ms）。只有 1 个样本，原因未查证（可能是首尔节点首次拉取新版本代码包）。

### 5. 并行负载对照

实验 2 只和第 1 轮重叠。冷样本按轮次：hello 第 1 轮 87–107 ms，第 2、3 轮 91–106 ms；db 第 1 轮 259–710 ms，第 2、3 轮 370–698 ms。两组范围重合，没有看出实验 2 带来的系统偏差。

## 分析

- **isolate 启动不是瓶颈**：`boot_time` 22–55 ms，而 trivial 函数冷调用服务端比热调用多约 68 ms（83 vs 15），多出的部分是调度、加载代码，Boot 日志里看不到。这和实验 4 的判断一致。
- **查库函数的冷成本主要在第一次出站请求**：冷 isolate 里的函数内查询 p50 296 ms，热 31 ms，差约 265 ms，占冷启动净增（约 460 ms）的一半以上。supabase-js 的模块初始化和 `boot_time` 加起来只解释几十毫秒。推测是新 isolate 要重新建到 PostgREST 的 HTTPS 连接（DNS + TCP + TLS）以及 supabase-js 的惰性初始化，未逐项拆分。
- **空闲越久，查库冷调用越慢**：30–60 s 档的 5 个冷样本函数内查询 p50 约 90 ms，300/900 s 档的 6 个约 320 ms，而 hello 的冷调用不随空闲变长。推测是 Edge Runtime 之外的某层（出站连接、PostgREST 或 Postgres 端缓存）也随空闲变冷，未查证。
- **旧 isolate 空闲后也会变慢**：空闲 20–60 s 后落回旧 isolate，hello 服务端 50 ms（热 15 ms），db 168 ms（热 52 ms），db 的紧接一次有时也到 240–300 ms。推测是空闲 isolate 被降优先级或出站 keep-alive 连接已断，未查证。
- **同一函数常有多个 isolate**：db 的背靠背热调用分布在 3 个 isolate 上，部分"紧接一次"也落到新 isolate（21 次中 4 次）。平台不保证请求落回刚热起来的那个 isolate。

## 局限

- 每个时点 n=3，冷样本合计 10/11 个，p95/p99 只是最大值附近的点。
- 测量客户端是 Edge Function，probe → 目标函数属于函数间调用（同一 trace、受 30 次/60 s 限流）。它和"首尔的普通外部客户端"走的是同一个 Cloudflare ICN 入口和网关，但不能完全排除平台对函数间调用有不同的内部路由。原计划用 Lambda 做第二个观测点验证，因 `iam:PassRole` 被拒没做。
- 冷/热只在 Free plan 一个项目、一个时段测过；`exp4b-db` 的查询仍是 RPC 存根，不是表查询。
- 驱动脚本到 probe 的那一跳不计时，但 probe 自身在长空闲后也会冷启动，它只影响 probe 返回时间，不影响 probe 内部的计时。

## 清理

运行结束后执行 `99_teardown.py`（[`results/99_teardown.log`](results/99_teardown.log)）：三个函数 `DELETE` 均 HTTP 200，`EXP4B_PROBE_TOKEN` 删除 HTTP 200；复查 `exp4b-*` 函数为 `[]`，`EXP4B_*` secret 为 `[]`；本地 `.env` 已删除。没有创建 Lambda（创建失败），没有其它云资源。

## 参考资料

- [Recursive / Nested Function Calls（函数间调用限流）](https://supabase.com/docs/guides/functions/recursive-functions)
- [Edge Function error: 'Rate limit exceeded for trace'](https://supabase.com/kb/troubleshooting/edge-function-error-rate-limit-exceeded-for-trace-1094d3)
- [Edge Functions › Routing（冷启动与区域）](https://supabase.com/docs/guides/functions/routing)
- [Management API 参考](https://api.supabase.com/api/v1)
- [实验 4：Supabase 冷启动与连接池](../04-coldstart-pooling/README.md)
