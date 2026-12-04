# 实验 3：Agent 记忆 / RAG，Supabase vs TiDB Cloud Starter（us-east-1）

> 实验日期 / 最后查证日期: 2026-12-04（实测 02:10–03:25 UTC）
>
> 所有数字来自一次真实运行，原始数据在 [`results/`](results/)（已脱敏，不含任何凭证）。每项 n=200 条查询或 n=100 次循环，冷启动每档只有 2 个样本（HNSW、RRF、TiFlash 等名词解释和结果 3、5、6 的读法，写在对应结果小节的下面），结论按"数量级"读，不要当 SLA。官方资料均为改写，不是原文翻译。

## 结论

| 问题 | Supabase（Free，pgvector 0.8.2 + PGroonga 3.2.5） | TiDB Cloud Starter（v8.5.3，MySQL 模式） |
|---|---|---|
| 向量检索能不能用 | 能。HNSW，`ef_search=40` 时 ANN recall@10 **0.964**，`ef_search=100` 时 **0.990** | 能。Starter us-east-1 上 `VECTOR(1024)` + HNSW 正常建索引并被优化器使用，ANN recall@10 **0.970** |
| 向量检索延迟（同区域，p50 / p95） | **3.7 / 4.6 ms**（ef40），4.9 / 5.4 ms（ef100） | **12.3 / 18.2 ms** |
| 中文关键词检索 | 默认 `tsvector` 完全不能用（195/200 条查询 0 命中）。平台提供 **PGroonga**（没有 zhparser / pg_jieba），最好的组合（客户端 jieba 分词 + `scorer_tf_idf`）recall@10 **0.558** | **`FULLTEXT ... WITH PARSER MULTILINGUAL` 在 Starter us-east-1 可用**，直接传整句中文，BM25 排序，recall@10 **0.789**，MRR **0.899**，p50 11.2 ms |
| 混合检索（RRF，客户端融合） | 对比纯向量没有提升（0.853 vs 0.857） | 比纯向量高 3 个点（**0.885** vs 0.855） |
| 写后读（Agent 记忆） | 100/100 次写入后立刻可见（同连接和另一连接都可见），写入到另一连接读到 p50 **12.4 ms** | 默认计划（2000 行小表走 TiKV 全表扫）100/100 可见，p50 **33 ms**；**强制走 TiFlash 向量索引时 200/200 次读都报错**，见下一行 |
| 删除后的向量查询 | 正常 | **重现了一个严重问题**：在带 HNSW 向量索引的表上执行任何 `DELETE` 后，走 TiFlash 向量索引的查询一直报 `read_block failed in columnar`，10 分钟内不恢复，`COMPACT TIFLASH REPLICA` 也不能恢复。全文检索和强制 TiKV 的向量查询不受影响 |
| 冷启动 | 不缩到零（实验 4 已测） | 空闲 5 分钟：看不出冷启动；空闲 15 分钟：新连接 **656–943 ms**（热连接 58–71 ms），首个向量查询 **59–61 ms**（随后 10–11 ms） |
| 成本 | Free plan $0；本实验占 249 MB，项目库总计 456 MB（Free 上限 500 MB） | 估算约 **9.2 万 RU**（≈ $0.009，免费额度每月 5000 万 RU）；向量 / 全文查询走 TiFlash，`ru_consumption` 显示接近 0，TiFlash 部分可能没计入 |

一句话：在这份 1 万条中文段落的数据上，两边的**向量检索质量持平**，Supabase 同区域延迟低约 3 倍；**中文全文检索 TiDB 明显更好**，混合检索也只有 TiDB 有收益；但 TiDB Starter 当前版本在**删除行后向量索引查询直接报错**，对需要删改记忆的 Agent 是阻断问题，上线前必须复测。

## 环境

| 项 | 值 | 来源 |
|---|---|---|
| 客户端 | AWS EC2 `r8g.xlarge`，`us-east-1a`，只有 IPv4 | `aws ec2 describe-instances`（沙箱禁止访问 IMDS） |
| Supabase | ref `<useast1-project-ref>`，us-east-1，Postgres 17.12（aarch64），Free plan。`max_connections=60`、`shared_buffers=224 MB`、`maintenance_work_mem=32 MB`、`max_parallel_maintenance_workers=1` | Management API、`pg_settings`（[00_env.json](results/00_env.json)） |
| Supabase 连接 | Supavisor **session 模式**（`:5432`，IPv4）；直连主机只有 IPv6，客户端不可达 | `GET /config/database/pooler` |
| Supabase 可用扩展（与本实验相关） | `vector 0.8.2`、`pg_trgm 1.6`、`pgroonga 3.2.5`、`rum 1.3`；**没有** `zhparser`、`pg_jieba`、`pg_bigm`、`pg_search` | `pg_available_extensions` |
| TiDB | TiDB Cloud Starter，`8.0.11-TiDB-v8.5.3-serverless`，us-east-1，公网端点 + TLS | `select version()` |
| 网络基线（已开连接上 `SELECT 1`，n=50） | Supabase pooler p50 **1.9 ms**；TiDB p50 **3.9 ms** | [00_env.json](results/00_env.json) |
| Embedding | Amazon Bedrock `amazon.titan-embed-text-v2:0`，**1024 维**，`normalize=true`（余弦 = 内积） | [02_embed.json](results/02_embed.json) |
| 客户端驱动 | Python 3.12，psycopg 3（Postgres）、PyMySQL（TiDB），单连接串行查询 | — |

## 数据集

- **来源**：[mteb/T2Retrieval](https://huggingface.co/datasets/mteb/T2Retrieval)（C-MTEB 中文检索集之一，数据卡标注 **Apache-2.0**；上游为 [T2Ranking](https://github.com/THUIR/T2Ranking)，段落来自公开网页，查询来自搜索日志并经人工标注）。只用了公开文本，没有写入任何凭证、个人数据或私有内容。
- **抽样**（[01_dataset.py](01_dataset.py)，seed=42）：从 dev 集抽 **200 条**有 1–10 个相关段落的查询，保留它们标注的全部 **867** 个相关段落，再随机补干扰段落到 **10,000 条**。按全文去重（这份样本里没有重复），每段截断到 1000 字（中位数 473 字）。
- **相关性标注**：mteb 版 qrels 已经二值化（全部 score=1），每条查询平均 4.33 个相关段落。
- **基准上限**：本地 numpy 精确余弦 top-10 的 recall@10 = **0.867**，MRR@10 = 0.934。这是这个 embedding 模型在这份数据上的天花板，数据库里的 ANN 结果只能逼近它。
- **Bedrock 用量**：10,200 次调用，**6,251,986** 个输入 token，按 Titan Text Embeddings V2 按需单价 $0.00002 / 1K token 估算 **$0.125**，远低于 $3 预算。单价来自 [Bedrock 定价](https://aws.amazon.com/bedrock/pricing/)，该页为动态渲染，本次没有抓取到原文核对（**未查证**）；即使单价高 10 倍也只有 $1.25。

## 方法

```mermaid
flowchart LR
  D[T2Retrieval 抽样<br/>1 万段落 + 200 查询] --> E[Bedrock Titan V2<br/>1024 维]
  E --> N[numpy 精确 top-10<br/>ANN 基准]
  E --> S[(Supabase exp3<br/>pgvector HNSW + PGroonga + pg_trgm)]
  E --> T[(TiDB exp3<br/>TiFlash + HNSW + FULLTEXT)]
  S & T --> M[同一批查询<br/>预热 1 轮 + 计时 1 轮]
```

| 步骤 | 脚本 | 说明 |
|---|---|---|
| 0 | [00_env.py](00_env.py) | 环境与 `SELECT 1` 网络基线 |
| 1 | [01_dataset.py](01_dataset.py) | 下载、抽样、去重 |
| 2 | [02_embed.py](02_embed.py) | Bedrock embedding（12 并发），算精确 top-10，记 token 数 |
| 3 | [03_ingest.py](03_ingest.py) | 建表（[sql/supabase_setup.sql](sql/supabase_setup.sql)、[sql/tidb_setup.sql](sql/tidb_setup.sql)），两边都用 200 行一批的多行 `INSERT`；Supabase 另测 `COPY`；之后单独计时建索引 |
| 4 | [04_search.py](04_search.py) | 向量 / 关键词 / 混合检索，每种方法 200 条查询先预热一轮，再逐条计时一轮 |
| 5 | [05_memory_loop.py](05_memory_loop.py) | Agent 记忆写后读：插入 1 条记忆，立刻在同一连接和另一连接上做 top-1 向量查询，看是否返回刚插入的 id |
| 5b–5e | [05b](05b_tidb_tiflash_probe.py)、[05c](05c_tidb_delete_probe.py)、[05d](05d_tidb_docs_delete.py)、[05e](05e_tidb_after_delete.py) | 隔离第 5 步里 TiDB TiFlash 读报错的原因 |
| 6 | [06_tidb_coldstart.py](06_tidb_coldstart.py) | TiDB 空闲 5 / 15 分钟后的连接和首查延迟，在其他步骤的空闲窗口里跑（窗口内本实验不碰 TiDB） |
| 7 | [07_cost.py](07_cost.py) | TiDB 每类语句的 RU（`@@tidb_last_query_info`），Supabase 存储占用 |
| 99 | [99_teardown.py](99_teardown.py) | 执行 [sql/supabase_teardown.sql](sql/supabase_teardown.sql) 和 [sql/tidb_teardown.sql](sql/tidb_teardown.sql) 并列出剩余对象 |

指标：

- **ANN recall@10**：数据库返回的 top-10 和 numpy 精确 top-10 的重合比例，只衡量索引的近似误差。
- **recall@10 / MRR@10**：按人工标注算，衡量"能不能找到对的段落"。
- **延迟**：从客户端发出到取完结果，单连接串行，热缓存，n=200。

### 复现

```bash
cd experiments/03-rag-supabase-vs-tidb
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# 凭证：~/.config/supabase-lab/supabase_pat（USEAST1* 键）和 ~/.config/supabase-lab/tidb.env，
# 可用 SUPABASE_LAB_CRED / TIDB_LAB_CRED 覆盖；脚本不打印也不写出任何凭证
curl -sL -o data/t2_corpus_dev-00000-of-00001.parquet  https://huggingface.co/datasets/mteb/T2Retrieval/resolve/main/corpus/dev-00000-of-00001.parquet
curl -sL -o data/t2_queries_dev-00000-of-00001.parquet https://huggingface.co/datasets/mteb/T2Retrieval/resolve/main/queries/dev-00000-of-00001.parquet
curl -sL -o data/t2_data_dev-00000-of-00001.parquet    https://huggingface.co/datasets/mteb/T2Retrieval/resolve/main/data/dev-00000-of-00001.parquet
.venv/bin/python 01_dataset.py && .venv/bin/python 02_embed.py
.venv/bin/python 03_ingest.py supabase && .venv/bin/python 03_ingest.py tidb
.venv/bin/python 04_search.py supabase && .venv/bin/python 04_search.py tidb
.venv/bin/python 05_memory_loop.py supabase && .venv/bin/python 05_memory_loop.py tidb && .venv/bin/python 05_memory_loop.py tidb_tiflash
.venv/bin/python 06_tidb_coldstart.py <tag> 5 5 15 15   # 期间不要有其他 TiDB 流量
.venv/bin/python 07_cost.py
.venv/bin/python 99_teardown.py
```

`data/`（语料、embedding）和 `.venv/` 已 gitignore。

## 结果 1：写入与建索引

| 项 | Supabase | TiDB Starter |
|---|---|---|
| 多行 `INSERT`（200 行/批，1 万行，每行约 9 KB 向量文本） | **3.5 s，2,822 行/s** | **10.0 s，1,002 行/s** |
| `COPY` | 4.7 s，2,126 行/s（这次反而比批量 INSERT 慢，单次样本，看作持平） | — |
| 向量索引前置条件 | 无 | 先 `ALTER TABLE docs SET TIFLASH REPLICA 1`：DDL 0.07 s，副本 **30.1 s** 后 `AVAILABLE=1` |
| 向量索引 | `CREATE INDEX ... USING hnsw (embedding vector_cosine_ops)`：**24.7 s**；建到第 6,966 行时提示 `hnsw graph no longer fits into maintenance_work_mem`（32 MB），后半段变慢 | `ADD VECTOR INDEX ... USING HNSW`：DDL **23.8 s** 才返回，返回时 `information_schema.tiflash_indexes` 已显示 10,000 行全部建好（`ROWS_STABLE_NOT_INDEXED=0`），可以立即使用 |
| 关键词索引 | pg_trgm GIN **14.6 s**（73 MB）；PGroonga **6.4 s** | `ADD FULLTEXT INDEX ... WITH PARSER MULTILINGUAL`：**8.0 s**，DDL 返回后立刻可查 |
| 空间 | `exp3.docs` 含索引 218 MB（HNSW 78 MB、trgm 73 MB） | `information_schema.tables` 的 `DATA_LENGTH` 显示 0（Starter 不报） |

从 0 到"向量检索可用"，Supabase 约 28 s（写入 + HNSW），TiDB 约 64 s（写入 + TiFlash 副本 + 向量索引）。官方说 TiDB 向量索引在 TiFlash 上异步构建，但在这个数据量下 DDL 是等建完才返回的。

### 什么是 TiFlash

TiFlash 是 TiDB 的**列式存储引擎**，和行式存储 TiKV 配合使用。给表加上 TiFlash 副本后，TiKV 里的数据通过 Raft Learner 异步、实时地复制一份到 TiFlash，以列存方式保存；优化器可以把分析类查询放到 TiFlash 上并行执行（MPP），事务和点查仍走 TiKV。

和本实验相关的三点：

- TiDB 的**向量索引和全文索引都建在 TiFlash 上**，所以建向量索引前要先 `ALTER TABLE ... SET TIFLASH REPLICA 1`，本实验等了约 30 s 副本才可用（见上表）。
- 小表时优化器可能不走 TiFlash：结果 5 的 2000 行记忆表默认计划在 TiKV 上全表扫描，没用向量索引。
- 本实验发现的严重问题出在 TiFlash：带向量索引的表做过 `DELETE` 后，走 TiFlash 向量索引的查询一直报 `read_block failed in columnar`（[详见](#tidb删除行后-tiflash-向量查询报错)）。

参考：[TiFlash 概览](https://docs.pingcap.com/tidb/stable/tiflash-overview/)。

## 结果 2：向量检索

| 方法 | ANN recall@10 | recall@10 | MRR@10 | p50 | p95 | p99 |
|---|---|---|---|---|---|---|
| numpy 精确（上限） | 1.000 | 0.867 | 0.934 | — | — | — |
| Supabase HNSW `ef_search=40`（默认） | 0.964 | 0.842 | 0.918 | **3.7 ms** | 4.6 ms | 5.9 ms |
| Supabase HNSW `ef_search=100` | **0.990** | 0.857 | 0.929 | 4.9 ms | 5.4 ms | 5.6 ms |
| TiDB HNSW（默认参数） | 0.970 | 0.855 | 0.924 | 12.3 ms | 18.2 ms | 25.4 ms |

- 两边 `EXPLAIN` 都确认用了向量索引：Supabase 是 `Index Scan using docs_emb_hnsw`；TiDB 是 `mpp[tiflash]` 上的 `annIndex:COSINE(...)`（[04_search_tidb.json](results/04_search_tidb.json)）。
- TiDB 的 `EXPLAIN ANALYZE` 显示 TiFlash 内部只花 0.14 ms，总时间约 4 ms，剩下的是 SQL 层 → TiFlash MPP 调度和网络。所以 12 ms 的 p50 主要是固定开销，和数据量关系不大。
- Supabase 默认 `ef_search=40` 会丢约 3.6% 的精确近邻，调到 100 只多 1.2 ms。TiDB Starter 没有暴露 HNSW 参数。

### 什么是 HNSW

HNSW（Hierarchical Navigable Small World，分层可导航小世界图）是最常用的近似最近邻（ANN）向量索引。它把向量连成一张多层图：上层点少、边长，用来快速跳到目标附近；下层点多、边短，用来精细查找。查询时从最上层入口出发，每层贪心地走向更近的邻居，再下到下一层。

![HNSW 查询示意：从最上层入口出发，逐层贪心走向查询向量 Q，在第 0 层取 ef_search 个候选里的 top-k](assets/hnsw.svg)

- 分层：所有向量都在第 0 层，每个点只连附近几个点；越往上层点越少（随机挑选），一条边能跨很远，像高速公路。
- 为什么是近似：贪心可能停在一个"局部最近"的点，真正最近的点在图的另一侧；`ef_search` 越大，第 0 层保留的候选越多，越容易绕过这种情况。
- 好处：查询只看图上一小部分点，不用和全部向量逐一比较，所以 1 万条数据也只要几毫秒。
- 代价：结果是近似的，可能漏掉少数真正的近邻。漏多少用 **ANN recall@10** 衡量：HNSW 返回的前 10 条里，有多少条也在精确暴力检索的前 10 条里。
- 参数：`ef_search` 是查询时每层保留的候选数，越大越准、越慢。本实验 Supabase 从默认 40 调到 100，ANN recall@10 从 0.964 升到 0.990，p50 只多 1.2 ms（见上表）。TiDB Starter 不开放这个参数。
- 建索引要内存：pgvector 建 HNSW 时图放在 `maintenance_work_mem` 里，Supabase Free 是 32 MB，超出后会变慢，见[结果 1](#结果-1写入与建索引)里的提示。

参考：[pgvector HNSW](https://github.com/pgvector/pgvector#hnsw)，[TiDB 向量索引](https://docs.pingcap.com/tidbcloud/vector-search-index/)。

## 结果 3：中文关键词检索

| 方法 | 需要什么 | recall@10 | MRR@10 | 0 命中查询 | p50 | p95 |
|---|---|---|---|---|---|---|
| Supabase `to_tsvector('simple')` + `plainto_tsquery`（无索引） | 无 | 0.011 | 0.025 | **195 / 200** | 402 ms | 427 ms |
| Supabase pg_trgm `word_similarity`（阈值 0.3，GIN） | `pg_trgm` | 0.260 | 0.444 | 83 / 200 | 9.1 ms | 24.7 ms |
| Supabase PGroonga `&@*`（相似检索，直接传整句） | `pgroonga` | 0.428 | 0.620 | 0 | **2.5 ms** | 2.9 ms |
| Supabase PGroonga `&@~`，jieba 分词后 `OR` 连接 | `pgroonga` + 客户端 jieba | 0.454 | 0.525 | 0 | 4.4 ms | 8.4 ms |
| Supabase PGroonga 同上 + `scorer_tf_idf` | 同上 | **0.558** | **0.629** | 0 | 4.6 ms | 8.9 ms |
| TiDB `FTS_MATCH_WORD`，MULTILINGUAL，直接传整句 | 无 | **0.789** | **0.899** | 0 | 11.2 ms | 15.0 ms |
| TiDB 同上，传 jieba 分词结果 | 客户端 jieba | 0.761 | 0.880 | 0 | 10.7 ms | 15.9 ms |

- `simple` 配置按空白切词，整句中文变成一个 token，所以几乎不可能命中。Postgres 默认 `english` 配置同样不能切中文。
- pg_trgm 能处理中文（数据库 locale 是 `en_US.UTF-8`，汉字算字母），但对自然语言长查询，阈值调低后仍有 83 条查询 0 命中，排序也差。
- PGroonga 默认用 `TokenBigram` 把中文切成二元组。直接用 `&@~` 传整句，相当于要求整句连续出现，探测时前 5 条查询全部 0 命中，所以没有放进正式方法。实用的两种用法是 `&@*` 相似检索，或者客户端分词后用 `OR` 组合，再换 `scorer_tf_idf` 打分（默认打分只是词频）。
- TiDB 的 MULTILINGUAL 解析器自己切中文，`FTS_MATCH_WORD` 是 OR 语义 + BM25 排序，不用客户端分词就是这里最好的结果。原文档说该功能只在 Starter / Essential 的部分 AWS 区域可用；**us-east-1 的 Starter 实测可用**。
- 这里的 Supabase 结果是"平台自带扩展能做到的程度"。差距的主要原因是 PGroonga 的打分（TF / TF-IDF）不如 BM25；如果换成带 BM25 的扩展（例如 ParadeDB `pg_search`），结果可能不同，但 Supabase 平台目前不提供（**未实测**）。

### 怎么读"0 命中查询"

"0 命中查询"是 200 条测试查询里**一条结果都没返回**的查询数。**越少越好**：

- **0**：每条查询都至少返回了结果，说明这种方法"能检索中文"。但返回了不等于返回得对，好坏要看 recall@10 和 MRR@10。例如 PGroonga `&@*` 是 0 条 0 命中，recall@10 只有 0.428。
- **195 / 200**（Supabase `to_tsvector('simple')` + `plainto_tsquery`）是**很差**的结果：97.5% 的查询什么都没找到，等于这个方法对中文基本不能用。原因是 `simple` 配置按空格切词，一句没有空格的中文整句变成一个 token，只有和文档里某个 token 一字不差才会命中。
- **83 / 200**（pg_trgm）介于两者之间：四成多查询没结果。

## 结果 4：混合检索（RRF）

向量 top-50 和关键词 top-50 在客户端做 reciprocal rank fusion（k=60），取前 10。延迟是两条查询串行执行的总和。

| 方法 | recall@10 | MRR@10 | p50 | p95 | 相比纯向量 |
|---|---|---|---|---|---|
| Supabase 向量（ef100）+ PGroonga `&@*` | 0.853 | 0.920 | 10.5 ms | 17.1 ms | −0.004 |
| Supabase 向量 + PGroonga jieba + TF-IDF | 0.808 | 0.867 | 14.6 ms | 31.4 ms | −0.049 |
| Supabase 向量 + PGroonga jieba OR | 0.803 | 0.846 | 10.6 ms | 15.1 ms | −0.054 |
| TiDB 向量 + FTS（整句） | **0.885** | 0.918 | 24.5 ms | 33.2 ms | **+0.031** |
| TiDB 向量 + FTS（jieba） | 0.866 | 0.914 | 23.5 ms | 32.9 ms | +0.012 |

混合检索只有在关键词那一路本身足够好时才有用。TiDB 的 BM25 全文检索单独就有 0.79 的 recall，融合后超过了精确向量检索的上限（0.867）；Supabase 上 PGroonga 那一路太弱，融合反而拉低结果。

### 什么是 RRF

RRF（Reciprocal Rank Fusion，倒数排名融合）是把多路检索结果合成一个排名的简单方法。它只看每条结果在各路里的**名次**，不看原始分数：

`RRF 分数(d) = Σ 1 / (k + 名次_i(d))`，本实验 k = 60。

某个文档在向量检索里排第 1、在关键词检索里排第 3，分数就是 1/61 + 1/63；只出现在一路里，就只有一项。最后按总分取前 10。

- 为什么用名次：向量的余弦距离和全文的 BM25 分数量纲不同，直接相加没有意义，名次可以直接比。
- 什么时候有用：两路各自都靠谱、又能找到对方漏掉的结果时。本实验 TiDB 的关键词一路单独就有 0.789，融合后从 0.855 升到 0.885；Supabase 的关键词一路只有 0.43–0.56，融合进来的多是噪声，结果反而下降（见上表）。

参考：[Cormack et al., 2009, Reciprocal Rank Fusion](https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf)。

## 结果 5：Agent 记忆写后读

`exp3.memory` 预置 2000 条记忆并建 HNSW 索引，循环 100 次：插入 1 条（autocommit），立刻用同一个向量查 top-1。

| | 写入 p50 / p95 | 同连接读 p50 | 另一连接读 p50 | 写入到另一连接读到 p50 / p95 | 可见 |
|---|---|---|---|---|---|
| Supabase（HNSW） | 5.8 / 8.0 ms | 3.3 ms | 3.4 ms | **12.4 / 15.4 ms** | 100/100，100/100 |
| TiDB 默认计划 | 10.2 / 17.0 ms | 13.5 ms | 8.0 ms | 33.0 / 46.4 ms | 100/100，100/100 |
| TiDB 强制 TiFlash（`READ_FROM_STORAGE(TIFLASH[memory])`） | 11.0 / 23.0 ms | 报错 | 报错 | — | **0/100，200 次读全部报错** |

- Supabase 第一次运行时写入有长尾（p99 287 ms、最大 1.0 s），重跑后 p95 8 ms，见 [05_memory_supabase.json](results/05_memory_supabase.json)（保存的是第二次）。
- TiDB 默认计划下，2000 行的小表被优化器放到 TiKV 全表扫描（没用向量索引），所以写后立即可见、延迟也还可以。TiDB 自动 ID 有缓存：`memory` 表插入 2000 行后 `AUTO_INCREMENT` 已到 30001，id 不连续，不要拿它当顺序号。

### 这个测试测的是什么，几列有什么区别

**目的**：模拟 agent 把一条新记忆写进库，紧接着就要把它查回来，例如同一轮对话里"记住我喜欢 X"之后马上要用；或者另一个 worker、另一个会话、连接池里的另一个连接去查。要回答两个问题：**刚写的记忆能不能立刻被向量检索查到**（读后写一致性，以及索引是否同步更新），以及**要多久**。

这件事并不理所当然：pgvector 的 HNSW 索引随事务同步更新；TiDB 的向量索引在 TiFlash 上，数据从 TiKV 异步复制过去，理论上可能有延迟。

每次循环做三步，按顺序执行：

1. 用写连接插入 1 条记忆（autocommit）→ 记为"写入"耗时。
2. 在**同一个连接**上用同一个向量查 top-1 → "同连接读"。
3. 在**另一个已打开的连接**上做同样的查询 → "另一连接读"。

两种读想看的东西不同：

- **同连接读**：写入方自己能不能马上读到。这是最宽松的情况，同一会话一般总能看到自己已提交的写入。
- **另一连接读**：别的会话能不能马上读到，也就是写入是否已经对全局可见。agent 系统里写和读常常不在同一个连接上，这一项更接近真实情况。TiDB 上两个连接可能落在不同的 TiDB 计算节点，更能暴露复制延迟。

**"另一连接读 p50"和"写入到另一连接读到 p50 / p95"的区别**：

- "另一连接读"只计第 3 步这一次查询本身的耗时（Supabase 3.4 ms）。
- "写入到另一连接读到"从第 1 步开始计时，到第 3 步返回为止，是**端到端**时间，包含写入、同连接读和另一连接读三步（Supabase 约 5.8 + 3.3 + 3.4 ≈ 12.4 ms）。它回答的是"从 agent 发起写入，到另一个会话拿到这条记忆，总共要多久"。因为中间夹了一次同连接读，这个数比纯粹的"写入 + 另一连接读"略大，是偏保守的上界。

**可见**一列的"100/100，100/100"分别是同连接和另一连接上，top-1 正好返回刚插入那条的次数。

TiDB 默认计划下同连接读（13.5 ms）比另一连接读（8.0 ms）慢，很可能是顺序效应：同连接读总是第一个查，替后面那次预热了缓存和执行计划。这一点没有单独验证。

### TiDB：删除行后 TiFlash 向量查询报错

第 5 步强制 TiFlash 时出现 `ERROR 1105: other error for mpp stream: Code: 49, DB::Exception: read_block failed in columnar`。逐步隔离：

| 探测 | 表 | 结果 |
|---|---|---|
| 5b | 新建 `mem_probe`（同样流程：插入 2000 行 → TiFlash 副本 → 向量索引），只插入不删除 | 正常；新插入的行立刻能被 TiFlash 向量查询查到（50–180 ms） |
| 5c | 在 `mem_probe` 上插入 100 行 | 正常 |
| 5c | 再 `DELETE` 掉这 100 行 | **立即报错**，每 30 s 重试一次，**10 分钟内一直报错** |
| 5d | 1 万行的 `docs`（默认计划就走 TiFlash 向量索引，无 hint），删 1 行不相关段落 | **默认向量查询立即报错**，5 分钟内不恢复 |
| 5e | 同上，查 `FTS_MATCH_WORD` | 正常（14.7 ms） |
| 5e | 同上，强制 TiKV 的向量查询 | 正常，但是全表暴力扫描，**362 ms** |
| 5e | `ALTER TABLE docs COMPACT TIFLASH REPLICA` 之后 | 仍然报错 |

结论：在这个 Starter 集群（v8.5.3-serverless）上，**带向量索引的表只要发生 `DELETE`，走向量索引的查询就会失败**，且不会在 10 分钟内自愈。Agent 记忆一定会有删除（过期、用户要求遗忘、去重），所以这是阻断问题。没有测 `UPDATE`。这是单个集群上的观察；结果在 [05c](results/05c_tidb_delete_probe.json)、[05d](results/05d_tidb_docs_delete.json)、[05e](results/05e_tidb_after_delete.json)。

**查证（2026-12-04）：有一个报错相同的已修复 issue，但不能确定是同一个问题。**

- [pingcap/tiflash#11064](https://github.com/pingcap/tiflash/issues/11064)（2026-08-28，`type/bug`、`severity/major`、`affects-26.3`）：标题就是"read_block failed in columnar for vector index file"，报错和触发查询（`ORDER BY vec_cosine_distance(...) LIMIT k`）都和本实验一样，版本写的是 "master next-gen"，日志里有 keyspace（多租户 serverless 架构才有）。
- 修复：[PR #11065](https://github.com/pingcap/tiflash/pull/11065)「fix vector index load concurrently」，2026-08-31 合入 master，原因是并发加载同一个向量索引文件时的竞态；[PR #11066](https://github.com/pingcap/tiflash/pull/11066) 同日合入 `release-nextgen-202603`。
- 不能确定是同一问题的原因：本实验在修复合入三个多月后（2026-12-04）仍能稳定复现；#11064 说的是并发加载的竞态，没有提到 `DELETE`，而本实验只插入一直正常、删 1 行就开始报错且不恢复。可能是 Starter 还没部署 #11065，也可能是另一个 bug。Starter 返回的版本 `8.0.11-TiDB-v8.5.3-serverless` 是兼容性字符串，看不出实际的 TiFlash 构建。按 "read_block failed"、"vector index + delete" 搜 pingcap 各仓库，没有找到专门讲"DELETE 之后报错"的 issue。
- 非 Starter 版本：报错里的 "columnar" 和 #11064 的 "next-gen" 指 Starter / Essential 使用的新一代存算分离架构；#11064 只标了 `affects-26.3`，没有标 `may-affects-8.5` 这类传统版本标签。所以 TiDB Cloud Dedicated 和自建 TiDB（传统 TiFlash）**大概率不走这段代码**，但本仓库没有在传统版本上实测。
- 已向 PingCAP 报告本实验的最小复现：[pingcap/tiflash#11414](https://github.com/pingcap/tiflash/issues/11414)（2026-12-04 提交），问三件事：是否和 #11064 同一根因、#11065 是否已部署到 Starter、传统 TiFlash 是否有同样问题。官方回复后再更新这里。
- 在 PingCAP 确认修复前，如果要在 Starter 上用向量索引做 agent 记忆：不要物理 `DELETE` 带向量索引的表，改用软删除（例如 `is_active` 标记列，查询时过滤），或者像[场景 01](../../scenarios/01-oss-intel-agent/README.md) 那样把向量放在别的库里。

## 结果 6：TiDB Starter 冷启动

每次空闲窗口内本实验不发任何 TiDB 请求，窗口结束后新建连接测量；紧接着再新建一个连接作为热对照。

| 空闲 | 采样时间（UTC） | TCP | 新连接（TCP+TLS+认证） | 首个 `SELECT 1` | 首个向量 top-10 | 第二个向量 top-10 |
|---|---|---|---|---|---|---|
| 5 min | 02:15:45 | 3.8 ms | 154 ms（热对照 213 ms） | 3.0 ms | 表未建 | — |
| 5 min | 02:20:45 | 23.4 ms | 115 ms（热对照 57 ms） | 2.8 ms | 表未建 | — |
| 15 min | 02:54:35 | 11.1 ms | **943 ms**（热对照 71 ms） | 2.9 ms | **58.8 ms**（热对照 19.5 ms） | 10.4 ms |
| 15 min | 03:09:36 | 4.1 ms | **656 ms**（热对照 58 ms） | 3.1 ms | **60.6 ms**（热对照 11.4 ms） | 11.4 ms |

- 5 分钟空闲后看不出冷启动，新连接时间和热连接在同一范围（57–213 ms 波动）。
- 15 分钟空闲后，**新连接多出约 0.6–0.9 s**，一旦连上，`SELECT 1` 马上就是热的（3 ms）。首个向量查询比之后慢约 50 ms（TiFlash 侧预热），第二次就恢复到 10–11 ms。
- 每档只有 2 个样本，没有测更长的空闲（例如 1 小时）。和 Supabase 对比：Supabase Free 不会缩到零，但闲置 1 周会被暂停，需要手动恢复（实验 4）。

### 这张表怎么读

**两列连接时间测的是不同层：**

- **TCP**：只建一条到 TiDB Starter 入口地址的 TCP 连接（三次握手），马上关掉。这只到 TiDB Cloud 前面的负载均衡 / 网关为止，不会唤醒计算节点，所以无论空闲多久都只有几毫秒到二十几毫秒，基本就是网络往返。
- **新连接（TCP + TLS + 认证）**：用数据库驱动建一个真正能执行 SQL 的连接：TCP 握手、TLS 握手、MySQL 协议认证。网关要为这个连接找到可用的计算资源，冷启动的开销就落在这一步。所以判断有没有冷启动看这一列，TCP 列只用来排除"网络本身慢"。

**热对照为什么可能比冷连接还慢（213 ms vs 154 ms）：**

热对照是冷连接测完后**紧接着再新建的一个连接**，不是复用的旧连接，它同样要走 TCP + TLS + 认证。每档每次只有 1 个样本，新连接本身就在 57–213 ms 之间波动（TLS 握手、网关分配、网络抖动），213 ms 只是这次波动落在了高处。所以结论是：**空闲 5 分钟时，冷连接和热连接在同一个波动范围内，看不出冷启动**，而不是"热连接更慢"。

**为什么同一档两次的数字不一样：**

每一行是一次独立的试验，在不同时间点测（5 分钟档在 02:15 和 02:20，15 分钟档在 02:54 和 03:09），每个数字都是单个样本，不是平均值。差异来自：

- 网络和网关的随机波动，例如 02:20 那次 TCP 是 23.4 ms，另一次是 3.8 ms，计算层没有变化，只是网络往返偶然慢。
- 每次可能被分到不同的网关或计算实例，TLS 会话也不会复用。
- 15 分钟档里，资源回收的程度和重新拉起的路径每次不完全一样，所以冷连接一次 943 ms、一次 656 ms，但两次都比热对照（58–71 ms）多出 0.6–0.9 s，这个**量级**是稳定的。

所以这张表要按数量级读：空闲 5 分钟看不出冷启动；空闲 15 分钟后第一个连接多出约 0.6–0.9 s，连上之后 `SELECT 1` 马上是热的，第一个向量查询比之后慢约 50 ms。要得到可靠的分布，每档至少需要几十个样本，本实验每档只有 2 个（见[已知局限](#已知局限)）。

## 结果 7：成本

| | Supabase Free | TiDB Starter |
|---|---|---|
| 计费方式 | 按项目固定计费（Free $0） | 按 RU + 存储，[$0.10 / 100 万 RU（us-east-1）](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)，每个实例每月免费 5000 万 RU、5 GiB 行存、5 GiB 列存 |
| 本实验存储 | `exp3` 249 MB；整个库 456 MB，已接近 Free 的 500 MB 上限（库里还有其他实验的数据） | 未读到（`DATA_LENGTH` 报 0） |
| 每条语句 RU（`@@tidb_last_query_info.ru_consumption`，n=20） | — | 向量 top-10 **0.001**；向量 top-50 0.007；全文 top-10 平均 0.17（最大 3.3）；单行记忆写入 **11.3**；200 行批量写入 **1,773**（约 8.9 RU/行） |
| 本实验估算 | $0 | 写入 1 万行约 8.9 万 RU，查询和记忆循环约 0.4 万 RU，合计约 **9.2 万 RU ≈ $0.009**（在免费额度内） |

- 写入是 RU 大头：每行 1024 维向量以文本传输约 9 KB，按"2 KiB 写入负载 = 1 RU、写入复制 3 份"的规则，一行大约就是 10 RU 量级，和实测吻合。
- 走 TiFlash 的向量 / 全文查询 RU 几乎为 0，和它们实际花的 10 ms 级时间不符，推测 `ru_consumption` 没有计入 TiFlash MPP 的资源（**未查证**）。控制台和 TiDB Cloud API 需要额外凭证，本实验没有读，**月度账单口径的 RU 未测**。

## 清理

执行 [99_teardown.py](99_teardown.py)（结果 [99_teardown.json](results/99_teardown.json)）：

| 对象 | 结果 |
|---|---|
| Supabase schema `exp3`（全部表、索引） | 已删除，剩余对象 0 |
| Supabase 扩展 `pgroonga`、`pg_trgm`（本实验安装） | 已删除 |
| Supabase 扩展 `vector`（本实验安装） | **保留**：实验期间另一个工作负载在 schema `intel` 里建了 `intel.readme_chunks`、`intel.memories` 两张依赖 `vector` 的表，`DROP EXTENSION vector`（不带 CASCADE）报 `2BP01` 拒绝。没有用 CASCADE，以免删掉别人的数据 |
| Supabase `exp4c.*`、`public.exp4c_items` | 未触碰 |
| TiDB 数据库 `exp3` | 已删除（集群上另有 `intel` 库，不是本实验创建的，未触碰）。集群由用户之后删除 |

没有修改任何项目设置；没有创建 Bedrock 调用以外的 AWS 资源。如果 `intel` 的表以后删掉了，可以再执行 `drop extension if exists vector;`。

## 选型建议（Agent 记忆 / RAG）

| 场景 | 建议 |
|---|---|
| 以向量检索为主的 RAG / 记忆，已经在用 Supabase 或 Postgres | **Supabase**。pgvector HNSW 同区域 p50 4–5 ms，`ef_search=100` 几乎无损；写后立即可见；删改不影响检索；和业务表、RLS、事务在一个库里 |
| 中文为主、关键词召回很重要（专有名词、型号、政策条款） | **TiDB Starter 的 FULLTEXT MULTILINGUAL** 明显更好（recall 0.79 vs 0.56），而且不需要客户端分词。在 Supabase 上做中文关键词只能用 PGroonga，需要客户端分词 + TF-IDF 打分，效果有限 |
| 需要混合检索提升效果 | 这份数据上只有 TiDB 的混合检索有收益（+3 个点）。在 Supabase 上先保证关键词那一路足够好，否则融合会拉低结果 |
| 记忆需要删除 / 遗忘 / 去重 | 目前**不要**依赖 TiDB Starter 的向量索引：本实验在 v8.5.3-serverless 上一次 `DELETE` 就让向量查询持续报错。上线前请在目标版本上复测，或者改用软删除（加 `deleted_at` 过滤，不物理删除，**未实测**） |
| 大量小租户、大多数时间空闲 | TiDB Starter 按 RU 计费、能缩到零，这类负载基本在免费额度内；代价是空闲 15 分钟后首个连接多约 0.6–0.9 s。Supabase 每个项目固定计费，Free 只有 500 MB，1 万条 1024 维向量加索引就占了约 220 MB |

## 已知局限

- 单次运行、单客户端、单连接串行；没有测并发吞吐。
- 只测了一个 embedding 模型（Titan V2 1024 维）和一个 1 万条的中文数据集；更大数据量下 Supabase Free 的 `maintenance_work_mem`（32 MB）会让 HNSW 建索引明显变慢。
- PGroonga 的 `&@~` 整句短语匹配只在探测时看了前 5 条查询（全部 0 命中），没有作为正式方法跑完 200 条。
- TiDB 的删除问题只在这一个 Starter 集群上重现，没有测 `UPDATE`、没有测更长的恢复时间。

## 参考资料

- [mteb/T2Retrieval 数据卡（Apache-2.0）](https://huggingface.co/datasets/mteb/T2Retrieval)
- [T2Ranking（THUIR）](https://github.com/THUIR/T2Ranking)
- [Amazon Bedrock 定价](https://aws.amazon.com/bedrock/pricing/)
- [Supabase: Vector indexes](https://supabase.com/docs/guides/ai/vector-indexes)
- [Supabase: Full Text Search](https://supabase.com/docs/guides/database/full-text-search)
- [PGroonga: pgroonga_condition 与 scorer](https://pgroonga.github.io/reference/functions/pgroonga-condition.html)
- [TiDB Vector Search Index](https://docs.pingcap.com/tidb/stable/vector-search-index/)
- [TiDB Full-Text Search with SQL](https://docs.pingcap.com/ai/vector-search-full-text-search-sql/)
- [TiDB Cloud Starter 定价与 RU 规则](https://www.pingcap.com/tidb-cloud-starter-pricing-details/)
