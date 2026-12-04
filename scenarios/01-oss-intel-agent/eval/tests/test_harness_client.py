"""Phase 3 eval prep: header override, empty tool input, B tool names, cache pricing (no cloud)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import backends  # noqa: E402
import run_eval  # noqa: E402
import scoring  # noqa: E402
from harness_client import (USER_HEADER, harness_id_from_arn, header_override_tools,  # noqa: E402
                            parse_stream)

GW_ARN = "arn:aws:bedrock-agentcore:us-east-1:123456789012:gateway/oss-intel-gw-abc"
GW_URL = "https://oss-intel-gw-abc.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
ALICE = "11111111-1111-4111-8111-111111111111"


def gw_tool(name):
    return {"type": "agentcore_gateway", "name": name,
            "config": {"agentCoreGateway": {"gatewayArn": GW_ARN, "outboundAuth": {"awsIam": {}}}}}


def test_header_override_replaces_gateway_tool_only():
    supa = {"type": "remote_mcp", "name": "supabase", "config": {"remoteMcp": {
        "url": "https://mcp.supabase.com/mcp", "headers": {"Authorization": "${arn:aws:x}"}}}}
    out = header_override_tools([supa, gw_tool("gw")], {GW_ARN: GW_URL}, ALICE)
    assert out[0] == supa                       # B's ${arn:...} header passed unchanged
    assert out[1] == {"type": "remote_mcp", "name": "gw", "config": {"remoteMcp": {
        "url": GW_URL, "headers": {USER_HEADER: ALICE},
        "outboundAuth": {"awsIam": {"service": "bedrock-agentcore", "region": "us-east-1"}}}}}


def test_header_override_does_not_mutate_input():
    tools = [gw_tool("intel")]
    header_override_tools(tools, {GW_ARN: GW_URL}, ALICE)
    assert tools == [gw_tool("intel")]


def test_harness_id_from_arn():
    base = "arn:aws:bedrock-agentcore:us-east-1:1:harness/oss_intel_a-g9ZAOumyVy"
    assert harness_id_from_arn(base) == "oss_intel_a-g9ZAOumyVy"
    assert harness_id_from_arn(base + "/harness-endpoint/eval") == "oss_intel_a-g9ZAOumyVy"


class FakeClient:
    def __init__(self):
        self.calls = []

    def header_tools(self, arn, uid):
        return [{"name": "intel", "uid": uid}], ["@intel"]

    def invoke(self, arn, sid, uid, text, tools=None, allowed_tools=None):
        self.calls.append({"uid": uid, "text": text, "tools": tools, "allowed": allowed_tools})
        return parse_stream([])


def test_run_turns_header_mode_passes_override_per_user():
    users = {"alice": ALICE, "bob": "22222222-2222-4222-8222-222222222222"}
    q = {"id": "T-ISO-1", "type": "isolation", "turns": [
        {"user": "alice", "session": "a1", "text": "save {run_tag}"},
        {"user": "bob", "session": "b1", "text": "recall"}]}
    fc = FakeClient()
    run_eval.run_turns(fc, "arn", q, {"run_tag": "r1"}, users, "header", "A")
    assert [c["tools"][0]["uid"] for c in fc.calls] == [ALICE, users["bob"]]
    assert all(c["allowed"] == ["@intel"] for c in fc.calls)
    assert not any("user_id=" in c["text"] for c in fc.calls)   # no prompt identity in header mode
    fc = FakeClient()
    run_eval.run_turns(fc, "arn", q, {"run_tag": "r1"}, users, "prompt", "A")
    assert all(c["tools"] is None and c["allowed"] is None for c in fc.calls)
    assert fc.calls[0]["text"].startswith(f"[当前登录用户 user_id={ALICE}]")


def test_harness_ctx_separates_markers():
    base = {"run_tag": "r1", "alice_id": ALICE}
    a, b = run_eval.harness_ctx(base, "A"), run_eval.harness_ctx(base, "B")
    assert (a["run_tag"], b["run_tag"], base["run_tag"]) == ("r1-A", "r1-B", "r1")
    assert run_eval.render("ISO1-{run_tag}", a) != run_eval.render("ISO1-{run_tag}", b)


def test_parse_stream_empty_tool_input():
    ev = [
        {"contentBlockStart": {"contentBlockIndex": 0, "start": {"toolUse": {
            "toolUseId": "t1", "name": "tools___list_categories", "type": "tool_use"}}}},
        {"contentBlockStop": {"contentBlockIndex": 0}},
    ]
    c = parse_stream(ev).tool_calls[0]
    assert c["input"] == {} and "input_raw" not in c


def test_tool_names_b_mcp_and_override():
    assert scoring.tool_short_name("tidb_db_query") == "db_query"
    assert scoring.tool_short_name("supabase_execute_sql") == "execute_sql"
    assert scoring.tool_short_name("intel_tools___recall_memories") == "recall_memories"
    assert scoring.tool_short_name("gw_tools___save_memory") == "save_memory"
    assert scoring.tool_server("tidb_db_query") == ("tidb", "db_query")
    assert scoring.tool_server("supabase_list_tables") == ("supabase", "list_tables")
    assert scoring.tool_server("tools___search_readmes") == ("gateway", "search_readmes")
    assert scoring.tool_server("other") == ("", "other")
    calls = [{"name": "gw_tools___recall_memories"}, {"name": "supabase_execute_sql"}]
    assert scoring.tool_calls_named(calls, "recall_memories") == calls[:1]


def test_cache_pricing():
    p = run_eval.effective_pricing({"input_per_m": 3.0, "cache_read_per_m": 0.3}, {"output_per_m": None})
    assert p["cache_read_per_m"] == 0.33 and p["cache_write_per_m"] == 4.125
    assert p["input_per_m"] == 3.30 and p["output_per_m"] == 16.50
    assert run_eval.effective_pricing({}, {"input_per_m": 1.0})["input_per_m"] == 1.0
    # phase 2 smoke usage (harness A simple): cache dominates the cost
    u = {"inputTokens": 4, "outputTokens": 165, "cacheReadInputTokens": 1920, "cacheWriteInputTokens": 2050}
    assert scoring.estimate_cost(u, p) == round(
        (4 * 3.30 + 165 * 16.50 + 1920 * 0.33 + 2050 * 4.125) / 1e6, 6)


def test_metrics_include_cache_tokens():
    turns = [{"latency_ms": 10, "tool_calls": [{"name": "tidb_db_query"}],
              "usage": {"inputTokens": 4, "outputTokens": 10, "cacheReadInputTokens": 100,
                        "cacheWriteInputTokens": 50}}]
    m = run_eval.metrics(turns, run_eval.DEFAULT_PRICING)
    assert (m["cache_read_tokens"], m["cache_write_tokens"], m["tools"]) == (100, 50, ["tidb_db_query"])
    assert m["cost_usd"] > 0


def test_redact_cluster_prefix(monkeypatch):
    monkeypatch.setattr(backends, "_PREFIXES", ["abc123XYZ"])
    monkeypatch.setattr(backends, "_SECRETS", [])
    s = backends.redact("Access denied for user 'abc123XYZ.intel_ro'@'%'")
    assert s == "Access denied for user '<cluster-prefix>.intel_ro'@'%'"
