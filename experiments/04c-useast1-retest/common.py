"""Shared helpers for experiment 4c (us-east-1 retest of experiment 4):
credentials, redaction, Management API, stats.

Same as experiments/04-coldstart-pooling/common.py except that the project is
taken from the USEAST1* keys of the credential file and the ref is derived
from the project URL. Secrets are read from a key=value file and never
printed. Every string that leaves this module through `redact()` has the
secret values replaced.
"""
import json
import math
import os
import re
import statistics
import time
import urllib.parse
from pathlib import Path

import requests

CRED_FILE = Path(os.environ.get(
    "SUPABASE_LAB_CRED", "/home/ubuntu/.config/supabase-lab/supabase_pat"))
UA = "supabase-lab-exp4c/1.0 (+https://github.com/liangruibupt/supabase-lab)"
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)


def load_creds():
    creds = {}
    for line in CRED_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        creds[k.strip()] = v.strip().strip('"').strip("'")
    return creds


CREDS = load_creds()
PAT = CREDS["kirocrew-test-useast1-token"]
PROJECT_URL = CREDS["USEAST1ProjectURL"].rstrip("/")
PUB_KEY = CREDS["USEAST1PublishableKey"]
DB_PASSWORD = CREDS["USEAST1DatabasePassword"]
DIRECT_DSN_RAW = CREDS["USEAST1DirectConnectionString"]
REF = urllib.parse.urlparse(PROJECT_URL).hostname.split(".")[0]
API = f"https://api.supabase.com/v1/projects/{REF}"
PROJECT_REGION = "us-east-1"
# Supavisor host for this project, from GET /config/database/pooler (00_env.py).
POOLER_HOST = "aws-2-us-east-1.pooler.supabase.com"

_SECRETS = [s for s in (PAT, PUB_KEY, DB_PASSWORD, DIRECT_DSN_RAW,
                        urllib.parse.quote(DB_PASSWORD, safe="")) if s]


def redact(obj):
    """Return a string with every known secret value replaced."""
    s = obj if isinstance(obj, str) else str(obj)
    for sec in sorted(_SECRETS, key=len, reverse=True):
        s = s.replace(sec, "<redacted>")
    # Any remaining postgres URI password segment.
    s = re.sub(r"(postgres(?:ql)?://[^:/\s]+:)[^@\s]+@", r"\1<redacted>@", s)
    return s


def mgmt(method, path, **kw):
    headers = kw.pop("headers", {})
    headers.update({"Authorization": f"Bearer {PAT}", "User-Agent": UA})
    r = requests.request(method, API + path, headers=headers, timeout=60, **kw)
    return r


def sql(query):
    r = mgmt("POST", "/database/query", json={"query": query})
    if r.status_code >= 300:
        raise RuntimeError(f"SQL HTTP {r.status_code}: {redact(r.text[:500])}")
    return r.json()


def direct_conninfo():
    """Direct connection (db.<ref>.supabase.co:5432) as psycopg kwargs."""
    # Parse by hand: the DSN may hold a "[YOUR-PASSWORD]" placeholder or a raw
    # password with URL-special characters, which urllib rejects. The password
    # always comes from DatabasePassword.
    rest = DIRECT_DSN_RAW.split("://", 1)[1]
    userinfo, _, hostpart = rest.rpartition("@")
    user = userinfo.split(":", 1)[0] or "postgres"
    hostport, _, db = hostpart.partition("/")
    host, _, port = hostport.partition(":")
    return dict(host=host, port=int(port or 5432), user=user, password=DB_PASSWORD,
                dbname=(db.split("?")[0] or "postgres"), sslmode="require")


def pooler_conninfo(port, pooler_host):
    """Supavisor: user is postgres.<ref>; 6543 = transaction, 5432 = session."""
    return dict(host=pooler_host, port=port, user=f"postgres.{REF}",
                password=DB_PASSWORD, dbname="postgres", sslmode="require")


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


def ms(t0):
    return (time.perf_counter() - t0) * 1000
