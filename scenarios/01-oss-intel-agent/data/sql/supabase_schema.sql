-- Scenario 01, Supabase us-east-1: schema `intel` (SPEC §3.2, verbatim) + roles (SPEC §4.3).
-- Applied by data/apply_schema.py through the Management API (as postgres).
-- The §3.2 part runs only when schema intel does not exist yet; the §4.3 part
-- is idempotent and runs every time. ${READER_PASSWORD} / ${MEMORY_PASSWORD}
-- are generated and stored only in
-- /home/ubuntu/.config/supabase-lab/supabase_intel_roles.env (chmod 600).

-- ==== SPEC §3.2 ====
create schema intel;
create extension if not exists vector;

create table intel.readme_chunks (
  id        bigserial primary key,
  repo_name text not null,      -- lowercase, same as TiDB
  category  text not null,
  chunk_no  int  not null,
  content   text not null,
  embedding vector(1024) not null,   -- amazon.titan-embed-text-v2:0, dimensions=1024, normalize=true
  unique (repo_name, chunk_no)
);
create index on intel.readme_chunks using hnsw (embedding vector_cosine_ops);

create table intel.memories (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null,
  kind       text not null check (kind in ('preference','note')),
  content    text not null check (length(content) <= 2000),
  embedding  vector(1024),
  created_at timestamptz not null default now()
);
alter table intel.memories enable row level security;
create policy mem_select on intel.memories for select to authenticated using (user_id = (select auth.uid()));
create policy mem_insert on intel.memories for insert to authenticated with check (user_id = (select auth.uid()));
create policy mem_delete on intel.memories for delete to authenticated using (user_id = (select auth.uid()));
grant usage on schema intel to authenticated;
grant select, insert, delete on intel.memories to authenticated;
-- readme_chunks: no grant to anon/authenticated; read by intel_reader (§4.3)

-- ==== SPEC §4.3 roles ====
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'intel_reader') then
    create role intel_reader login;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'intel_memory') then
    create role intel_memory login;
  end if;
end $$;
alter role intel_reader with login password '${READER_PASSWORD}';
alter role intel_memory with login password '${MEMORY_PASSWORD}';
-- The vector type and <=> operator live in schema extensions on Supabase.
alter role intel_reader set search_path = intel, public, extensions;
alter role intel_memory set search_path = intel, public, extensions;
grant usage on schema extensions to intel_reader;

-- intel_reader: read README chunks only, nothing on intel.memories.
grant usage on schema intel to intel_reader;
grant select on intel.readme_chunks to intel_reader;
revoke all on intel.memories from intel_reader;

-- intel_memory: no direct table rights; only membership in authenticated,
-- used via `set local role authenticated` so RLS applies.
grant authenticated to intel_memory;
revoke all on intel.readme_chunks from intel_memory;
revoke all on intel.memories from intel_memory;
