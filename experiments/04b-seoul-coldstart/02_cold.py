"""Step 2: cold vs warm, measured from inside the project region.

Every call to exp4b-hello / exp4b-db is made by exp4b-probe, which runs in the
ap-northeast-2 Edge Runtime, so there is no cross-region client leg.

1. Deploy exp4b-hello and exp4b-db, sample both right after deploy.
2. Warm: n=50 back-to-back calls per function.
3. Idle gaps 10/20/30/45/60/300/900 s, three rounds; within a round the gaps
   run in that order and the two functions alternate which goes first. Each
   point = first call after the gap + an immediate follow-up (paired warm).
4. Between rounds, a light pg_stat_activity snapshot records what else (e.g.
   experiment 2) is using the project.

~70 minutes. Rewrites results/02_cold.json after every point.
Usage: python 02_cold.py [--gaps 10,20,30,45,60,300,900] [--rounds 3] [--warm 50]
"""
import argparse
import time

from lib import deploy, now_iso, probe, save, sql

TARGETS = ["exp4b-hello", "exp4b-db"]


def activity():
    try:
        rows = sql("select coalesce(nullif(application_name,''),'(none)') app, state, count(*) n "
                   "from pg_stat_activity where backend_type='client backend' group by 1,2 order by 3 desc")
        tables = sql("select count(*) n from pg_tables where tablename like 'exp2%'")
        return {"ts": now_iso(), "client_backends": rows, "exp2_tables": tables[0]["n"]}
    except Exception as e:  # noqa: BLE001 - snapshot is best effort
        return {"ts": now_iso(), "error": str(e)[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gaps", default="10,20,30,45,60,300,900")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--warm", type=int, default=50)
    a = ap.parse_args()
    gaps = [int(g) for g in a.gaps.split(",")]
    out = {"started": now_iso(), "gaps_s": gaps, "rounds": a.rounds, "deploy": {},
           "after_deploy": [], "warm": {}, "points": [], "activity": [activity()]}

    for name in TARGETS:
        info = deploy(name)
        out["deploy"][name] = {"deployed_at": now_iso(), "version": info.get("version")}
    for attempt in range(20):  # wait until the new versions answer
        d = probe("sample", targets=TARGETS)
        out["after_deploy"].append(d)
        if all(p["first"]["status"] == 200 for p in d.get("points", [])) and d.get("points"):
            break
        time.sleep(1)
    print("after deploy", [(p["fn"], p["first"]["status"], round(p["first"]["client_ms"], 1))
                           for p in out["after_deploy"][-1]["points"]], flush=True)
    save("02_cold", out)

    # The Edge Runtime rate-limits outbound calls per request trace (~30 within
    # a minute, see results/aborted_ratelimit_02_cold.json), so warm samples
    # are taken in batches of 10 per probe request.
    for name in TARGETS:
        d = {"batches": [], "samples": []}
        for i in range(0, a.warm, 10):
            b = probe("warm", target=name, n=min(10, a.warm - i))
            d["batches"].append({"_outer": b.get("_outer"), "error": b.get("error")})
            d["samples"] += b.get("samples", [])
        out["warm"][name] = d
        ok = sorted(s["client_ms"] for s in d.get("samples", []) if s["status"] == 200)
        print("warm", name, len(ok), "ok, p50", round(ok[len(ok) // 2], 1) if ok else None, flush=True)
    save("02_cold", out)

    k = 0
    for rnd in range(a.rounds):
        for gap in gaps:
            time.sleep(gap)
            order = TARGETS if k % 2 == 0 else TARGETS[::-1]
            k += 1
            d = probe("sample", targets=order)
            d.update(round=rnd, gap_s=gap)
            out["points"].append(d)
            print(now_iso()[11:19], f"r{rnd} gap {gap}s",
                  [(p["fn"], p["first"]["status"], round(p["first"]["client_ms"], 1),
                    (p["first"].get("body") or {}).get("invocations"), round(p["follow"]["client_ms"], 1))
                   for p in d.get("points", [])], flush=True)
            save("02_cold", out)
        out["activity"].append(activity())
    out["finished"] = now_iso()
    save("02_cold", out)


if __name__ == "__main__":
    main()
