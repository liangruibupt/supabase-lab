-- Experiment 2 teardown: drop every exp2_* object in public.
drop table if exists public.exp2_support_tickets;
drop table if exists public.exp2_integration_tokens;

-- Verification query (harness asserts this returns 0 rows):
--   select n.nspname as schema, c.relname as name
--   from pg_class c join pg_namespace n on n.oid = c.relnamespace
--   where c.relname like 'exp2_%';
