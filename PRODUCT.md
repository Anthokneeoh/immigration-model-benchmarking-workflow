# Product: Immigration AI Evaluation Workbench

<!-- impeccable:product-schema 1 -->

## Platform

Web

## Users

The primary users are subject matter experts evaluating whether AI systems can support real business workflows. Current users include immigration SMEs and lawyers, product and AI teams, researchers, and technical evaluators comparing models on controlled cases. The product should support other verticals over time without making vertical selection the main task or exposing provider architecture in ordinary workflow UI.

## Product Purpose

This standalone demonstration supports reproducible, human-reviewed evaluation of model quality and operational reliability on workflow-specific cases. It serves as an independent proof-of-concept and practical reference resource for AI evaluation workflows. It operates as a dedicated evaluation workbench, separate from production platforms.

Evaluators need to inspect evidence, uncertainty, structured outputs, execution failures, and human judgments, then compare results without overstating what a benchmark proves.

Immigration is the current use case. Its three existing evaluation workflows are Documentation Intelligence, Case Intake, and Case Intelligence. This is a research and stakeholder-evaluation prototype, not a legal-advice system, an autonomous decision-maker, or a guarantee of model performance.

## Operating Context

The repository has three distinct parts:

- **Benchmark scripts (existing):** reproducible model evaluation and benchmark runs against repository datasets and provider adapters.
- **Evaluation backend (existing):** a separate FastAPI service for workflow/model/scenario metadata, model execution, provider integration, persistence, and feedback APIs.
- **Web workbench (implemented demo):** a mobile-first Nuxt 3/Vue 3 interface for evaluators to select workflows and models, submit cases, inspect structured results, compare runs from the current session, and provide human feedback. See `frontend/README.md` and `docs/engineering/workbench-architecture.md` for implementation details and limits.

The backend API contract and model registry are authoritative. Nuxt server API routes must call the existing FastAPI contract. Provider credentials, database credentials, and the shared backend token must stay server-side and out of browser code. This demonstration intentionally has no login or stakeholder accounts: anyone with the demonstration URL can use it. That is a scoped demo decision, not a production security recommendation. Keep it isolated from production data and credentials, and apply rate, payload-size, and timeout safeguards at the server boundary.

## Capabilities and Constraints

### Existing

- Three immigration workflows: Documentation Intelligence, Case Intake, and Case Intelligence.
- Seven enabled model keys in the backend registry, with explicit modality and per-workflow input routing; callers submit registry keys, never provider model IDs.
- Versioned prompts and a shared strict `WorkflowResult` schema for current workflows.
- Backend APIs for workflow/model/scenario metadata, individual persisted execution retrieval, and feedback.
- Successful and failed model attempts are persisted. Provider/model failure may be represented inside an HTTP 200 execution response with `status: "failed"`.
- Curated scenario listing currently returns an empty list until entries pass validation. Execution accepts caller-supplied scenario text.
- Existing benchmark data includes synthetic cases; answer keys must never be sent to models.
- Latency and token counts are recorded when available; absent values remain unknown.
- The Nuxt workbench proxies the existing APIs server-side and implements workflow selection, registered-model selection, synthetic case execution, structured result review, current-session comparison, execution retrieval, and human feedback submission/retrieval.
- The no-login internal demo safeguards include private server runtime credentials, allowlisted request fields, bounded payloads and upstream timeouts, process-local rate limits, no-store API responses, and baseline security headers.

### Planned

- Historical execution listing and search, which the current FastAPI API does not expose.
- Cross-session comparison and any aggregate analytics, which are outside the current API and evaluation scope.
- Production identity, authorization, deployment hardening, and supported-framework migration; these are not implemented by this standalone demonstration.

Do not describe planned workbench capabilities as implemented. Use synthetic or appropriately anonymised inputs only; submitted scenario content is sent to the selected model provider. Do not send answer keys. Do not treat model outputs as legal advice, immigration decisions, or guarantees. Human review remains necessary. Do not add or approve domain reference content outside the established review process.

## Product Principles

- Evaluate the real workflow the model is meant to support, using controlled cases.
- Earn trust through inspectable evidence, uncertainty, provenance, and honest failure states.
- Preserve the backend schema and distinguish observations, inferences, unknowns, and reviewer judgment.
- Make execution reliability visible, including provider failures, elapsed latency, and token usage when available.
- Keep model inputs separate from answer keys and restrict input data to synthetic or appropriately anonymised content.
- Keep qualified human review in the evaluation loop; the system does not make business or immigration decisions.
- Keep vertical-specific terminology in relevant workflow content rather than making it the product’s central navigation concept.

## Accessibility & Inclusion

The workbench uses a mobile-first layout, semantic controls, visible keyboard focus, and clear language for domain experts and technical evaluators. Preserve reading order and task access at mobile, tablet, and desktop widths. A full WCAG 2.2 AA audit has not been completed.

## Design Authority

`DESIGN.md` defines the approved visual system. `docs/ui-design/design-brief.md` records the approved information architecture, responsive compositions, interaction states, and implementation constraints. The running implementation is the current reference for the implemented demo; architecture gaps and future capabilities remain documented separately.
