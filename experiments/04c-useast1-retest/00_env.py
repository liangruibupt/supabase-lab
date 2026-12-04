"""Step 0: record environment (project, compute size, pooler config, DB limits)
and the network baseline (TCP connect RTT) from this client to each endpoint.

Client region is passed in via CLIENT_REGION / CLIENT_AZ / CLIENT_INSTANCE env
(read from the EC2 API, see README) because IMDS is not reachable from the
agent sandbox.
"""
import os
import socket
import ssl
import struct
import time
import urllib.parse

from common import (PROJECT_URL, REF, direct_conninfo, mgmt, ms, redact, save,
                    sql, summarize)


def tcp_rtt(host, port, n=20):
    out = []
    for _ in range(n):
        t0 = time.perf_counter()
        s = socket.create_connection((host, port), timeout=10)
        out.append(ms(t0))
        s.close()
        time.sleep(0.1)
    return summarize(out)


def tls_rtt(host, port=443, n=20):
    """TCP connect + TLS handshake time (HTTPS hosts only)."""
    ctx = ssl.create_default_context()
    out = []
    for _ in range(n):
        t0 = time.perf_counter()
        s = socket.create_connection((host, port), timeout=10)
        ss = ctx.wrap_socket(s, server_hostname=host)
        out.append(ms(t0))
        ss.close()
        time.sleep(0.1)
    return summarize(out)


def pg_tls_rtt(host, port, n=20):
    """TCP connect + Postgres SSLRequest + TLS handshake (no auth).

    The pooler certificate chains to Supabase's own root CA, which is not in
    the system store, so verification is off here: this only times the
    handshake and sends no credentials.
    """
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    out = []
    for _ in range(n):
        t0 = time.perf_counter()
        s = socket.create_connection((host, port), timeout=10)
        s.sendall(struct.pack("!ii", 8, 80877103))
        if s.recv(1) != b"S":
            s.close()
            return "server refused SSLRequest"
        ss = ctx.wrap_socket(s, server_hostname=host)
        out.append(ms(t0))
        ss.close()
        time.sleep(0.1)
    return summarize(out)


def get(path):
    r = mgmt("GET", path)
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text[:300]
    return {"status": r.status_code, "body": body}


def main():
    env = {"client": {k: os.environ.get(k) for k in ("CLIENT_REGION", "CLIENT_AZ", "CLIENT_INSTANCE")}}
    proj = get("")
    if proj["status"] != 200:
        print("Management API failed:", proj["status"], redact(proj["body"]))
        raise SystemExit(1)
    b = proj["body"]
    env["project"] = {k: b.get(k) for k in ("id", "name", "region", "status", "created_at")}
    env["project"]["database"] = {k: (b.get("database") or {}).get(k)
                                  for k in ("host", "version", "postgres_engine", "release_channel")}
    # Compute size: try the add-ons endpoint (may need billing scope) and the
    # pooler config, which reports the default pool size for the instance.
    env["addons"] = get("/billing/addons")
    env["pooler"] = get("/config/database/pooler")
    env["postgres_config"] = get("/config/database/postgres")
    env["db_settings"] = sql(
        "select name, setting, unit from pg_settings where name in "
        "('max_connections','superuser_reserved_connections','reserved_connections',"
        "'shared_buffers','max_worker_processes','work_mem') order by name")
    env["db_conn_now"] = sql(
        "select coalesce(usename,'(bg)') as usename, coalesce(application_name,'') as app, "
        "state, count(*) from pg_stat_activity group by 1,2,3 order by 4 desc")
    env["db_version"] = sql("select version()")
    env["mem"] = sql("select pg_size_pretty(pg_database_size('postgres')) as db_size")

    hosts = {"api": urllib.parse.urlparse(PROJECT_URL).hostname,
             "direct": direct_conninfo()["host"]}
    pooler = env["pooler"]["body"]
    if isinstance(pooler, list) and pooler:
        hosts["pooler"] = pooler[0].get("db_host")
    elif isinstance(pooler, dict):
        hosts["pooler"] = pooler.get("db_host")
    env["hosts"] = hosts
    env["resolve"] = {}
    for name, h in hosts.items():
        if not h:
            continue
        try:
            env["resolve"][name] = sorted({ai[4][0] for ai in socket.getaddrinfo(h, None)})
        except OSError as e:
            env["resolve"][name] = f"error: {e}"
    env["tcp_rtt_ms"] = {}
    for name, port in (("api", 443), ("direct", 5432), ("pooler", 6543), ("pooler", 5432)):
        h = hosts.get(name)
        if not h:
            continue
        try:
            env["tcp_rtt_ms"][f"{name}:{port}"] = tcp_rtt(h, port)
        except OSError as e:
            env["tcp_rtt_ms"][f"{name}:{port}"] = f"error: {e}"
    env["tls_handshake_ms"] = {}
    for name, port, fn in (("api", 443, tls_rtt), ("pooler", 6543, pg_tls_rtt),
                           ("pooler", 5432, pg_tls_rtt), ("direct", 5432, pg_tls_rtt)):
        h = hosts.get(name)
        if not h:
            continue
        try:
            env["tls_handshake_ms"][f"{name}:{port}"] = fn(h, port)
        except (OSError, ssl.SSLError) as e:
            env["tls_handshake_ms"][f"{name}:{port}"] = f"error: {e}"
    save("00_env", env)
    print(redact({k: env[k] for k in ("project", "hosts", "resolve", "tcp_rtt_ms", "tls_handshake_ms")}))
    print("addons:", env["addons"]["status"], redact(str(env["addons"]["body"])[:600]))
    print("pooler:", redact(env["pooler"]))
    print("settings:", env["db_settings"])


if __name__ == "__main__":
    main()
