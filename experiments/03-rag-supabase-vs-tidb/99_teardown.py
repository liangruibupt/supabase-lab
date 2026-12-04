"""Teardown: run sql/supabase_teardown.sql (Management API) and
sql/tidb_teardown.sql, then list what is left. Each statement is reported on
its own; a failure is recorded, not worked around.
"""
from common import HERE, mgmt_sql, redact, save, tidb_connect


def stmts(name):
    text = "\n".join(l for l in (HERE / "sql" / name).read_text().splitlines()
                     if not l.strip().startswith("--"))
    return [s.strip() for s in text.split(";") if s.strip()]


def main():
    out = {"supabase": [], "tidb": []}
    for s in stmts("supabase_teardown.sql"):
        try:
            mgmt_sql(s)
            out["supabase"].append({"sql": s, "ok": True})
        except Exception as e:
            out["supabase"].append({"sql": s, "ok": False, "error": redact(str(e))[:300]})
    out["supabase_left"] = {
        "exp3_objects": mgmt_sql("select count(*) as n from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                                 "where n.nspname = 'exp3'"),
        "exp3_schema": mgmt_sql("select count(*) as n from pg_namespace where nspname = 'exp3'"),
        "extensions": mgmt_sql("select extname from pg_extension where extname in ('vector','pg_trgm','pgroonga')"),
    }
    c = tidb_connect(db=None)
    cur = c.cursor()
    for s in stmts("tidb_teardown.sql"):
        try:
            cur.execute(s)
            out["tidb"].append({"sql": s, "ok": True})
        except Exception as e:
            out["tidb"].append({"sql": s, "ok": False, "error": redact(repr(e))[:300]})
    cur.execute("SHOW DATABASES")
    out["tidb_left_databases"] = [r[0] for r in cur.fetchall()]
    c.close()
    save("99_teardown", out)


if __name__ == "__main__":
    main()
