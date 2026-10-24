# Immigration AI Evaluation Workbench Backend

Canonical operating guide for the separately runnable FastAPI service in this directory. The root [README](../README.md) covers the existing benchmark repository and its scripts. This service supports controlled evaluation only; outputs are experimental, require human review, and are not legal advice or immigration decisions.

## Architecture and ownership

- `app/api/` defines authenticated API routes and liveness/readiness probes.
- `app/core/registry.py` owns enabled model keys, provider/model-ID mapping, modality capabilities, and the per-workflow/input routing policy. Clients submit `model_key`, never a provider ID.
- `app/core/workflows.py` selects the default immutable prompt version; `app/prompts/<workflow>/<version>.md` contains each versioned system prompt.
- `app/providers/` contains OpenRouter and Novita OpenAI-compatible adapters.
- `app/services/execution.py` validates model output, records safe failure reasons, and persists both succeeded and failed attempts.
- `app/services/persistence.py` uses direct PostgreSQL through `psycopg` and touches only `public.ai_eval_executions` and `public.ai_eval_feedback`.
- `app/knowledge/` owns an empty approved-reference manifest and its Markdown references.
- `app/services/scenarios.py` exposes only scenarios that pass its curated validation filter.
- `migrations/` is version-controlled SQL for a **fresh setup only**; `tests/` uses mocked providers and databases.

The root `requirements.txt` belongs to the original benchmark scripts. This directory's `requirements.txt` is the complete dependency set for running/testing this service; keep them separate.

## API and authentication

Base path: `/api/v1`.

| Method | Path | Authentication | Purpose |
|---|---|---|---|
| GET | `/api/v1/health` | none | Liveness; HTTP 200 while the process responds |
| GET | `/api/v1/ready` | none | Readiness; HTTP 200 only when required configuration and database/schema checks pass, otherwise HTTP 503 |
| GET | `/api/v1/workflows` | Bearer | Workflow descriptions and active prompt versions |
| GET | `/api/v1/models` | Bearer | Enabled model keys and provider routing |
| GET | `/api/v1/scenarios` | Bearer | Curated scenario metadata; currently an intentionally empty list until scenario validation is approved |
| POST | `/api/v1/executions` | Bearer | Run and persist one evaluation attempt |
| GET | `/api/v1/executions/{execution_id}` | Bearer | Retrieve normalized execution result/status |
| POST | `/api/v1/executions/{execution_id}/feedback` | Bearer | Submit stakeholder feedback |
| GET | `/api/v1/executions/{execution_id}/feedback` | Bearer | Retrieve feedback for an execution |

The protected contract is `Authorization: Bearer <API_TOKEN>`. Swagger UI at `/docs` exposes an **Authorize** control. Paste only the token value there; Swagger adds the `Bearer` prefix. Missing, malformed, and incorrect credentials all return the same 401 response.

`API_TOKEN` is a shared credential for this restricted prototype, not an acceptable browser-shipped production credential. The standalone internal demonstration intentionally has no login or stakeholder accounts: anyone with its URL can use the workbench. Nuxt server routes inject `API_TOKEN` privately and proxy only required operations; never put it, provider keys, or database credentials in browser variables, browser storage, or `NUXT_PUBLIC_*`. The Nuxt edge applies process-local rate limits, bounded body sizes, request timeouts, non-cacheable responses, and security headers. Keep the demo isolated from production data and credentials. This access model is scoped to the demonstration and is not a production recommendation. Swagger should be used locally or in a suitably restricted environment.

### Execution and feedback semantics

`POST /executions` returns HTTP 200 after an execution attempt is successfully persisted, including when the model attempt fails. Inspect the body’s `status`: `succeeded` includes a validated `result`; `failed` includes a concise `error` with a safe machine-readable `failure_reason`. HTTP success alone does not mean the model execution succeeded. Persistence/preflight failures fail closed with HTTP 503 before a provider call. Failure reasons distinguish empty content, provider refusal, incomplete generation, invalid JSON, schema validation, unexpected provider responses, and provider errors.

Feedback accepts a rating from 1–5, one or more of `accuracy`, `groundedness`, `uncertainty`, `completeness`, `usefulness`, `safety`, or `other`, optional written feedback up to 3000 characters, and an opaque session identifier. The backend HMAC-pseudonymizes evaluator/session identifiers. Duplicate `(execution_id, session_hash)` submissions return HTTP 409; successful submission returns HTTP 201. Use random opaque identifiers, not names or email addresses.

The scenarios endpoint remains empty intentionally until cases have passed the approval/validation filter. The execution API currently also accepts a caller-supplied `scenario_input`; use synthetic scenarios only. Do not change draft dataset statuses or expose answer keys to populate the endpoint.

## Model routing, prompts, and traceability

The current registry maps these keys server-side:

| Model key | Provider | Provider model ID |
|---|---|---|
| `gemma-4-31b` | OpenRouter | `google/gemma-4-31b-it` |
| `mimo-v2-6-flash` | OpenRouter | `xiaomi/mimo-v2.6-flash` |
| `qwen-3-8-27b` | Novita | `qwen/qwen3.8-27b` |
| `kimi-k2-6` | Novita | `moonshotai/kimi-k2.6` |
| `qwen-3-6-27b` | Novita | `qwen/qwen3.6-27b` |
| `minimax-m2-5` | Novita | `minimax/minimax-m2.5` |
| `glm-5-3-flash` | Novita | `zai-org/glm-5.3-flash` |
| `deepseek-v4-1-flash-1017` | Novita | `deepseek/deepseek-v4.1-flash-1017` |
| `deepseek-ocr-2` | Novita | `deepseek/deepseek-ocr-2` (OCR-only; restricted from standalone structured workflow routes) |

The three workflows are `documentation_intelligence`, `case_intake`, and `case_intelligence`. Documentation Intelligence exposes exactly two strategies through `GET /capabilities`: Gemma 4 31B direct document evaluation and the DeepSeek OCR 2 → Gemma OCR-first pipeline. The other workflows expose the eight structured text models and reject attachments. `direct_models` and `ocr_pipelines` in the capability response are the authoritative selection contract; execution enforces the same rules. New executions select the registry's current prompt version, currently `v2`, and persist that exact version in the response and execution row. Once a version has been used, do not edit its file; create a new version and update the registry default.

The former `v1.md` files are retained as legacy evidence, but Git has no recoverable history for their original contents in this checkout. They cannot be assumed to reproduce the exact prompt text used for historical rows marked `v1`. Such records may not be directly comparable by prompt version alone. No historical database row is relabelled. Adding prompt-content hashes would require a future migration decision; no database column is added here.

## Knowledge references

`app/knowledge/manifest.json` intentionally has an empty `sources` array. See [`app/knowledge/README.md`](app/knowledge/README.md) before proposing a reference. The loader injects only explicitly approved documents assigned to the workflow, caps context at 3000 characters by default, and labels reference text as guidance rather than case evidence. Only SME/legal-reviewed sources may be marked approved.

## Local configuration and startup

Install this backend's dependencies in the virtual environment used for the service:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r evaluation_backend/requirements.txt
cp evaluation_backend/.env.example evaluation_backend/.env
```

Set local values in `evaluation_backend/.env` or in the process environment; never commit that file or print its contents. The settings loader resolves it by absolute path. Required variables are `API_TOKEN`, `OPENROUTER_API_KEY`, `NOVITA_API_KEY`, `DATABASE_URL`, and `FEEDBACK_HMAC_SECRET`. `CORS_ORIGINS`, `REQUEST_TIMEOUT_SECONDS`, `PROVIDER_RETRIES`, and `MAX_INPUT_CHARS` have local defaults. `SUPABASE_URL` is optional informational metadata and is not used to connect to the database.

From the repository root:

```bash
./.venv/bin/uvicorn app.main:app --app-dir evaluation_backend --host 127.0.0.1 --port 8000
```

Or from `evaluation_backend/`:

```bash
../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The database connection is direct PostgreSQL through `psycopg` using `DATABASE_URL` (with SSL), not the Supabase REST/Data API or `SUPABASE_URL`. The configured login is the restricted `evaluation_workbench_app` role using the session pooler; it inherits permissions through membership in the NOLOGIN `evaluation_workbench_runtime` group. That group receives only `USAGE` on `public` and `SELECT`/`INSERT` on the two evaluation tables. The service does not need a Supabase service-role key.

### Existing project and fresh-install migration

The existing Supabase project already contains `public.ai_eval_executions` and `public.ai_eval_feedback`, with RLS enabled and runtime-role SELECT/INSERT policies. The migration at `migrations/001_create_ai_eval_schema.sql` is for a **fresh setup only**. It has not been run against the current project and must not be applied to the already populated project. No remote SQL, migration, or database connection was performed for this repository task. Create the login and set its password separately through the approved secure administration flow; this migration does not create a login or grant membership in `postgres` or `service_role`.

Readiness checks configuration, both public table schemas, nonnegative/status/workflow/provider/rating/category/text constraints, primary/FK/deduplication constraints, effective runtime privileges, RLS enablement, runtime SELECT/INSERT policies, and absence of anon/authenticated/service-role table grants. `/api/v1/ready` returns only safe dependency identifiers: HTTP 200 with `status: "ready"` or HTTP 503 with `status: "not_ready"`. It never calls OpenRouter or Novita. Execution repeats database preflight and fails closed before provider calls when persistence is unavailable.

## Tests

From the repository root, with backend dependencies installed into `.venv`:

```bash
./.venv/bin/python -m pytest -q
```

From `evaluation_backend/`:

```bash
../.venv/bin/python -m pytest -q tests
```

Tests use mocked provider responses and a mocked PostgreSQL catalog/connection; they do not require credentials or touch Supabase. Do not use real immigration-client data in this prototype. Submitted scenario content is sent to the selected model provider for inference even though raw scenario input is not stored in the execution table.
# Phase 3A document intake

Document route candidates, supported modalities, workflow allowlists, and the preferred document model are maintained in `app/core/registry.py`. Gemma 4 31B (OpenRouter model ID `google/gemma-4-31b-it`) and DeepSeek OCR 2 (Novita model ID `deepseek/deepseek-ocr-2`) have image routes listed from provider model/API documentation. The backend remains authoritative and only allows compatible document routes. Recheck provider support before changing IDs or enabling any additional route.

Set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET` only in `evaluation_backend/.env`. Copy the placeholder values from `.env.example`. These values must not be added to Nuxt public runtime configuration or sent to the browser. Uploads use backend-controlled ingestion (`POST /api/v1/uploads`): the browser sends the file to the Nuxt BFF (`POST /api/uploads`), which forwards it with `X-Session-ID` to FastAPI. FastAPI validates signatures and container structure, optimizes supported JPEG/PNG/WebP images before upload when byte reduction is achieved (retaining the validated original when re-encoding is not smaller or for PDF/DOCX), uploads the artifact server-side to Cloudinary (`authenticated` delivery in the `immigration-workbench` folder), persists durable asset metadata and SHA-256 checksums in `public.ai_eval_attachments` (defined in `migrations/002_create_ai_eval_attachments.sql`), and returns an HMAC-signed, session-bound `attachment_ref`.

On Cloudinary Free accounts, PDF delivery is blocked by default, including private delivery flows. To use PDF uploads, an account administrator must enable **Allow delivery of PDF and ZIP files** in the Cloudinary Console Settings → Security page for the relevant product environment. The workbench does not change this setting. If it remains disabled, PDF retrieval during evaluation will report a private retrieval error; image and DOCX upload paths do not require this PDF setting.

Limits are 10 MB per file, 3 files and 20 MB combined, 20 PDF pages by default (with up to 10 rendered scanned pages at 150 DPI, 1800 px max dimension, 2 MB per rendered page, and 10 MB total image payload), and 50,000 extracted characters. Change the bounded settings in `app/core/config.py`; upload validation, optimization, and durable lifecycle handling are centralized in `app/services/uploads.py`. DOCX paragraphs and tables are extracted; embedded images are not analyzed. PDFs extract text per page with `pypdf` and render non-extractable/scanned pages to bounded PNG images using `pypdfium2` and `Pillow` (both installed via `evaluation_backend/requirements.txt` with prebuilt wheels and no external OS binaries required), preserving page order and `[Page N]` provenance labels. Encrypted, corrupt, and over-limit PDFs receive processing errors. Private retrieval verifies both byte length and SHA-256 checksum against the persisted `AttachmentRecord`.

Durable attachment records in `public.ai_eval_attachments` and execution-to-attachment links in `public.ai_eval_execution_attachments` are defined in `migrations/002_create_ai_eval_attachments.sql`. Per-stage pipeline traceability (direct vs OCR-first, stage role, model/provider/model ID, status, failure code, latency, extraction metadata) is stored in `public.ai_eval_execution_stages`, defined in `migrations/003_create_ai_eval_execution_stages.sql`. Apply 002 and then 003 with an administrative role on existing Supabase projects where `evaluation_workbench_app` lacks `CREATE` privileges. Readiness fails closed until 003 exists, so apply it before starting the updated backend. Unreferenced expired assets can be listed with `python scripts/cleanup_demo_uploads.py --older-than-hours 72`; the script queries `public.ai_eval_attachments` and `public.ai_eval_execution_attachments` to skip assets referenced by active attachments or retained evaluations, and requires `--delete` to remove only unreferenced authenticated assets under `immigration-workbench/`.

Document-specific prompts are new immutable `v3` files. Text-only requests continue to use `v2`. OpenRouter Gemma image content (for direct image uploads and rendered scanned PDF pages) is sent as an inline image data URL using the same OpenAI-compatible multimodal content shape demonstrated by `scripts/vision_benchmark_runner_phase1.py`. PDF and DOCX text are extracted server-side; no external URL or Cloudinary signed URL is sent to model providers. DeepSeek OCR 2 (`deepseek/deepseek-ocr-2`) does not support JSON mode or the structured `WorkflowResult` contract and is explicitly restricted from standalone workflow completion routes.

For local end-to-end testing, start FastAPI with credentials configured, then start Nuxt with its private backend URL/token. Upload synthetic files only. Without Cloudinary credentials, unit tests should mock `UploadManager` provider calls; the browser upload and account-specific PDF delivery cannot be live-verified.
