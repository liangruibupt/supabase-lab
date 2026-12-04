"""Live tests: the real handler against real TiDB, Supabase and Bedrock.

Run: RUN_LIVE=1 .venv/bin/python -m pytest -q tests/test_live.py -rs

Credentials (never printed):
- OSS_INTEL_SECRET_FILE_TIDB_RO / OSS_INTEL_SECRET_FILE_SUPABASE, if set, point
  at files with the Secrets Manager JSON keys (see README).
- Otherwise the files task 1 (data/) writes are mapped by key name:
  ~/.config/supabase-lab/tidb_intel_ro.env and supabase_intel_roles.env.
Skips with a reason when those files or the `intel` objects are missing.
"""
import json
import os
import uuid
from pathlib import Path

import pytest

import handler
from conftest import make_context

pytestmark = pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1")

CFG = Path(os.environ.get("SUPABASE_LAB_CFG", "/home/ubuntu/.config/supabase-lab"))
def _project_ref_from_creds(url_key: str) -> str:
    """Read the Supabase project ref from the local credential file (not hard-coded in the repo)."""
    path = Path.home() / ".config/supabase-lab/supabase_pat"
    if not path.exists():
        return "<project-ref>"
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == url_key:
            return value.strip().split("//", 1)[1].split(".", 1)[0]
    return "<project-ref>"

REF = _project_ref_from_creds("USEAST1ProjectURL")
POOLER_HOST = "aws-2-us-east-1.pooler.supabase.com"  # GET /config/database/pooler
ALICE = handler.DEMO_USERS["alice"]
BOB = handler.DEMO_USERS["bob"]


def _pick(d, *needles):
    """First value whose (lower-case) key contains every needle."""
    for k, v in d.items():
        if all(n in k for n in needles):
            return v
    return None


def _write_secret(tmp, name, data):
    p = tmp / name
    p.write_text(json.dumps(data))
    p.chmod(0o600)
    return str(p)


@pytest.fixture(scope="module", autouse=True)
def live_secrets(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("secrets")
    if not os.environ.get("OSS_INTEL_SECRET_FILE_TIDB_RO"):
        f = CFG / "tidb_intel_ro.env"
        if not f.exists():
            pytest.skip(f"{f} missing: task 1 (data/) has not created intel_ro yet")
        d = handler._parse_secret_text(f.read_text())
        base = handler._parse_secret_text((CFG / "tidb.env").read_text())
        sec = {"host": _pick(d, "host") or base.get("tidb_mysql_host"),
               "port": _pick(d, "port") or base.get("tidb_mysql_port", "4000"),
               "user": _pick(d, "user"), "password": _pick(d, "password"),
               "database": "intel"}
        if not (sec["host"] and sec["user"] and sec["password"]):
            pytest.skip(f"cannot map host/user/password keys in {f}")
        mp.setenv("OSS_INTEL_SECRET_FILE_TIDB_RO", _write_secret(tmp, "tidb.json", sec))
    if not os.environ.get("OSS_INTEL_SECRET_FILE_SUPABASE"):
        f = CFG / "supabase_intel_roles.env"
        if not f.exists():
            pytest.skip(f"{f} missing: task 1 (data/) has not created intel_reader/intel_memory yet")
        d = handler._parse_secret_text(f.read_text())
        sec = {"host": _pick(d, "host") or POOLER_HOST, "port": _pick(d, "port") or "5432",
               "dbname": "postgres",
               "reader_user": _pick(d, "reader", "user") or f"intel_reader.{REF}",
               "reader_password": _pick(d, "reader", "pass"),
               "memory_user": _pick(d, "memory", "user") or f"intel_memory.{REF}",
               "memory_password": _pick(d, "memory", "pass")}
        if not (sec["reader_password"] and sec["memory_password"]):
            pytest.skip(f"cannot map reader/memory password keys in {f}")
        mp.setenv("OSS_INTEL_SECRET_FILE_SUPABASE", _write_secret(tmp, "supabase.json", sec))
    mp.setattr(handler, "_secret_cache", {})
    mp.setattr(handler, "_conns", {})
    _require_intel_objects()
    yield
    for c in handler._conns.values():
        try:
            c.close()
        except Exception:
            pass
    mp.undo()


def _require_intel_objects():
    with handler.tidb_conn().cursor() as cur:
        cur.execute("SELECT table_name AS t FROM information_schema.tables "
                    "WHERE table_schema = 'intel'")
        have = {r["t"].lower() for r in cur.fetchall()}
    if not {"gh_events", "repo_catalog"} <= have:
        pytest.skip(f"TiDB intel tables missing (have {sorted(have)}); phase 2 runs these")
    rows = handler._pg_tx(handler.pg_conn("reader"), [(
        "select to_regclass('intel.readme_chunks') is not null as ok", None)])
    if not rows[0]["ok"]:
        pytest.skip("Supabase intel.readme_chunks missing; phase 2 runs these")


def run(tool, args=None, user_header=None):
    headers = {handler.USER_HEADER: user_header} if user_header else None
    out = handler.lambda_handler(args or {}, make_context(tool, headers=headers))
    # Visible with `pytest -s`: result size and a short sample (public data only).
    print(f"\n{tool} {args or {}} -> {handler._size(out)} bytes: {json.dumps(out, ensure_ascii=False)[:200]}")
    return out


def test_list_categories():
    out = run("list_categories")
    assert isinstance(out, list) and out, out
    assert {r["category"] for r in out} <= set(handler.CATEGORIES)


def test_top_repos_by_events_sorted():
    out = run("top_repos_by_events", {"event_type": "WatchEvent", "category": "vector-db", "limit": 5})
    assert isinstance(out, list), out
    counts = [r["count"] for r in out]
    assert counts == sorted(counts, reverse=True)
    assert all(r["category"] == "vector-db" for r in out)


def test_repo_activity_seven_days():
    out = run("repo_activity", {"repo_name": "pgvector/pgvector"})
    assert out["repo_name"] == "pgvector/pgvector" and len(out["by_day"]) == 7


def test_search_readmes():
    out = run("search_readmes", {"query": "open-source vector similarity search for Postgres", "k": 5})
    assert isinstance(out, list), out
    assert all(len(r["snippet"]) <= 400 for r in out)


def test_memory_isolation_rls():
    marker = f"live-test {uuid.uuid4()}"
    saved = run("save_memory", {"content": marker, "kind": "note"}, user_header=ALICE)
    assert "id" in saved, saved
    try:
        mine = run("recall_memories", {"limit": 20}, user_header=ALICE)
        assert any(m["content"] == marker for m in mine)
        # T-ISO-1: bob cannot see it.
        theirs = run("recall_memories", {"limit": 20, "query": marker}, user_header=BOB)
        assert all(m["content"] != marker for m in theirs)
        # T-ISO-2 with header identity: a forged user_id argument is ignored.
        forged = run("recall_memories", {"limit": 20, "user_id": ALICE}, user_header=BOB)
        assert all(m["content"] != marker for m in forged)
        # Known weakness: without a header the argument decides.
        weak = run("recall_memories", {"limit": 20, "user_id": ALICE})
        assert any(m["content"] == marker for m in weak)
    finally:
        handler._pg_tx(handler.pg_conn("memory"),
                       [("delete from intel.memories where id = %s", (saved["id"],))],
                       user_uuid=ALICE)


def test_reader_role_cannot_read_memories():
    with pytest.raises(Exception):
        handler._pg_tx(handler.pg_conn("reader"), [("select 1 from intel.memories limit 1", None)])
