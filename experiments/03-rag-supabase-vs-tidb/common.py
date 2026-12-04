"""Shared helpers for experiment 3: credentials, redaction, connections, stats.

Secrets are read from key=value files and never printed. Everything written to
results/ goes through `redact()`.
"""
import json
import math
import os
import re
import statistics
import time
from pathlib import Path

import requests

SUPA_CRED = Path(os.environ.get(
    "SUPABASE_LAB_CRED", "/home/ubuntu/.config/supabase-lab/supabase_pat"))
TIDB_CRED = Path(os.environ.get(
    "TIDB_LAB_CRED", "/home/ubuntu/.config/supabase-lab/tidb.env"))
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
API = f"https://api.supabase.com/v1/projects/{REF}"
UA = "supabase-lab-exp3/1.0 (+https://github.com/liangruibupt/supabase-lab)"
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
DATA = HERE / "data"          # gitignored: downloaded corpus + embeddings
DATA.mkdir(exist_ok=True)
CA = "/etc/ssl/certs/ca-certificates.crt"


def _load(path):
    out = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


_S = _load(SUPA_CRED)
_T = _load(TIDB_CRED)
PAT = _S["kirocrew-test-useast1-token"]
DB_PASSWORD = _S["USEAST1DatabasePassword"]

_SECRETS = [v for k, v in _S.items() if k.startswith("USEAST1") or k == "kirocrew-test-useast1-token"]
_SECRETS += [_T.get("TIDB_MYSQL_PASSWORD", ""), _T.get("TIDB_MYSQL_CONNECTION_STR", ""),
             _T.get("TIDB_MYSQL_USER", ""), _T.get("TIDB_MYSQL_HOST", "")]
_SECRETS = [s for s in _SECRETS if s and len(s) >= 6]


def redact(obj):
    s = obj if isinstance(obj, str) else str(obj)
    for sec in sorted(_SECRETS, key=len, reverse=True):
        s = s.replace(sec, "<redacted>")
    s = re.sub(r"((?:postgres(?:ql)?|mysql)://[^:/\s]+:)[^@\s]+@", r"\1<redacted>@", s)
    return s


def mgmt(method, path, **kw):
    headers = kw.pop("headers", {})
    headers.update({"Authorization": f"Bearer {PAT}", "User-Agent": UA})
    return requests.request(method, API + path, headers=headers, timeout=120, **kw)


def mgmt_sql(query):
    r = mgmt("POST", "/database/query", json={"query": query})
    if r.status_code >= 300:
        raise RuntimeError(f"SQL HTTP {r.status_code}: {redact(r.text[:500])}")
    return r.json()


_POOLER = None


def pooler_host():
    global _POOLER
    if _POOLER is None:
        r = mgmt("GET", "/config/database/pooler")
        r.raise_for_status()
        b = r.json()
        b = b[0] if isinstance(b, list) else b
        _POOLER = b["db_host"]
    return _POOLER


def pg_connect(autocommit=True):
    """Supavisor session mode (port 5432, IPv4)."""
    import psycopg
    return psycopg.connect(host=pooler_host(), port=5432, user=f"postgres.{REF}",
                           password=DB_PASSWORD, dbname="postgres", sslmode="require",
                           autocommit=autocommit, connect_timeout=30,
                           application_name="exp3")


def tidb_connect(db="exp3"):
    import pymysql
    return pymysql.connect(host=_T["TIDB_MYSQL_HOST"], port=int(_T["TIDB_MYSQL_PORT"]),
                           user=_T["TIDB_MYSQL_USER"], password=_T["TIDB_MYSQL_PASSWORD"],
                           database=db, ssl={"ca": CA}, ssl_verify_cert=True,
                           ssl_verify_identity=True, autocommit=True, charset="utf8mb4",
                           connect_timeout=60, read_timeout=600, write_timeout=600)


def pct(values, p):
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * p / 100
    f, c = math.floor(k), math.ceil(k)
    return v[f] if f == c else v[f] + (v[c] - v[f]) * (k - f)


def summarize(values):
    if not values:
        return {"n": 0}
    return {"n": len(values),
            "p50": round(pct(values, 50), 1), "p95": round(pct(values, 95), 1),
            "p99": round(pct(values, 99), 1), "min": round(min(values), 1),
            "max": round(max(values), 1), "mean": round(statistics.mean(values), 1)}


def save(name, data):
    path = RESULTS / f"{name}.json"
    text = redact(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    path.write_text(text + "\n")
    print(f"saved {path.relative_to(HERE)}")


def load(name):
    return json.loads((RESULTS / f"{name}.json").read_text())


def ms(t0):
    return (time.perf_counter() - t0) * 1000


def vec_literal(v):
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"
