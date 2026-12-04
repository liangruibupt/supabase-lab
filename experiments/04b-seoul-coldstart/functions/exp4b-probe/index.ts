// exp4b-probe: an HTTP client that runs inside Supabase's Edge Runtime in the
// project region (the caller sends `x-region: ap-northeast-2`). It times calls
// to the exp4b-hello / exp4b-db functions, so the measured latency has no
// cross-region client leg.
//
// Guarded by a random token (secret EXP4B_PROBE_TOKEN). JWT verification is off
// so the publishable key works. No secret value is ever returned.

const TOKEN = Deno.env.get("EXP4B_PROBE_TOKEN") ?? "";
const BASE = (Deno.env.get("SUPABASE_URL") ?? "").replace(/\/$/, "");
const HOST = new URL(BASE).hostname;
const ANON = Deno.env.get("SUPABASE_ANON_KEY") ?? "";
const KEEP = ["x-sb-edge-region", "sb-request-id", "cf-ray", "x-served-by",
              "x-deno-execution-id", "x-sb-compute-multiplier", "server"];

function pick(h: Headers) {
  const o: Record<string, string> = {};
  for (const k of KEEP) { const v = h.get(k); if (v !== null) o[k] = v; }
  return o;
}

async function call(path: string, method: string, region: string | null) {
  const headers: Record<string, string> = { apikey: ANON, "content-type": "application/json" };
  if (region) headers["x-region"] = region;
  const t0 = performance.now();
  const ts = new Date().toISOString();
  try {
    const r = await fetch(`${BASE}${path}`, { method, headers, body: method === "POST" ? "{}" : undefined,
                                              signal: AbortSignal.timeout(30000) });
    const text = await r.text();
    const client_ms = performance.now() - t0;
    let body: unknown = null;
    try { body = JSON.parse(text); } catch { body = { raw: text.slice(0, 120) }; }
    return { ts, path, status: r.status, client_ms, headers: pick(r.headers), body };
  } catch (e) {
    return { ts, path, status: 0, client_ms: performance.now() - t0, error: String(e).slice(0, 200) };
  }
}

// Gateway round trip that does not run any function: unknown slug -> 404.
const GATEWAY = "/functions/v1/exp4b-nonexistent";

async function tcpConnect(n: number) {
  const out: number[] = [];
  for (let i = 0; i < n; i++) {
    const t0 = performance.now();
    const c = await Deno.connect({ hostname: HOST, port: 443 });
    out.push(performance.now() - t0);
    c.close();
  }
  return out;
}

Deno.serve(async (req) => {
  if (!TOKEN || req.headers.get("x-exp4b-token") !== TOKEN) {
    return new Response("forbidden", { status: 403 });
  }
  const b = await req.json().catch(() => ({}));
  const region: string | null = b.region ?? null; // x-region for the inner calls
  let result: unknown;
  switch (b.action) {
    case "info": {
      // Where does this probe run? SB_REGION env + Cloudflare trace of the
      // outbound path (colo = Cloudflare data center that saw the request).
      let trace = "";
      try { trace = await (await fetch("https://www.cloudflare.com/cdn-cgi/trace")).text(); } catch (e) { trace = String(e); }
      const kv = Object.fromEntries(trace.split("\n").filter((l) => l.includes("="))
        .map((l) => l.split("=", 2)).filter(([k]) => ["colo", "loc", "http", "tls"].includes(k)));
      const gw = await call(GATEWAY, "GET", region);
      result = { sb_region: Deno.env.get("SB_REGION") ?? null, deno: Deno.version, cf_trace: kv,
                 gateway: { status: gw.status, headers: gw.headers }, host: HOST };
      break;
    }
    case "baseline": {
      const n = Math.min(Number(b.n ?? 20), 100);
      const tcp = await tcpConnect(n);
      const http: unknown[] = [];
      for (let i = 0; i < n; i++) http.push(await call(GATEWAY, "GET", region));
      result = { tcp_connect_ms: tcp, gateway_404: http };
      break;
    }
    case "sample": {
      // One cold-or-warm data point per target: a gateway warm-up (opens the
      // keep-alive connection, so the target call excludes TCP/TLS), then the
      // target call, then an immediate follow-up call as a paired warm sample.
      const targets: string[] = (b.targets ?? []).filter((t: string) => /^exp4b-[a-z]+$/.test(t));
      const gw = await call(GATEWAY, "GET", region);
      const points = [];
      for (const t of targets) {
        const first = await call(`/functions/v1/${t}`, "POST", region);
        const follow = await call(`/functions/v1/${t}`, "POST", region);
        points.push({ fn: t, first, follow });
      }
      result = { sb_region: Deno.env.get("SB_REGION") ?? null, gateway: gw, points };
      break;
    }
    case "warm": {
      const t = String(b.target ?? "");
      if (!/^exp4b-[a-z]+$/.test(t)) return new Response("bad target", { status: 400 });
      const n = Math.min(Number(b.n ?? 50), 200);
      await call(GATEWAY, "GET", region);
      const samples = [];
      for (let i = 0; i < n; i++) samples.push(await call(`/functions/v1/${t}`, "POST", region));
      result = { sb_region: Deno.env.get("SB_REGION") ?? null, samples };
      break;
    }
    default:
      return new Response("unknown action", { status: 400 });
  }
  return new Response(JSON.stringify(result), { headers: { "content-type": "application/json" } });
});
