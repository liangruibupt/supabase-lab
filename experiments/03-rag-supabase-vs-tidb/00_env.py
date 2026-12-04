"""Step 0: environment and network baseline.

Records Supabase project/compute facts and pooler host, TiDB version, and the
round-trip floor (`SELECT 1` over an open connection, 50 samples) from this
box to each endpoint. Pass skip_tidb=1 to measure Supabase only (used while a
TiDB idle window is running).
"""
import os
import sys
import time

from common import mgmt, mgmt_sql, ms, pg_connect, pooler_host, save, summarize, tidb_connect


def rtt(run):
    out = []
    for _ in range(50):
        t0 = time.perf_counter()
        run()
        out.append(ms(t0))
    return summarize(out)


def main():
    skip_tidb = "skip_tidb=1" in sys.argv
    env = {"client": {k: os.environ.get(k) for k in ("CLIENT_REGION", "CLIENT_AZ")}}
    p = mgmt("GET", "").json()
    env["supabase_project"] = {k: p.get(k) for k in ("region", "status")}
    env["supabase_project"]["pg_version"] = (p.get("database") or {}).get("version")
    env["supabase_pooler_host_suffix"] = pooler_host().split(".", 1)[-1]
    env["supabase_settings"] = mgmt_sql(
        "select name, setting, unit from pg_settings where name in ('max_connections','shared_buffers',"
        "'maintenance_work_mem','work_mem','max_parallel_maintenance_workers') order by name")
    env["supabase_extensions_available"] = mgmt_sql(
        "select name, default_version from pg_available_extensions where name in "
        "('vector','pg_trgm','pgroonga','zhparser','pg_jieba','pg_bigm','rum','pg_search','vectorscale') order by name")
    c = pg_connect()
    c.execute("select 1")
    env["supabase_select1_ms"] = rtt(lambda: c.execute("select 1").fetchall())
    c.close()
    if not skip_tidb:
        t = tidb_connect()
        cur = t.cursor()
        cur.execute("select version()")
        env["tidb_version"] = cur.fetchone()[0]

        def one():
            cur.execute("SELECT 1")
            cur.fetchall()
        env["tidb_select1_ms"] = rtt(one)
        t.close()
    save("00_env" + ("_supabase" if skip_tidb else ""), env)


if __name__ == "__main__":
    main()
