"""Unit tests for the read-only guard and tool surface (no network)."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402


@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "  select repo_name from intel.repo_catalog limit 5;",
    "WITH t AS (SELECT 1) SELECT * FROM t",
    "SHOW TABLES",
    "DESCRIBE intel.gh_events",
    "EXPLAIN SELECT 1",
    "-- comment\nSELECT 1",
    "/* c */ SELECT 1",
])
def test_allows_single_read(sql):
    assert not server.check_read_only(sql).endswith(";")


@pytest.mark.parametrize("sql", [
    "",
    "   ;",
    "INSERT INTO intel.repo_catalog VALUES ('a/b','devtools',NULL)",
    "CREATE TABLE intel.x (a INT)",
    "DROP TABLE intel.gh_events",
    "SELECT 1; DROP TABLE intel.gh_events",
    "SET GLOBAL tidb_gc_life_time = '1m'",
    "GRANT ALL ON *.* TO someone",
    "-- SELECT\nDELETE FROM intel.gh_events",
])
def test_rejects_non_read(sql):
    with pytest.raises(ValueError):
        server.check_read_only(sql)


def test_write_and_identity_tools_removed():
    tools = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert tools == {"db_query", "show_databases", "show_tables"}
