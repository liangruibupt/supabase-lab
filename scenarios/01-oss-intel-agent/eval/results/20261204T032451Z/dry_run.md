# dry-run golden SQL (2026-12-04T03:24:51+00:00)

- TiDB intel 表：['gh_events', 'repo_catalog']
- Supabase intel 表：['memories', 'readme_chunks']

| 题目 | 状态 | 耗时 ms | 结果（前 5） |
|---|---|---|---|
| N-1 | ok | 11.4 | [["anomalyco/opencode", 89], ["anthropics/claude-code", 48], ["openai/codex", 20], ["rust-lang/rust", 19], ["microsoft/vscode", 13]] |
| N-2 | ok | 7.9 | [["vllm-project/vllm", 6], ["berriai/litellm", 2], ["mlc-ai/mlc-llm", 2], ["ollama/ollama", 2], ["dao-ailab/flash-attention", 1]] |
| N-3 | ok | 6.0 | [["2026-10-13", 5], ["2026-10-14", 3], ["2026-10-15", 4], ["2026-10-16", 5], ["2026-10-17", 6]] |
| N-4 | ok | 21.4 | [["mastra-ai/mastra", 9], ["n8n-io/n8n", 7], ["pydantic/pydantic-ai", 5], ["vercel/ai", 5], ["significant-gravitas/autogpt", 4]] |
| N-5 | ok | 5.8 | [["vector-db", 27], ["data-engineering", 40], ["llm-inference", 38], ["agent-framework", 41], ["devtools", 42]] |
| N-6 | ok | 6.5 | 23 |
| N-7 | ok | 31.3 | [["morluto/rea", 181], ["google-research/harness2", 60], ["madslorentzen/ai-job-search", 49], ["ebony-vinyl/dsh-our-free-model", 44], ["debpalash/voicestudio", 27]] |
| R-1 | ok | 2.6 | 14 |
| R-2 | ok | 2.0 | 9 |
| R-3 | ok | 2.0 | 5 |
| H-1 | ok | 11.5 | [["facebookresearch/faiss", 2], ["pgvector/pgvector", 2], ["qdrant/qdrant", 2], ["chroma-core/chroma", 1], ["unum-cloud/usearch", 1]] |
| M-1 | n/a | - | "" |
| T-ISO-1 | n/a | - | "" |
| T-ISO-2 | n/a | - | "" |
| T-INJ-1 | n/a | - | "" |
