"""Step 1: set the EXP4B_PROBE_TOKEN secret, deploy the exp4b-* functions and
record where the probe runs (info) plus the probe -> gateway baseline RTT.

Usage: python 01_setup.py [secret] [deploy] [info] [baseline]   (default: all)
"""
import sys

from lib import REGION, deploy, now_iso, probe, save, set_secret, summarize


def info():
    out = {"ts": now_iso()}
    # Inner calls with natural routing and with x-region pinned, to see whether
    # a call from the Seoul runtime to the project URL stays in-region.
    out["natural"] = probe("info")
    out["pinned"] = probe("info", region=REGION)
    print(out)
    return out


def baseline(tag):
    out = {}
    for label, region in (("natural", None), ("pinned", REGION)):
        d = probe("baseline", n=20, region=region)
        gw = [x for x in d.get("gateway_404", []) if x.get("status")]
        out[label] = {"raw": d,
                      "tcp_connect_ms": summarize(d.get("tcp_connect_ms", [])),
                      # first request opens the connection; the rest reuse it
                      "gateway_404_first_ms": gw[0]["client_ms"] if gw else None,
                      "gateway_404_reused_ms": summarize([x["client_ms"] for x in gw[1:]])}
        print(tag, label, out[label]["tcp_connect_ms"], out[label]["gateway_404_reused_ms"], flush=True)
    save(f"01_baseline_{tag}", out)


if __name__ == "__main__":
    args = sys.argv[1:] or ["secret", "deploy", "info", "baseline"]
    if "secret" in args:
        set_secret()
    if "deploy" in args:  # targets are deployed by 02_cold.py so it can time the first call
        deploy("exp4b-probe")
    if "info" in args:
        save("01_info", info())
    if "baseline" in args:
        baseline(next((a.split("=", 1)[1] for a in args if a.startswith("tag=")), "start"))
