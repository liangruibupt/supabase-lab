# 场景 01 数据：GH Archive 事件、项目目录、README 向量

最后查证日期：2026-12-04

本目录是 [SPEC](../SPEC.md) §2、§3、§4.3 的数据部分：在 TiDB 建 `intel` 库并加载 GitHub 事件与项目目录，在 Supabase 建 `intel` schema、两个数据库角色，并把 README 切块、嵌入后写入。阶段 1 只跑小样本验证管线，全量加载留到阶段 2（实验 3 结束后）。

## 重要发现：GH Archive 的 4 类事件在新窗口里同样稀少

SPEC 在 2026-12-04 把窗口改成 **2026-10-13 00:00 至 2026-10-19 23:00 UTC**（左闭右开 `[2026-10-13, 2026-10-20)`），理由是 11-20 至 11-26 正落在 GH Archive 采集故障期（[gharchive.org issue #326](https://github.com/igrigorik/gharchive.org/issues/326)）。阶段 2 全量加载后发现，新窗口的小时文件大小正常（11–15 MB），但其中绝大多数是 `PushEvent`，SPEC 要的 4 类事件只占约 2%。同一小时 `2026-10-13-0` 的本机实测对比：

| 来源 | 小时文件大小 | 事件总数 | 4 类事件 | 其中 PushEvent |
|---|---|---|---|---|
| [GH Archive](https://data.gharchive.org/2026-10-13-0.json.gz) | 14.9 MB | 82,370 | 1,605 | 67,188 |
| [OpenDigger 兼容归档](https://github.com/igrigorik/gharchive.org/issues/323)（`gharchive.open-digger.net`） | 427.6 MB | 605,966 | 150,338 | 292,062 |

所以 GH Archive 在 10 月中旬就已经缺了大部分 PR、Issues、Watch、Fork 事件，SPEC 里"降级前一周"的前提不成立。本次全量加载按 SPEC 用 GH Archive：一周 469,271 行，目录内 236 个仓库只有 3,501 行，vector-db 分类一周只有 9 个 star。评测题里有 3 道因此退化，已在 `eval/questions.yaml` 调整（见 [eval/README.md](../eval/README.md)）。

如果要更有区分度的数据，可以 `load_gharchive.py --base-url https://gharchive.open-digger.net/` 换到 OpenDigger 镜像。按上表推算，一周约 2,500 万行，在 30,000,000 行上限之内。但 OpenDigger 数据的许可**未查证**，换源要改 SPEC §2，本次没有做。

另外，GitHub 2025 年以后的事件里 `PullRequestEvent.action` 多了 `merged`、`labeled` 等取值（一周里 `opened` 121,519，`merged` 87,674，`labeled` 49,178），`prs_opened` 只统计 `opened`，不受影响。

## 数据来源与许可

| 数据 | 来源 | 许可 / 使用条件 |
|---|---|---|
| GitHub 事件 | [GH Archive](https://www.gharchive.org/) 小时文件 `https://data.gharchive.org/YYYY-MM-DD-H.json.gz` | 官网没有写数据许可，**不是** SPEC 里推测的 CC0。仓库代码和文档是 MIT，网站内容是 CC-BY-4.0（见 [gharchive.org README 的 Licenses 一节](https://github.com/igrigorik/gharchive.org#licenses)）。事件本身来自 GitHub 公开 API，受 [GitHub 可接受使用政策第 7 节](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies#7-information-usage-restrictions)约束：研究者可以把公开、非个人信息用于研究，前提是成果开放获取；档案用途也可以使用公开信息；不得用于垃圾信息或出售个人信息。本场景只保留 `actor_login`（公开用户名），不保留邮箱、提交内容等字段。 |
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
.venv/bin/python load_gharchive.py --sample-hours 6   # 样本：在 7 天里均匀取 6 个小时文件（含最后一小时）
.venv/bin/python load_gharchive.py --workers 4 # 全量（阶段 2）；4 个小时文件并行，可断点续跑，进度在 .progress_gharchive.json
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
  - 经 Supavisor 连接时用户名是 `<role>.olwygcmeondftyadcqzl`，主机 `aws-2-us-east-1.pooler.supabase.com`，端口 5432 是 session 模式。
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

## 全量加载结果（2026-12-04，阶段 2）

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

明细见 [`results/gharchive_full.json`](results/gharchive_full.json)（含每个小时文件的读取数、写入数、耗时）和 [`results/readmes_full.json`](results/readmes_full.json)（每个仓库的块数和 token 数）。

Bedrock 花费合计（阶段 1 + 阶段 2）：约 $0.0145，远低于 $1 上限。

## 已知限制

- 见上文"重要发现"：新窗口里 GH Archive 的 4 类事件只有正常量的约 1%，统计类问题的计数都很小。
- README 只取默认分支，文件名按 `README.md`、`readme.md`、`Readme.md`、`README.rst`、`README.markdown`、`README` 的顺序尝试；不支持 `.asciidoc`。
- 30,000,000 行上限达到时，当前小时不会被标记为完成，重跑时会从这一小时重新开始（INSERT IGNORE 保证不会重复）。
- 参考资料：[GH Archive](https://www.gharchive.org/)、[gharchive.org issue #326](https://github.com/igrigorik/gharchive.org/issues/326)、[issue #323（OpenDigger）](https://github.com/igrigorik/gharchive.org/issues/323)、[GitHub 可接受使用政策](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies)、[Bedrock 定价](https://aws.amazon.com/bedrock/pricing/)、[Titan Text Embeddings V2 发布](https://aws.amazon.com/blogs/aws/amazon-titan-text-v2-now-available-in-amazon-bedrock-optimized-for-improving-rag/)。
