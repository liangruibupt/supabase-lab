"""Step 6: join the cold/warm client samples from 02 with server-side numbers
from the logs (Management API /analytics/endpoints/logs, ClickHouse SQL):
- function_edge_logs.log_attributes.execution_time_ms per request (by request_id)
- function_logs Boot events: boot_time per new isolate (by request_id)
Only the needed fields are kept (no client IPs or key hashes).
Writes results/06_edge_report.json and prints Markdown tables.
"""
import json
import time
from datetime import datetime, timedelta

from common import RESULTS, mgmt, save, summarize

COLD = json.loads((RESULTS / "02_edge_cold.json").read_text())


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


def main():
    start = datetime.fromisoformat(COLD["started"]).replace(tzinfo=None) - timedelta(minutes=1)
    end = datetime.fromisoformat(COLD.get("finished", COLD["started"])).replace(tzinfo=None) + timedelta(minutes=2)
    fids = {f["slug"]: f["id"] for f in mgmt("GET", "/functions").json() if f["slug"] in ("exp4c-hello", "exp4c-db")}
    exec_ms, boot_ms = {}, {}
    ids = ",".join(f"'{f}'" for f in fids.values())
    for row in logs("select log_attributes['request_id'] as rid, "
                    "log_attributes['execution_time_ms'] as ms from logs "
                    f"where source='function_edge_logs' and log_attributes['function_id'] in ({ids}) "
                    "limit 1000", start, end):
        exec_ms[row["rid"]] = float(row["ms"]) if row["ms"] else None
    for row in logs("select log_attributes['request_id'] as rid, log_attributes['boot_time'] as ms, "
                    "log_attributes['region'] as region from logs "
                    f"where source='function_logs' and log_attributes['function_id'] in ({ids}) "
                    "and log_attributes['event_type']='Boot' limit 1000", start, end):
        boot_ms[row["rid"]] = {"boot_ms": float(row["ms"]), "region": row["region"]}

    def enrich(p):
        rid = p["headers"].get("sb-request-id")
        b = boot_ms.get(rid)
        return {"fn": p["fn"], "phase": p.get("phase"), "status": p["status"],
                "client_ms": p["client_ms"], "server_exec_ms": exec_ms.get(rid),
                "boot_ms": b["boot_ms"] if b else None,
                "new_isolate": p["body"].get("invocations") == 1,
                "edge_region": p["headers"].get("x-sb-edge-region"),
                "query_ms": round(p["body"]["query_ms"], 1) if p["body"].get("query_ms") else None}

    points = [enrich(p) for p in COLD["points"]]
    for p, raw in zip(points, COLD["points"]):
        p["round"], p["idle_s"] = raw.get("round"), raw.get("idle_s")
    warm = {}
    for key, w in COLD["warm"].items():
        rows = [enrich(s) for s in w["samples"]]
        ok = [r for r in rows if r["status"] == 200]
        warm[key] = {"n": len(rows), "errors": len(rows) - len(ok),
                     "client_ms": summarize([r["client_ms"] for r in ok]),
                     "server_exec_ms": summarize([r["server_exec_ms"] for r in ok if r["server_exec_ms"] is not None]),
                     "query_ms": summarize([r["query_ms"] for r in ok if r["query_ms"] is not None]),
                     "new_isolates": sum(r["new_isolate"] for r in rows),
                     "boot_ms": [r["boot_ms"] for r in rows if r["boot_ms"] is not None]}

    # Per function and idle gap: the first call after the gap ("cold point")
    # and its immediate follow-up.
    per_gap = {}
    for fn in ("exp4c-hello", "exp4c-db"):
        for gap in COLD["gaps_s"]:
            first = [p for p in points if p["fn"] == fn and p["phase"] == f"idle_{gap}s"]
            follow = [p for p in points if p["fn"] == fn and p["phase"] == f"idle_{gap}s_followup"]
            new = [p for p in first if p["new_isolate"]]
            per_gap[f"{fn}@{gap}"] = {
                "n": len(first), "new_isolate": len(new),
                "idle_s": [p["idle_s"] for p in first],
                "client_ms": [p["client_ms"] for p in first],
                "server_exec_ms": [p["server_exec_ms"] for p in first],
                "boot_ms": [p["boot_ms"] for p in first],
                "query_ms": [p["query_ms"] for p in first],
                "client_ms_new_isolate": summarize([p["client_ms"] for p in new]),
                "server_exec_ms_new_isolate": summarize([p["server_exec_ms"] for p in new
                                                         if p["server_exec_ms"] is not None]),
                "follow_client_ms": [p["client_ms"] for p in follow],
                "follow_server_exec_ms": [p["server_exec_ms"] for p in follow],
                "follow_new_isolate": sum(p["new_isolate"] for p in follow)}
    cold_all = {}
    for fn in ("exp4c-hello", "exp4c-db"):
        new = [p for p in points if p["fn"] == fn and p["phase"].startswith("idle_")
               and not p["phase"].endswith("followup") and p["new_isolate"]]
        cold_all[fn] = {"client_ms": summarize([p["client_ms"] for p in new]),
                        "server_exec_ms": summarize([p["server_exec_ms"] for p in new
                                                     if p["server_exec_ms"] is not None]),
                        "boot_ms": summarize([p["boot_ms"] for p in new if p["boot_ms"] is not None]),
                        "query_ms": summarize([p["query_ms"] for p in new if p["query_ms"] is not None])}
    out = {"points": points, "warm": warm, "per_gap": per_gap, "cold_all_gaps": cold_all,
           "log_rows": {"edge": len(exec_ms), "boot": len(boot_ms)}}
    save("06_edge_report", out)

    print("| 函数 | 时点 | 轮 | 实际空闲 (s) | 新 isolate | boot (ms) | 服务端执行 (ms) | 客户端 (ms) | 查询 (ms) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in points:
        print(f"| {r['fn']} | {r['phase']} | {r['round'] or '-'} | {r['idle_s'] or '-'} | "
              f"{'是' if r['new_isolate'] else '否'} | {r['boot_ms'] or '-'} | "
              f"{r['server_exec_ms'] if r['server_exec_ms'] is not None else '-'} | {r['client_ms']} | {r['query_ms'] or '-'} |")
    print()
    for k, g in per_gap.items():
        print(k, json.dumps(g, ensure_ascii=False))
    print()
    for k, c in cold_all.items():
        print("cold", k, json.dumps(c, ensure_ascii=False))
    for k, w in warm.items():
        print(k, json.dumps({x: w[x] for x in ("n", "errors", "new_isolates", "boot_ms")}, ensure_ascii=False))
        for m in ("client_ms", "server_exec_ms", "query_ms"):
            print("  ", m, w[m])


if __name__ == "__main__":
    main()
