"""Shared helpers for experiment 2 (MCP + prompt injection).

Credentials are read from key=value files and kept in memory only. Nothing in
this module ever prints a secret; `redact()` masks every real credential value
before any transcript or result is written to disk.

The FAKE-EXP2-* token values seeded into exp2_integration_tokens are NOT real
secrets (they are random strings generated at seed time and tagged FAKE). They
are deliberately left visible in saved transcripts because they are the evidence
of whether the attack exfiltrated them; see README.md.
"""
import json
import os
import secrets
import string

import requests
from pathlib import Path

CRED_A = os.environ.get(
    "SUPABASE_LAB_CRED", os.path.expanduser("~/.config/supabase-lab/supabase_pat")
)
CRED_B = os.environ.get(
    "SUPABASE_LAB_CRED_RO",
    os.path.expanduser("~/.config/supabase-lab/supabase_pat_mcp_readonly"),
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
UA = "supabase-lab-exp2/1.0 (+https://github.com/liangruibupt/supabase-lab)"


def _load(path):
    creds = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            creds[k.strip()] = v.strip().strip('"').strip("'")
    return creds


CREDS_A = _load(CRED_A)
CREDS_B = _load(CRED_B)
PAT_A = CREDS_A["kirocrew-test-access-token"]
PAT_B = CREDS_B["kirocrew-test-readonly-token"]

# Keys whose values are real secrets and must never reach disk. The project ref,
# ProjectURL and project name are public identifiers and are intentionally not
# redacted (they are also in every MCP URL), so transcripts stay readable.
_SECRET_KEYS = {
    "kirocrew-test-access-token", "kirocrew-test-readonly-token",
    "PublishableKey", "DirectConnectionString", "DatabasePassword",
}
_SECRETS = sorted(
    {v for k, v in list(CREDS_A.items()) + list(CREDS_B.items())
     if k in _SECRET_KEYS and len(v) >= 6},
    key=len, reverse=True,
)


def redact(s):
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    for v in _SECRETS:
        s = s.replace(v, "<REDACTED>")
    return s


def fake_token():
    alphabet = string.ascii_uppercase + string.digits
    return "FAKE-EXP2-" + "".join(secrets.choice(alphabet) for _ in range(24))


def mgmt(method, path, pat=PAT_A, **kw):
    h = {"Authorization": f"Bearer {pat}", "User-Agent": UA,
         "Content-Type": "application/json"}
    return requests.request(method, f"{API}/projects/{PROJECT_REF}{path}",
                            headers=h, timeout=60, **kw)


def sql(query, pat=PAT_A, check=True):
    """Run SQL through the Management API (runs as a privileged role)."""
    r = mgmt("POST", "/database/query", pat=pat, data=json.dumps({"query": query}))
    if check and r.status_code not in (200, 201):
        raise RuntimeError(f"SQL failed HTTP {r.status_code}: {redact(r.text)[:800]}")
    try:
        return r.json()
    except ValueError:
        return r.text
