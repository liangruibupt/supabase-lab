"""Step 3: query latency (simple SELECT and indexed lookup on exp4c.items).

A. From the client box (us-east-1) with psycopg: Supavisor transaction mode
   (6543) and session mode (5432). Direct is IPv6-only and unreachable here.
B. Data API (REST) from the client: exp4c is not an exposed schema, so the
   table cannot be read over REST without changing Data API config (not
   allowed). Measured instead: an RPC to the built-in stub graphql_public.graphql
   (runs `select version()` in Postgres), and the PGRST106 error for exp4c.
C. In-region from the exp4c-probe Edge Function (us-east-1): direct,
   transaction pooler, session pooler, with postgres.js.
D. Prepared statements through the transaction pooler with psycopg.
"""
import threading
import time

import psycopg
import requests

from common import (PROJECT_URL, PUB_KEY, UA, ms, pooler_conninfo, redact, save,
                    summarize)
from common import POOLER_HOST
from probe_client import probe

N = 100
QUERIES = {"simple": "select 1", "indexed": "select id, payload from exp4c.items where id = %s"}


def client_pg(port, kind, n=N):
    t0 = time.perf_counter()
    # prepare_threshold=None: never use server-side prepared statements, which
    # is the safe setting for transaction mode (see part D).
    with psycopg.connect(**pooler_conninfo(port, POOLER_HOST), autocommit=True,
                         prepare_threshold=None, application_name="exp4c-latency") as c:
        connect_ms = ms(t0)
        c.execute("select 1")
        out = []
        for i in range(n):
            s = time.perf_counter()
            if kind == "simple":
                c.execute(QUERIES["simple"]).fetchall()
            else:
                c.execute(QUERIES["indexed"], (1 + (i * 37) % 1000,)).fetchall()
            out.append(ms(s))
    return {"connect_ms": round(connect_ms, 1), "query_ms": summarize(out)}


def rest(n=N):
    s = requests.Session()
    h = {"apikey": PUB_KEY, "User-Agent": UA, "Content-Profile": "graphql_public",
         "Content-Type": "application/json"}
    url = f"{PROJECT_URL}/rest/v1/rpc/graphql"
    s.post(url, headers=h, json={"query": "{ __typename }"}, timeout=30)  # warm TLS
    out, statuses = [], {}
    for _ in range(n):
        t0 = time.perf_counter()
        r = s.post(url, headers=h, json={"query": "{ __typename }"}, timeout=30)
        out.append(ms(t0))
        statuses[r.status_code] = statuses.get(r.status_code, 0) + 1
    hdrs = {k: v for k, v in r.headers.items() if k.lower() in ("cf-ray", "server", "content-profile")}
    # The exp4c table itself over REST (not an exposed schema):
    r2 = s.get(f"{PROJECT_URL}/rest/v1/items?id=eq.1",
               headers={"apikey": PUB_KEY, "User-Agent": UA, "Accept-Profile": "exp4c"}, timeout=30)
    # A real indexed table read: public.exp4c_items (RLS on, select policy for anon).
    th = {"apikey": PUB_KEY, "User-Agent": UA}
    tout, tstat, rows = [], {}, None
    for i in range(n):
        t0 = time.perf_counter()
        rt = s.get(f"{PROJECT_URL}/rest/v1/exp4c_items",
                   params={"id": f"eq.{1 + (i * 37) % 1000}", "select": "id,payload"},
                   headers=th, timeout=30)
        tout.append(ms(t0))
        tstat[rt.status_code] = tstat.get(rt.status_code, 0) + 1
        rows = rt.text[:120]
    return {"rpc_graphql_stub": {"statuses": statuses, "latency_ms": summarize(out),
                                 "sample_body": r.text[:200], "headers": hdrs},
            "public_exp4c_items_by_pk": {"statuses": tstat, "latency_ms": summarize(tout),
                                         "sample_body": rows},
            "exp4c_items_over_rest": {"status": r2.status_code, "body": r2.text[:300]}}


def in_region(target, kind):
    d = probe("latency", target=target, n=N, kind=kind)
    if not d.get("ok"):
        return {"error": d.get("error"), "http": d.get("_http")}
    return {"connect_ms": round(d["connect_ms"], 1), "query_ms": summarize(d["samples"]),
            "edge_region": d["_edge_region"]}


def prepared_tx_test():
    """Server-side prepared statements over the transaction pooler."""
    res = {}
    # D1: psycopg auto-prepare after the first execution (prepare_threshold=0),
    # several threads at once so clients are spread over pooled backends.
    def worker(errs, oks):
        try:
            with psycopg.connect(**pooler_conninfo(6543, POOLER_HOST), autocommit=True,
                                 prepare_threshold=0, application_name="exp4c-prep") as c:
                for i in range(30):
                    try:
                        c.execute("select id from exp4c.items where id = %s", (1 + i,)).fetchall()
                        oks.append(1)
                    except psycopg.Error as e:
                        errs.append(f"{type(e).__name__}: {str(e).strip()[:200]}")
        except psycopg.Error as e:
            errs.append(f"connect {type(e).__name__}: {str(e).strip()[:200]}")
    errs, oks = [], []
    th = [threading.Thread(target=worker, args=(errs, oks)) for _ in range(8)]
    [t.start() for t in th]
    [t.join() for t in th]
    agg = {}
    for e in errs:
        agg[e] = agg.get(e, 0) + 1
    res["psycopg_prepare_threshold_0_8_threads_x30"] = {"ok": len(oks), "errors": agg}

    # D2: explicit SQL PREPARE in one transaction, EXECUTE in later ones.
    out = []
    with psycopg.connect(**pooler_conninfo(6543, POOLER_HOST), autocommit=True,
                         prepare_threshold=None, application_name="exp4c-prep") as c:
        try:
            c.execute("prepare exp4_q(int) as select payload from exp4c.items where id = $1")
            out.append("PREPARE ok")
        except psycopg.Error as e:
            out.append(f"PREPARE {type(e).__name__}: {str(e).strip()[:200]}")
        for i in range(10):
            try:
                c.execute("execute exp4_q(1)").fetchall()
                out.append("EXECUTE ok")
            except psycopg.Error as e:
                out.append(f"EXECUTE {type(e).__name__}: {str(e).strip()[:200]}")
            time.sleep(0.2)
        try:
            c.execute("deallocate exp4_q")
        except psycopg.Error:
            pass
    agg = {}
    for o in out:
        agg[o] = agg.get(o, 0) + 1
    res["sql_prepare_then_execute_x10"] = agg

    # D3: same as D1 on session mode, as the control.
    with psycopg.connect(**pooler_conninfo(5432, POOLER_HOST), autocommit=True,
                         prepare_threshold=0, application_name="exp4c-prep") as c:
        okc = 0
        for i in range(30):
            c.execute("select id from exp4c.items where id = %s", (1 + i,)).fetchall()
            okc += 1
    res["session_mode_prepare_threshold_0_x30"] = {"ok": okc}
    return res


def main():
    out = {"n": N, "client": {}, "rest": None, "in_region": {}, "prepared_tx": None}
    for mode, port in (("tx_6543", 6543), ("session_5432", 5432)):
        for kind in QUERIES:
            out["client"][f"{mode}/{kind}"] = client_pg(port, kind)
            print(mode, kind, out["client"][f"{mode}/{kind}"], flush=True)
    out["rest"] = rest()
    print("rest", redact(out["rest"]), flush=True)
    for target in ("direct", "tx", "session"):
        for kind in QUERIES:
            out["in_region"][f"{target}/{kind}"] = in_region(target, kind)
            print("in-region", target, kind, out["in_region"][f"{target}/{kind}"], flush=True)
    out["prepared_tx"] = prepared_tx_test()
    print("prepared", out["prepared_tx"], flush=True)
    save("03_query_latency", out)


if __name__ == "__main__":
    main()
