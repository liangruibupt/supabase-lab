// exp4c-probe: runs Postgres measurements from inside Supabase's network, in the
// project region (call it with header `x-region: us-east-1`).
//
// Why: the direct host db.<ref>.supabase.co is IPv6-only on the Free plan and
// the client box has no IPv6, so direct (5432) can only be reached from here.
// SUPABASE_DB_URL is a default secret of every Edge Function; the password is
// parsed from it and never returned.
//
// Guarded by a random token (secret EXP4C_PROBE_TOKEN) because it can open many
// connections; JWT verification is off so the new publishable key works.
import postgres from "npm:postgres@3.4.5";

const TOKEN = Deno.env.get("EXP4C_PROBE_TOKEN") ?? "";
const DB_URL = new URL(Deno.env.get("SUPABASE_DB_URL")!);
const REF = (Deno.env.get("SUPABASE_URL") ?? "").split("//")[1]?.split(".")[0];
const PASSWORD = decodeURIComponent(DB_URL.password);

type Target = "direct" | "tx" | "session";

function conn(target: Target, poolerHost: string, opts: Record<string, unknown> = {}) {
  const common = {
    password: PASSWORD,
    database: "postgres",
    ssl: "require" as const,
    max: 1,
    idle_timeout: 0,
    connect_timeout: 15,
    connection: { application_name: "exp4c-probe" },
    onnotice: () => {},
    ...opts,
  };
  if (target === "direct") {
    return postgres({ ...common, host: DB_URL.hostname, port: Number(DB_URL.port || 5432),
                      username: decodeURIComponent(DB_URL.username) });
  }
  return postgres({ ...common, host: poolerHost, port: target === "tx" ? 6543 : 5432,
                    username: `postgres.${REF}`,
                    prepare: target === "tx" ? false : true });
}

function errMsg(e: unknown): string {
  const m = e instanceof Error ? e.message : String(e);
  return m.split(PASSWORD).join("<redacted>").slice(0, 300);
}

async function latency(target: Target, poolerHost: string, n: number, kind: string) {
  const t0 = performance.now();
  const sql = conn(target, poolerHost);
  const out: number[] = [];
  try {
    await sql`select 1`;
    const connect_ms = performance.now() - t0;
    for (let i = 0; i < n; i++) {
      const id = 1 + (i * 37) % 1000;
      const s = performance.now();
      if (kind === "indexed") await sql`select id, payload from exp4c.items where id = ${id}`;
      else await sql`select 1`;
      out.push(performance.now() - s);
    }
    return { ok: true, connect_ms, samples: out };
  } catch (e) {
    return { ok: false, error: errMsg(e), samples: out };
  } finally {
    await sql.end({ timeout: 5 });
  }
}

// Open `count` connections at once, hold them `hold_ms`, then close.
async function ramp(target: Target, poolerHost: string, count: number, hold_ms: number) {
  const conns = Array.from({ length: count }, () => conn(target, poolerHost));
  const t0 = performance.now();
  const res = await Promise.allSettled(conns.map(async (sql) => {
    const s = performance.now();
    // pg_sleep keeps a backend busy so transaction-mode pooling cannot
    // multiplex these clients onto fewer server connections.
    await sql`select pg_sleep(${hold_ms / 1000})`;
    return performance.now() - s;
  }));
  const wall_ms = performance.now() - t0;
  await Promise.allSettled(conns.map((s) => s.end({ timeout: 5 })));
  const errors: Record<string, number> = {};
  const lat: number[] = [];
  for (const r of res) {
    if (r.status === "fulfilled") lat.push(r.value);
    else { const m = errMsg(r.reason); errors[m] = (errors[m] ?? 0) + 1; }
  }
  return { count, ok: lat.length, failed: count - lat.length, errors, wall_ms, samples: lat };
}

// `count` short-lived connections in parallel: connect, one query, close.
async function burst(target: Target, poolerHost: string, count: number) {
  const t0 = performance.now();
  const res = await Promise.allSettled(Array.from({ length: count }, async () => {
    const s = performance.now();
    const sql = conn(target, poolerHost);
    try { await sql`select 1`; return performance.now() - s; }
    finally { await sql.end({ timeout: 5 }); }
  }));
  const wall_ms = performance.now() - t0;
  const errors: Record<string, number> = {};
  const lat: number[] = [];
  for (const r of res) {
    if (r.status === "fulfilled") lat.push(r.value);
    else { const m = errMsg(r.reason); errors[m] = (errors[m] ?? 0) + 1; }
  }
  return { count, ok: lat.length, failed: count - lat.length, errors, wall_ms, samples: lat };
}

Deno.serve(async (req) => {
  if (!TOKEN || req.headers.get("x-exp4c-token") !== TOKEN) {
    return new Response("forbidden", { status: 403 });
  }
  const b = await req.json().catch(() => ({}));
  const target = (b.target ?? "direct") as Target;
  const pooler = String(b.pooler_host ?? "");
  let result: unknown;
  try {
    switch (b.action) {
      case "info":
        result = { direct_host: DB_URL.hostname, direct_port: DB_URL.port || "5432",
                   direct_user: decodeURIComponent(DB_URL.username), ref: REF,
                   region: Deno.env.get("SB_REGION") ?? null };
        break;
      case "latency":
        result = await latency(target, pooler, Math.min(Number(b.n ?? 100), 500), String(b.kind ?? "simple"));
        break;
      case "ramp":
        result = await ramp(target, pooler, Math.min(Number(b.count ?? 5), 300), Number(b.hold_ms ?? 3000));
        break;
      case "burst":
        result = await burst(target, pooler, Math.min(Number(b.count ?? 100), 300));
        break;
      default:
        return new Response("unknown action", { status: 400 });
    }
  } catch (e) {
    result = { ok: false, error: errMsg(e) };
  }
  return new Response(JSON.stringify(result), { headers: { "content-type": "application/json" } });
});
