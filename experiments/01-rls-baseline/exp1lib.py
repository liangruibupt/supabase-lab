"""Shared helpers for experiment 1 (RLS baseline).

Secrets are read from a key=value file and kept in memory only.
Every string that leaves this module through `redact()` has secret values masked.
"""
import json
import os
import time

import requests
from pathlib import Path

CRED_FILE = os.environ.get(
    "SUPABASE_LAB_CRED", os.path.expanduser("~/.config/supabase-lab/supabase_pat")
)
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

PROJECT_REF = _project_ref_from_creds("ProjectURL")
API = "https://api.supabase.com/v1"
UA = "supabase-lab-exp1/1.0 (+https://github.com/liangruibupt/supabase-lab)"


def _load():
    creds = {}
    with open(CRED_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            creds[k.strip()] = v.strip().strip('"').strip("'")
    return creds


CREDS = _load()
PAT = CREDS["kirocrew-test-access-token"]
PROJECT_URL = CREDS["ProjectURL"].rstrip("/")
PUBLISHABLE = CREDS["PublishableKey"]
_SECRETS = [v for k, v in CREDS.items() if k != "ProjectURL" and len(v) >= 6]
_SECRET_KEY = None


def redact(s):
    s = str(s)
    for v in _SECRETS:
        s = s.replace(v, "<REDACTED>")
    return s


def mgmt(method, path, **kw):
    h = {"Authorization": f"Bearer {PAT}", "User-Agent": UA, "Content-Type": "application/json"}
    r = requests.request(method, f"{API}/projects/{PROJECT_REF}{path}", headers=h, timeout=60, **kw)
    return r


def sql(query, check=True):
    """Run SQL through the Management API (runs as a privileged role)."""
    r = mgmt("POST", "/database/query", data=json.dumps({"query": query}))
    if check and r.status_code not in (200, 201):
        raise RuntimeError(f"SQL failed HTTP {r.status_code}: {redact(r.text)[:800]}")
    try:
        return r.json()
    except ValueError:
        return r.text


def secret_key():
    global _SECRET_KEY
    if _SECRET_KEY is None:
        r = mgmt("GET", "/api-keys?reveal=true")
        if r.status_code != 200:
            raise RuntimeError(f"api-keys HTTP {r.status_code}: {redact(r.text)[:500]}")
        for k in r.json():
            if k.get("type") == "secret" and k.get("api_key"):
                _SECRET_KEY = k["api_key"]
                _SECRETS.append(_SECRET_KEY)
                break
        if _SECRET_KEY is None:
            raise RuntimeError("no secret key returned by api-keys?reveal=true")
    return _SECRET_KEY


def rest(method, path, key="publishable", bearer=None, body=None, headers=None, schema=None):
    """Call the Data API. Returns a dict suitable for a results table."""
    k = PUBLISHABLE if key == "publishable" else secret_key()
    h = {"apikey": k, "User-Agent": UA, "Content-Type": "application/json",
         "Prefer": "return=representation"}
    if bearer:
        h["Authorization"] = f"Bearer {bearer}"
    if schema:
        h["Accept-Profile" if method == "GET" else "Content-Profile"] = schema
    if headers:
        h.update(headers)
    r = requests.request(method, f"{PROJECT_URL}/rest/v1/{path}", headers=h,
                         data=json.dumps(body) if body is not None else None, timeout=30)
    try:
        js = r.json()
    except ValueError:
        js = r.text
    rows = len(js) if isinstance(js, list) else None
    code = js.get("code") if isinstance(js, dict) else None
    msg = js.get("message") if isinstance(js, dict) else None
    return {"req": f"{method} /rest/v1/{path}", "key": key + ("+user JWT" if bearer else ""),
            "status": r.status_code, "rows": rows, "pg_code": code,
            "message": redact(msg) if msg else None,
            "body": redact(json.dumps(js, ensure_ascii=False))[:300]}


def auth_admin(method, path, body=None):
    k = secret_key()
    h = {"apikey": k, "Authorization": f"Bearer {k}", "User-Agent": UA,
         "Content-Type": "application/json"}
    return requests.request(method, f"{PROJECT_URL}/auth/v1{path}", headers=h,
                            data=json.dumps(body) if body is not None else None, timeout=30)


def auth_password_login(email, password):
    h = {"apikey": PUBLISHABLE, "User-Agent": UA, "Content-Type": "application/json"}
    r = requests.post(f"{PROJECT_URL}/auth/v1/token?grant_type=password", headers=h,
                      data=json.dumps({"email": email, "password": password}), timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def reload_schema_cache():
    sql("notify pgrst, 'reload schema';")
    time.sleep(3)
