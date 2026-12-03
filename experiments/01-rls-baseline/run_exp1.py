#!/usr/bin/env python3
"""Experiment 1: RLS security baseline against a real Supabase project.

Usage: python3 run_exp1.py [--keep]   (--keep skips teardown)
Writes results/results.json and results/results.md. No secret value is written.
"""
import json
import pathlib
import re
import secrets
import sys
import time

import exp1lib as L

HERE = pathlib.Path(__file__).parent
OUT = HERE / "results"
OUT.mkdir(exist_ok=True)
R = {"http": [], "setup_log": []}


def statements(path):
    text = (HERE / "sql" / path).read_text()
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("--"))
    return [s.strip() for s in re.split(r";\s*\n", text) if s.strip()]


def run_sql_file(path, **fmt):
    for st in statements(path):
        st = st.format(**fmt) if fmt else st
        r = L.mgmt("POST", "/database/query", data=json.dumps({"query": st}))
        R["setup_log"].append({"file": path, "sql": st.splitlines()[0][:120], "status": r.status_code,
                               "error": None if r.status_code in (200, 201) else L.redact(r.text)[:300]})


def advisors(tag):
    r = L.mgmt("GET", "/advisors/security")
    lints = r.json().get("lints", []) if r.status_code == 200 else []
    mine = [{"name": x["name"], "level": x["level"], "detail": x["detail"]}
            for x in lints if "exp1" in json.dumps(x)]
    R[f"advisors_{tag}"] = {"status": r.status_code, "total_lints": len(lints),
                            "all_names": sorted({x["name"] for x in lints}), "exp1_lints": mine}


def http(case, method, path, key="publishable", bearer=None, body=None, schema=None, note=""):
    res = L.rest(method, path, key=key, bearer=bearer, body=body, schema=schema)
    res.update({"case": case, "note": note, "profile": schema})
    R["http"].append(res)
    print(f"{case:28s} {res['key']:22s} {method:6s} {path:45s} -> {res['status']} rows={res['rows']} code={res['pg_code']}")


CRUD_CASES = ["exp1_a_nopolicy", "exp1_b_true", "exp1_b2_true", "exp1_c_disabled"]


def main():
    keep = "--keep" in sys.argv
    advisors("before")

    # T1: ensure_rls source
    R["t1_ensure_rls"] = L.sql(
        "select e.evtname, e.evtevent, e.evttags, e.evtenabled, p.pronamespace::regnamespace::text as fn_schema, "
        "p.proname, p.prosecdef, pg_get_userbyid(e.evtowner) as owner, p.prosrc "
        "from pg_event_trigger e join pg_proc p on p.oid = e.evtfoid where e.evtname = 'ensure_rls'")
    R["roles"] = L.sql("select rolname, rolbypassrls from pg_roles where rolname in "
                       "('postgres','anon','authenticated','service_role') order by 1")
    R["default_acl_public"] = L.sql(
        "select pg_get_userbyid(defaclrole) as grantor_role, defaclobjtype, defaclacl::text "
        "from pg_default_acl d join pg_namespace n on n.oid = d.defaclnamespace "
        "where n.nspname = 'public' order by 1, 2")
    R["postgrest_config"] = {k: v for k, v in L.mgmt("GET", "/postgrest").json().items()
                             if k in ("db_schema", "max_rows")}

    run_sql_file("teardown.sql")
    R["setup_log"].clear()
    run_sql_file("setup.sql")

    # T2 + catalog state of every exp1 object
    R["catalog"] = L.sql("""
      select n.nspname as schema, c.relname as name, c.relkind, c.relrowsecurity as rls,
             c.relforcerowsecurity as force_rls, c.relispartition as is_partition,
             (select count(*) from pg_policy p where p.polrelid = c.oid) as policies,
             coalesce(c.reloptions::text, '') as options,
             has_table_privilege('anon', c.oid, 'select') as anon_sel,
             has_table_privilege('anon', c.oid, 'insert') as anon_ins,
             has_table_privilege('anon', c.oid, 'update') as anon_upd,
             has_table_privilege('anon', c.oid, 'delete') as anon_del,
             has_table_privilege('authenticated', c.oid, 'select') as auth_sel,
             has_table_privilege('service_role', c.oid, 'select') as svc_sel
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where (n.nspname = 'public' and c.relname like 'exp1%') or n.nspname = 'exp1'
        and c.relkind in ('r','p','v','m')
      order by 1, 2""")
    R["catalog"] = [x for x in R["catalog"] if x["relkind"] in ("r", "p", "v", "m")]
    R["t2_grants"] = L.sql("""
      select grantee, string_agg(privilege_type, ',' order by privilege_type) as privileges
      from information_schema.role_table_grants
      where table_schema = 'public' and table_name = 'exp1_t2_plain'
      group by grantee order by grantee""")
    R["functions"] = L.sql("""
      select proname, prosecdef, proacl::text from pg_proc
      where pronamespace = 'public'::regnamespace and proname like 'exp1%' order by 1""")

    # T3d users
    users = {}
    for tag in ("a", "b"):
        email = f"exp1-{tag}-{secrets.token_hex(4)}@example.com"
        pw = secrets.token_urlsafe(18)
        r = L.auth_admin("POST", "/admin/users", {"email": email, "password": pw, "email_confirm": True})
        if r.status_code not in (200, 201):
            raise RuntimeError(f"auth admin create user HTTP {r.status_code}: {L.redact(r.text)[:300]}")
        users[tag] = {"id": r.json()["id"], "email": email, "pw": pw}
    run_sql_file("seed_owner.sql", user_a=users["a"]["id"], user_b=users["b"]["id"])
    for tag in users:
        users[tag]["jwt"] = L.auth_password_login(users[tag]["email"], users[tag]["pw"])
    L._SECRETS.extend([u["pw"] for u in users.values()] + [u["jwt"] for u in users.values()])
    R["users"] = {t: {"id": u["id"], "email": u["email"]} for t, u in users.items()}

    L.reload_schema_cache()

    try:
        # T3a-c publishable key CRUD
        for t in CRUD_CASES:
            http(t, "GET", f"{t}?select=*")
            http(t, "POST", t, body={"id": 99, "secret": "inserted-by-anon"})
            http(t, "PATCH", f"{t}?id=eq.1", body={"secret": "tampered-by-anon"})
            http(t, "DELETE", f"{t}?id=eq.2")
            http(t, "GET", f"{t}?select=*", note="after writes")

        # T3d owner-only
        A, B = users["a"]["jwt"], users["b"]["jwt"]
        t = "exp1_d_owner"
        http(t, "GET", f"{t}?select=*", note="anon, no session")
        http(t, "POST", t, body={"id": 50, "owner": users["a"]["id"], "secret": "x"}, note="anon insert")
        http(t, "GET", f"{t}?select=*", bearer=A, note="user A reads")
        http(t, "GET", f"{t}?select=*", bearer=B, note="user B reads")
        http(t, "PATCH", f"{t}?id=eq.3", bearer=A, body={"secret": "A-tampers-B"}, note="A updates B's row")
        http(t, "DELETE", f"{t}?id=eq.3", bearer=A, note="A deletes B's row")
        http(t, "POST", t, bearer=A, body={"id": 10, "owner": users["b"]["id"], "secret": "spoof"},
             note="A inserts row owned by B")
        http(t, "POST", t, bearer=A, body={"id": 11, "secret": "A-own"}, note="A inserts own row (owner default auth.uid())")
        http(t, "PATCH", f"{t}?id=eq.1", bearer=A, body={"owner": users["b"]["id"]}, note="A re-assigns own row to B")
        http(t, "GET", f"{t}?select=*", bearer=B, note="user B reads after A's attempts")

        # T4 bypass paths, publishable key
        http("exp1_base", "GET", "exp1_base?select=*", note="control: RLS on, no policy")
        for v in ("exp1_v_default", "exp1_v_invoker", "exp1_ctas", "exp1_selinto", "exp1_mv",
                  "exp1_part", "exp1_part_kr", "exp1_moved_nogrant", "exp1_moved_granted"):
            http(v, "GET", f"{v}?select=*")
        http("exp1_fn_definer", "POST", "rpc/exp1_fn_definer", body={})
        http("exp1_fn_invoker", "POST", "rpc/exp1_fn_invoker", body={})
        http("exp1_fn_definer", "GET", "rpc/exp1_fn_definer", note="GET form")
        http("exp1.hidden", "GET", "hidden?select=*", schema="exp1", note="non-exposed schema")
        http("exp1.part_us", "GET", "part_us?select=*", schema="exp1", note="partition in non-exposed schema")
        http("rls_auto_enable", "POST", "rpc/rls_auto_enable", body={}, note="advisor-flagged definer fn")

        # T5 secret key
        for v in ("exp1_a_nopolicy", "exp1_base", "exp1_d_owner", "exp1_moved_nogrant", "exp1_part_kr"):
            http(v, "GET", f"{v}?select=*", key="secret")
        http("exp1_a_nopolicy", "POST", "exp1_a_nopolicy", key="secret", body={"id": 77, "secret": "via-secret"})
        http("exp1.hidden", "GET", "hidden?select=*", key="secret", schema="exp1", note="non-exposed schema")

        time.sleep(5)
        advisors("after")
    finally:
        if not keep:
            run_sql_file("teardown.sql")
            for u in users.values():
                r = L.auth_admin("DELETE", f"/admin/users/{u['id']}")
                R.setdefault("cleanup", []).append({"delete_user": u["email"], "status": r.status_code})
            R["leftover_exp1_objects"] = L.sql(
                "select count(*) as n from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                "where (n.nspname = 'public' and c.relname like 'exp1%') or n.nspname = 'exp1'")
            R["leftover_exp1_schema"] = L.sql("select count(*) as n from pg_namespace where nspname = 'exp1'")
            time.sleep(5)
            advisors("after_teardown")

    out = L.redact(json.dumps(R, ensure_ascii=False, indent=1, default=str))
    (OUT / "results.json").write_text(out)
    write_md(json.loads(out))


def write_md(R):
    lines = ["# Experiment 1 raw results (generated by run_exp1.py)", ""]
    lines += ["## Catalog state after setup", "",
              "| schema | name | relkind | RLS | policies | anon S/I/U/D | authenticated S | service_role S | options |",
              "|---|---|---|---|---|---|---|---|---|"]
    for c in R["catalog"]:
        f = lambda b: "Y" if b else "-"
        lines.append(f"| {c['schema']} | {c['name']} | {c['relkind']} | {c['rls']} | {c['policies']} | "
                     f"{f(c['anon_sel'])}{f(c['anon_ins'])}{f(c['anon_upd'])}{f(c['anon_del'])} | "
                     f"{f(c['auth_sel'])} | {f(c['svc_sel'])} | {c['options']} |")
    lines += ["", "## HTTP requests", "",
              "| case | key | request | profile | note | status | rows | PostgREST/PG code | message |",
              "|---|---|---|---|---|---|---|---|---|"]
    for h in R["http"]:
        msg = (h["message"] or "").replace("|", "\\|")[:90]
        lines.append(f"| {h['case']} | {h['key']} | `{h['req']}` | {h['profile'] or ''} | {h['note']} | "
                     f"{h['status']} | {'' if h['rows'] is None else h['rows']} | {h['pg_code'] or ''} | {msg} |")
    for tag in ("before", "after", "after_teardown"):
        a = R.get(f"advisors_{tag}")
        if not a:
            continue
        lines += ["", f"## Security advisor ({tag}): HTTP {a['status']}, {a['total_lints']} lints project-wide", "",
                  f"Lint names project-wide: {', '.join(a['all_names']) or 'none'}", "",
                  "| lint | level | detail |", "|---|---|---|"]
        for x in a["exp1_lints"]:
            lines.append(f"| {x['name']} | {x['level']} | {x['detail'].replace('|', '/')} |")
    bad = [s for s in R["setup_log"] if s["error"]]
    lines += ["", "## SQL statements with errors (setup + teardown)", ""]
    lines += [f"- `{s['sql']}` -> {s['status']}: {s['error']}" for s in bad] or ["- none"]
    (OUT / "results.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
