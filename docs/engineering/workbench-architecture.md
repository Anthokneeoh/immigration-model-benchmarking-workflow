# Immigration AI Evaluation Workbench Architecture and Onboarding

## Purpose and boundary

This repository is a standalone demonstration of AI evaluation work and serves as a practical reference implementation and onboarding resource. It is an independent evaluation workbench, separate from production platforms.

The demonstration takes evaluation UX, engineering, reliability, security, and documentation seriously while avoiding production-platform scope. Its intentional no-login access model is limited to a demonstration environment where anyone with the URL can use it. It must not be treated as a production authentication decision.

## System boundaries

```mermaid
flowchart LR
  User[Internal stakeholder] --> Browser[Nuxt 3 / Vue 3 browser UI]
  Browser -->|same-origin only| BFF[Nuxt server API routes]
  BFF -->|private Bearer API_TOKEN| API[FastAPI /api/v1]
  API --> Registry[Workflow and model registry]
  API --> Prompts[Versioned workflow prompts]
  API --> Providers[OpenRouter or Novita adapter]
  API --> DB[(PostgreSQL via Supabase session pooler)]
  Providers --> API
  Scripts[Benchmark scripts] --> Providers
```

The three repository parts have separate ownership:

- `scripts/` runs reproducible batch benchmarks and writes local CSV results.
- `evaluation_backend/` owns model execution, provider mapping, prompts, scenario filtering, response validation, persistence, and feedback APIs.
- `frontend/` is a stakeholder-facing UI and narrow server-side backend-for-frontend (BFF). It does not implement execution logic or create a parallel model registry.

`evaluation_backend/README.md` is the detailed backend operating guide. `PRODUCT.md`, `DESIGN.md`, and `docs/ui-design/` describe durable product/design decisions.

## Workflow and model registry

The backend exposes three workflows: `documentation_intelligence`, `case_intake`, and `case_intelligence`. Workflow name, description, and active prompt version come from `GET /api/v1/workflows`.

The backend registry owns the enabled model keys, modalities, workflow allowlists, and per-workflow/per-input routing policy. `gemma-4-31b` supports structured `WorkflowResult` output across text, image, PDF text, rendered scanned-PDF page images (`pdf_scan`), and DOCX text routes; text choices remain available for text-only inputs. `deepseek-ocr-2` is registered with its Novita model ID for traceability, restricted from standalone workflow execution because it outputs raw OCR text (`json_mode=False`) rather than the strict `WorkflowResult` contract. The browser may submit a registered `model_key`; it cannot choose a provider URL or provider model ID. Nuxt exposes additive capability metadata and shows compatible input routes. Returned provider/model identifiers remain available in secondary execution details for traceability.

Documentation Intelligence exposes exactly two strategies: Gemma 4 31B direct document evaluation and the DeepSeek OCR 2 → Gemma OCR-first pipeline. `GET /capabilities` returns `direct_models` and `ocr_pipelines`, and execution enforces the same workflow/model/modality contract; document attachments are rejected outside Documentation Intelligence. The other workflows expose the eight structured text models.

The frontend issues one `POST /api/v1/executions` request per selected model. The existing API contract is one workflow/model/scenario per execution. The UI compares only runs created in its current in-memory session or explicitly retrieved by execution ID; the backend has no execution list or history-search endpoint.

## Prompt lifecycle and provider routing

The workflow registry selects `v2` for text-only input and a new `v3` document addendum for attached input. `v3` appends to the unchanged `v2` prompt. The resolved version is included in the execution response and persisted with the attempt. Once a prompt version has been used, do not edit its file; add a new version and update the registry default. Historical prompt text for old v1 rows is incomplete in this checkout; see the backend README.

The registry maps `gemma-4-31b` and `mimo-v2-6-flash` to OpenRouter; it maps `qwen-3-8-27b`, `kimi-k2-6`, `qwen-3-6-27b`, `minimax-m2-5`, `glm-5-3-flash`, `deepseek-v4-1-flash-1017`, and `deepseek-ocr-2` to Novita. Provider credentials and provider model IDs exist only in backend configuration and registry code. The workbench never accepts arbitrary provider identifiers.

## Execution lifecycle

1. The browser loads workflows, models, capability routes, limits, and scenario metadata through same-origin Nuxt routes.
2. The evaluator chooses a workflow and registered models, then provides scenario instructions and/or up to three synthetic/anonymised files.
3. For each file, Nuxt issues an opaque HttpOnly session cookie and streams the file to `POST /api/uploads`, which forwards the bounded stream with `X-Session-ID` to FastAPI `POST /api/v1/uploads`. FastAPI validates file signatures/containers, optimizes supported images before storage when doing so reduces byte size, uploads the artifact server-side to Cloudinary (`authenticated` delivery under `immigration-workbench/`), persists durable metadata and checksums in `public.ai_eval_attachments`, and returns an HMAC-signed, session-bound `attachment_ref`. The browser never receives Cloudinary credentials or private delivery URLs.
4. The browser submits one model request at a time to Nuxt. The BFF accepts only workflow/model/scenario text, attachment references, and its own opaque session ID; it enforces bounded text and JSON sizes. Attachment refs are session-bound, HMAC-verified, and backed by durable attachment records.
5. The BFF adds the private `API_TOKEN` and forwards only to the configured FastAPI base URL. FastAPI checks persistence readiness before provider invocation, resolves the durable attachment record, privately downloads the Cloudinary asset, verifies byte size and SHA-256 checksum, extracts text or renders scanned PDF pages, resolves the workflow and capability route, selects `v2` or `v3`, and calls the mapped provider adapter. Incompatible model selections are routed to a compatible model from the backend policy; the returned model key is the model actually used.
6. The backend validates the model response against the shared strict `WorkflowResult` schema and persists succeeded and failed attempts together with execution-to-attachment links in `public.ai_eval_execution_attachments`. It records safe error reasons and operational metadata. A persisted failed attempt can still be HTTP 200; the frontend reads `status` rather than interpreting HTTP success as model success.
7. The UI presents returned fields faithfully, including evidence kind/source/confidence, uncertainty, missing information, contradictions, risks, recommended actions, human-review questions, and next question. Null metrics display “Not reported”; empty arrays display “No items returned.”
8. The evaluator can submit a 1–5 rating, one or more existing categories, and an optional comment. Nuxt uses the same opaque session for feedback; the backend HMAC-pseudonymizes it and enforces one feedback record per execution/session. The BFF also proxies individual execution and feedback retrieval for persistence checks.

The Nuxt upstream execution timeout is bounded at 190 seconds, above the backend's configured maximum provider timeout (180 seconds). If Nuxt times out without receiving a response, the UI reports an unknown outcome and does not automatically repeat that potentially billable request.

## Response validation and operational status

All three current workflows return the shared `WorkflowResult` schema. It contains:

- `summary`
- `established_facts` and `inferences` arrays of facts with `fact`, optional `source`, `confidence`, and `kind`
- `missing_information`, `contradictions`, `risks_or_limitations`, `recommended_actions`, `human_review_questions`, and `uncertainty_notes` arrays
- nullable `next_question`

Do not invent task-specific schemas, aggregate scores, rankings, or confidence values. The UI separates persisted model failures from API request failures, transport failures, and timeouts with unknown outcomes. No fake progress estimate is shown; elapsed time is a real wall-clock display.

## Persistence and feedback

FastAPI uses `DATABASE_URL` to connect directly to PostgreSQL through the configured Supabase session pooler. It accesses only `public.ai_eval_executions` and `public.ai_eval_feedback`. Runtime configuration and the restricted database role are documented in `evaluation_backend/README.md`; the fresh-install migration must not be run against the existing project. The workbench has no production database access.

The execution record stores normalized output and metadata; it does not store submitted raw scenario text in that table. The scenario is still sent to the provider. Avoid assuming that this means no other system/log can ever retain request data. No raw scenario is written to Nuxt logs or browser storage.

Feedback accepts `accuracy`, `groundedness`, `uncertainty`, `completeness`, `usefulness`, `safety`, and `other`; comment length is capped at 3,000 characters. Duplicate submissions return HTTP 409. No evaluator account or name/email is required.

## Configuration and local development

Backend settings live in `evaluation_backend/.env` or the backend process environment. Never commit or print it. Required backend values are `API_TOKEN`, provider keys, `DATABASE_URL`, and `FEEDBACK_HMAC_SECRET`; Cloudinary variables are required for uploads. See the backend README for Cloudinary account setup, Supabase setup, and readiness semantics.

Frontend settings live in ignored `frontend/.env` or Nuxt server runtime environment:

- `NUXT_EVALUATION_BACKEND_URL` (defaults to `http://127.0.0.1:8000`)
- `NUXT_EVALUATION_BACKEND_TOKEN` (same local value as backend `API_TOKEN`)
- `NUXT_EXECUTION_TIMEOUT_MS` (defaults to 190000)
- optional `NUXT_REQUEST_LIMIT_WINDOW_MS`, `NUXT_EXECUTION_REQUESTS_PER_WINDOW`, `NUXT_METADATA_REQUESTS_PER_WINDOW`, and `NUXT_FEEDBACK_REQUESTS_PER_WINDOW`

These are private runtime fields. Do not prefix them `NUXT_PUBLIC_`, put them in client config, or store them in browser storage. Run the backend per its guide, then from `frontend/` run `npm ci --legacy-peer-deps` and `npm run dev`; the frontend binds to `127.0.0.1:3000`.

## Demo-specific decisions and reusable principles

**Specific to this demonstration:** no login; process-local in-memory rate limits; current immigration workflows; single shared backend bearer token behind Nuxt; separate standalone repo; no historical execution listing; current curated scenario list empty.

**Useful for production work:** workflow-first evaluation, a registry-owned model allowlist, prompt version traceability, schema validation, explicit evidence/uncertainty labels, honest failed/unknown outcomes, no automatic retries after uncertain paid execution, human feedback tied to execution, and accessible responsive task composition. A production platform must choose its own authentication/authorization and infrastructure controls rather than copying the demo's no-login boundary.

## Known limitations

- No login or individual stakeholder identity by explicit decision; anyone with the URL can run evaluations.
- Rate limits are per Nuxt process, reset on restart, and are not distributed. Restrict the demo URL/network to intended internal viewers.
- Nuxt 3 is explicitly requested, but Nuxt's official documentation states Nuxt 3 reached end of life on 31 July 2026 and no longer receives bug fixes or security patches. Keep this implementation isolated to the authorized demo and do not promote it as a production frontend without moving to a supported release or arranging extended support. See [Nuxt's lifecycle notice](https://nuxt.com/docs/3.x/bridge/configuration).
- The 2026-10-21 production dependency audit reported 11 high-severity advisories in the Nuxt/Nitro dependency tree (`braces` and `node-forge` paths). npm offered only a forced downgrade to Nuxt 3.15.1, so no unreviewed downgrade was applied. Reassess framework support and dependency advisories before any wider deployment.
- The BFF's bounded timeout may return an unknown outcome if the network fails after provider work begins. Do not assume the run did not persist.
- No curated scenario content or historical list endpoint is currently available.
- PDF pages with extractable text use `pypdf`; pages without extractable text are rendered to bounded PNG images with `pypdfium2` and routed to a compatible vision-capable structured model (`gemma-4-31b`). DOCX embedded images are not analyzed. Cloudinary delivery setting and upload limits must be checked on the account before live uploads.
- Conversational US visa eligibility or visa-route guidance is a future feature and is not implemented in this phase.
- Existing local benchmark CSVs are not general performance claims.
- Real provider and database end-to-end verification requires local credentials and a ready evaluation database; automated tests use mocks.
