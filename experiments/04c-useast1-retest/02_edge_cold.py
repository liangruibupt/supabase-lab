"""Step 2: Edge Functions cold vs warm (us-east-1 project, client in us-east-1).

Changes against experiment 4's script: several cold samples per idle gap,
gaps interleaved across rounds, warm n=50.

1. Deploy exp4c-hello and exp4c-db, call each right after deploy (+ one
   immediate follow-up call).
2. Warm: n back-to-back calls per function on one keep-alive session.
3. Cold: `--rounds` rounds; each round walks the gaps in a rotated order.
   At each point the script sleeps the gap, then calls both functions, each
   call followed immediately by a paired warm call. The actual idle time per
   function (since its own previous call) is recorded as `idle_s`.
   Every cold point uses a fresh HTTP session, so its client time includes a
   new TCP+TLS handshake to the API host (~9 ms here, see 00_env); the
   follow-up reuses that connection.

Default 3 rounds x (30+60+300+900 s) = ~65 minutes.
Writes results/02_edge_cold.json after every point.
Usage: python 02_edge_cold.py [--gaps 30,60,300,900] [--rounds 3] [--warm 50]
"""
import argparse
import time
from datetime import datetime, timezone

import requests

from common import PROJECT_URL, PUB_KEY, UA, ms, save, summarize

setup_mod = __import__("01_setup")

FUNCS = ["exp4c-hello", "exp4c-db"]
HDR_KEEP = ("x-sb-edge-region", "x-served-by", "sb-request-id", "x-deno-execution-id",
            "cf-ray", "x-sb-compute-multiplier", "x-deno-execution-time")


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def invoke(sess, name, region=None):
    headers = {"apikey": PUB_KEY, "User-Agent": UA}
    if region:
        headers["x-region"] = region
    t0 = time.perf_counter()
    try:
        r = sess.post(f"{PROJECT_URL}/functions/v1/{name}", headers=headers, json={}, timeout=60)
    except requests.RequestException as e:
        return {"ts": now_iso(), "fn": name, "status": None, "client_ms": round(ms(t0), 1),
                "headers": {}, "body": {}, "error": str(e)[:200]}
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
    ap.add_argument("--gaps", default="30,60,300,900")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--warm", type=int, default=50)
    a = ap.parse_args()
    gaps = [int(g) for g in a.gaps.split(",")]
    out = {"started": now_iso(), "gaps_s": gaps, "rounds": a.rounds, "deploy": {},
           "points": [], "warm": {}}
    last_call = {}

    for name in FUNCS:
        t_dep = time.perf_counter()
        info = setup_mod.deploy(name)
        out["deploy"][name] = {"deployed_at": now_iso(), "deploy_ms": round(ms(t_dep)),
                               "version": info.get("version")}
    sess = requests.Session()
    for name in FUNCS:
        tries, t0 = 0, time.perf_counter()
        while True:
            tries += 1
            p = invoke(sess, name)
            if p["status"] == 200 or tries >= 20:
                break
            time.sleep(1)
        p.update(phase="after_deploy", tries=tries, since_deploy_start_ms=round(ms(t0)))
        q = invoke(sess, name)
        q.update(phase="after_deploy_followup")
        out["points"] += [p, q]
        print(name, p["phase"], p["status"], p["client_ms"], q["client_ms"], flush=True)

    for name in FUNCS:
        samples = [invoke(sess, name) for _ in range(a.warm)]
        ok = [s for s in samples if s["status"] == 200]
        out["warm"][name] = {
            "samples": samples,
            "client_ms": summarize([s["client_ms"] for s in ok]),
            "query_ms": summarize([s["body"]["query_ms"] for s in ok
                                   if s["body"].get("query_ms") is not None]),
            "errors": len(samples) - len(ok)}
        last_call[name] = time.monotonic()
        print(name, "warm", out["warm"][name]["client_ms"], out["warm"][name]["query_ms"], flush=True)
    save("02_edge_cold", out)

    for rnd in range(a.rounds):
        order = gaps[rnd % len(gaps):] + gaps[:rnd % len(gaps)]
        for gap in order:
            print(f"round {rnd + 1} idle {gap}s ...", flush=True)
            time.sleep(gap)
            for name in FUNCS:
                s = requests.Session()
                idle = time.monotonic() - last_call[name]
                p = invoke(s, name)
                p.update(phase=f"idle_{gap}s", round=rnd + 1, idle_s=round(idle, 1))
                q = invoke(s, name)
                q.update(phase=f"idle_{gap}s_followup", round=rnd + 1)
                last_call[name] = time.monotonic()
                s.close()
                out["points"] += [p, q]
                print(name, p["phase"], p["status"], p["client_ms"], q["client_ms"],
                      "inv", p["body"].get("invocations"), flush=True)
            save("02_edge_cold", out)
    out["finished"] = now_iso()
    save("02_edge_cold", out)


if __name__ == "__main__":
    main()
