// exp4b-hello: trivial function. Module-level values mark one isolate, so the
// client can tell a fresh isolate (cold) from a reused one (warm).
const ISOLATE_ID = crypto.randomUUID();
const ISOLATE_BOOT = Date.now();
let invocations = 0;

Deno.serve((_req) => {
  const t0 = performance.now();
  invocations += 1;
  const body = {
    fn: "exp4b-hello",
    isolate_id: ISOLATE_ID,
    isolate_age_ms: Date.now() - ISOLATE_BOOT,
    invocations,
    region: Deno.env.get("SB_REGION") ?? null,
    handler_ms: performance.now() - t0,
  };
  return new Response(JSON.stringify(body), {
    headers: { "content-type": "application/json" },
  });
});
