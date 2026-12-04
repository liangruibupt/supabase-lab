"""Teardown: delete the exp4-* Edge Functions, the EXP4_PROBE_TOKEN secret and
the exp4 schema. Touches nothing else. Scripts and results stay in the repo.
"""
from common import HERE, mgmt, redact, sql

for name in ("exp4-hello", "exp4-db", "exp4-probe"):
    r = mgmt("DELETE", f"/functions/{name}")
    print(f"delete function {name}: HTTP {r.status_code} {redact(r.text[:150])}")

r = mgmt("DELETE", "/secrets", json=["EXP4_PROBE_TOKEN"])
print(f"delete secret EXP4_PROBE_TOKEN: HTTP {r.status_code} {redact(r.text[:150])}")

sql("drop schema if exists exp4 cascade")
print("exp4 schema left:", sql("select count(*) from pg_namespace where nspname = 'exp4'"))
print("exp4-* functions left:",
      [f["slug"] for f in mgmt("GET", "/functions").json() if f["slug"].startswith("exp4-")])
print("EXP4 secrets left:",
      [s["name"] for s in mgmt("GET", "/secrets").json() if s["name"].startswith("EXP4")])

env = HERE / ".env"
if env.exists():
    env.unlink()
    print("removed local .env (probe token)")
