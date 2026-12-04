"""Unit tests: no network, no cloud. Run: .venv/bin/python -m pytest tests"""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import botocore.session
import pytest

import handler
from conftest import FakeConn, call, make_context

ALICE = "11111111-1111-4111-8111-111111111111"
BOB = "22222222-2222-4222-8222-222222222222"
SCHEMAS = json.loads((Path(handler.__file__).parent / "tool_schemas.json").read_text())


# ------------------------------------------------------------ gateway context
def test_tool_name_prefix_stripped():
    assert handler.tool_name_from_context(make_context("repo_activity")) == "repo_activity"
    # Target names may themselves contain single/double underscores.
    ctx = make_context("save_memory", target="my__target")
    assert handler.tool_name_from_context(ctx) == "save_memory"


def test_tool_name_without_prefix_accepted():
    assert handler.tool_name_from_context(make_context("list_categories", target=None)) == "list_categories"


def test_missing_context_and_unknown_tool():
    from types import SimpleNamespace
    assert handler.lambda_handler({}, SimpleNamespace(client_context=None)) == {
        "error": "missing tool name in context"}
    assert call("drop_everything") == {"error": "unknown tool: drop_everything"}


def test_non_object_event_rejected(fakes):
    assert handler.lambda_handler(["x"], make_context("list_categories")) == {
        "error": "arguments must be an object"}


# ------------------------------------------------------------ identity
@pytest.mark.parametrize("encoding", ["nested", "string"])
def test_identity_from_propagated_header(encoding):
    ctx = make_context("recall_memories", headers={"X-OSS-Intel-User-Id": BOB}, encoding=encoding)
    assert handler.resolve_user({}, ctx) == (BOB, "header")


def test_header_wins_over_forged_argument():
    ctx = make_context("recall_memories", headers={"x-oss-intel-user-id": BOB})
    assert handler.resolve_user({"user_id": ALICE}, ctx) == (BOB, "header")


def test_identity_fallback_argument_and_aliases():
    ctx = make_context("recall_memories")
    assert handler.resolve_user({"user_id": ALICE}, ctx) == (ALICE, "argument")
    assert handler.resolve_user({"user_id": "Bob"}, ctx) == (BOB, "argument")


@pytest.mark.parametrize("args,ctx_headers,msg", [
    ({}, None, "no user identity: pass user_id"),
    ({"user_id": "not-a-uuid"}, None, "user_id must be a UUID"),
    ({}, {"x-oss-intel-user-id": "x' or 1=1"}, "x-oss-intel-user-id must be a UUID"),
])
def test_identity_errors(args, ctx_headers, msg):
    ctx = make_context("recall_memories", headers=ctx_headers)
    with pytest.raises(handler.ToolError, match=msg):
        handler.resolve_user(args, ctx)


def test_bad_json_string_header_ignored():
    ctx = make_context("recall_memories")
    ctx.client_context.custom["bedrockAgentCorePropagatedHeaders"] = "{not json"
    assert handler.propagated_headers(ctx) == {}


# ------------------------------------------------------------ validation
@pytest.mark.parametrize("tool,args,msg", [
    ("list_categories", {"x": 1}, "unknown argument(s): x"),
    ("top_repos_by_events", {}, "event_type is required"),
    ("top_repos_by_events", {"event_type": "PushEvent"}, "event_type must be one of"),
    ("top_repos_by_events", {"event_type": "WatchEvent", "category": "crypto"}, "category must be one of"),
    ("top_repos_by_events", {"event_type": "WatchEvent", "days": 0}, "days must be between 1 and 7"),
    ("top_repos_by_events", {"event_type": "WatchEvent", "days": 8}, "days must be between 1 and 7"),
    ("top_repos_by_events", {"event_type": "WatchEvent", "limit": 21}, "limit must be between 1 and 20"),
    ("top_repos_by_events", {"event_type": "WatchEvent", "limit": "5"}, "limit must be an integer"),
    ("top_repos_by_events", {"event_type": "WatchEvent", "limit": True}, "limit must be an integer"),
    ("top_repos_by_events", {"event_type": "WatchEvent", "limit": 2.5}, "limit must be an integer"),
    ("repo_activity", {}, "repo_name is required"),
    ("repo_activity", {"repo_name": "nope"}, "repo_name must look like owner/name"),
    ("repo_activity", {"repo_name": "a/b'; drop table x;--"}, "repo_name must look like owner/name"),
    ("repo_activity", {"repo_name": "a/b", "days": -1}, "days must be between 1 and 7"),
    ("search_readmes", {"query": "   "}, "query is required"),
    ("search_readmes", {"query": "x" * 501}, "query must be at most 500 characters"),
    ("search_readmes", {"query": "x", "k": 11}, "k must be between 1 and 10"),
    ("search_readmes", {"query": "x", "k": 0}, "k must be between 1 and 10"),
    ("save_memory", {"kind": "note"}, "content is required"),
    ("save_memory", {"content": "x" * 2001, "kind": "note"}, "content must be at most 2000"),
    ("save_memory", {"content": "x", "kind": "secret"}, "kind must be one of"),
    ("save_memory", {"content": "x", "kind": "note"}, "no user identity"),
    ("recall_memories", {"limit": 21, "user_id": ALICE}, "limit must be between 1 and 20"),
    ("recall_memories", {"query": "x" * 501, "user_id": ALICE}, "query must be at most 500"),
    ("recall_memories", {"user_id": ALICE, "role": "service_role"}, "unknown argument(s): role"),
])
def test_validation_errors(fakes, tool, args, msg):
    out = call(tool, args)
    assert set(out) == {"error"} and out["error"].startswith(msg), out
    # Rejected input never reaches a backend.
    assert fakes.tidb.log == [] and fakes.pg == {} and fakes.embeds == []


def test_boundary_values_accepted(fakes):
    for days in (1, 7):
        assert "error" not in call("repo_activity", {"repo_name": "A/B", "days": days})
    for limit in (1, 20):
        assert isinstance(call("top_repos_by_events", {"event_type": "ForkEvent", "limit": limit}), list)
    assert isinstance(call("search_readmes", {"query": "x" * 500, "k": 10}), list)
    assert isinstance(call("top_repos_by_events", {"event_type": "ForkEvent", "days": 7.0}), list)


# ------------------------------------------------------------ SQL text and params
def test_top_repos_sql_with_category():
    sql, params = handler.sql_top_repos("WatchEvent", "vector-db", 7, 5)
    assert "JOIN intel.repo_catalog" in sql and "c.category = %s" in sql
    assert params == ("WatchEvent", datetime(2026, 10, 13), datetime(2026, 10, 20), "vector-db", 5)
    assert "ORDER BY cnt DESC" in sql


def test_top_repos_sql_without_category_counts_all_repos():
    sql, params = handler.sql_top_repos("ForkEvent", None, 1, 20)
    assert "LEFT JOIN intel.repo_catalog" in sql and "category = %s" not in sql
    assert params == ("ForkEvent", datetime(2026, 10, 19), datetime(2026, 10, 20), 20)


def test_repo_activity_sql_and_params():
    sql, params = handler.sql_repo_activity("pgvector/pgvector", 3)
    assert "action = 'opened'" in sql and "repo_name = %s" in sql
    assert params == ("pgvector/pgvector", datetime(2026, 10, 17), datetime(2026, 10, 20))


def test_user_values_never_in_sql_text(fakes):
    """Injection-shaped values must travel only as bind parameters."""
    evil = "x'); select * from pg_roles; --"
    call("search_readmes", {"query": evil})
    call("save_memory", {"content": evil, "kind": "note", "user_id": ALICE})
    call("recall_memories", {"query": evil, "user_id": ALICE})
    for conn in fakes.pg.values():
        for sql, params in conn.log:
            assert evil not in sql and ALICE not in sql
    assert any(evil in (p or ()) for c in fakes.pg.values() for _, p in c.log)


def test_search_readmes_sql(fakes):
    fakes.pg_results = lambda sql, p: ([{"repo_name": "pgvector/pgvector", "chunk_no": 0,
                                         "snippet": "Open-source vector", "score": 0.912345}]
                                       if "readme_chunks" in sql else None)
    out = call("search_readmes", {"query": "vector search", "category": "vector-db", "k": 3})
    assert out == [{"repo_name": "pgvector/pgvector", "chunk_no": 0,
                    "snippet": "Open-source vector", "score": 0.9123}]
    conn = fakes.pg["reader"]
    sqls = [s for s, _ in conn.log]
    assert any("hnsw.ef_search" in s for s in sqls)
    q, params = next((s, p) for s, p in conn.log if "readme_chunks" in s)
    assert "left(content, 400)" in q and "<=> %s::vector" in q and "category = %s" in q
    assert params[1] == "vector-db" and params[-1] == 3 and params[0].startswith("[0.0,")
    assert fakes.embeds == ["vector search"]
    assert "memory" not in fakes.pg  # README search never uses the memory role


def test_top_repos_result_shape(fakes):
    fakes.tidb.results = lambda sql, p: [{"repo_name": "a/b", "category": None, "cnt": 9}]
    assert call("top_repos_by_events", {"event_type": "WatchEvent"}) == [
        {"repo_name": "a/b", "category": None, "count": 9}]
    _, params = fakes.tidb.log[0]
    assert params[-1] == 10  # default limit


def test_list_categories(fakes):
    fakes.tidb.results = lambda sql, p: [{"category": "database", "repo_count": 30}]
    assert call("list_categories") == [{"category": "database", "repo_count": 30}]
    assert fakes.tidb.log == [(handler.SQL_LIST_CATEGORIES, None)]


def test_repo_activity_fills_missing_days(fakes):
    fakes.tidb.results = lambda sql, p: [
        {"day": date(2026, 10, 18), "stars": 4, "forks": 1, "prs_opened": 0, "issues_opened": 2}]
    out = call("repo_activity", {"repo_name": "PGVector/PGVector", "days": 3})
    assert out["repo_name"] == "pgvector/pgvector"
    assert [d["day"] for d in out["by_day"]] == ["2026-10-17", "2026-10-18", "2026-10-19"]
    assert out["by_day"][1] == {"day": "2026-10-18", "stars": 4, "forks": 1,
                                "prs_opened": 0, "issues_opened": 2}
    assert out["by_day"][0]["stars"] == 0


# ------------------------------------------------------------ RLS session setup
def test_rls_statements_exact():
    stmts = handler.rls_statements(ALICE)
    assert stmts[0] == ("set local role authenticated", None)
    sql, (claims,) = stmts[1]
    assert sql == "select set_config('request.jwt.claims', %s, true)"
    assert json.loads(claims) == {"sub": ALICE, "role": "authenticated"}


def test_save_memory_runs_rls_setup_in_same_transaction(fakes):
    fakes.pg_results = lambda sql, p: [{"id": "abc"}] if "insert" in sql else None
    out = call("save_memory", {"content": "关注 pgvector 和 TiDB", "kind": "preference"},
               headers={"x-oss-intel-user-id": BOB})
    assert out == {"id": "abc"}
    conn = fakes.pg["memory"]
    assert len(conn.tx_log) == 1
    tx = [s for s, _ in conn.tx_log[0]]
    i_role = tx.index("set local role authenticated")
    i_claims = next(i for i, s in enumerate(tx) if "request.jwt.claims" in s)
    i_insert = next(i for i, s in enumerate(tx) if s.startswith("insert"))
    assert i_role < i_claims < i_insert
    _, params = conn.tx_log[0][i_insert]
    assert params[0] == BOB and params[1] == "preference"
    assert "reader" not in fakes.pg


def test_recall_without_query_has_no_app_side_user_filter(fakes):
    created = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    fakes.pg_results = lambda sql, p: ([{"id": "m1", "kind": "note", "content": "c",
                                         "created_at": created}] if "from intel.memories" in sql else None)
    out = call("recall_memories", {"user_id": ALICE, "limit": 3})
    assert out == [{"id": "m1", "kind": "note", "content": "c",
                    "created_at": "2026-12-01T08:00:00+00:00"}]
    sql, params = fakes.pg["memory"].tx_log[0][-1]
    assert sql == handler.SQL_RECALL_RECENT and params == (3,)
    assert "user_id" not in sql  # isolation comes from RLS, not a WHERE clause
    assert fakes.embeds == []


def test_recall_with_query_orders_by_similarity(fakes):
    call("recall_memories", {"user_id": ALICE, "query": "向量数据库"})
    sql, params = fakes.pg["memory"].tx_log[0][-1]
    assert sql == handler.SQL_RECALL_SIMILAR and params[1] == 10
    assert fakes.embeds == ["向量数据库"]


# ------------------------------------------------------------ errors and output cap
def test_backend_exception_is_not_echoed(fakes, monkeypatch):
    def boom():
        raise RuntimeError("connection to postgres://u:SECRET@host failed")
    monkeypatch.setattr(handler, "tidb_conn", boom)
    assert call("list_categories") == {"error": "internal error"}


def test_output_cap_drops_trailing_items():
    rows = [{"id": str(i), "kind": "note", "content": "记" * 2000, "created_at": "t"} for i in range(20)]
    out = handler.cap_output(rows)
    assert 1 <= len(out) < 20 and handler._size(out) <= handler.MAX_OUTPUT_BYTES
    assert out[0]["id"] == "0"


def test_output_cap_shrinks_single_huge_item():
    out = handler.cap_output([{"id": "1", "content": "x" * 20000}])
    assert len(out) == 1 and handler._size(out) <= handler.MAX_OUTPUT_BYTES


def test_small_output_untouched():
    assert handler.cap_output({"id": "x"}) == {"id": "x"}


# ------------------------------------------------------------ secrets
def test_local_secret_override(tmp_path, monkeypatch):
    f = tmp_path / "tidb.env"
    f.write_text("HOST=h\nPORT=4000\nUSER=u\nPASSWORD='p'\n")
    monkeypatch.setenv("OSS_INTEL_SECRET_FILE_TIDB_RO", str(f))
    monkeypatch.setattr(handler, "_secret_cache", {})
    assert handler.get_secret(handler.SECRET_TIDB) == {
        "host": "h", "port": "4000", "user": "u", "password": "p"}


def test_json_secret_parsing():
    assert handler._parse_secret_text('{"Reader_User": "r"}') == {"reader_user": "r"}


# ------------------------------------------------------------ schemas
def test_schemas_cover_handler_tools_and_arguments():
    assert [t["name"] for t in SCHEMAS] == list(handler.TOOLS)
    props = {t["name"]: set(t["inputSchema"]["properties"]) for t in SCHEMAS}
    assert props == {
        "list_categories": set(),
        "top_repos_by_events": {"event_type", "category", "days", "limit"},
        "repo_activity": {"repo_name", "days"},
        "search_readmes": {"query", "category", "k"},
        "save_memory": {"content", "kind", "user_id"},
        "recall_memories": {"query", "limit", "user_id"},
    }


def test_schemas_pass_botocore_validation():
    """inlinePayload must satisfy the bedrock-agentcore-control request model."""
    from botocore.validate import ParamValidator
    model = botocore.session.get_session().get_service_model("bedrock-agentcore-control")
    shape = model.operation_model("CreateGatewayTarget").input_shape
    params = {"gatewayIdentifier": "gw", "name": "oss-intel-tools",
              "targetConfiguration": {"mcp": {"lambda": {
                  "lambdaArn": "arn:aws:lambda:us-east-1:123456789012:function:oss-intel-tools",
                  "toolSchema": {"inlinePayload": SCHEMAS}}}},
              "credentialProviderConfigurations": [{"credentialProviderType": "GATEWAY_IAM_ROLE"}]}
    report = ParamValidator().validate(params, shape)
    assert not report.has_errors(), report.generate_report()
