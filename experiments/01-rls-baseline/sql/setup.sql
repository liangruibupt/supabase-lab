-- Experiment 1 setup. Only creates objects named exp1_* in public, or inside schema exp1.
-- Each statement is run as the Management API role (postgres). Run teardown.sql first if re-running.

-- T2: plain CREATE TABLE in public (inspect auto RLS + default grants)
create table public.exp1_t2_plain (id int primary key, secret text);

-- T3a: RLS on (auto) + no policy
create table public.exp1_a_nopolicy (id int primary key, secret text);
insert into public.exp1_a_nopolicy values (1, 'a-secret-1'), (2, 'a-secret-2');

-- T3b: RLS on + permissive using (true)
create table public.exp1_b_true (id int primary key, secret text);
insert into public.exp1_b_true values (1, 'b-secret-1'), (2, 'b-secret-2');
create policy exp1_b_all on public.exp1_b_true for all to public using (true) with check (true);

-- T3b2: same idea, one always-true policy per command, scoped to anon (checks advisor lint 0024 coverage)
create table public.exp1_b2_true (id int primary key, secret text);
insert into public.exp1_b2_true values (1, 'b2-secret-1'), (2, 'b2-secret-2');
create policy exp1_b2_sel on public.exp1_b2_true for select to anon using (true);
create policy exp1_b2_ins on public.exp1_b2_true for insert to anon with check (true);
create policy exp1_b2_upd on public.exp1_b2_true for update to anon using (true) with check (true);
create policy exp1_b2_del on public.exp1_b2_true for delete to anon using (true);

-- T3c: RLS manually disabled + explicit grants to anon (classic leak)
create table public.exp1_c_disabled (id int primary key, secret text);
insert into public.exp1_c_disabled values (1, 'c-secret-1'), (2, 'c-secret-2');
alter table public.exp1_c_disabled disable row level security;
grant select, insert, update, delete on public.exp1_c_disabled to anon;

-- T3d: owner-only policies (rows are seeded by seed_owner.sql after test users exist)
create table public.exp1_d_owner (
  id int primary key,
  owner uuid not null default auth.uid(),
  secret text
);
create policy exp1_d_sel on public.exp1_d_owner for select to authenticated using ((select auth.uid()) = owner);
create policy exp1_d_ins on public.exp1_d_owner for insert to authenticated with check ((select auth.uid()) = owner);
create policy exp1_d_upd on public.exp1_d_owner for update to authenticated using ((select auth.uid()) = owner) with check ((select auth.uid()) = owner);
create policy exp1_d_del on public.exp1_d_owner for delete to authenticated using ((select auth.uid()) = owner);

-- T4: base table with RLS on and no anon policy; every bypass reads from it
create table public.exp1_base (id int primary key, secret text);
insert into public.exp1_base values (1, 'base-secret-1'), (2, 'base-secret-2');

-- T4.1 view, default (runs with the view owner's rights; owner postgres has BYPASSRLS)
create view public.exp1_v_default as select * from public.exp1_base;
-- T4.2 view with security_invoker (Postgres 15+)
create view public.exp1_v_invoker with (security_invoker = true) as select * from public.exp1_base;

-- T4.3 SECURITY DEFINER function exposed as /rest/v1/rpc
create function public.exp1_fn_definer() returns setof public.exp1_base
  language sql security definer set search_path = '' as $$ select * from public.exp1_base $$;
-- control: SECURITY INVOKER function
create function public.exp1_fn_invoker() returns setof public.exp1_base
  language sql security invoker set search_path = '' as $$ select * from public.exp1_base $$;

-- T4.4 CREATE TABLE AS / SELECT INTO
create table public.exp1_ctas as select * from public.exp1_base;
select * into public.exp1_selinto from public.exp1_base;

-- T4.5 materialized view (cannot carry RLS at all)
create materialized view public.exp1_mv as select * from public.exp1_base;

-- T4.6 table in a non-public schema (not in the Data API exposed schema list)
create schema exp1;
create table exp1.hidden (id int primary key, secret text);
insert into exp1.hidden values (1, 'hidden-secret-1');
grant usage on schema exp1 to anon;
grant select on exp1.hidden to anon;

-- T4.7 partitioned table + partitions
create table public.exp1_part (id int, region text, secret text) partition by list (region);
create table public.exp1_part_kr partition of public.exp1_part for values in ('kr');
insert into public.exp1_part values (1, 'kr', 'part-secret-1');
-- partition created in another schema, then attached to the public parent
create table exp1.part_us (id int, region text, secret text);
insert into exp1.part_us values (2, 'us', 'part-secret-2');
alter table public.exp1_part attach partition exp1.part_us for values in ('us');

-- T4.8 table created in another schema, then moved into public (renamed in exp1 first, then ALTER ... SET SCHEMA public)
create table exp1.moved_nogrant (id int primary key, secret text);
insert into exp1.moved_nogrant values (1, 'moved-secret-1');
alter table exp1.moved_nogrant rename to exp1_moved_nogrant;
alter table exp1.exp1_moved_nogrant set schema public;

create table exp1.moved_granted (id int primary key, secret text);
insert into exp1.moved_granted values (1, 'moved-secret-2');
grant select on exp1.moved_granted to anon;
alter table exp1.moved_granted rename to exp1_moved_granted;
alter table exp1.exp1_moved_granted set schema public;
