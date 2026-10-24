-- Phase 3A durable document attachment metadata and execution-attachment linkage.
-- Apply with an administrative database role before enabling live PostgreSQL-backed
-- document uploads on an existing Supabase project.
--
-- Role note: the application login is `evaluation_workbench_app`, a member of the NOLOGIN
-- privilege group `evaluation_workbench_runtime`. Legacy deployments that still use older
-- role names must rename those roles first (see the role-transition script) so the
-- prerequisite check below passes.
BEGIN;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='evaluation_workbench_runtime') THEN
    RAISE EXCEPTION 'Required NOLOGIN runtime group evaluation_workbench_runtime does not exist. Create it and grant it to the application login before applying this migration.';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_auth_members m
    JOIN pg_roles member ON member.oid=m.member
    JOIN pg_roles granted ON granted.oid=m.roleid
    WHERE granted.rolname='evaluation_workbench_runtime' AND member.rolcanlogin
  ) THEN
    RAISE EXCEPTION 'No login role is a member of evaluation_workbench_runtime. Grant the application login membership before applying this migration.';
  END IF;
END $$;

CREATE TABLE public.ai_eval_attachments (
  id uuid PRIMARY KEY,
  session_hash text NOT NULL CONSTRAINT ai_eval_attachments_session_hash_check
    CHECK (session_hash ~ '^[a-f0-9]{64}$'),
  idempotency_key text NOT NULL CONSTRAINT ai_eval_attachments_idempotency_key_check
    CHECK (length(idempotency_key) BETWEEN 8 AND 128),
  filename text NOT NULL CONSTRAINT ai_eval_attachments_filename_check
    CHECK (length(filename) BETWEEN 1 AND 180),
  content_type text NOT NULL CONSTRAINT ai_eval_attachments_content_type_check
    CHECK (content_type IN (
      'application/pdf',
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      'image/jpeg',
      'image/png',
      'image/webp'
    )),
  file_kind text NOT NULL CONSTRAINT ai_eval_attachments_file_kind_check
    CHECK (file_kind IN ('pdf', 'docx', 'image')),
  original_size_bytes integer NOT NULL CONSTRAINT ai_eval_attachments_original_size_check
    CHECK (original_size_bytes > 0 AND original_size_bytes <= 10485760),
  original_sha256 text NOT NULL CONSTRAINT ai_eval_attachments_original_sha256_check
    CHECK (original_sha256 ~ '^[a-f0-9]{64}$'),
  stored_size_bytes integer NOT NULL CONSTRAINT ai_eval_attachments_stored_size_check
    CHECK (stored_size_bytes > 0 AND stored_size_bytes <= 10485760),
  stored_sha256 text NOT NULL CONSTRAINT ai_eval_attachments_stored_sha256_check
    CHECK (stored_sha256 ~ '^[a-f0-9]{64}$'),
  optimization_status text NOT NULL CONSTRAINT ai_eval_attachments_optimization_status_check
    CHECK (optimization_status IN ('optimized', 'unchanged_original', 'not_applicable')),
  optimization_method text NOT NULL CONSTRAINT ai_eval_attachments_optimization_method_check
    CHECK (length(optimization_method) BETWEEN 1 AND 80),
  optimization_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  cloudinary_asset_id text UNIQUE,
  cloudinary_public_id text NOT NULL UNIQUE CONSTRAINT ai_eval_attachments_public_id_namespace_check
    CHECK (cloudinary_public_id LIKE 'immigration-workbench/%' AND position('..' in cloudinary_public_id) = 0),
  cloudinary_resource_type text NOT NULL CONSTRAINT ai_eval_attachments_resource_type_check
    CHECK (cloudinary_resource_type IN ('image', 'raw')),
  cloudinary_version bigint CONSTRAINT ai_eval_attachments_version_check
    CHECK (cloudinary_version IS NULL OR cloudinary_version > 0),
  delivery_type text NOT NULL DEFAULT 'authenticated' CONSTRAINT ai_eval_attachments_delivery_type_check
    CHECK (delivery_type = 'authenticated'),
  status text NOT NULL CONSTRAINT ai_eval_attachments_status_check
    CHECK (status IN ('uploading', 'ready', 'failed', 'orphaned_remote', 'expired')),
  failure_code text CONSTRAINT ai_eval_attachments_failure_code_check
    CHECK (failure_code IS NULL OR length(failure_code) BETWEEN 1 AND 80),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  CONSTRAINT ai_eval_attachments_session_idempotency_unique UNIQUE (session_hash, idempotency_key),
  CONSTRAINT ai_eval_attachments_status_consistency CHECK (
    (status = 'ready' AND cloudinary_asset_id IS NOT NULL AND cloudinary_version IS NOT NULL AND failure_code IS NULL) OR
    (status = 'uploading' AND failure_code IS NULL) OR
    (status IN ('failed', 'orphaned_remote') AND failure_code IS NOT NULL) OR
    (status = 'expired')
  )
);

CREATE TABLE public.ai_eval_execution_attachments (
  execution_id uuid NOT NULL,
  attachment_id uuid NOT NULL,
  ordinal smallint NOT NULL CONSTRAINT ai_eval_execution_attachments_ordinal_check
    CHECK (ordinal BETWEEN 1 AND 3),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (execution_id, attachment_id),
  CONSTRAINT ai_eval_execution_attachments_ordinal_unique UNIQUE (execution_id, ordinal),
  CONSTRAINT ai_eval_execution_attachments_execution_fk FOREIGN KEY (execution_id)
    REFERENCES public.ai_eval_executions(id) ON DELETE RESTRICT,
  CONSTRAINT ai_eval_execution_attachments_attachment_fk FOREIGN KEY (attachment_id)
    REFERENCES public.ai_eval_attachments(id) ON DELETE RESTRICT
);

CREATE INDEX ai_eval_attachments_session_status_idx
  ON public.ai_eval_attachments(session_hash, status, expires_at DESC);
CREATE INDEX ai_eval_attachments_created_at_idx
  ON public.ai_eval_attachments(created_at DESC);
CREATE INDEX ai_eval_attachments_status_expires_idx
  ON public.ai_eval_attachments(status, expires_at);
CREATE INDEX ai_eval_execution_attachments_attachment_id_idx
  ON public.ai_eval_execution_attachments(attachment_id);

REVOKE ALL ON TABLE public.ai_eval_attachments FROM PUBLIC;
REVOKE ALL ON TABLE public.ai_eval_execution_attachments FROM PUBLIC;
DO $$
DECLARE role_name text;
BEGIN
  FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
      EXECUTE format('REVOKE ALL ON TABLE public.ai_eval_attachments FROM %I', role_name);
      EXECUTE format('REVOKE ALL ON TABLE public.ai_eval_execution_attachments FROM %I', role_name);
    END IF;
  END LOOP;
END $$;

GRANT USAGE ON SCHEMA public TO evaluation_workbench_runtime;
GRANT SELECT, INSERT, UPDATE (status, cloudinary_asset_id, cloudinary_version, failure_code, updated_at)
  ON TABLE public.ai_eval_attachments TO evaluation_workbench_runtime;
GRANT SELECT, INSERT ON TABLE public.ai_eval_execution_attachments TO evaluation_workbench_runtime;

ALTER TABLE public.ai_eval_attachments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ai_eval_execution_attachments ENABLE ROW LEVEL SECURITY;

CREATE POLICY ai_eval_attachments_runtime_select ON public.ai_eval_attachments
  FOR SELECT TO evaluation_workbench_runtime USING (true);
CREATE POLICY ai_eval_attachments_runtime_insert ON public.ai_eval_attachments
  FOR INSERT TO evaluation_workbench_runtime WITH CHECK (true);
CREATE POLICY ai_eval_attachments_runtime_update ON public.ai_eval_attachments
  FOR UPDATE TO evaluation_workbench_runtime USING (true) WITH CHECK (true);

CREATE POLICY ai_eval_execution_attachments_runtime_select ON public.ai_eval_execution_attachments
  FOR SELECT TO evaluation_workbench_runtime USING (true);
CREATE POLICY ai_eval_execution_attachments_runtime_insert ON public.ai_eval_execution_attachments
  FOR INSERT TO evaluation_workbench_runtime WITH CHECK (true);

COMMIT;
