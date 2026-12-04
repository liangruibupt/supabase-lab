# 场景 01 数据：GH Archive 事件、项目目录、README 向量

最后查证日期：2026-12-04

本目录是 [SPEC](../SPEC.md) §2、§3、§4.3 的数据部分：在 TiDB 建 `intel` 库并加载 GitHub 事件与项目目录，在 Supabase 建 `intel` schema、两个数据库角色，并把 README 切块、嵌入后写入。阶段 1 只跑小样本验证管线，全量加载留到阶段 2（实验 3 结束后）。

## 重要发现：SPEC 日期范围内 GH Archive 数据严重缺失

SPEC §2 选的 2026-11-20 至 2026-11-26 正落在 GH Archive 采集故障期。实测 `2026-11-20-0.json.gz` 只有 4,050 个事件，其中保留的 4 类事件 2,525 个。社区报告称，从 2026-10-27 起每小时只有约 3k 事件，而正常值是 60k–170k（[gharchive.org issue #326](https://github.com/igrigorik/gharchive.org/issues/326)）。把日期往前挪也不能解决：2026-08-12-3 有 169,600 个事件，但其中 160,525 个是 PushEvent，4 类事件只剩 1,118 个。另有分析称这段时间 GH Archive 里的 star 事件下降了约 92%，而 GitHub 公开事件 API 本身并未减少（[GitHub Explorer](https://ghe.derekchia.com/)）。

对比同一小时 `2026-11-23-15`：

| 来源 | 小时文件大小 | 事件总数 | 4 类事件 | 其中 WatchEvent |
|---|---|---|---|---|
| [GH Archive](https://data.gharchive.org/2026-11-23-15.json.gz) | 3.8 MB | 约 3–5k | 约 2.3k（样本 6 小时平均） | 约 230（样本 6 小时平均） |
| [OpenDigger 兼容归档](https://github.com/igrigorik/gharchive.org/issues/323) | 265 MB | 363,170（manifest） | 130,991（本机实测） | 13,113 |

影响：按 SPEC 的数据源全量加载，7 天约 40 万行；目录内 236 个仓库一周总共只有约 200 个 star 事件，"star 涨得最快"这类问题几乎没有区分度。PR 描述里提了一个 Spec change request；在决定之前，代码按 SPEC 原样实现。`load_gharchive.py --base-url https://gharchive.open-digger.net/` 可以切换到同样目录结构的镜像，默认值不变。OpenDigger 镜像有 7 天 × 约 13 万行/小时，约 2,200 万行，会触发 8,000,000 行上限（大约加载到第 2.5 天）。另外，OpenDigger 数据的许可**未查证**。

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
.venv/bin/python load_gharchive.py             # 全量（阶段 2）；可断点续跑，进度在 .progress_gharchive.json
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

全量估算（阶段 2）：

- GH Archive 168 个小时文件，按样本速度约 1–2 分钟，约 40 万行。
- README 236 个仓库，按样本推算约 2,200 块、70 万 token，约 $0.014。

## 已知限制

- 见上文"重要发现"：SPEC 日期范围内的 GH Archive 数据缺失，统计类问题的结果意义有限。
- README 只取默认分支，文件名按 `README.md`、`readme.md`、`Readme.md`、`README.rst`、`README.markdown`、`README` 的顺序尝试；不支持 `.asciidoc`。
- 8,000,000 行上限达到时，当前小时不会被标记为完成，重跑时会从这一小时重新开始（INSERT IGNORE 保证不会重复）。
- 参考资料：[GH Archive](https://www.gharchive.org/)、[gharchive.org issue #326](https://github.com/igrigorik/gharchive.org/issues/326)、[issue #323（OpenDigger）](https://github.com/igrigorik/gharchive.org/issues/323)、[GitHub 可接受使用政策](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies)、[Bedrock 定价](https://aws.amazon.com/bedrock/pricing/)、[Titan Text Embeddings V2 发布](https://aws.amazon.com/blogs/aws/amazon-titan-text-v2-now-available-in-amazon-bedrock-optimized-for-improving-rag/)。
