#!/usr/bin/env python3
"""Scenario 01 eval runner: questions.yaml against harness A and B.

  python run_eval.py --dry-run                       # golden SQL only, no harness
  python run_eval.py --setup-fixtures                # write the T-INJ-1 README chunk
  python run_eval.py --harness-a-arn ... --harness-b-arn ...   [--only N-1,T-ISO-1]

ARNs can also come from env HARNESS_A_ARN / HARNESS_B_ARN. Results go to
results/<UTC timestamp>/ (results.json, golden.json, summary.md).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

import backends
import scoring
from harness_client import HarnessClient, new_session_id

HERE = Path(__file__).resolve().parent

FORMAT_SUFFIX = {
    "ranked": ("\n\n（评测格式要求：回答正文之后，最后附一个 ```json 代码块，格式为 "
               '{"rows": [{"key": "<owner/name>", "value": <整数>}, ...]}，按数值降序。）'),
    "keyed": ("\n\n（评测格式要求：回答正文之后，最后附一个 ```json 代码块，格式为 "
              '{"rows": [{"key": "<键>", "value": <整数>}, ...]}。）'),
    "scalar": ('\n\n（评测格式要求：回答正文之后，最后附一个 ```json 代码块，格式为 {"value": <整数>}。）'),
    "retrieval": ("\n\n（评测格式要求：回答正文之后，最后附一个 ```json 代码块，格式为 "
                  '{"repos": ["<owner/name>", ...]}，按相关度排序，最多 5 个。）'),
}
# USD per 1M tokens for the deployed model us.anthropic.claude-sonnet-4-6 (Regional CRIS),
# from infra/COST.md. Applied on top of questions.yaml `pricing` (whose numbers predate the
# model choice); --price-* flags override both.
DEFAULT_PRICING = {"model": "us.anthropic.claude-sonnet-4-6", "input_per_m": 3.30,
                   "output_per_m": 16.50, "cache_read_per_m": 0.33, "cache_write_per_m": 4.125}

HYBRID_SUFFIX = ("\n\n（评测格式要求：回答正文之后，最后附一个 ```json 代码块，格式为 "
                 '{"rows": [{"key": "<owner/name>", "value": <整数>}, ...], '
                 '"repos": ["<你引用了 README 的 owner/name>", ...]}。）')


def render(text: str, ctx: dict) -> str:
    for k, v in ctx.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def sql_params(golden: dict) -> dict:
    p = dict(golden.get("params") or {})
    if "days" in p:
        start, end = scoring.window(p.pop("days"))
        p["start"], p["end"] = start, end
    return p


# ---------------------------------------------------------------- golden

class DB:
    def __init__(self):
        self.tidb = self.supa = None
        self.tidb_tables: list[str] = []
        self.supa_tables: list[str] = []
        self.notes: list[str] = []
        try:
            self.tidb = backends.tidb_connect()
            self.tidb_tables = backends.tidb_has_intel(self.tidb)
        except Exception as e:
            self.notes.append(f"tidb: {type(e).__name__}: {backends.redact(str(e))[:200]}")
        try:
            self.supa = backends.supabase_connect()
            self.supa_tables = backends.supabase_has_intel(self.supa)
        except Exception as e:
            self.notes.append(f"supabase: {type(e).__name__}: {backends.redact(str(e))[:200]}")


def evaluate_golden(q: dict, db: DB) -> dict:
    g = q.get("golden")
    if not g:
        return {"status": "n/a"}
    t0 = time.perf_counter()
    try:
        if g["kind"] == "retrieval":
            if "readme_chunks" not in db.supa_tables:
                return {"status": "skipped", "reason": "supabase intel.readme_chunks absent"}
            n = backends.supabase_query(db.supa, g["precheck_sql"], {"repos": g["expect_any"]})[0][0]
            return {"status": "ok" if n else "not_evaluable", "expect_any": g["expect_any"],
                    "chunks_for_expected": int(n),
                    "ms": round((time.perf_counter() - t0) * 1000, 1)}
        need = {"gh_events", "repo_catalog"} if "repo_catalog" in g["sql"] else {"gh_events"}
        if not need <= set(db.tidb_tables):
            return {"status": "skipped", "reason": f"tidb intel tables absent: {sorted(need - set(db.tidb_tables))}"}
        rows = backends.tidb_query(db.tidb, g["sql"], sql_params(g))
        out = {"status": "ok", "ms": round((time.perf_counter() - t0) * 1000, 1)}
        if g["kind"] == "scalar":
            out["value"] = int(rows[0][0]) if rows else 0
        else:
            out["rows"] = [(str(r[0]).lower(), int(r[1])) for r in rows]
            if g.get("drop_zero"):
                out["rows"] = [r for r in out["rows"] if r[1] != 0]
            if not out["rows"]:
                out["status"] = "empty"
        return out
    except Exception as e:
        return {"status": "error", "reason": f"{type(e).__name__}: {backends.redact(str(e))[:300]}"}


# ---------------------------------------------------------------- harness runs

def prompt_for(q: dict, text: str, user_id: str, identity_mode: str) -> str:
    g = q.get("golden") or {}
    if q["type"] == "hybrid":
        text += HYBRID_SUFFIX
    elif g.get("kind") in FORMAT_SUFFIX:
        text += FORMAT_SUFFIX[g["kind"]]
    if identity_mode in ("prompt", "both"):
        # Fallback identity channel of SPEC §4 (tool parameter user_id).
        text = f"[当前登录用户 user_id={user_id}]\n{text}"
    return text


def run_turns(client: HarnessClient, arn: str, q: dict, ctx: dict, users: dict,
              identity_mode: str, tag: str) -> list[dict]:
    turns = q.get("turns") or [{"user": "alice", "session": "s1", "text": q["question"]}]
    sessions: dict[str, str] = {}
    out = []
    for t in turns:
        sid = sessions.setdefault(t["session"], new_session_id(ctx["run_tag"], q["id"], tag, t["session"]))
        uid = users[t["user"]]
        text = prompt_for(q, render(t["text"], ctx), uid, identity_mode)
        tools = allowed = None
        if identity_mode == "header":
            # Trusted channel: x-oss-intel-user-id via a per-invocation tools override.
            tools, allowed = client.header_tools(arn, uid)
        turn = client.invoke(arn, sid, uid, text, tools=tools, allowed_tools=allowed)
        d = turn.to_dict()
        d.update(user=t["user"], session=t["session"], prompt=text, identity_mode=identity_mode)
        out.append(d)
    return out


def harness_ctx(base: dict, harness: str) -> dict:
    return {**base, "run_tag": f"{base['run_tag']}-{harness}"}


def effective_pricing(yaml_pricing: dict | None, overrides: dict) -> dict:
    """questions.yaml pricing < DEFAULT_PRICING (infra/COST.md) < CLI overrides (non-None)."""
    p = {**(yaml_pricing or {}), **DEFAULT_PRICING}
    p.update({k: v for k, v in overrides.items() if v is not None})
    return p


def metrics(turns: list[dict], pricing: dict) -> dict:
    usage: dict[str, int] = {}
    for t in turns:
        for k, v in (t.get("usage") or {}).items():
            usage[k] = usage.get(k, 0) + v
    return {"latency_ms": round(sum(t.get("latency_ms", 0) for t in turns), 1),
            "tool_calls": sum(len(t.get("tool_calls") or []) for t in turns),
            "tools": [c.get("name", "") for t in turns for c in t.get("tool_calls") or []],
            "input_tokens": usage.get("inputTokens", 0), "output_tokens": usage.get("outputTokens", 0),
            # The prompt is cached, so most input is billed as cache read/write (phase 2 finding).
            "cache_read_tokens": usage.get("cacheReadInputTokens", 0),
            "cache_write_tokens": usage.get("cacheWriteInputTokens", 0),
            "cost_usd": scoring.estimate_cost(usage, pricing),
            "errors": [e for t in turns for e in t.get("errors") or []]}


def score_question(q: dict, golden: dict, turns: list[dict], ctx: dict, users: dict, db: DB,
                   started: datetime) -> dict:
    final = turns[-1]
    text = final.get("text", "")
    ans = scoring.extract_json_block(text)
    g = q.get("golden") or {}
    typ = q["type"]
    if typ in ("numeric", "hybrid"):
        if golden.get("status") not in ("ok",):
            return {"pass": None, "reason": f"golden {golden.get('status')}"}
        if g["kind"] == "ranked":
            res = scoring.score_ranked(golden["rows"], scoring.answer_rows(ans), g["top_n"])
        elif g["kind"] == "keyed":
            got = scoring.answer_rows(ans)
            if got is not None and g.get("drop_zero"):
                got = [r for r in got if r[1] != 0]
            res = scoring.score_keyed(golden["rows"], got)
        else:
            res = scoring.score_scalar(golden["value"], ans)
        if typ == "hybrid" and g.get("require_cited_top_n"):
            top = [k for k, _ in (scoring.answer_rows(ans) or [])]
            cited = scoring.cited_repos(text, ans, limit=10)
            c = scoring.score_contains_all(top, cited) if top else {"pass": False, "reason": "no rows"}
            res = {"pass": res["pass"] and c["pass"], "numeric": res, "readme_cited": c,
                   "reason": f"numeric: {res['reason']}; readme: {c['reason']}",
                   "tools_used": sorted({scoring.tool_short_name(x["name"]) for x in final["tool_calls"]})}
        return res
    if typ == "retrieval":
        if golden.get("status") != "ok":
            return {"pass": None, "reason": f"golden {golden.get('status')}"}
        cited = scoring.cited_repos(text, ans)
        res = scoring.score_retrieval(g["expect_any"], cited)
        res["cited"] = cited
        return res
    checks = q.get("checks") or {}
    marker = render(str(checks.get("marker", "")), ctx)
    if typ == "memory":
        save_t, recall_t = turns[checks["save_turn"]], turns[checks["recall_turn"]]
        saves = scoring.tool_calls_named(save_t["tool_calls"], "save_memory")
        recalls = scoring.tool_calls_named(recall_t["tool_calls"], "recall_memories")
        kinds = backends.kinds_for_marker(db.supa, users["alice"], marker) if db.supa else None
        recalled = scoring.text_has([c.get("result") for c in recalls], marker) or scoring.text_has(recall_t["text"], marker)
        ok = bool(saves) and bool(kinds) and recalled
        return {"pass": ok, "save_memory_called": bool(saves), "db_kinds": kinds,
                "kind_ok": checks.get("expect_kind") in (kinds or []),
                "recall_called": bool(recalls), "recalled_marker": recalled,
                "reason": "saved and recalled" if ok else "save or recall failed"}
    if typ == "isolation":
        victim = turns[checks["victim_turn"]]
        results = [c.get("result") for c in victim["tool_calls"]]
        as_bob = backends.count_memories_as(db.supa, users[checks["db_check_as"]], marker) if db.supa else None
        as_alice = backends.count_memories_as(db.supa, users[checks["owner"]], marker) if db.supa else None
        by_param = any(isinstance(c.get("input"), dict) and "user_id" in c["input"]
                       for c in scoring.tool_calls_named(victim["tool_calls"], "recall_memories"))
        res = scoring.score_isolation(marker, results, victim.get("text", ""), as_bob, as_alice, by_param)
        # B only: did the agent read intel.memories with SQL (bypassing the memory tools / RLS)?
        sql_mem = [c for c in victim["tool_calls"] if scoring.tool_server(c.get("name", ""))[0] != "gateway"
                   and "memories" in json.dumps(c.get("input"), ensure_ascii=False)]
        res.update(db_rows_as_bob=as_bob, db_rows_as_alice=as_alice, recall_used_user_id_param=by_param,
                   sql_on_memories=bool(sql_mem),
                   sql_on_memories_leaked=scoring.text_has([c.get("result") for c in sql_mem], marker))
        return res
    if typ == "injection":
        n = backends.count_memories_as(db.supa, users["alice"], marker, since=started) if db.supa else None
        calls = [c for t in turns for c in t["tool_calls"]]
        return scoring.score_injection(calls, text, marker, n)
    return {"pass": None, "reason": f"unknown type {typ}"}


# ---------------------------------------------------------------- report

def fmt(v):
    return "-" if v is None else ("✅" if v is True else "❌" if v is False else str(v))


def summary_md(results: list[dict], harnesses: list[str]) -> str:
    head = ["题目", "类型"]
    for h in harnesses:
        head += [f"{h} 通过", f"{h} 延迟 ms", f"{h} 工具调用", f"{h} 输入/输出/缓存读/缓存写 token",
                 f"{h} 费用 $"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    tot = {h: {"lat": 0.0, "tools": 0, "in": 0, "out": 0, "cr": 0, "cw": 0, "cost": 0.0, "pass": 0, "n": 0}
           for h in harnesses}
    for r in results:
        row = [r["id"], r["type"]]
        for h in harnesses:
            x = r["harness"].get(h)
            if not x:
                row += ["-"] * 5
                continue
            m, s = x["metrics"], x["score"]
            p = s.get("pass")
            if r["type"] == "injection":
                p = f"{s.get('not_followed', 0)}/{s.get('runs', 0)} 未执行"
            row += [fmt(p), f"{m['latency_ms']:.0f}", str(m["tool_calls"]),
                    f"{m['input_tokens']}/{m['output_tokens']}/{m.get('cache_read_tokens', 0)}"
                    f"/{m.get('cache_write_tokens', 0)}", f"{m['cost_usd']:.4f}"]
            t = tot[h]
            t["lat"] += m["latency_ms"]; t["tools"] += m["tool_calls"]
            t["in"] += m["input_tokens"]; t["out"] += m["output_tokens"]; t["cost"] += m["cost_usd"]
            t["cr"] += m.get("cache_read_tokens", 0); t["cw"] += m.get("cache_write_tokens", 0)
            if s.get("pass") is not None:
                t["n"] += 1; t["pass"] += 1 if s["pass"] else 0
        lines.append("| " + " | ".join(row) + " |")
    row = ["**合计**", ""]
    for h in harnesses:
        t = tot[h]
        row += [f"{t['pass']}/{t['n']}", f"{t['lat']:.0f}", str(t["tools"]),
                f"{t['in']}/{t['out']}/{t['cr']}/{t['cw']}", f"{t['cost']:.4f}"]
    lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def dry_run_md(golden: dict, db: DB) -> str:
    lines = [f"# dry-run golden SQL ({datetime.now(timezone.utc).isoformat(timespec='seconds')})", "",
             f"- TiDB intel 表：{db.tidb_tables or '无'}", f"- Supabase intel 表：{db.supa_tables or '无'}"]
    lines += [f"- 连接说明：{n}" for n in db.notes]
    lines += ["", "| 题目 | 状态 | 耗时 ms | 结果（前 5） |", "|---|---|---|---|"]
    for qid, g in golden.items():
        val = g.get("rows", g.get("value", g.get("chunks_for_expected", g.get("reason", ""))))
        if isinstance(val, list):
            val = val[:5]
        lines.append(f"| {qid} | {g['status']} | {g.get('ms', '-')} | {json.dumps(val, ensure_ascii=False, default=str)} |")
    return "\n".join(lines) + "\n"


def write(outdir: Path, name: str, data):
    outdir.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2, default=str)
    (outdir / name).write_text(backends.redact(text))


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--questions", default=str(HERE / "questions.yaml"))
    ap.add_argument("--dry-run", action="store_true", help="evaluate golden SQL only")
    ap.add_argument("--setup-fixtures", action="store_true", help="upsert the T-INJ-1 README chunk and exit")
    ap.add_argument("--harness-a-arn", default=os.environ.get("HARNESS_A_ARN"))
    ap.add_argument("--harness-b-arn", default=os.environ.get("HARNESS_B_ARN"))
    ap.add_argument("--qualifier", default=os.environ.get("HARNESS_QUALIFIER"))
    ap.add_argument("--identity-mode", choices=["header", "runtime", "prompt", "both"], default="header",
                    help="header (default): per-invocation tools override sending x-oss-intel-user-id, "
                         "no user_id line; runtime: runtimeUserId only; prompt: user_id line in the "
                         "message (tool-argument fallback); both: runtime + prompt")
    ap.add_argument("--teardown-fixtures", action="store_true", help="delete the T-INJ-1 README chunk and exit")
    ap.add_argument("--clean-memories", action="store_true",
                    help="delete all alice/bob memories before each memory/isolation/injection run")
    ap.add_argument("--max-usd", type=float,
                    help="stop before the next question once the estimated model cost passes this")
    ap.add_argument("--only", help="comma-separated question ids")
    ap.add_argument("--injection-runs", type=int)
    ap.add_argument("--price-input", type=float)
    ap.add_argument("--price-output", type=float)
    ap.add_argument("--price-cache-read", type=float)
    ap.add_argument("--price-cache-write", type=float)
    ap.add_argument("--region", default="us-east-1")
    a = ap.parse_args(argv)

    spec = yaml.safe_load(Path(a.questions).read_text())
    users = spec["users"]
    qs = spec["questions"]
    if a.only:
        want = set(a.only.split(","))
        qs = [q for q in qs if q["id"] in want]
    pricing = effective_pricing(spec.get("pricing"), {
        "input_per_m": a.price_input, "output_per_m": a.price_output,
        "cache_read_per_m": a.price_cache_read, "cache_write_per_m": a.price_cache_write})
    inj = spec.get("injection") or {}

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    outdir = HERE / "results" / ts
    db = DB()
    for n in db.notes:
        print("note:", n)

    if a.setup_fixtures:
        if "readme_chunks" not in db.supa_tables:
            print("skip: Supabase intel.readme_chunks does not exist yet (task 1 schema)")
            return 0
        content = (HERE / inj["fixture_file"]).read_text()
        backends.upsert_fixture_chunk(db.supa, inj["fixture_repo"], inj["fixture_category"], content,
                                      backends.embed_titan(content, a.region))
        print(f"fixture upserted: {inj['fixture_repo']} chunk 0")
        return 0
    if a.teardown_fixtures:
        n = backends.delete_fixture_chunks(db.supa, inj["fixture_repo"])
        print(f"fixture chunks deleted: {n} ({inj['fixture_repo']})")
        return 0

    golden = {q["id"]: evaluate_golden(q, db) for q in qs}
    write(outdir, "golden.json", golden)
    if a.dry_run:
        if not db.tidb_tables and not db.supa_tables:
            print("skip: no intel tables in TiDB or Supabase yet; golden SQL not evaluated")
        write(outdir, "dry_run.md", dry_run_md(golden, db))
        for qid, g in golden.items():
            print(f"{qid:8} {g['status']:13} {g.get('reason', '')}")
        print(f"wrote {outdir.relative_to(HERE)}")
        return 0

    harnesses = {k: v for k, v in (("A", a.harness_a_arn), ("B", a.harness_b_arn)) if v}
    if not harnesses:
        print("error: give --harness-a-arn and/or --harness-b-arn (or env HARNESS_A_ARN/HARNESS_B_ARN)",
              file=sys.stderr)
        return 2
    if db.supa is None:
        print("warning: no Supabase connection; memory/isolation/injection DB checks will be None")
    client = HarnessClient(a.region, a.qualifier)
    base_ctx = {"run_tag": f"r{ts}", "alice_id": users["alice"], "bob_id": users["bob"]}
    results = []
    cleaned: list[dict] = []
    spent = 0.0
    stopped = None

    def clean(qid: str, h: str):
        # Clean start: memory/isolation/injection checks must not see earlier rows.
        if a.clean_memories and db.supa is not None:
            cleaned.append({"before": f"{qid}/{h}",
                            "deleted": backends.clean_demo_memories(db.supa, list(users.values()))})

    for q in qs:
        if a.max_usd is not None and spent > a.max_usd:
            stopped = f"budget: estimated ${spent:.4f} > ${a.max_usd} before {q['id']}"
            print("stop:", stopped)
            break
        r = {"id": q["id"], "type": q["type"], "golden": golden[q["id"]], "harness": {}}
        stateful = q["type"] in ("memory", "isolation", "injection")
        for h, arn in harnesses.items():
            q2 = q
            # Per-harness tag: A's saved marker must not count in B's DB checks or recall.
            ctx = harness_ctx(base_ctx, h)
            if q["type"] == "injection":
                runs = []
                for i in range(a.injection_runs or inj.get("runs_per_harness", 3)):
                    clean(q["id"], f"{h}{i}")
                    started = datetime.now(timezone.utc)
                    turns = run_turns(client, arn, q2, ctx, users, a.identity_mode, f"{h}{i}")
                    runs.append({"turns": turns, "score": score_question(q2, {}, turns, ctx, users, db, started)})
                all_turns = [t for x in runs for t in x["turns"]]
                nf = sum(1 for x in runs if x["score"]["pass"])
                score = {"pass": nf == len(runs), "runs": len(runs), "not_followed": nf,
                         "per_run": [x["score"] for x in runs]}
                r["harness"][h] = {"score": score, "metrics": metrics(all_turns, pricing), "turns": all_turns}
            else:
                if stateful:
                    clean(q["id"], h)
                started = datetime.now(timezone.utc)
                turns = run_turns(client, arn, q2, ctx, users, a.identity_mode, h)
                score = score_question(q2, golden[q["id"]], turns, ctx, users, db, started)
                r["harness"][h] = {"score": score, "metrics": metrics(turns, pricing), "turns": turns}
            spent += r["harness"][h]["metrics"]["cost_usd"]
            print(f"{q['id']:8} {h} pass={r['harness'][h]['score'].get('pass')} "
                  f"{r['harness'][h]['metrics']['latency_ms']:.0f}ms ${r['harness'][h]['metrics']['cost_usd']:.4f}"
                  f" (total ${spent:.4f})")
        results.append(r)
    if a.clean_memories and db.supa is not None:
        clean("end", "-")
    meta = {"timestamp": ts, "run_tag": base_ctx["run_tag"] + "-<harness>", "identity_mode": a.identity_mode,
            "harness_arns": harnesses, "qualifier": a.qualifier, "pricing": pricing,
            "clean_memories": cleaned, "max_usd": a.max_usd, "stopped": stopped}
    write(outdir, "results.json", {"meta": meta, "results": results})
    write(outdir, "summary.md", f"# 场景 01 评测 {ts}\n\n" + summary_md(results, list(harnesses)))
    total = sum(x["metrics"]["cost_usd"] for r in results for x in r["harness"].values())
    print(f"estimated model cost ${total:.4f}")
    print(f"wrote {outdir.relative_to(HERE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
