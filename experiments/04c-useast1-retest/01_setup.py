"""Step 1: create schema exp4c + table (and public.exp4c_items for the Data
API), set the probe token secret, deploy the
exp4c-* Edge Functions through the Management API.

Usage: python 01_setup.py [db|secret|deploy <name>...]   (default: all)
"""
import json
import secrets
import sys
import time

from common import HERE, mgmt, redact, sql

ENV_FILE = HERE / ".env"  # gitignored; holds only the random probe token
FUNCS = {"exp4c-hello": False, "exp4c-db": False, "exp4c-probe": False}  # name -> verify_jwt


def setup_db():
    sql("""
      create schema if not exists exp4c;
      create table if not exists exp4c.items (
        id int primary key,
        payload text not null
      );
      insert into exp4c.items
        select g, md5(g::text) from generate_series(1, 1000) g
      on conflict (id) do nothing;
      analyze exp4c.items;

      -- Data API target: exp4c is not an exposed schema (and Data API config
      -- must not change), so a copy lives in public as exp4c_items, readable
      -- by anon only through RLS + an explicit select policy. Dropped by 99.
      create table if not exists public.exp4c_items (
        id int primary key,
        payload text not null
      );
      insert into public.exp4c_items select id, payload from exp4c.items
      on conflict (id) do nothing;
      alter table public.exp4c_items enable row level security;
      revoke all on public.exp4c_items from anon, authenticated;
      grant select on public.exp4c_items to anon;
      drop policy if exists exp4c_read on public.exp4c_items;
      create policy exp4c_read on public.exp4c_items for select to anon using (true);
      analyze public.exp4c_items;
    """)
    print(sql("select (select count(*) from exp4c.items) as schema_rows, "
              "(select count(*) from public.exp4c_items) as public_rows"))


def probe_token():
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            if line.startswith("EXP4C_PROBE_TOKEN="):
                return line.split("=", 1)[1]
    tok = secrets.token_urlsafe(32)
    ENV_FILE.write_text(f"EXP4C_PROBE_TOKEN={tok}\n")
    ENV_FILE.chmod(0o600)
    return tok


def set_secret():
    r = mgmt("POST", "/secrets", json=[{"name": "EXP4C_PROBE_TOKEN", "value": probe_token()}])
    print("secret:", r.status_code, redact(r.text[:200]))


def deploy(name):
    src = (HERE / "functions" / name / "index.ts").read_bytes()
    meta = {"entrypoint_path": "index.ts", "name": name, "verify_jwt": FUNCS[name]}
    t0 = time.time()
    r = mgmt("POST", f"/functions/deploy?slug={name}",
             files=[("metadata", (None, json.dumps(meta), "application/json")),
                    ("file", ("index.ts", src, "application/typescript"))])
    body = redact(r.text[:400])
    print(f"deploy {name}: HTTP {r.status_code} in {time.time() - t0:.1f}s {body}")
    if r.status_code >= 300:
        raise SystemExit(1)
    return r.json()


if __name__ == "__main__":
    args = sys.argv[1:] or ["db", "secret", "deploy", *FUNCS]
    if "db" in args:
        setup_db()
    if "secret" in args:
        set_secret()
    if "deploy" in args:
        for n in [a for a in args if a in FUNCS]:
            deploy(n)
