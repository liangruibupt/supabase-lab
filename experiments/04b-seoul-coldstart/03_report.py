"""Step 3: join the probe's client-side samples (results/02_cold.json) with the
server side from the logs (Management API /analytics/endpoints/logs):
- function_edge_logs.execution_time_ms per request (by sb-request-id)
- function_logs Boot events: boot_time + region per new isolate
Only the needed fields are kept. Writes results/03_report.json, prints Markdown.
"""
import json
import time
from collections import defaultdict
from datetime import datetime, timedelta

from lib import RESULTS, mgmt, save, summarize

COLD = json.loads((RESULTS / "02_cold.json").read_text())
TARGETS = ("exp4b-hello", "exp4b-db")


def logs(q, start, end):
    f = "%Y-%m-%dT%H:%M:%SZ"
    for attempt in range(6):  # the logs endpoint rate-limits (HTTP 429)
        r = mgmt("GET", "/analytics/endpoints/logs",
                 params={"sql": q, "iso_timestamp_start": start.strftime(f),
                         "iso_timestamp_end": end.strftime(f)})
        if r.status_code != 429:
            break
        time.sleep(15 * (attempt + 1))
    d = r.json()
    if "result" not in d:
        raise RuntimeError(f"logs HTTP {r.status_code}: {str(d)[:300]}")
    return d["result"]


def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fmt(s, keys=("p50", "p95", "p99")):
    return " / ".join(str(s.get(k, "-")) for k in keys) if s.get("n") else "-"


def main():
    start = parse_ts(COLD["started"]).replace(tzinfo=None) - timedelta(minutes=1)
    end = parse_ts(COLD.get("finished", COLD["started"])).replace(tzinfo=None) + timedelta(minutes=2)
    fids = {f["slug"]: f["id"] for f in mgmt("GET", "/functions").json() if f["slug"] in TARGETS}
    ids = ",".join(f"'{v}'" for v in fids.values())
    exec_ms, boot = {}, {}
    # The logs endpoint caps the window and rows; query in 20-minute slices.
    t = start
    while t < end:
        t2 = min(t + timedelta(minutes=20), end)
        for row in logs("select log_attributes['request_id'] as rid, log_attributes['execution_time_ms'] as ms "
                        f"from logs where source='function_edge_logs' and log_attributes['function_id'] in ({ids}) "
                        "limit 1000", t, t2):
            exec_ms[row["rid"]] = float(row["ms"]) if row["ms"] not in (None, "") else None
        for row in logs("select log_attributes['request_id'] as rid, log_attributes['boot_time'] as ms, "
                        "log_attributes['region'] as region from logs where source='function_logs' "
                        f"and log_attributes['function_id'] in ({ids}) and log_attributes['event_type']='Boot' "
                        "limit 1000", t, t2):
            boot[row["rid"]] = {"boot_ms": float(row["ms"]), "region": row["region"]}
        t = t2

    def row(c, phase, gap=None, idle=None):
        b = c.get("body") or {}
        rid = (c.get("headers") or {}).get("sb-request-id")
        bt = boot.get(rid)
        return {"fn": b.get("fn"), "phase": phase, "gap_s": gap, "idle_s": idle, "ts": c["ts"],
                "status": c["status"], "error": c.get("error"),
                "client_ms": round(c["client_ms"], 1), "server_exec_ms": exec_ms.get(rid),
                "boot_ms": bt["boot_ms"] if bt else None, "boot_region": bt["region"] if bt else None,
                "new_isolate": b.get("invocations") == 1, "isolate_id": b.get("isolate_id"),
                "edge_region": (c.get("headers") or {}).get("x-sb-edge-region"),
                "fn_region": b.get("region"),
                "query_ms": round(b["query_ms"], 1) if b.get("query_ms") is not None else None}

    last_end = {}  # fn -> datetime the previous call to it finished

    def track(c, fn):
        if c.get("ts"):
            last_end[fn] = parse_ts(c["ts"]) + timedelta(milliseconds=c["client_ms"])

    rows = []
    for d in COLD["after_deploy"][-1:]:
        for p in d["points"]:
            rows += [row(p["first"], "after_deploy"), row(p["follow"], "after_deploy_follow")]
            track(p["follow"], p["fn"])
    warm_rows = defaultdict(list)
    for fn, w in COLD["warm"].items():
        for s in w["samples"]:
            r = row(s, "warm")
            r["fn"] = r["fn"] or fn
            warm_rows[fn].append(r)
            if s.get("ts"):
                track(s, fn)
    for d in COLD["points"]:
        for p in d.get("points", []):
            idle = None
            if p["fn"] in last_end and p["first"].get("ts"):
                idle = round((parse_ts(p["first"]["ts"]) - last_end[p["fn"]]).total_seconds(), 1)
            rows += [row(p["first"], "first", d["gap_s"], idle), row(p["follow"], "follow", d["gap_s"])]
            track(p["follow"], p["fn"])

    # Per-gap distributions.
    per_gap = {}
    for fn in TARGETS:
        for gap in COLD["gaps_s"]:
            f = [r for r in rows if r["fn"] == fn and r["phase"] == "first" and r["gap_s"] == gap and r["status"] == 200]
            fo = [r for r in rows if r["fn"] == fn and r["phase"] == "follow" and r["gap_s"] == gap and r["status"] == 200]
            per_gap[f"{fn}@{gap}"] = {
                "n": len(f), "cold": sum(r["new_isolate"] for r in f),
                "idle_s": [r["idle_s"] for r in f], "client_ms": [r["client_ms"] for r in f],
                "server_exec_ms": [r["server_exec_ms"] for r in f], "boot_ms": [r["boot_ms"] for r in f],
                "query_ms": [r["query_ms"] for r in f], "follow_client_ms": [r["client_ms"] for r in fo],
                "follow_new_isolate": sum(r["new_isolate"] for r in fo)}

    # Aggregates: cold = first call after a gap that landed on a new isolate;
    # warm = back-to-back batch samples on a reused isolate.
    agg = {}
    for fn in TARGETS:
        cold = [r for r in rows if r["fn"] == fn and r["phase"] == "first" and r["new_isolate"] and r["status"] == 200]
        warm = [r for r in warm_rows[fn] if not r["new_isolate"] and r["status"] == 200]
        for label, rs in (("cold", cold), ("warm", warm)):
            agg[f"{fn}:{label}"] = {
                "n": len(rs), "client_ms": summarize([r["client_ms"] for r in rs]),
                "server_exec_ms": summarize([r["server_exec_ms"] for r in rs if r["server_exec_ms"] is not None]),
                "boot_ms": summarize([r["boot_ms"] for r in rs if r["boot_ms"] is not None]),
                "query_ms": summarize([r["query_ms"] for r in rs if r["query_ms"] is not None])}
        w = warm_rows[fn]
        agg[f"{fn}:warm"].update(samples=len(w), errors=[r["error"] for r in w if r["status"] != 200],
                                 new_isolates_in_warm=sum(r["new_isolate"] for r in w),
                                 distinct_isolates=len({r["isolate_id"] for r in w if r["isolate_id"]}))

    regions = defaultdict(int)
    for r in rows + [x for v in warm_rows.values() for x in v]:
        regions[(r["edge_region"], r["fn_region"], r["boot_region"])] += 1
    out = {"log_rows": {"edge": len(exec_ms), "boot": len(boot)}, "aggregate": agg, "per_gap": per_gap,
           "regions": {str(k): v for k, v in regions.items()}, "rows": rows,
           "warm_rows": dict(warm_rows)}
    save("03_report", out)

    print("log rows", out["log_rows"], "regions", out["regions"])
    print("\n| 函数 | 类型 | n | 客户端 p50 / p95 / p99 | 服务端 p50 / p95 / p99 | boot p50 | 函数内查询 p50 / p95 / p99 |")
    print("|---|---|---|---|---|---|---|")
    for k, a in agg.items():
        fn, label = k.split(":")
        print(f"| {fn} | {label} | {a['n']} | {fmt(a['client_ms'])} | {fmt(a['server_exec_ms'])} | "
              f"{a['boot_ms'].get('p50', '-')} | {fmt(a['query_ms'])} |")
    print("\n| 函数 | 空闲 | 冷/样本 | 实际空闲 (s) | 客户端 (ms) | 服务端 (ms) | boot (ms) | 查询 (ms) | 紧接一次客户端 (ms) |")
    print("|---|---|---|---|---|---|---|---|---|")
    j = lambda xs: ", ".join("-" if x is None else f"{x:g}" for x in xs)  # noqa: E731
    for k, g in per_gap.items():
        fn, gap = k.split("@")
        print(f"| {fn} | {gap} s | {g['cold']}/{g['n']} | {j(g['idle_s'])} | {j(g['client_ms'])} | "
              f"{j(g['server_exec_ms'])} | {j(g['boot_ms'])} | {j(g['query_ms']) if fn == 'exp4b-db' else '-'} | "
              f"{j(g['follow_client_ms'])} |")


if __name__ == "__main__":
    main()
