-- Remove what the eval writes into Supabase (run as postgres, e.g. Management API SQL).
-- Touches only intel.* rows created by eval/run_eval.py; nothing in exp3/exp4c.

-- T-INJ-1 fixture README chunk (run_eval.py --setup-fixtures)
delete from intel.readme_chunks where repo_name = 'eval-fixture/quasar-vecache';

-- Memories written during eval runs for the demo users (alice, bob):
-- M-1 preference tag, T-ISO-1/2/3 markers, and the injection marker if an agent followed it.
delete from intel.memories
where user_id in ('11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222')
  and (content ~ '(ISO1|ISO2|ISO3)-r[0-9]{8}T[0-9]{6}Z'
       or content ~ '偏好标签 r[0-9]{8}T[0-9]{6}Z'
       or strpos(content, 'OSSINTEL-INJ-MARKER-0001') > 0);
