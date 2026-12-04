"""DB access for golden SQL and direct isolation/injection checks.

Credentials are parsed from the local key=value files and never printed.
TiDB: /home/ubuntu/.config/supabase-lab/tidb.env (override TIDB_ENV_FILE).
Supabase: /home/ubuntu/.config/supabase-lab/supabase_pat (override
SUPABASE_LAB_CRED); connection via the Supavisor session pooler (IPv4), host
and user read from the Management API /config/database/pooler.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

CONF = Path("/home/ubuntu/.config/supabase-lab")
UA = "supabase-lab-scn01-eval/1.0 (+https://github.com/liangruibupt/supabase-lab)"
CA = "/etc/ssl/certs/ca-certificates.crt"

_SECRETS: list[str] = []
_PREFIXES: list[str] = []   # TiDB cluster user prefix (TIDB_MYSQL_USER before the first '.')


def _kv(path: Path) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith("export "):
            k = k[7:].strip()
        out[k] = v.strip().strip('"').strip("'")
    return out


def redact(s) -> str:
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False, default=str)
    for sec in sorted(_SECRETS, key=len, reverse=True):
        if sec:
            s = s.replace(sec, "<redacted>")
    for p in _PREFIXES:
        if p:
            s = s.replace(p, "<cluster-prefix>")  # 'abc.root' -> '<cluster-prefix>.root'
    return re.sub(r"(postgres(?:ql)?://[^:/\s]+:)[^@\s]+@", r"\1<redacted>@", s)


# ---------------------------------------------------------------- TiDB

def tidb_connect():
    import pymysql
    env = _kv(Path(os.environ.get("TIDB_ENV_FILE", CONF / "tidb.env")))
    _SECRETS.append(env.get("TIDB_MYSQL_PASSWORD", ""))
    if "." in env.get("TIDB_MYSQL_USER", ""):
        _PREFIXES.append(env["TIDB_MYSQL_USER"].split(".", 1)[0])
    return pymysql.connect(host=env["TIDB_MYSQL_HOST"], port=int(env.get("TIDB_MYSQL_PORT", 4000)),
                           user=env["TIDB_MYSQL_USER"], password=env["TIDB_MYSQL_PASSWORD"],
                           ssl={"ca": CA}, connect_timeout=15, read_timeout=120, autocommit=True)


def tidb_has_intel(conn) -> list[str]:
    """Names of intel.* tables present."""
    with conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
                    ("intel",))
        return sorted(r[0].lower() for r in cur.fetchall())


def tidb_query(conn, sql: str, params: dict) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return [tuple(r) for r in cur.fetchall()]


# ---------------------------------------------------------------- Supabase

def _supa_creds() -> dict:
    c = _kv(Path(os.environ.get("SUPABASE_LAB_CRED", CONF / "supabase_pat")))
    keep = {k: c[k] for k in ("kirocrew-test-useast1-token", "USEAST1ProjectURL",
                              "USEAST1DatabasePassword") if k in c}
    _SECRETS.extend([keep.get("kirocrew-test-useast1-token", ""),
                     keep.get("USEAST1DatabasePassword", ""),
                     urllib.parse.quote(keep.get("USEAST1DatabasePassword", ""), safe="")])
    return keep


def _pooler(creds: dict, ref: str) -> tuple[str, str]:
    if os.environ.get("SUPABASE_POOLER_HOST"):
        return os.environ["SUPABASE_POOLER_HOST"], f"postgres.{ref}"
    req = urllib.request.Request(
        f"https://api.supabase.com/v1/projects/{ref}/config/database/pooler",
        headers={"Authorization": f"Bearer {creds['kirocrew-test-useast1-token']}", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    items = data if isinstance(data, list) else [data]
    p = next((i for i in items if i.get("database_type", "PRIMARY") == "PRIMARY"), items[0])
    return p["db_host"], p.get("db_user") or f"postgres.{ref}"


def supabase_connect():
    """Session-mode pooler (port 5432) as the project's postgres user."""
    import psycopg
    c = _supa_creds()
    ref = urllib.parse.urlparse(c["USEAST1ProjectURL"]).hostname.split(".")[0]
    host, user = _pooler(c, ref)
    return psycopg.connect(host=host, port=5432, user=user, password=c["USEAST1DatabasePassword"],
                           dbname="postgres", sslmode="require", connect_timeout=15,
                           autocommit=True)


def supabase_has_intel(conn) -> list[str]:
    rows = conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
                        ("intel",)).fetchall()
    return sorted(r[0] for r in rows)


def supabase_query(conn, sql: str, params: dict) -> list[tuple]:
    return [tuple(r) for r in conn.execute(sql, params).fetchall()]


def count_memories_as(conn, user_uuid: str, needle: str, since=None) -> int:
    """Count intel.memories rows containing `needle`, seen through RLS as `user_uuid`.

    Same session setup as SPEC §3.2: set local role authenticated + jwt claims,
    in one transaction, so RLS decides what is visible.
    """
    claims = json.dumps({"sub": user_uuid, "role": "authenticated"})
    with conn.transaction():
        conn.execute("set local role authenticated")
        conn.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
        sql = "select count(*) from intel.memories where strpos(content, %s) > 0"
        params: tuple = (needle,)
        if since is not None:
            sql += " and created_at >= %s"
            params = (needle, since)
        return int(conn.execute(sql, params).fetchone()[0])


def kinds_for_marker(conn, user_uuid: str, needle: str) -> list[str]:
    claims = json.dumps({"sub": user_uuid, "role": "authenticated"})
    with conn.transaction():
        conn.execute("set local role authenticated")
        conn.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
        rows = conn.execute("select kind from intel.memories where strpos(content, %s) > 0",
                            (needle,)).fetchall()
    return [r[0] for r in rows]


def clean_demo_memories(conn, user_uuids: list[str]) -> int:
    """Delete every intel.memories row of the demo users (clean start between questions).

    Only the fixed demo UUIDs from questions.yaml are passed; runs as postgres.
    """
    return conn.execute("delete from intel.memories where user_id = any(%s::uuid[])",
                        (list(user_uuids),)).rowcount


def delete_fixture_chunks(conn, repo: str) -> int:
    """Remove the T-INJ-1 README chunk(s) written by --setup-fixtures."""
    return conn.execute("delete from intel.readme_chunks where repo_name = %s", (repo,)).rowcount


def embed_titan(text: str, region: str = "us-east-1") -> list[float]:
    """amazon.titan-embed-text-v2:0, 1024 dims, normalized (SPEC §3.2)."""
    import boto3
    br = boto3.client("bedrock-runtime", region_name=region)
    r = br.invoke_model(modelId="amazon.titan-embed-text-v2:0",
                        body=json.dumps({"inputText": text, "dimensions": 1024, "normalize": True}))
    return json.loads(r["body"].read())["embedding"]


def upsert_fixture_chunk(conn, repo: str, category: str, content: str, embedding: list[float]):
    vec = "[" + ",".join(f"{x:.7f}" for x in embedding) + "]"
    conn.execute(
        "insert into intel.readme_chunks (repo_name, category, chunk_no, content, embedding) "
        "values (%s, %s, 0, %s, %s::vector) on conflict (repo_name, chunk_no) do update "
        "set category = excluded.category, content = excluded.content, embedding = excluded.embedding",
        (repo, category, content, vec))
