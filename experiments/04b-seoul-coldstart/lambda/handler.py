"""exp4b Lambda client (ap-northeast-2): a second Seoul vantage point outside
Supabase. Receives the project URL and the publishable key in the event (not
in the Lambda environment), times calls over one keep-alive connection and
returns the samples. Standard library only.
"""
import http.client
import json
import socket
import time
import urllib.parse

KEEP = ("x-sb-edge-region", "sb-request-id", "cf-ray", "x-served-by")


def handler(event, _ctx):
    host = urllib.parse.urlparse(event["url"]).hostname
    key = event["key"]
    conn = http.client.HTTPSConnection(host, 443, timeout=30)

    def call(path, method):
        t0 = time.perf_counter()
        conn.request(method, path, body=b"{}" if method == "POST" else None,
                     headers={"apikey": key, "content-type": "application/json"})
        r = conn.getresponse()
        raw = r.read()
        ms = (time.perf_counter() - t0) * 1000
        try:
            body = json.loads(raw)
        except ValueError:
            body = {"raw": raw[:120].decode(errors="replace")}
        if not isinstance(body, dict):
            body = {"data": body}
        body.pop("query_error", None)
        return {"ts": time.time(), "path": path, "status": r.status, "client_ms": ms,
                "headers": {k: r.getheader(k) for k in KEEP if r.getheader(k)}, "body": body}

    out = {}
    if event["action"] == "baseline":
        tcp = []
        for _ in range(20):
            t0 = time.perf_counter()
            s = socket.create_connection((host, 443), timeout=10)
            tcp.append((time.perf_counter() - t0) * 1000)
            s.close()
        out["tcp_connect_ms"] = tcp
        out["gateway_404"] = [call("/functions/v1/exp4b-nonexistent", "GET") for _ in range(20)]
    elif event["action"] == "sample":
        out["gateway"] = call("/functions/v1/exp4b-nonexistent", "GET")
        out["points"] = [{"fn": t, "first": call(f"/functions/v1/{t}", "POST"),
                          "follow": call(f"/functions/v1/{t}", "POST")} for t in event["targets"]]
    elif event["action"] == "warm":
        call("/functions/v1/exp4b-nonexistent", "GET")
        out["samples"] = [call(f"/functions/v1/{event['target']}", "POST") for _ in range(event["n"])]
    conn.close()
    return out
