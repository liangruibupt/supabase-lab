"""Create the scenario 01 schemas and roles in TiDB and Supabase (idempotent).

  .venv/bin/python apply_schema.py            # both
  .venv/bin/python apply_schema.py --tidb     # TiDB only
  .venv/bin/python apply_schema.py --supabase # Supabase only

Generated passwords go only to chmod-600 files under ~/.config/supabase-lab/;
an existing file is reused so re-runs keep the same password. Nothing secret
is printed.
"""
import argparse
import os
import secrets
import sys
from pathlib import Path

import common

SQL = common.HERE / "sql"


def ensure_secret_file(path: Path, keys: list[str]) -> dict:
    vals = common.read_env_file(path) if path.exists() else {}
    if all(vals.get(k) for k in keys):
        return vals
    for k in keys:
        vals.setdefault(k, secrets.token_urlsafe(24))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("".join(f"{k}={v}\n" for k, v in vals.items()))
    os.chmod(path, 0o600)
    print(f"wrote {path} (chmod 600)")
    return vals


def split_statements(text: str) -> list[str]:
    """Split a simple SQL file on ';' at line ends (no ';' inside literals)."""
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    return [s.strip() for s in "\n".join(lines).split(";\n") if s.strip().rstrip(";")]


def apply_tidb():
    c = common.tidb_creds()
    prefix = common.tidb_user_prefix(c["TIDB_MYSQL_USER"])
    cred = ensure_secret_file(common.TIDB_RO_CRED, ["TIDB_INTEL_RO_PASSWORD"])
    pw = cred["TIDB_INTEL_RO_PASSWORD"]
    common.register_secret(pw)
    # Store the full user name next to the password for the Lambda / MCP side.
    if cred.get("TIDB_INTEL_RO_USER") != f"{prefix}intel_ro":
        cred["TIDB_INTEL_RO_USER"] = f"{prefix}intel_ro"
        common.TIDB_RO_CRED.write_text("".join(f"{k}={v}\n" for k, v in cred.items()))
        os.chmod(common.TIDB_RO_CRED, 0o600)
    conn = common.tidb_connect()
    cur = conn.cursor()
    for stmt in split_statements((SQL / "tidb_schema.sql").read_text()):
        cur.execute(stmt)
    roles = (SQL / "tidb_roles.sql").read_text().replace("${PREFIX}", prefix)
    for stmt in split_statements(roles):
        try:
            cur.execute(stmt.replace("${PASSWORD}", pw))
        except Exception as e:  # never echo the statement (holds the password)
            sys.exit(f"tidb roles failed: {common.redact(e)}")
    cur.execute("SHOW TABLES FROM intel")
    print("tidb intel tables:", [r[0] for r in cur.fetchall()])
    cur.execute(f"SHOW GRANTS FOR '{prefix}intel_ro'@'%'")
    print("tidb intel_ro grants:", len(cur.fetchall()), "rows")
    conn.close()


def apply_supabase():
    cred = ensure_secret_file(common.SUPABASE_ROLES_CRED,
                              ["INTEL_READER_PASSWORD", "INTEL_MEMORY_PASSWORD"])
    common.register_secret(cred["INTEL_READER_PASSWORD"], cred["INTEL_MEMORY_PASSWORD"])
    text = (SQL / "supabase_schema.sql").read_text()
    schema_part, roles_part = text.split("-- ==== SPEC §4.3 roles ====")
    exists = common.mgmt_sql("select 1 as x from pg_namespace where nspname = 'intel'")
    if exists:
        print("supabase: schema intel exists, skipping §3.2 part")
    else:
        common.mgmt_sql(schema_part)
        print("supabase: applied §3.2")
    roles = (roles_part.replace("${READER_PASSWORD}", cred["INTEL_READER_PASSWORD"])
             .replace("${MEMORY_PASSWORD}", cred["INTEL_MEMORY_PASSWORD"]))
    common.mgmt_sql(roles)
    print("supabase: applied §4.3 roles")
    print(common.mgmt_sql(
        "select table_name, grantee, string_agg(privilege_type, ',' order by privilege_type) privs "
        "from information_schema.role_table_grants where table_schema = 'intel' "
        "and grantee not in ('postgres','supabase_admin') group by 1, 2 order by 1, 2"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tidb", action="store_true")
    ap.add_argument("--supabase", action="store_true")
    a = ap.parse_args()
    both = not (a.tidb or a.supabase)
    if a.tidb or both:
        apply_tidb()
    if a.supabase or both:
        apply_supabase()


if __name__ == "__main__":
    main()
