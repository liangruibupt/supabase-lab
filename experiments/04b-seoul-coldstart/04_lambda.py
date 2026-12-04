"""Step 4 (optional second vantage point): an AWS Lambda in ap-northeast-2.

Uses an EXISTING execution role (no IAM changes). The publishable key and the
project URL travel in the invoke payload only; the Lambda has no environment
variables. Run after 02_cold.py has finished, so its calls cannot warm the
targets in the middle of the probe's cold series.

Usage: python 04_lambda.py create | run | delete
"""
import io
import json
import os
import sys
import time
import zipfile

import boto3

from lib import HERE, PROJECT_URL, PUB_KEY, now_iso, save, summarize

FN = "exp4b-coldstart-client"
ROLE = os.environ.get("EXP4B_LAMBDA_ROLE_ARN", "arn:aws:iam::<aws-account-id>:role/basic-execution-role")  # pre-existing Lambda role
lam = boto3.client("lambda", region_name="ap-northeast-2")


def create():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(HERE / "lambda" / "handler.py", "handler.py")
    r = lam.create_function(FunctionName=FN, Runtime="python3.12", Role=ROLE, Handler="handler.handler",
                            Code={"ZipFile": buf.getvalue()}, Timeout=120, MemorySize=256,
                            Architectures=["arm64"], Description="supabase-lab exp4b client, temporary")
    print("created", r["FunctionArn"], r["State"])
    lam.get_waiter("function_active_v2").wait(FunctionName=FN)
    print("active")


def invoke(**event):
    event.update(url=PROJECT_URL, key=PUB_KEY)
    r = lam.invoke(FunctionName=FN, Payload=json.dumps(event).encode())
    d = json.loads(r["Payload"].read())
    if r.get("FunctionError"):
        raise RuntimeError(str(d)[:300])
    return d


def run():
    out = {"started": now_iso()}
    b = invoke(action="baseline")
    out["baseline"] = {"raw": b, "tcp_connect_ms": summarize(b["tcp_connect_ms"]),
                       "gateway_404_reused_ms": summarize([x["client_ms"] for x in b["gateway_404"][1:]]),
                       "edge_region": b["gateway_404"][0]["headers"].get("x-sb-edge-region"),
                       "cf_ray": b["gateway_404"][0]["headers"].get("cf-ray")}
    print("baseline", out["baseline"]["tcp_connect_ms"], out["baseline"]["gateway_404_reused_ms"],
          out["baseline"]["edge_region"], out["baseline"]["cf_ray"], flush=True)
    out["warm"] = {}
    for t in ("exp4b-hello", "exp4b-db"):
        s = invoke(action="warm", target=t, n=50)["samples"]
        out["warm"][t] = {"samples": s, "client_ms": summarize([x["client_ms"] for x in s if x["status"] == 200]),
                          "errors": sum(x["status"] != 200 for x in s)}
        print("warm", t, out["warm"][t]["client_ms"], "errors", out["warm"][t]["errors"], flush=True)
    out["points"] = []
    for gap in (30, 60, 30, 60, 30, 60):
        time.sleep(gap)
        d = invoke(action="sample", targets=["exp4b-hello", "exp4b-db"])
        d["gap_s"] = gap
        out["points"].append(d)
        print(gap, [(p["fn"], round(p["first"]["client_ms"], 1), p["first"]["body"].get("invocations"))
                    for p in d["points"]], flush=True)
    out["finished"] = now_iso()
    save("04_lambda", out)


def delete():
    lam.delete_function(FunctionName=FN)
    print("deleted", FN)


if __name__ == "__main__":
    {"create": create, "run": run, "delete": delete}[sys.argv[1]]()
