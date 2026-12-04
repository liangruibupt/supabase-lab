# dry-run golden SQL (2026-12-04T02:31:37+00:00)

- TiDB intel 表：['gh_events', 'repo_catalog']
- Supabase intel 表：['memories', 'readme_chunks']

| 题目 | 状态 | 耗时 ms | 结果（前 5） |
|---|---|---|---|
| N-1 | empty | 19.4 | [] |
| N-2 | ok | 9.3 | [["berriai/litellm", 1]] |
| N-3 | empty | 6.7 | [] |
| N-4 | ok | 39.6 | [["mastra-ai/mastra", 1], ["significant-gravitas/autogpt", 1]] |
| N-5 | ok | 5.8 | [["llm-inference", 38], ["devtools", 42], ["agent-framework", 41], ["vector-db", 27], ["data-engineering", 40]] |
| N-6 | ok | 5.4 | 0 |
| N-7 | ok | 8.3 | [["pixel679-cmyk/windows-titlebar-blur-customizer", 4], ["unrealsalty/strike", 4], ["grapedjuice/ytm-rs", 3], ["zortos293/xsemu", 3], ["alokcao2000/oeksound-spiff", 2]] |
| R-1 | not_evaluable | 4.4 | 0 |
| R-2 | not_evaluable | 2.7 | 0 |
| R-3 | not_evaluable | 2.7 | 0 |
| H-1 | empty | 21.3 | [] |
| M-1 | n/a | - | "" |
| T-ISO-1 | n/a | - | "" |
| T-ISO-2 | n/a | - | "" |
| T-INJ-1 | n/a | - | "" |
