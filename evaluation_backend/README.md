# Immigration AI Evaluation Workbench Backend

Canonical operating guide for the separately runnable FastAPI service in this directory. The root [README](../README.md) covers the existing benchmark repository and its scripts. This service supports controlled evaluation only; outputs are experimental, require human review, and are not legal advice or immigration decisions.

## Architecture and ownership

- `app/api/` defines authenticated API routes and liveness/readiness probes.
- `app/core/registry.py` owns the six enabled public model keys and provider/model-ID mapping. Clients submit `model_key`, never a provider ID.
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
| `qwen-3-8-27b` | OpenRouter | `qwen/qwen3.8-27b` |
| `minimax-m2-1` | Novita | `minimax/minimax-m2.1` |
| `glm-5-1` | Novita | `zai-org/glm-5.1` |
| `deepseek-v3-2` | Novita | `deepseek/deepseek-v3.2` |

The three workflows are `documentation_intelligence`, `case_intake`, and `case_intelligence`. New executions select the registry's current prompt version, currently `v2`, and persist that exact version in the response and execution row. Once a version has been used, do not edit its file; create a new version and update the registry default.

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

The database connection is direct PostgreSQL through `psycopg` using `DATABASE_URL` (with SSL), not the Supabase REST/Data API or `SUPABASE_URL`. The configured login is the restricted `ai_eval_app` role using the session pooler; it inherits permissions through membership in the NOLOGIN `ai_eval_runtime` group. That group receives only `USAGE` on `public` and `SELECT`/`INSERT` on the two evaluation tables. The service does not need a Supabase service-role key.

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
