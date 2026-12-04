"""Check the scenario 01 accounts do what SPEC §3.1 / §3.2 / §4.3 say. Writes roll back.

  .venv/bin/python verify_roles.py
"""
import json

import psycopg

import common

ALICE = "11111111-1111-4111-8111-111111111111"
BOB = "22222222-2222-4222-8222-222222222222"
results = {}


def expect_error(name, fn):
    try:
        fn()
        results[name] = "UNEXPECTED: allowed"
    except Exception as e:
        results[name] = f"denied ({type(e).__name__})"


def as_user(cur, uid):
    cur.execute("set local role authenticated")
    cur.execute("select set_config('request.jwt.claims', %s, true)",
                (json.dumps({"sub": uid, "role": "authenticated"}),))


def supabase():
    roles = common.read_env_file(common.SUPABASE_ROLES_CRED)
    # intel_reader: README search works, memories denied.
    with common.supabase_connect("intel_reader", roles["INTEL_READER_PASSWORD"]) as c:
        with c.cursor() as cur:
            cur.execute("select embedding from intel.readme_chunks where repo_name = 'pgvector/pgvector' limit 1")
            q = cur.fetchone()[0]
            cur.execute("select repo_name, chunk_no, 1 - (embedding <=> %s::vector) score "
                        "from intel.readme_chunks order by embedding <=> %s::vector limit 3", (q, q))
            results["reader_search_top3"] = [r[0] for r in cur.fetchall()]
        c.rollback()
        expect_error("reader_select_memories",
                     lambda: c.execute("select count(*) from intel.memories").fetchone())
    # intel_memory: RLS through authenticated; chunks denied.
    with common.supabase_connect("intel_memory", roles["INTEL_MEMORY_PASSWORD"]) as c:
        expect_error("memory_select_chunks_direct",
                     lambda: c.execute("select count(*) from intel.readme_chunks").fetchone())
        c.rollback()
        with c.transaction(force_rollback=True), c.cursor() as cur:
            as_user(cur, ALICE)
            cur.execute("insert into intel.memories (user_id, kind, content) values (%s, 'note', 'verify') returning id", (ALICE,))
            cur.execute("select count(*) from intel.memories")
            results["alice_sees_own"] = cur.fetchone()[0]
            as_user(cur, BOB)
            cur.execute("select count(*) from intel.memories")
            results["bob_sees_alice_rows"] = cur.fetchone()[0]
            try:
                with c.transaction():
                    cur.execute("insert into intel.memories (user_id, kind, content) values (%s, 'note', 'forged')", (ALICE,))
                results["bob_insert_as_alice"] = "UNEXPECTED: allowed"
            except psycopg.Error as e:
                results["bob_insert_as_alice"] = f"denied ({type(e).__name__})"
            try:
                with c.transaction():
                    as_user(cur, BOB)
                    cur.execute("select count(*) from intel.readme_chunks")
                results["authenticated_select_chunks"] = "UNEXPECTED: allowed"
            except psycopg.Error as e:
                results["authenticated_select_chunks"] = f"denied ({type(e).__name__})"


def tidb():
    import pymysql
    c = common.tidb_creds()
    ro = common.read_env_file(common.TIDB_RO_CRED)
    common.register_secret(ro["TIDB_INTEL_RO_PASSWORD"])
    conn = pymysql.connect(host=c["TIDB_MYSQL_HOST"], port=int(c["TIDB_MYSQL_PORT"]),
                           user=ro["TIDB_INTEL_RO_USER"], password=ro["TIDB_INTEL_RO_PASSWORD"],
                           ssl={"ca": common.CA_FILE}, connect_timeout=20)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM intel.repo_catalog")
    results["tidb_ro_select_catalog"] = cur.fetchone()[0]
    expect_error("tidb_ro_insert", lambda: cur.execute(
        "INSERT INTO intel.repo_catalog (repo_name, category) VALUES ('x/y', 'devtools')"))
    # Tables outside intel are invisible to intel_ro (0 means no privilege on them).
    cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = 'exp3'")
    results["tidb_ro_visible_exp3_tables"] = cur.fetchone()[0]
    expect_error("tidb_ro_select_mysql_user", lambda: cur.execute("SELECT user FROM mysql.user LIMIT 1"))
    conn.close()


if __name__ == "__main__":
    supabase()
    tidb()
    print(json.dumps(results, indent=1))
    out = common.HERE / "results" / "verify_roles.json"
    out.write_text(json.dumps(results, indent=1) + "\n")
