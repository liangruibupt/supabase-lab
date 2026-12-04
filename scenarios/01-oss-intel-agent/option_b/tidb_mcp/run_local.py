#!/usr/bin/env python3
"""Start server.py locally on 127.0.0.1:8000 as intel_ro, for smoke tests.

Reads the host/port from tidb.env and the intel_ro user/password from
tidb_intel_ro.env (both written by data/apply_schema.py), and passes them to
the server through its environment only. Nothing is printed.
"""
import os
import sys

CONF = os.path.expanduser("~/.config/supabase-lab")


def load_kv(path):
    out = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def main():
    base = load_kv(os.path.join(CONF, "tidb.env"))
    ro = load_kv(os.path.join(CONF, "tidb_intel_ro.env"))
    env = dict(os.environ)
    env.update({
        "TIDB_HOST": base["TIDB_MYSQL_HOST"],
        "TIDB_PORT": base["TIDB_MYSQL_PORT"],
        "TIDB_USERNAME": ro["TIDB_INTEL_RO_USER"],
        "TIDB_PASSWORD": ro["TIDB_INTEL_RO_PASSWORD"],
        "TIDB_DATABASE": "intel",
        "TIDB_MCP_HOST": "127.0.0.1",
    })
    here = os.path.dirname(os.path.abspath(__file__))
    os.execve(sys.executable, [sys.executable, os.path.join(here, "server.py")], env)


if __name__ == "__main__":
    main()
