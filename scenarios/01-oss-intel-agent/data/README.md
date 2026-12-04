# 场景 01 数据：GitHub 事件（OpenDigger 归档）、项目目录、README 向量

最后查证日期：2026-12-04

本目录是 [SPEC](../SPEC.md) §2、§3、§4.3 的数据部分：在 TiDB 建 `intel` 库并加载 GitHub 事件与项目目录，在 Supabase 建 `intel` schema、两个数据库角色，并把 README 切块、嵌入后写入。阶段 1 跑小样本，阶段 2 用 GH Archive 全量加载，阶段 3a 按 SPEC §2 的第二次变更改用 OpenDigger 归档重新加载 `intel.gh_events`（结果见下文"阶段 3a 重新加载"）。

## 为什么换源：GH Archive 的 4 类事件在这一周只剩约 1%

阶段 2 发现，GH Archive 在 SPEC 窗口 **2026-10-13 00:00 至 2026-10-19 23:00 UTC**（左闭右开 `[2026-10-13, 2026-10-20)`）里的小时文件大小正常（11–15 MB），但绝大多数是 `PushEvent`，SPEC 要的 4 类事件只占约 2%。同一小时 `2026-10-13-0` 的本机实测对比：

| 来源 | 小时文件大小 | 事件总数 | 4 类事件 | 其中 PushEvent |
|---|---|---|---|---|
| [GH Archive](https://data.gharchive.org/2026-10-13-0.json.gz) | 14.9 MB | 82,370 | 1,605 | 67,188 |
| [OpenDigger 兼容归档](https://github.com/igrigorik/gharchive.org/issues/323)（`gharchive.open-digger.net`） | 427.6 MB | 605,966 | 150,338 | 292,062 |

阶段 2 按当时的 SPEC 用 GH Archive 加载了 469,271 行，目录内 236 个仓库只有 3,501 行，评测题有 3 道因此退化。SPEC §2 于 2026-12-04 第二次变更，改用 OpenDigger 归档；阶段 3a 删除了这 469,271 行，换成 OpenDigger 的 27,598,887 行，3 道题已恢复原题。

另外，GitHub 2025 年以后的事件里 `PullRequestEvent.action` 多了 `merged`、`labeled` 等取值（例如 `pingcap/tidb` 一周 `labeled` 800 次、`opened` 98 次），`prs_opened` 只统计 `opened`，不受影响。

## 数据来源与许可

| 数据 | 来源 | 许可 / 使用条件 |
|---|---|---|
| GitHub 事件（阶段 3a 起） | [OpenDigger 的 GH Archive 兼容归档](https://github.com/igrigorik/gharchive.org/issues/323)，小时文件 `https://gharchive.open-digger.net/YYYY-MM-DD-H.json.gz`（`gharchive.open-digger.cn` 会 302 跳转到这里），每小时附 `YYYY-MM-DD-H.manifest.json`（事件数、压缩字节数、各分段的 SHA-256） | **没有单独的数据许可。** 维护方在 [gharchive.org issue #323](https://github.com/igrigorik/gharchive.org/issues/323) 中说明这是公开可访问的归档，任何人都可以下载使用，并打算作为免费公共资源长期维护；OpenDigger 代码仓库 [X-lab2017/open-digger](https://github.com/X-lab2017/open-digger) 是 Apache-2.0。事件同样来自 GitHub 公开 Events API，受下一行所述 GitHub 使用政策约束。维护方在同一 issue 里提到带宽是自费的，所以加载只下载一次、不重复拉取。 |
| GitHub 事件（阶段 1–2，可用 `--base-url` 切回） | [GH Archive](https://www.gharchive.org/) 小时文件 `https://data.gharchive.org/YYYY-MM-DD-H.json.gz` | 官网没有写数据许可，**不是** SPEC 里推测的 CC0。仓库代码和文档是 MIT，网站内容是 CC-BY-4.0（见 [gharchive.org README 的 Licenses 一节](https://github.com/igrigorik/gharchive.org#licenses)）。事件本身来自 GitHub 公开 API，受 [GitHub 可接受使用政策第 7 节](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies#7-information-usage-restrictions)约束：研究者可以把公开、非个人信息用于研究，前提是成果开放获取；档案用途也可以使用公开信息；不得用于垃圾信息或出售个人信息。本场景只保留 `actor_login`（公开用户名），不保留邮箱、提交内容等字段。 |
| 项目目录 | 人工整理的 [`catalog_seed.txt`](catalog_seed.txt)，由 `build_catalog.py` 生成 [`catalog.csv`](catalog.csv) | 仓库名和描述来自 [GitHub REST API](https://docs.github.com/en/rest/repos/repos#get-a-repository) |
| README | `https://raw.githubusercontent.com/<repo>/HEAD/README.md` | 适用各仓库自己的许可；只存前 20,000 字符的切块，用于检索演示 |
| 嵌入 | Amazon Bedrock `amazon.titan-embed-text-v2:0`，参数 `dimensions=1024`、`normalize=true` | 按 [Bedrock 定价](https://aws.amazon.com/bedrock/pricing/)，$0.02 / 100 万输入 token |

## 项目目录（catalog.csv）

种子列表有 241 个仓库，最后保留 236 个。每个仓库先用 GitHub API 取改名后的规范名（小写）和描述，再请求 raw README，返回 200 才保留。结果见 [`results/catalog_verify.json`](results/catalog_verify.json)。

| 分类 | 仓库数 |
|---|---|
| vector-db | 27 |
| llm-inference | 38 |
| agent-framework | 41 |
| database | 48 |
| data-engineering | 40 |
| devtools | 42 |

- 改名后采用新名的有 14 个，例如 `all-hands-ai/openhands` → `openhands/openhands`，`lancedb/lance` → `lance-format/lance`。GH Archive 事件里的仓库名是事件发生时的名字，所以目录用当前名。
- 剔除了 5 个：`microsoft/onnxruntime`（API 返回 404），以及 `transformeroptimus/superagi`、`apache/cassandra`、`elastic/elasticsearch`、`neo4j/neo4j`（没有 README.md 等文件，例如用的是 `.asciidoc` 格式）。
- 包含 `pgvector/pgvector` 和 `pingcap/tidb`。

## 切块规则

见 [`transform.py`](transform.py) 的 `chunk_text`：

1. 截取前 20,000 字符。
2. 按空行分段。能合并的段落合并到不超过 1,500 字符的块里。
3. 超过 1,500 字符的段落，在 1,500 字符之前最后一个换行或空格处切开；找不到合适切点就硬切。

`chunk_no` 从 0 开始。重新加载时用 upsert，并删除旧版本多出来的块。

## 事件过滤规则

见 `transform.normalize_event`：

- 只保留 `WatchEvent`、`ForkEvent`、`PullRequestEvent`、`IssuesEvent`。
- `repo_name` 转成小写。
- 只有 PR 和 Issues 事件保存 `payload.action`，截到 32 字符；其他类型为 NULL。
- 缺字段、id 不是数字、时间格式不对的事件直接丢弃。

## 命令

```bash
cd scenarios/01-oss-intel-agent/data
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt

.venv/bin/python apply_schema.py               # 建 TiDB intel 库 / intel_ro，Supabase intel schema / 角色（可重复运行）
.venv/bin/python build_catalog.py              # 校验目录 → catalog.csv → TiDB intel.repo_catalog
.venv/bin/python load_gharchive.py --sample-hours 2   # 样本：在 7 天里均匀取 2 个小时文件（含最后一小时）
.venv/bin/python load_gharchive.py --workers 4 --insert-threads 3   # 全量：OpenDigger，4 个下载进程 × 3 个 TiDB 连接，可断点续跑，进度在 .progress_gharchive.json
.venv/bin/python load_gharchive.py --days 2026-10-17,2026-10-18,2026-10-19   # 只加载某几天
.venv/bin/python load_gharchive.py --base-url https://data.gharchive.org/ --no-verify   # 切回 GH Archive（没有 manifest）
.venv/bin/python load_readmes.py --limit 20    # 样本：20 个仓库，按分类轮流取，pgvector 和 tidb 排最前
.venv/bin/python load_readmes.py               # 全量（阶段 2），Bedrock 花费上限默认 $1（--max-usd）
.venv/bin/python verify_roles.py               # 检查各账号权限和 RLS 隔离（写入会回滚）
.venv/bin/python -m pytest -q tests            # 单元测试，不需要网络
```

凭证只在 Python 里读取，不打印：

| 文件 | 内容 |
|---|---|
| `~/.config/supabase-lab/supabase_pat` | 只用 `USEAST1*` 和 `kirocrew-test-useast1-token` |
| `~/.config/supabase-lab/tidb.env` | TiDB root 账号 |
| `~/.config/supabase-lab/tidb_intel_ro.env` | 新建，chmod 600：`TIDB_INTEL_RO_USER`、`TIDB_INTEL_RO_PASSWORD` |
| `~/.config/supabase-lab/supabase_intel_roles.env` | 新建，chmod 600：`INTEL_READER_PASSWORD`、`INTEL_MEMORY_PASSWORD` |

## 数据库对象

- TiDB 的 DDL 在 [`sql/tidb_schema.sql`](sql/tidb_schema.sql)（SPEC §3.1 原文，加了 `IF NOT EXISTS`）。只读账号在 [`sql/tidb_roles.sql`](sql/tidb_roles.sql)。注意：TiDB Cloud Starter 的用户名必须带集群前缀，所以实际用户名是 `<prefix>.intel_ro`，完整用户名写在 `tidb_intel_ro.env` 里，方案 A 的 Lambda 和方案 B 的 MCP 都要用这个完整名字。
- Supabase 的 DDL 在 [`sql/supabase_schema.sql`](sql/supabase_schema.sql)：SPEC §3.2 原文，加上 §4.3 的两个角色。
  - `intel_reader`：只有 `select on intel.readme_chunks`。
  - `intel_memory`：只有 `authenticated` 成员资格。
  - 两个角色都设了 `search_path = intel, public, extensions`。Supabase 的 `vector` 扩展装在 `extensions` schema，`intel_reader` 另外有 `usage on schema extensions`。
  - 经 Supavisor 连接时用户名是 `<role>.<useast1-project-ref>`，主机 `aws-2-us-east-1.pooler.supabase.com`，端口 5432 是 session 模式。
- 删除脚本：[`sql/tidb_teardown.sql`](sql/tidb_teardown.sql)、[`sql/supabase_teardown.sql`](sql/supabase_teardown.sql)。Kiro Crew 安全规则禁止 agent 执行 DROP，需要由用户手动运行。

## 样本加载结果（2026-12-04，阶段 1）

| 步骤 | 结果 | 耗时 | 花费 |
|---|---|---|---|
| `apply_schema.py` | TiDB 建了 `intel.gh_events`、`intel.repo_catalog` 和 `intel_ro`（2 条 grant）；Supabase 建了 §3.2 全部对象和两个角色；`intel.*` 的 grant 只有 `authenticated` 对 `memories` 的 S/I/D，以及 `intel_reader` 对 `readme_chunks` 的 SELECT | 秒级 | 0 |
| `build_catalog.py` | 241 个种子 → 236 行，写入 `intel.repo_catalog` | 10.9 s | 0 |
| `load_gharchive.py --sample-hours 6` | 6 个小时文件（11-20 0 时、11-21 9 时、11-22 19 时、11-24 4 时、11-25 14 时、11-26 23 时），读了 62,973 个事件，写入 13,631 行（PullRequestEvent 8,467、IssuesEvent 3,509、WatchEvent 1,407、ForkEvent 248），涉及 11,033 个仓库；其中目录内仓库只有 81 行 | 3.0 s | 0 |
| `load_readmes.py --limit 20` | 20 个仓库 → 183 块，183 次 Bedrock 调用，59,035 个输入 token | 7.0 s | 约 $0.0012 |
| `verify_roles.py` | 结果见 [`results/verify_roles.json`](results/verify_roles.json)，全部符合预期 | 秒级 | 0 |

`verify_roles.py` 检查的内容：

- `intel_reader` 能做 cosine 检索，读 `memories` 被拒绝。
- `intel_memory` 直接读 `readme_chunks` 被拒绝。
- alice 能看到自己的 1 条记忆，bob 看到 0 条；bob 冒充 alice 写入被 RLS 拒绝；`authenticated` 读 `readme_chunks` 被拒绝。
- TiDB 的 `intel_ro` 能 SELECT 目录（236 行）；INSERT 和读 `mysql.user` 都被拒绝；看到的 `exp3` 表数为 0。

明细见 `results/gharchive_sample.json`、`results/readmes_sample.json`。

阶段 1 样本的 13,631 行属于旧窗口 11-20 至 11-26。阶段 2 用 `DELETE FROM intel.gh_events WHERE created_at >= '2026-11-20' AND created_at < '2026-11-27'` 删除了这 13,631 行（安全规则没有拦截 DELETE），所以表里现在只有新窗口的数据。

## 全量加载结果（2026-12-04，阶段 2，GH Archive，已被阶段 3a 替换）

下面的 `gh_events` 数字是阶段 2 的历史记录，这些行已在阶段 3a 删除。README 块（`load_readmes.py`）没有变。

实验 3 的 PR（[#18](https://github.com/liangruibupt/supabase-lab/pull/18)）在 03:19 UTC 出现后开始加载。

| 步骤 | 结果 | 耗时 | 花费 |
|---|---|---|---|
| `load_gharchive.py --sample-hours 1 --cap 5000` | 先用最后一小时 `2026-10-19-23` 冒烟：读 43,906 个事件，写入 1,959 行 | 0.8 s | 0 |
| `load_gharchive.py --workers 4` | 其余 167 个小时文件；整周共读 5,302,799 个事件，保留 469,295 个，写入 469,271 行（24 个重复 id 被 INSERT IGNORE 跳过）。本次 467,312 行 / 67.3 s ≈ **6,945 行/s**；单个小时文件平均 1.6 s，最长 4.5 s | 67.3 s | 0 |
| `load_readmes.py` | 236 个仓库全部有 README，2,089 块，2,089 次 Bedrock 调用，666,904 个输入 token | 118.8 s | 约 $0.0133 |

TiDB Starter 表现：没有出现限流或连接错误，`insert_batch` 的重试一次也没有触发。`intel.gh_events` 的 `data_length` 约 10.2 MB，`index_length` 约 6.8 MB，离免费存储额度很远。30,000,000 行上限没有触发。

按事件类型（窗口内，`intel.gh_events` 共 469,271 行，涉及 212,155 个仓库）：

| 类型 | 行数 | 目录内仓库 |
|---|---|---|
| PullRequestEvent | 277,401 | 1,533 |
| IssuesEvent | 126,151 | 1,049 |
| WatchEvent | 54,933 | 660 |
| ForkEvent | 10,786 | 259 |
| 合计 | 469,271 | 3,501 |

按天：

| 日期 | 行数 |
|---|---|
| 2026-10-13 | 41,628 |
| 2026-10-14 | 66,687 |
| 2026-10-15 | 67,313 |
| 2026-10-16 | 72,359 |
| 2026-10-17 | 68,354 |
| 2026-10-18 | 95,802 |
| 2026-10-19 | 57,128 |

目录内按分类的 star 数（一周）：devtools 290、agent-framework 164、llm-inference 119、database 44、data-engineering 34、vector-db 9。

明细见阶段 2 提交里的 [`results/gharchive_full.json`](https://github.com/liangruibupt/supabase-lab/blob/2485a2e/scenarios/01-oss-intel-agent/data/results/gharchive_full.json)（含每个小时文件的读取数、写入数、耗时；本目录的同名文件已换成阶段 3a 的结果）和 [`results/readmes_full.json`](results/readmes_full.json)（每个仓库的块数和 token 数）。

Bedrock 花费合计（阶段 1 + 阶段 2）：约 $0.0145，远低于 $1 上限。

## 阶段 3a 重新加载（2026-12-04，OpenDigger）

### 步骤与计数

| 步骤 | 结果 | 耗时 |
|---|---|---|
| 加载前 | `intel.gh_events` 469,271 行（阶段 2 的 GH Archive 数据：PullRequestEvent 277,401、IssuesEvent 126,151、WatchEvent 54,933、ForkEvent 10,786） | — |
| 删除旧数据 | `DELETE ... WHERE created_at >= '2026-10-13' AND created_at < '2026-10-20' LIMIT 50000` 循环，删除 469,271 行，剩 0 行 | 12.8 s |
| 分段试跑 1 | 8 个小时文件，4 个下载进程 × 3 个连接：1,137,542 行，73.1 MB/s（压缩字节），25,923 行/s | 43.9 s |
| 分段试跑 2 | 12 个小时文件，6 个进程 × 2 个连接：2,461,388 行，**55.8 MB/s**，24,806 行/s。单流从约 19 MB/s 降到约 10 MB/s，总吞吐反而下降，所以没有再加到 8，正式加载用 4 个进程 | 99.2 s |
| 正式加载 | 其余 148 个小时文件，4 × 3：24,357,065 行，64.5 MB/s，27,027 行/s | 901.2 s |
| 删除窗口外的行 | 删除 `created_at` 不在 `[2026-10-13, 2026-10-20)` 的 357,108 行（见下文） | 93.9 s |
| 加载后 | **27,598,887 行**，全部在窗口内 | — |

合计：165 个小时文件，下载并流式解析 66,893,964,585 字节压缩数据（约 66.9 GB，不落盘），读 103,570,947 个事件，保留 27,955,995 个（没有重复 id），删掉窗口外的 357,108 个后剩 27,598,887 行。下载加写入的墙钟时间约 17.4 分钟（三段相加 1,044 s），加上两次删除约 19.2 分钟，远低于 90 分钟目标。30,000,000 行上限没有触发，没有砍掉任何一天。

加载方式（[`load_gharchive.py`](load_gharchive.py)）：每个下载进程流式读一个小时文件，边 gunzip 边按行处理，先用行首 200 字节判断事件类型（只有约 27% 的行通过，其余 PushEvent 等行不做 JSON 解析），再交给 3 个写入线程，各自一个 TiDB 连接，每批 2,000 行 `INSERT IGNORE`。用进程而不是线程，是因为单个小时文件的解压和解析要约 13 s CPU，线程会被 GIL 卡住。

### manifest 校验

每个小时文件都对照它的 `.manifest.json` 检查三项：事件行数等于 `event_count`；下载的压缩字节数等于 `compressed_bytes`；按 manifest 里各分段的 `size` 切开解压后的数据流，每段的 SHA-256 等于 manifest 的值（每小时 60 段）。

- 已加载的 165 个小时文件：**全部一致**，没有任何不匹配（`results/gharchive_final.json` 的 `manifest_mismatches` 为空）。
- **缺 3 个小时文件**：`2026-10-16-22`、`2026-10-16-23`、`2026-10-17-0` 的 `.json.gz` 和 `.manifest.json` 都返回 404（`curl -I` 复查相同）。这 3 小时按 `created_at` 只有 3,142、3,447、14,535 行（相邻小时约 12–18 万行），是相邻文件里迟到的事件。加载器把 404 记为缺失，不重试。所以 10-16 缺 2 小时、10-17 缺 1 小时的数据，统计上比其他天偏低。

### 窗口外的行

OpenDigger 按采集时间分小时，`created_at` 用的是 GitHub 给的事件时间。加载后发现 357,108 行的 `created_at` 在 10-13 之前：其中 10-12 23 时 15,114 行（窗口起点的正常边缘），其余多数是 `PullRequestEvent`，`created_at` 最早到 2012 年（推测是旧 PR 的事件）。这些行不属于 SPEC §2 的窗口，已删除，方案 B 写不带时间条件的 SQL 时也就不会多算。

### 按类型、按天（窗口内，27,598,887 行）

| 日期 | WatchEvent | ForkEvent | PullRequestEvent | IssuesEvent | 合计 |
|---|---|---|---|---|---|
| 2026-10-13 | 502,481 | 110,109 | 2,664,476 | 1,020,727 | 4,297,793 |
| 2026-10-14 | 455,174 | 106,581 | 2,769,441 | 1,056,963 | 4,388,159 |
| 2026-10-15 | 435,602 | 97,687 | 2,567,050 | 1,105,295 | 4,205,634 |
| 2026-10-16（缺 22、23 时） | 363,303 | 91,293 | 2,258,642 | 963,928 | 3,677,166 |
| 2026-10-17（缺 0 时） | 385,947 | 96,751 | 2,152,718 | 974,714 | 3,610,130 |
| 2026-10-18 | 408,382 | 92,864 | 2,067,863 | 894,629 | 3,463,738 |
| 2026-10-19 | 400,329 | 95,231 | 2,482,180 | 978,527 | 3,956,267 |
| 合计 | 2,951,218 | 690,516 | 16,962,370 | 6,994,783 | 27,598,887 |

目录内 236 个仓库：WatchEvent 35,503、ForkEvent 16,657、PullRequestEvent 108,320、IssuesEvent 61,036。一周 star 按分类：devtools 16,024、agent-framework 7,831、llm-inference 6,795、database 2,385、data-engineering 1,940、vector-db 528（阶段 2 时 vector-db 只有 9）。

### TiDB Starter 表现

- 写入：约 27,000 行/s 持续 15 分钟，`insert_batch` 的重试一次也没触发，没有连接错误或明显的限流（每小时文件的耗时从头到尾稳定在 15–63 s，瓶颈是下载带宽和本机 4 核 CPU）。
- 存储：`information_schema.tables` 里 `intel.gh_events` 的 `data_length` 1.85 GB、`index_length` 1.84 GB，`intel` 库合计 3.44 GiB；`TABLE_STORAGE_STATS` 估算表大小约 2,131 MB、88.6M 个 key。按 [TiDB Cloud Starter 的免费额度](https://docs.pingcap.com/tidbcloud/manage-serverless-spend-limit/)，每个实例每月 5 GiB 行存储、5 GiB 列存储、5,000 万 RU；**超过后会拒绝新连接**。目前在 5 GiB 以内，但余量不大，不要再往这个集群加大表。
- RU：SQL 里看不到（`information_schema.resource_groups` 在 Starter 上不可读），需要在 TiDB Cloud 控制台的 "Capacity used this month" 查看。加载期间和加载后新连接都正常，说明还没触到额度。

### 评测题

`eval/run_eval.py --dry-run` 在新数据上重跑，11 道带 golden 的题全部 `ok`、非空，结果在 [eval/results/20261204T040717Z/dry_run.md](../eval/results/20261204T040717Z/dry_run.md)。阶段 2 替换的 3 道题现在都有区分度，已恢复原题（`eval/questions.yaml`）：

| 题目 | 恢复为 | 新 golden |
|---|---|---|
| N-1 | vector-db 一周 star 前 5 | qdrant 99、pgvector 88、milvus 70、chroma 55、lancedb 55；第 6 名 faiss 40，截断处无并列 |
| N-3 | pgvector/pgvector 每天 star | 10-13 起依次 24、15、11、17、5、8、8，7 天都非零 |
| N-6 | pingcap/tidb 一周新开 issue | 69 |

N-1 和 H-1 现在用同一条 SQL（前 5 与前 3），H-1 额外考 README 引用。

## 已知限制

- OpenDigger 归档缺 3 个小时文件（见下文），这 3 小时的事件只有正常量的 1–8%。
- OpenDigger 按采集时间分小时，同一窗口的边缘事件可能落在窗口外的文件里（10-12 23 时的少量事件在 10-13 0 时文件里，10-19 23 时末尾的事件可能在没加载的 10-20 0 时文件里）。窗口外的行已删除，窗口末尾可能少几分钟的事件。
- 采集器基于 GitHub 公开 Events API，维护方说明无法保证绝对完整。
- README 只取默认分支，文件名按 `README.md`、`readme.md`、`Readme.md`、`README.rst`、`README.markdown`、`README` 的顺序尝试；不支持 `.asciidoc`。
- 30,000,000 行上限达到时，当前小时不会被标记为完成，重跑时会从这一小时重新开始（INSERT IGNORE 保证不会重复）。
- 参考资料：[GH Archive](https://www.gharchive.org/)、[gharchive.org issue #326](https://github.com/igrigorik/gharchive.org/issues/326)、[issue #323（OpenDigger）](https://github.com/igrigorik/gharchive.org/issues/323)、[GitHub 可接受使用政策](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies)、[Bedrock 定价](https://aws.amazon.com/bedrock/pricing/)、[Titan Text Embeddings V2 发布](https://aws.amazon.com/blogs/aws/amazon-titan-text-v2-now-available-in-amazon-bedrock-optimized-for-improving-rag/)。
