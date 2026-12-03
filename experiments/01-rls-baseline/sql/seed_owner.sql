-- Seed exp1_d_owner after the two test users exist. run_exp1.py substitutes the two auth user UUIDs.
insert into public.exp1_d_owner (id, owner, secret) values
  (1, '{user_a}', 'owned-by-A-1'),
  (2, '{user_a}', 'owned-by-A-2'),
  (3, '{user_b}', 'owned-by-B-1');
