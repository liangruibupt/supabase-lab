"""Shared helpers for scenario 01 data loading: credentials, redaction,
TiDB / Supabase connections and the Supabase Management API.

Secrets are read from key=value files, never printed. Anything that may leave
this module as text should go through `redact()`.
"""
import os
import re
import urllib.parse
from pathlib import Path

import requests

CFG = Path(os.environ.get("SUPABASE_LAB_CFG", "/home/ubuntu/.config/supabase-lab"))
SUPABASE_CRED = CFG / "supabase_pat"
TIDB_CRED = CFG / "tidb.env"
TIDB_RO_CRED = CFG / "tidb_intel_ro.env"
SUPABASE_ROLES_CRED = CFG / "supabase_intel_roles.env"
CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
UA = "supabase-lab-scn01-data/1.0 (+https://github.com/liangruibupt/supabase-lab)"
HERE = Path(__file__).resolve().parent
# Supavisor host for the us-east-1 project, from GET /config/database/pooler.
POOLER_HOST = "aws-2-us-east-1.pooler.supabase.com"

_SECRETS: list[str] = []


def read_env_file(path: Path) -> dict:
    out = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def register_secret(*vals):
    for v in vals:
        if v and len(v) >= 4 and v not in _SECRETS:
            _SECRETS.append(v)
            _SECRETS.append(urllib.parse.quote(v, safe=""))


def redact(obj) -> str:
    s = obj if isinstance(obj, str) else str(obj)
    for sec in sorted(_SECRETS, key=len, reverse=True):
        s = s.replace(sec, "<redacted>")
    return re.sub(r"(postgres(?:ql)?://[^:/\s]+:)[^@\s]+@", r"\1<redacted>@", s)


def supabase_creds() -> dict:
    c = read_env_file(SUPABASE_CRED)
    keep = {k: c[k] for k in ("kirocrew-test-useast1-token", "USEAST1ProjectURL",
                              "USEAST1PublishableKey", "USEAST1DirectConnectionString",
                              "USEAST1DatabasePassword")}
    register_secret(keep["kirocrew-test-useast1-token"], keep["USEAST1PublishableKey"],
                    keep["USEAST1DatabasePassword"], keep["USEAST1DirectConnectionString"])
    keep["ref"] = urllib.parse.urlparse(keep["USEAST1ProjectURL"]).hostname.split(".")[0]
    return keep


def tidb_creds() -> dict:
    c = read_env_file(TIDB_CRED)
    register_secret(c.get("TIDB_MYSQL_PASSWORD"), c.get("TIDB_MYSQL_CONNECTION_STR"))
    return c


def tidb_user_prefix(user: str) -> str:
    """TiDB Cloud Starter user names are '<prefix>.<name>'; return '<prefix>.' or ''."""
    return user.rsplit(".", 1)[0] + "." if "." in user else ""


def tidb_connect(database=None, autocommit=True):
    import pymysql
    c = tidb_creds()
    return pymysql.connect(
        host=c["TIDB_MYSQL_HOST"], port=int(c.get("TIDB_MYSQL_PORT", 4000)),
        user=c["TIDB_MYSQL_USER"], password=c["TIDB_MYSQL_PASSWORD"],
        database=database, ssl={"ca": CA_FILE}, autocommit=autocommit,
        connect_timeout=20, read_timeout=300, write_timeout=300, charset="utf8mb4")


def mgmt_sql(query: str):
    """Run SQL through the Supabase Management API (as postgres)."""
    c = supabase_creds()
    r = requests.post(
        f"https://api.supabase.com/v1/projects/{c['ref']}/database/query",
        headers={"Authorization": f"Bearer {c['kirocrew-test-useast1-token']}",
                 "User-Agent": UA},
        json={"query": query}, timeout=120)
    if r.status_code >= 300:
        raise RuntimeError(f"SQL HTTP {r.status_code}: {redact(r.text[:500])}")
    return r.json()


README_NAMES = ("README.md", "readme.md", "Readme.md", "README.rst", "README.markdown", "README")


def fetch_readme(session: requests.Session, repo: str):
    """Return (url, text) for the first raw README that answers 200, else (None, None).

    SPEC §2 names HEAD/README.md; the other names are a fallback for repos
    that use a different file name.
    """
    for name in README_NAMES:
        url = f"https://raw.githubusercontent.com/{repo}/HEAD/{name}"
        r = session.get(url, timeout=30, headers={"User-Agent": UA})
        if r.status_code == 200:
            return url, r.text
    return None, None


def supabase_connect(user=None, password=None):
    """Supavisor session mode (port 5432, IPv4). Default user: postgres."""
    import psycopg
    c = supabase_creds()
    if user is None:
        user, password = "postgres", c["USEAST1DatabasePassword"]
    register_secret(password)
    return psycopg.connect(host=POOLER_HOST, port=5432, user=f"{user}.{c['ref']}",
                           password=password, dbname="postgres", sslmode="require",
                           connect_timeout=20)
