"""Client for the exp4-probe Edge Function (in-region Postgres measurements)."""
import requests

from common import HERE, PROJECT_URL, PUB_KEY, UA

POOLER_HOST = "aws-1-ap-northeast-2.pooler.supabase.com"


def _token():
    for line in (HERE / ".env").read_text().splitlines():
        if line.startswith("EXP4_PROBE_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("run 01_setup.py secret first")


TOKEN = _token()


def probe(action, **kw):
    body = {"action": action, "pooler_host": POOLER_HOST, **kw}
    r = requests.post(f"{PROJECT_URL}/functions/v1/exp4-probe",
                      headers={"apikey": PUB_KEY, "x-exp4-token": TOKEN, "User-Agent": UA,
                               "x-region": "ap-northeast-2"},
                      json=body, timeout=150)
    try:
        data = r.json()
    except ValueError:
        data = {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
    data["_http"] = r.status_code
    data["_edge_region"] = r.headers.get("x-sb-edge-region")
    return data
