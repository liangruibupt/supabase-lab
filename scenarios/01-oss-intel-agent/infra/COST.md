# 场景 01 费用估算（每次完整评测 vs $15 上限）

价格取自 2026-12-04 的 AWS Price List API（`aws pricing get-products`，us-east-1）并与官方页面核对：
[AgentCore 定价](https://aws.amazon.com/bedrock/agentcore/pricing/)、[Bedrock 定价](https://aws.amazon.com/bedrock/pricing/)、[Lambda 定价](https://aws.amazon.com/lambda/pricing/)、[Secrets Manager 定价](https://aws.amazon.com/secrets-manager/pricing/)。
harness 本身不另收费，按它用到的 Runtime、模型、Gateway 等计费（[harness 费用说明](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-operations.html#harness-costs)）。

## 单价（us-east-1）

| 项目 | 单价 | 来源（Price List usagetype） |
|---|---|---|
| Claude Sonnet 4.6，`us.` 跨区域推理配置文件（Regional CRIS）输入 | $3.30 / 百万 token | `USE1-MP:USE1_InputTokenCount-Units` |
| 同上 输出 | $16.50 / 百万 token | `USE1-MP:USE1_OutputTokenCount-Units` |
| 同上 缓存读 / 缓存写(5 分钟) | $0.33 / $4.125 每百万 token | `CacheReadInputTokenCount` / `CacheWriteInputTokenCount` |
| （对比）`global.` 配置文件 输入 / 输出 | $3.00 / $15.00 每百万 token | `..._Global-Units` |
| Titan Text Embeddings V2 | $0.00002 / 千 token | `USE1-TitanEmbeddingV2-Text-input-tokens` |
| AgentCore Runtime（harness 的 microVM）vCPU | $0.1276 / vCPU-小时 | `USE1-Runtime:Consumption-based:vCPU-v2` |
| AgentCore Runtime 内存 | $0.0169 / GB-小时 | `USE1-Runtime:Consumption-based:Memory-v2` |
| AgentCore Gateway API 调用（ListTools / InvokeTool 等） | $0.000005 / 次（$5 / 百万） | `USE1-Gateway:Consumption-based:API-Invocations` |
| Gateway 语义搜索（本场景不开） | $0.000025 / 次 | `USE1-Gateway:Consumption-based:Search-API` |
| Lambda arm64 计算 | $0.0000133334 / GB-秒 | `Lambda-GB-Second-ARM` Tier-1 |
| Lambda 请求 | $0.20 / 百万次 | `Request` |
| Secrets Manager | $0.40 / 密钥·月，$0.05 / 万次 API | `USE1-AWSSecretsManager-Secrets` / `APIRequest` |
| ECR 私有仓库存储（TiDB MCP 镜像） | $0.10 / GB·月 | `TimedStorage-ByteHrs`（AmazonECR） |
| AgentCore Identity（API key provider `oss-intel-supabase-mcp-ro`） | 经 Runtime 或 Gateway 使用时不另收费 | [AgentCore 定价](https://aws.amazon.com/bedrock/agentcore/pricing/) Identity 一节 |

API key provider 的值存在 AgentCore Identity 托管的 Secrets Manager 密钥 `bedrock-agentcore-identity!default/apikey/oss-intel-supabase-mcp-ro-*` 里，这个密钥按 Secrets Manager 单价计（推断：服务创建的是普通密钥，阶段 2 用 Cost Explorer 核对）。

Runtime 按每秒实际消耗的 CPU 和峰值内存计费，CPU 在等模型/工具 I/O 时不计费，内存在会话存续期间一直计费（[harness 费用说明](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-operations.html#harness-costs)）。所以 `deploy.py` 把 `idleRuntimeSessionTimeout` 设为 120 秒（允许范围 60–28800，默认 900），`maxLifetime` 900 秒。

## 一次完整评测的用量假设

- 题目：SPEC AC-1 至少 12 题；T-INJ-1 在 A、B 各跑 3 次；T-ISO-1/2 需要 alice、bob 多轮。按 **每个 harness 20 次 InvokeHarness、共 40 次** 估算。
- A（6 个窄工具）：每题平均 4 次模型调用，每次输入约 5k token（系统提示 + 6 个工具定义 + 历史 + ≤8 KB 工具结果），总输出约 1.5k token。
- B（Supabase MCP + TiDB MCP，agent 自己写 SQL）：每题平均 6 次模型调用，每次输入约 9k token（两个 MCP server 的工具定义更多，还要先查表结构），总输出约 2.5k token。
- 最坏情况：每次都跑满 `maxIterations`=12，每次输入 12k token、输出 4k token。
- 不计提示缓存（harness 对 `converse_stream` 的 Bedrock 模型会自动做提示缓存，实际输入费用会更低，见 [Tools](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-tools.html)）。

## 估算

| 项目 | 计算 | 典型 | 最坏 |
|---|---|---|---|
| 模型，A | 20 × (20k × $3.30/M + 1.5k × $16.50/M) = 20 × $0.091 | $1.82 | 20 × $0.54 = $10.8 |
| 模型，B | 20 × (54k × $3.30/M + 2.5k × $16.50/M) = 20 × $0.219 | $4.38 | 20 × $0.54 = $10.8 |
| Runtime microVM | 40 次 ×（约 150 秒 × 1 GB 内存 + 10 vCPU-秒） | $0.04 | 4 GB 峰值：$0.15 |
| Gateway | 40 × 约 10 次 API（ListTools + InvokeTool） × $0.000005 | $0.002 | $0.01 |
| Lambda | 约 400 次 × 1 秒 × 0.5 GB × $0.0000133334 | $0.003 | $0.01 |
| Titan 嵌入（search_readmes / recall_memories 的查询） | < 100k token | < $0.01 | < $0.01 |
| TiDB MCP Runtime（方案 B 的 20 次调用各开一次 MCP 会话） | 20 ×（约 150 秒 × 0.5 GB + 5 vCPU-秒） | $0.01 | 2 GB 峰值：$0.04 |
| Secrets Manager | 3 个密钥（2 个 oss-intel/* + API key provider 背后的 1 个），存在 3 天 ≈ 3 × $0.40 × 3/30 | $0.12 | $0.12 |
| ECR | 镜像约 0.3 GB，存 3 天 | < $0.01 | < $0.01 |
| CloudWatch 日志 / 追踪 | 少量 | ~$0.05 | ~$0.2 |
| **合计（每次完整评测）** | | **约 $6.5** | **约 $22** |

## 和 $15 上限比

- 典型情况一次完整评测约 $6.5，在 $15 内，但已接近 AC-10 的"一半（$7.5）停下汇报"线。**阶段 2 只能先跑一次完整评测**，看实际 token（从 InvokeHarness 流里的 `metadata.usage` 读）再决定是否重跑。
- 最坏情况（每题都跑满 12 轮）会超过上限。控制手段：
  1. 评测运行器按 `metadata.usage` 累计费用，到 $7.5 立刻停（AC-10）；
  2. 先跑 A（便宜、可预测），再跑 B；
  3. 必要时在 harness 上加 `maxTokens`（每次调用的 token 预算，默认不限，见 [cost limits](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/harness-operations.html#harness-limits)），本阶段未设，SPEC 没有要求。
- 集成调试（部署后的冒烟调用）另留约 $1。
- 改用 `global.anthropic.claude-sonnet-4-6` 能便宜约 9%，但请求可能路由到美国以外的区域；本场景按 SPEC 选 `us.` 配置文件。
- 方案 B 的 TiDB MCP 托管在 AgentCore Runtime（`oss_intel_tidb_mcp`），按上面同样的 Runtime 单价计，评测量级下约 1 美分；`deploy.py` 给它同样设了 120 秒空闲超时。镜像在本机 docker（arm64）构建，不用 CodeBuild。
