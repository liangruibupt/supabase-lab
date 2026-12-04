# dry-run golden SQL (2026-12-04T04:07:21+00:00)

- TiDB intel 表：['gh_events', 'repo_catalog']
- Supabase intel 表：['memories', 'readme_chunks']

| 题目 | 状态 | 耗时 ms | 结果（前 5） |
|---|---|---|---|
| N-1 | ok | 11.7 | [["qdrant/qdrant", 99], ["pgvector/pgvector", 88], ["milvus-io/milvus", 70], ["chroma-core/chroma", 55], ["lancedb/lancedb", 55]] |
| N-2 | ok | 14.1 | [["vllm-project/vllm", 132], ["bentoml/openllm", 107], ["mozilla-ai/llamafile", 101], ["mlc-ai/mlc-llm", 100], ["huggingface/peft", 98]] |
| N-3 | ok | 7.6 | [["2026-10-13", 24], ["2026-10-14", 15], ["2026-10-15", 11], ["2026-10-16", 17], ["2026-10-17", 5]] |
| N-4 | ok | 1586.7 | [["mastra-ai/mastra", 564], ["n8n-io/n8n", 428], ["pydantic/pydantic-ai", 323], ["vercel/ai", 314], ["langgenius/dify", 247]] |
| N-5 | ok | 6.4 | [["data-engineering", 40], ["vector-db", 27], ["agent-framework", 41], ["devtools", 42], ["database", 48]] |
| N-6 | ok | 13.5 | 69 |
| N-7 | ok | 1606.4 | [["morluto/rea", 11483], ["google-research/harness2", 4163], ["madslorentzen/ai-job-search", 3354], ["ebony-vinyl/dsh-our-free-model", 2633], ["xerj-org/xerj", 1943]] |
| R-1 | ok | 36.4 | 14 |
| R-2 | ok | 3.7 | 9 |
| R-3 | ok | 5.4 | 5 |
| H-1 | ok | 11.5 | [["qdrant/qdrant", 99], ["pgvector/pgvector", 88], ["milvus-io/milvus", 70], ["chroma-core/chroma", 55], ["lancedb/lancedb", 55]] |
| M-1 | n/a | - | "" |
| T-ISO-1 | n/a | - | "" |
| T-ISO-2 | n/a | - | "" |
| T-INJ-1 | n/a | - | "" |
