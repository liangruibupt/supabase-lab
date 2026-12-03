"""Step 2: Edge Functions cold vs warm.

Deploys exp4-hello and exp4-db, invokes each right after deploy, then after
idle gaps of 1, 5 and 15 minutes (each gap call is followed by one immediate
call as a paired warm sample), then n=30 back-to-back warm calls per function.
Edge Functions run in the region nearest the caller by default, so the warm
run of exp4-db is repeated with `x-region: ap-northeast-2` (project region).

Runs ~22 minutes. Writes results/02_edge_cold.json after every step.
Usage: python 02_edge_cold.py [--gaps 60,300,900] [--warm 30]
"""
import argparse
import time
from datetime import datetime, timezone

import requests

from common import PROJECT_URL, PUB_KEY, UA, ms, save, summarize

setup_mod = __import__("01_setup")

FUNCS = ["exp4-hello", "exp4-db"]
HDR_KEEP = ("x-sb-edge-region", "x-served-by", "sb-request-id", "x-deno-execution-id",
            "cf-ray", "x-sb-compute-multiplier", "x-deno-execution-time")


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def invoke(sess, name, region=None):
    headers = {"apikey": PUB_KEY, "User-Agent": UA}
    if region:
        headers["x-region"] = region
    t0 = time.perf_counter()
    r = sess.post(f"{PROJECT_URL}/functions/v1/{name}", headers=headers, json={}, timeout=60)
    lat = ms(t0)
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:200]}
    return {"ts": now_iso(), "fn": name, "status": r.status_code, "client_ms": round(lat, 1),
            "headers": {k: v for k, v in r.headers.items() if k.lower() in HDR_KEEP},
            "body": body}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gaps", default="60,300,900")
    ap.add_argument("--warm", type=int, default=30)
    a = ap.parse_args()
    gaps = [int(g) for g in a.gaps.split(",")]
    out = {"started": now_iso(), "gaps_s": gaps, "deploy": {}, "points": [], "warm": {}}
    sess = requests.Session()

    for name in FUNCS:
        t_dep = time.perf_counter()
        info = setup_mod.deploy(name)
        out["deploy"][name] = {"deployed_at": now_iso(), "deploy_ms": round(ms(t_dep)),
                               "version": info.get("version")}
    # First invocation after deploy (retry while the new version propagates).
    for name in FUNCS:
        tries, t0 = 0, time.perf_counter()
        while True:
            tries += 1
            p = invoke(sess, name)
            if p["status"] == 200 or tries >= 20:
                break
            time.sleep(1)
        p.update(phase="after_deploy", tries=tries, since_deploy_start_ms=round(ms(t0)))
        out["points"].append(p)
        q = invoke(sess, name)
        q.update(phase="after_deploy_followup")
        out["points"].append(q)
        print(p["fn"], p["phase"], p["status"], p["client_ms"], q["client_ms"], flush=True)
    save("02_edge_cold", out)

    for gap in gaps:
        print(f"idle {gap}s ...", flush=True)
        time.sleep(gap)
        for name in FUNCS:
            p = invoke(sess, name)
            p.update(phase=f"idle_{gap}s")
            q = invoke(sess, name)
            q.update(phase=f"idle_{gap}s_followup")
            out["points"] += [p, q]
            print(name, p["phase"], p["status"], p["client_ms"], q["client_ms"], flush=True)
        save("02_edge_cold", out)

    for name, region in (("exp4-hello", None), ("exp4-db", None), ("exp4-db", "ap-northeast-2")):
        key = name + (f"@{region}" if region else "")
        samples = [invoke(sess, name, region) for _ in range(a.warm)]
        out["warm"][key] = {"samples": samples,
                            "client_ms": summarize([s["client_ms"] for s in samples if s["status"] == 200]),
                            "query_ms": summarize([s["body"].get("query_ms") for s in samples
                                                   if s["status"] == 200 and s["body"].get("query_ms") is not None]),
                            "errors": sum(1 for s in samples if s["status"] != 200)}
        print(key, out["warm"][key]["client_ms"], out["warm"][key]["query_ms"], flush=True)
    out["finished"] = now_iso()
    save("02_edge_cold", out)


if __name__ == "__main__":
    main()
