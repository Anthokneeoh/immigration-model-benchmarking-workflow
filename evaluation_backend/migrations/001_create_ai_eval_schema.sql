-- Fresh evaluation setup only. The already-configured Supabase project has
-- public.ai_eval_executions and public.ai_eval_feedback; DO NOT APPLY THERE.
-- This migration creates objects and privileges only; no migration is executed here.
BEGIN;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='evaluation_workbench_runtime') THEN
    CREATE ROLE evaluation_workbench_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
  ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='evaluation_workbench_runtime' AND (rolcanlogin OR rolsuper)) THEN
    RAISE EXCEPTION 'evaluation_workbench_runtime must remain a non-superuser NOLOGIN privilege group';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_auth_members m
    JOIN pg_roles member_role ON member_role.oid=m.member
    JOIN pg_roles granted_role ON granted_role.oid=m.roleid
    WHERE member_role.rolname='evaluation_workbench_runtime'
      AND granted_role.rolname IN ('postgres','service_role')
  ) THEN
    RAISE EXCEPTION 'evaluation_workbench_runtime must not inherit postgres or service_role';
  END IF;
END $$;

CREATE TABLE public.ai_eval_executions (
  id uuid PRIMARY KEY,
  workflow_key text NOT NULL CONSTRAINT ai_eval_executions_workflow_key_check
    CHECK (workflow_key IN ('documentation_intelligence','case_intake','case_intelligence')),
  model_key text NOT NULL,
  provider text NOT NULL CONSTRAINT ai_eval_executions_provider_check CHECK (provider IN ('openrouter','novita')),
  model_id text NOT NULL,
  prompt_version text NOT NULL,
  scenario_id text,
  status text NOT NULL CONSTRAINT ai_eval_executions_status_check CHECK (status IN ('succeeded','failed')),
  result_json jsonb,
  error_json jsonb,
  latency_ms integer CONSTRAINT ai_eval_executions_latency_nonnegative CHECK (latency_ms IS NULL OR latency_ms >= 0),
  input_tokens integer CONSTRAINT ai_eval_executions_input_tokens_nonnegative CHECK (input_tokens IS NULL OR input_tokens >= 0),
  output_tokens integer CONSTRAINT ai_eval_executions_output_tokens_nonnegative CHECK (output_tokens IS NULL OR output_tokens >= 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ai_eval_executions_result_error_consistency CHECK (
    (status='succeeded' AND result_json IS NOT NULL AND error_json IS NULL) OR
         (status='failed' AND result_json IS NULL AND error_json IS NOT NULL))
);

CREATE TABLE public.ai_eval_feedback (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  execution_id uuid NOT NULL,
  rating smallint NOT NULL CONSTRAINT ai_eval_feedback_rating_check CHECK (rating BETWEEN 1 AND 5),
  categories text[] NOT NULL CONSTRAINT ai_eval_feedback_categories_check CHECK (
    cardinality(categories) BETWEEN 1 AND 7 AND
    categories <@ ARRAY['accuracy','groundedness','uncertainty','completeness','usefulness','safety','other']::text[]
  ),
  written_feedback text CONSTRAINT ai_eval_feedback_written_feedback_check
    CHECK (written_feedback IS NULL OR length(written_feedback) <= 3000),
  evaluator_hash text,
  session_hash text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ai_eval_feedback_execution_fk FOREIGN KEY (execution_id)
    REFERENCES public.ai_eval_executions(id) ON DELETE RESTRICT,
  CONSTRAINT ai_eval_feedback_session_unique UNIQUE (execution_id, session_hash)
);

CREATE INDEX ai_eval_executions_created_at_idx ON public.ai_eval_executions(created_at DESC);
CREATE INDEX ai_eval_executions_workflow_model_idx ON public.ai_eval_executions(workflow_key, model_key, prompt_version);
CREATE INDEX ai_eval_feedback_execution_id_idx ON public.ai_eval_feedback(execution_id);
CREATE INDEX ai_eval_feedback_created_at_idx ON public.ai_eval_feedback(created_at DESC);

REVOKE ALL ON TABLE public.ai_eval_executions FROM PUBLIC;
REVOKE ALL ON TABLE public.ai_eval_feedback FROM PUBLIC;
DO $$
DECLARE role_name text;
BEGIN
  FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
      EXECUTE format('REVOKE ALL ON TABLE public.ai_eval_executions FROM %I', role_name);
      EXECUTE format('REVOKE ALL ON TABLE public.ai_eval_feedback FROM %I', role_name);
    END IF;
  END LOOP;
END $$;

GRANT USAGE ON SCHEMA public TO evaluation_workbench_runtime;
GRANT SELECT, INSERT ON TABLE public.ai_eval_executions TO evaluation_workbench_runtime;
GRANT SELECT, INSERT ON TABLE public.ai_eval_feedback TO evaluation_workbench_runtime;

ALTER TABLE public.ai_eval_executions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ai_eval_feedback ENABLE ROW LEVEL SECURITY;

CREATE POLICY ai_eval_executions_runtime_select ON public.ai_eval_executions
  FOR SELECT TO evaluation_workbench_runtime USING (true);
CREATE POLICY ai_eval_executions_runtime_insert ON public.ai_eval_executions
  FOR INSERT TO evaluation_workbench_runtime WITH CHECK (true);
CREATE POLICY ai_eval_feedback_runtime_select ON public.ai_eval_feedback
  FOR SELECT TO evaluation_workbench_runtime USING (true);
CREATE POLICY ai_eval_feedback_runtime_insert ON public.ai_eval_feedback
  FOR INSERT TO evaluation_workbench_runtime WITH CHECK (true);

-- Create evaluation_workbench_app separately, set its password out-of-band, and grant
-- it membership in evaluation_workbench_runtime. Do not grant privileged role membership.
COMMIT;
