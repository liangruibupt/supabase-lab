"""Teardown: delete the exp4c-* Edge Functions, the EXP4C_PROBE_TOKEN secret,
the exp4c schema and public.exp4c_items. Touches nothing else. Scripts and
results stay in the repo.

Usage: python 99_teardown.py [api|db|check]   (default: api db check)
  api   - Edge Functions, function secret, local .env
  db    - drop the exp4c schema and public.exp4c_items
  check - list what is left
"""
import sys

from common import HERE, mgmt, redact, sql

DB_TEARDOWN = ("drop schema if exists exp4c cascade; "
               "drop table if exists public.exp4c_items;")


def api():
    for name in ("exp4c-hello", "exp4c-db", "exp4c-probe"):
        r = mgmt("DELETE", f"/functions/{name}")
        print(f"delete function {name}: HTTP {r.status_code} {redact(r.text[:150])}")
    r = mgmt("DELETE", "/secrets", json=["EXP4C_PROBE_TOKEN"])
    print(f"delete secret EXP4C_PROBE_TOKEN: HTTP {r.status_code} {redact(r.text[:150])}")
    env = HERE / ".env"
    if env.exists():
        env.unlink()
        print("removed local .env (probe token)")


def db():
    sql(DB_TEARDOWN)


def check():
    print("exp4c schema left:", sql("select count(*) from pg_namespace where nspname = 'exp4c'"))
    print("exp4c_* tables left:",
          sql("select schemaname, tablename from pg_tables where tablename like 'exp4c%'"))
    print("exp4c-* functions left:",
          [f["slug"] for f in mgmt("GET", "/functions").json() if f["slug"].startswith("exp4c-")])
    print("EXP4C secrets left:",
          [s["name"] for s in mgmt("GET", "/secrets").json() if s["name"].startswith("EXP4C")])


if __name__ == "__main__":
    steps = sys.argv[1:] or ["api", "db", "check"]
    for step in ("api", "db", "check"):
        if step in steps:
            globals()[step]()
