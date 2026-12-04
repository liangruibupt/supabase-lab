// exp4c-db: imports supabase-js and runs one DB query through the Data API.
// The exp4c schema is not exposed to the Data API (and this experiment must not
// change Data API config), so the query is an RPC to the built-in stub
// graphql_public.graphql, which runs `select version()` inside Postgres. That
// is a real PostgREST -> Postgres round trip without touching anyone's tables.
import { createClient } from "npm:@supabase/supabase-js@2";

const ISOLATE_ID = crypto.randomUUID();
const ISOLATE_BOOT = Date.now();
let invocations = 0;

const supabase = createClient(
  Deno.env.get("SUPABASE_URL")!,
  Deno.env.get("SUPABASE_ANON_KEY")!,
  { auth: { persistSession: false } },
);

Deno.serve(async (_req) => {
  const t0 = performance.now();
  invocations += 1;
  const { error } = await supabase.schema("graphql_public").rpc("graphql", {
    query: "{ __typename }",
  });
  const query_ms = performance.now() - t0;
  const body = {
    fn: "exp4c-db",
    isolate_id: ISOLATE_ID,
    isolate_age_ms: Date.now() - ISOLATE_BOOT,
    invocations,
    region: Deno.env.get("SB_REGION") ?? null,
    query_ok: !error,
    query_error: error ? String(error.message).slice(0, 200) : null,
    query_ms,
    handler_ms: performance.now() - t0,
  };
  return new Response(JSON.stringify(body), {
    headers: { "content-type": "application/json" },
    status: error ? 500 : 200,
  });
});
