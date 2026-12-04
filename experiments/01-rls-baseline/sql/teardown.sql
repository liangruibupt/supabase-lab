-- Experiment 1 teardown: drops only objects created by setup.sql.
drop function if exists public.exp1_fn_definer();
drop function if exists public.exp1_fn_invoker();
drop view if exists public.exp1_v_default;
drop view if exists public.exp1_v_invoker;
drop materialized view if exists public.exp1_mv;
drop table if exists public.exp1_t2_plain;
drop table if exists public.exp1_a_nopolicy;
drop table if exists public.exp1_b_true;
drop table if exists public.exp1_b2_true;
drop table if exists public.exp1_c_disabled;
drop table if exists public.exp1_d_owner;
drop table if exists public.exp1_ctas;
drop table if exists public.exp1_selinto;
drop table if exists public.exp1_part;          -- also drops attached partitions (incl. exp1.part_us)
drop table if exists public.exp1_moved_nogrant;
drop table if exists public.exp1_moved_granted;
drop table if exists public.exp1_base;
drop schema if exists exp1 cascade;
