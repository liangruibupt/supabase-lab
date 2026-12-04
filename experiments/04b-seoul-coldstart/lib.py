"""Helpers for experiment 4b. Reuses experiment 4's common.py (credentials,
redaction, Management API, stats); adds deploy, the probe token and the probe
client. Secrets are never printed; every file written goes through redact().
"""
import json
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "04-coldstart-pooling"))
from common import PROJECT_URL, PUB_KEY, UA, mgmt, redact, sql, summarize, pct  # noqa: E402,F401

import requests  # noqa: E402

RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)
ENV_FILE = HERE / ".env"  # gitignored; holds only the random probe token
FUNCS = ("exp4b-hello", "exp4b-db", "exp4b-probe")
SECRET = "EXP4B_PROBE_TOKEN"
REGION = "ap-northeast-2"


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def save(name, data):
    path = RESULTS / f"{name}.json"
    path.write_text(redact(json.dumps(data, ensure_ascii=False, indent=2, default=str)) + "\n")
    print(f"saved results/{path.name}", flush=True)


def probe_token():
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if line.startswith(f"{SECRET}="):
                return line.split("=", 1)[1].strip()
    tok = secrets.token_urlsafe(32)
    ENV_FILE.write_text(f"{SECRET}={tok}\n")
    ENV_FILE.chmod(0o600)
    return tok


def set_secret():
    r = mgmt("POST", "/secrets", json=[{"name": SECRET, "value": probe_token()}])
    print("secret:", r.status_code, redact(r.text[:200]))


def deploy(name):
    src = (HERE / "functions" / name / "index.ts").read_bytes()
    meta = {"entrypoint_path": "index.ts", "name": name, "verify_jwt": False}
    t0 = time.time()
    r = mgmt("POST", f"/functions/deploy?slug={name}",
             files=[("metadata", (None, json.dumps(meta), "application/json")),
                    ("file", ("index.ts", src, "application/typescript"))])
    print(f"deploy {name}: HTTP {r.status_code} in {time.time() - t0:.1f}s {redact(r.text[:300])}", flush=True)
    if r.status_code >= 300:
        raise SystemExit(1)
    return r.json()


_SESS = requests.Session()


def probe(action, timeout=140, **kw):
    """Call exp4b-probe, pinned to the project region."""
    t0 = time.perf_counter()
    try:
        r = _SESS.post(f"{PROJECT_URL}/functions/v1/exp4b-probe",
                       headers={"apikey": PUB_KEY, "x-exp4b-token": probe_token(), "User-Agent": UA,
                                "x-region": REGION},
                       json={"action": action, **kw}, timeout=timeout)
    except requests.RequestException as e:
        return {"error": redact(str(e)[:300]), "points": [], "samples": [],
                "_outer": {"http": 0, "ms": round((time.perf_counter() - t0) * 1000, 1), "ts": now_iso()}}
    outer_ms = (time.perf_counter() - t0) * 1000
    try:
        data = r.json()
    except ValueError:
        data = {"error": f"HTTP {r.status_code}: {redact(r.text[:300])}"}
    if not isinstance(data, dict):
        data = {"data": data}
    data["_outer"] = {"http": r.status_code, "ms": round(outer_ms, 1), "ts": now_iso(),
                      "edge_region": r.headers.get("x-sb-edge-region"),
                      "request_id": r.headers.get("sb-request-id")}
    return data
