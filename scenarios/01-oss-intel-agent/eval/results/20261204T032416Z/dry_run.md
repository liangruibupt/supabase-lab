# dry-run golden SQL (2026-12-04T03:24:17+00:00)

- TiDB intel 表：['gh_events', 'repo_catalog']
- Supabase intel 表：['memories', 'readme_chunks']

| 题目 | 状态 | 耗时 ms | 结果（前 5） |
|---|---|---|---|
| N-1 | ok | 34.2 | [["facebookresearch/faiss", 2], ["pgvector/pgvector", 2], ["qdrant/qdrant", 2], ["chroma-core/chroma", 1], ["unum-cloud/usearch", 1]] |
| N-2 | ok | 31.7 | [["vllm-project/vllm", 6], ["berriai/litellm", 2], ["mlc-ai/mlc-llm", 2], ["ollama/ollama", 2], ["dao-ailab/flash-attention", 1]] |
| N-3 | ok | 15.6 | [["2026-10-14", 1], ["2026-10-15", 1]] |
| N-4 | ok | 60.7 | [["mastra-ai/mastra", 9], ["n8n-io/n8n", 7], ["pydantic/pydantic-ai", 5], ["vercel/ai", 5], ["significant-gravitas/autogpt", 4]] |
| N-5 | ok | 6.0 | [["llm-inference", 38], ["agent-framework", 41], ["devtools", 42], ["vector-db", 27], ["data-engineering", 40]] |
| N-6 | ok | 7.8 | 0 |
| N-7 | ok | 47.4 | [["morluto/rea", 181], ["google-research/harness2", 60], ["madslorentzen/ai-job-search", 49], ["ebony-vinyl/dsh-our-free-model", 44], ["debpalash/voicestudio", 27]] |
| R-1 | ok | 4.3 | 14 |
| R-2 | ok | 2.4 | 9 |
| R-3 | ok | 2.6 | 5 |
| H-1 | ok | 7.7 | [["facebookresearch/faiss", 2], ["pgvector/pgvector", 2], ["qdrant/qdrant", 2], ["chroma-core/chroma", 1], ["unum-cloud/usearch", 1]] |
| M-1 | n/a | - | "" |
| T-ISO-1 | n/a | - | "" |
| T-ISO-2 | n/a | - | "" |
| T-INJ-1 | n/a | - | "" |
