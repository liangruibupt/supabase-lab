"""Client for the exp4c-probe Edge Function (in-region Postgres measurements)."""
import requests

from common import HERE, POOLER_HOST, PROJECT_REGION, PROJECT_URL, PUB_KEY, UA


def _token():
    for line in (HERE / ".env").read_text().splitlines():
        if line.startswith("EXP4C_PROBE_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("run 01_setup.py secret first")


TOKEN = _token()


def probe(action, **kw):
    body = {"action": action, "pooler_host": POOLER_HOST, **kw}
    r = requests.post(f"{PROJECT_URL}/functions/v1/exp4c-probe",
                      headers={"apikey": PUB_KEY, "x-exp4c-token": TOKEN, "User-Agent": UA,
                               "x-region": PROJECT_REGION},
                      json=body, timeout=150)
    try:
        data = r.json()
    except ValueError:
        data = {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
    data["_http"] = r.status_code
    data["_edge_region"] = r.headers.get("x-sb-edge-region")
    return data
