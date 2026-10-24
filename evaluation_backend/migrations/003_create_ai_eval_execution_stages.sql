-- Durable per-stage trace for evaluation pipelines (direct structured or OCR-first).
-- Apply with an administrative role after migrations 001 and 002.
-- Pipeline is repeated on each stage row because an execution has at most two
-- stages (OCR extraction then structured evaluation); this avoids altering the
-- existing execution table and its readiness contract.
BEGIN;

CREATE TABLE public.ai_eval_execution_stages (
  execution_id uuid NOT NULL,
  stage_ordinal smallint NOT NULL CONSTRAINT ai_eval_execution_stages_ordinal_check
    CHECK (stage_ordinal BETWEEN 1 AND 2),
  pipeline text NOT NULL CONSTRAINT ai_eval_execution_stages_pipeline_check
    CHECK (pipeline IN ('direct', 'ocr_first')),
  stage_role text NOT NULL CONSTRAINT ai_eval_execution_stages_role_check
    CHECK (stage_role IN ('ocr_extraction', 'structured_evaluation')),
  model_key text NOT NULL CONSTRAINT ai_eval_execution_stages_model_key_check
    CHECK (length(model_key) BETWEEN 1 AND 64),
  provider text NOT NULL CONSTRAINT ai_eval_execution_stages_provider_check
    CHECK (provider IN ('openrouter', 'novita')),
  model_id text NOT NULL CONSTRAINT ai_eval_execution_stages_model_id_check
    CHECK (length(model_id) BETWEEN 1 AND 200),
  status text NOT NULL CONSTRAINT ai_eval_execution_stages_status_check
    CHECK (status IN ('succeeded', 'failed')),
  failure_code text CONSTRAINT ai_eval_execution_stages_failure_code_check
    CHECK (failure_code IS NULL OR length(failure_code) BETWEEN 1 AND 80),
  latency_ms integer CONSTRAINT ai_eval_execution_stages_latency_check
    CHECK (latency_ms IS NULL OR latency_ms >= 0),
  metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (execution_id, stage_ordinal),
  CONSTRAINT ai_eval_execution_stages_execution_fk FOREIGN KEY (execution_id)
    REFERENCES public.ai_eval_executions(id) ON DELETE RESTRICT,
  CONSTRAINT ai_eval_execution_stages_status_consistency CHECK (
    (status = 'succeeded' AND failure_code IS NULL) OR
    (status = 'failed' AND failure_code IS NOT NULL)
  ),
  CONSTRAINT ai_eval_execution_stages_pipeline_shape CHECK (
    (pipeline = 'direct' AND stage_ordinal = 1 AND stage_role = 'structured_evaluation') OR
    (pipeline = 'ocr_first' AND (
      (stage_ordinal = 1 AND stage_role = 'ocr_extraction') OR
      (stage_ordinal = 2 AND stage_role = 'structured_evaluation')
    ))
  )
);

CREATE INDEX ai_eval_execution_stages_model_idx
  ON public.ai_eval_execution_stages(model_key, created_at DESC);

REVOKE ALL ON TABLE public.ai_eval_execution_stages FROM PUBLIC;
DO $$
DECLARE role_name text;
BEGIN
  FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
      EXECUTE format('REVOKE ALL ON TABLE public.ai_eval_execution_stages FROM %I', role_name);
    END IF;
  END LOOP;
END $$;

GRANT USAGE ON SCHEMA public TO evaluation_workbench_runtime;
GRANT SELECT, INSERT ON TABLE public.ai_eval_execution_stages TO evaluation_workbench_runtime;

ALTER TABLE public.ai_eval_execution_stages ENABLE ROW LEVEL SECURITY;
CREATE POLICY ai_eval_execution_stages_runtime_select ON public.ai_eval_execution_stages
  FOR SELECT TO evaluation_workbench_runtime USING (true);
CREATE POLICY ai_eval_execution_stages_runtime_insert ON public.ai_eval_execution_stages
  FOR INSERT TO evaluation_workbench_runtime WITH CHECK (true);

COMMIT;
