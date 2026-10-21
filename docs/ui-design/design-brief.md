# Immigration AI Evaluation Workbench: Phase 1 design brief

## Status and decision

The Phase 1 design foundation and screen compositions were approved before Phase 2 implementation. The selected direction is **a familiar task UI with editorial evidence details**: conventional, learnable task flow with unusually clear evidence and provenance presentation. The implementation now lives in `frontend/`; this brief records its design authority and responsive composition decisions.

The workbench is a general-purpose model evaluation surface. Immigration is the current vertical and the only one currently supported by the backend workflows. The product should not make vertical selection its center, imply unimplemented verticals, or expose provider internals as routine task content.

## Product job

Help subject matter experts, immigration lawyers, product/AI teams, researchers, and technical evaluators run controlled cases, inspect model and operational outcomes, compare available runs, and submit human-reviewed feedback. Success is transparent evidence that supports evaluation, not an automated legal or business decision.

The benchmark scripts, FastAPI backend, and web workbench have separate responsibilities. Scripts produce reproducible benchmark runs. FastAPI owns model execution, provider mapping, prompts, scenarios, persistence, and feedback. Nuxt is a user-facing workbench and server-side backend-for-frontend (BFF), not a new execution authority. Keep the existing FastAPI contract unchanged.

## Current API facts that shape the interface

- Workflows come from `GET /api/v1/workflows`; current keys are `documentation_intelligence`, `case_intake`, and `case_intelligence`. Display backend names, descriptions, and prompt version.
- Models come from `GET /api/v1/models`; there are six enabled registry entries. Use backend display names and workflow support. Keep provider architecture out of routine model selection; retain returned provider/model identifiers only in secondary execution details where they support traceability. Never expose provider model IDs as caller-selectable values.
- The curated scenario endpoint currently returns an empty list. The backend accepts caller-supplied `scenario_input` up to 20,000 characters (or a lower configured server limit) and optional `scenario_id` and safe metadata. Do not surface unapproved repository fixtures as curated choices.
- Submitted scenario content is sent to the selected model provider. Use only synthetic or appropriately anonymised content. Never include answer keys.
- One execution request selects one workflow and one model. Multi-model comparisons require separate requests; preserve every returned execution ID and status.
- `POST /api/v1/executions` checks persistence readiness before provider invocation. A persisted attempt can return HTTP 200 with `status: "succeeded"` or `status: "failed"`. Failed model attempts have safe `error` information and may have no result.
- `GET /api/v1/executions/{execution_id}` retrieves one execution. There is no execution-list or historical-search endpoint. Limit comparison to executions available in the current session or specifically retrieved by ID.
- All current workflows use the same strict `WorkflowResult`: `summary`; `established_facts` and `inferences` arrays of `{fact, source?, confidence, kind}`; `missing_information`; `contradictions`; `risks_or_limitations`; `recommended_actions`; `human_review_questions`; nullable `next_question`; and `uncertainty_notes`. Do not invent per-workflow schemas. Empty arrays mean no items were returned, not a positive finding.
- The execution response includes execution/workflow/model/provider/model ID/prompt version/status/result/error, optional latency and token counts, and creation time. Show missing metrics as “Not reported,” not zero. The browser should not need to expose model IDs as workflow UI.
- Feedback accepts a 1–5 rating, one or more categories (`accuracy`, `groundedness`, `uncertainty`, `completeness`, `usefulness`, `safety`, `other`), optional written feedback up to 3,000 characters, optional evaluator ID, and required opaque session ID. IDs are HMAC-pseudonymized. A duplicate execution/session submission returns HTTP 409.

## Information architecture and task flow

**Workflow → Models → Scenario → Results → Feedback**

The step navigation reflects the evaluator’s current place. It must not imply a hidden backend state. Keep selected workflow/model context visible across steps, and always bind feedback to a named execution ID. Support returning to results within the active session. Do not show aggregate analytics, historical search, or comparisons the API cannot support.

## Screen compositions

### 1. Workflow selection

**Purpose:** choose the evaluation task and understand what it measures.

- **Mobile:** page title and short instruction; three full-width single-select rows; each row contains workflow name, backend-provided description, and prompt version in readable order. A clear selected treatment and bottom “Continue” action. No side panel.
- **Tablet:** keep the same list in the main column; place a short selected-workflow detail panel beside it only when there is comfortable width. Collapse it below the list if the available reading width is tight.
- **Desktop:** persistent step rail on the left, workflow list in the main region, and selected-workflow detail in a narrow right region. Keep the workflow list the visual focus.

### 2. Model selection

**Purpose:** choose one or more registered models for controlled comparisons.

- **Mobile:** single-column accessible checklist with model display name and availability for the selected workflow. Keep a visible selection count and sticky bottom continue action. Explain each selection will create a separate execution.
- **Tablet:** two columns only if each row has room for full names and checkbox; otherwise retain a single column. Show the comparison explanation above the list.
- **Desktop:** compact list/table with selection, model display name, and supported workflow only if returned by the API. No provider column or unreturned performance/capability chips. Selected count and continue action remain visible.

### 3. Scenario execution

**Purpose:** submit one controlled case to each selected model.

- **Mobile:** selected workflow and models summarized first; prominent synthetic/anonymised data notice; labeled scenario text area with 20,000-character counter and configured-limit handling; explicit notice that content is sent to selected model providers; full-width run action naming the number of runs. Keep the action reachable without covering input or errors.
- **Tablet:** same one-column form with a compact selection/run summary beside it only if the input remains full width and readable. Otherwise stack the summary above the form.
- **Desktop:** input occupies the broad primary column; a smaller side summary lists workflow, models, input limit, and provider-transmission notice. Submission creates one request per model and reports progress independently per execution.

The empty curated-scenario state must say no approved scenarios are available and offer the existing user-supplied input path. It must not imply that draft or benchmark fixtures are selectable. Never send answer keys. Do not place provider architecture, credentials, or technical adapter details in the evaluator’s main task path.

### 4. Structured results and comparison

**Purpose:** inspect returned output and execution reliability without turning evidence into unsupported rankings.

- **Mobile:** show a run selector and one execution at a time. Lead with status, workflow/model, created time, and execution ID. Place operational metrics in a compact definition list, then preserve schema order and section headings. Give failed attempts equal navigability. Comparison changes execution selection rather than shrinking columns.
- **Tablet:** show a two-run summary comparison only where labels and values remain legible; below it, show one detailed result at a time. Additional runs use the run selector.
- **Desktop:** align selected executions in columns for status and returned metadata, retaining failure columns. Detailed schema sections follow below in clearly labeled, individually navigable runs. Keep prompt version, latency, tokens, and execution ID visible without crowding evidence text; tuck provider identifiers into collapsed execution details.

Render the shared `WorkflowResult` faithfully. In each evidence fact, keep fact text primary and show `kind`, optional `source`, and `confidence` adjacent. Do not translate `unknown` into a score. Preserve null `next_question`; present it as absent rather than fabricate one. Empty arrays display “No items returned.” Keep a visible notice that outputs require human review. Place provider and provider model identifiers in a collapsed execution-details region rather than the routine result hierarchy.

### 5. Human feedback

**Purpose:** record evaluator judgment on a specific execution.

- **Mobile:** repeat the model and execution ID above a vertical rating, category checklist, optional comment, and full-width submit button. Use accessible radio buttons for the 1–5 rating.
- **Tablet:** group rating and categories in a two-column band only when labels fit; place optional comment and submit below.
- **Desktop:** place a feedback panel beside the referenced result, repeating execution identity before submission. Do not let feedback visually detach from its execution.

After success, show a receipt with feedback ID and execution ID. On HTTP 409, state that feedback was already submitted for this execution/session. Do not ask for names or email. Generate an opaque session ID in a secure server-side flow; never treat a publicly shared server token as evaluator identity.

## Responsive behavior

| Screen | Mobile | Tablet | Desktop |
|---|---|---|---|
| Workflow | Full-width single choice | List with optional detail | Step rail, list, selected detail |
| Models | One-column checklist | Two columns only when legible | Compact comparison-ready list |
| Scenario | Stacked form and notices | Form plus optional compact summary | Broad input plus run summary |
| Results | One run at a time | Two-run summary, one detailed run | Aligned summaries and full results |
| Feedback | Vertical form | Group short controls when legible | Panel adjacent to named execution |

Across widths: preserve reading order, descriptive labels, keyboard operation, focus visibility, error recovery, and content access. Avoid horizontal scrolling for forms. Do not hide failure status, evidence kind, or necessary caveats to gain density. Use browser reflow/zoom testing in Phase 2.

## Execution and feedback states

| State | Required presentation and behavior |
|---|---|
| Loading workflows/models/scenarios | Identify what is loading; keep layout stable; allow safe retry for idempotent GETs. |
| Empty scenarios | State that no curated scenarios were returned and present caller-supplied synthetic/anonymised input. |
| Invalid input | Point to the relevant field; show actual character limit; preserve text locally; do not echo submitted content into generic errors. |
| Execution queued/active | Show per-model status and actual elapsed time; no fake percentage. If only one request is active, say so. |
| Slow execution | Explain it is still waiting; elapsed time uses actual clock. Let user leave/wait. Do not trigger another provider call. |
| Client/proxy timeout | Mark outcome as unknown if execution ID was not received. Do not auto-repeat potentially billable request. Explain that a request may have completed; allow a deliberate, clearly labeled manual retry only after warning. |
| Persisted model/provider failure | Render HTTP 200 plus `status: failed` as a failed execution, with safe message and `failure_reason`; retain execution ID and any returned metrics. |
| Request/auth/persistence failure | Distinguish API-level 401/404/413/422/503 or transport failure from a persisted model failure. Preserve input and show actionable, non-sensitive error text. |
| Malformed model output | Use backend normalized `invalid_json` / `schema_validation` or other safe error data. Never render raw provider traces as if they were valid structured output. |
| Success | Show only returned result fields and metrics. Preserve schema order and provenance labels. |
| Feedback submitting | Disable duplicate submit and provide textual pending state. |
| Feedback success | Show receipt associated with execution. |
| Feedback duplicate/failure | Explain existing 409 distinctly; for other errors preserve form and permit intentional resubmission when safe. |

## Accessibility acceptance for Phase 2

- WCAG 2.2 AA target for text/non-text contrast; verify actual token pairings, including semantic status backgrounds.
- Complete keyboard access with visible focus that is not hidden by sticky actions.
- Semantic heading order, landmarks, labels, field descriptions, radio/checkbox grouping, and table headers.
- Status updates announced through an appropriate live region without flooding screen readers; do not rely on color, animation, or shape alone.
- 200% zoom and narrow-screen reflow preserve all actions and data. Touch targets are preferably at least 44×44px.
- Reduced-motion setting is respected; execution waiting uses no simulated progress animation.
- Validation and API errors are connected to their controls, plain-language, and do not disclose credentials, provider secrets, or raw exception traces.

## Authentication, privacy, and scoped demo decisions

**Decision: no login, accounts, SSO, or identity-provider integration for this standalone demonstration.** Anyone with the demonstration URL can use the workbench. This is an explicit internal demo scope decision, not a claim that unauthenticated access is suitable for production. Do not leave authentication as an unresolved implementation blocker or add auth infrastructure in this phase.

The FastAPI routes still require the shared `API_TOKEN`; Nuxt must inject it from private runtime configuration. Never expose it, provider credentials, or database credentials in browser code, storage, `NUXT_PUBLIC_*`, or client-exposed config. Keep the demo separate from production data and credentials. Proxy only required backend operations; apply request rate limits, payload-size limits, and bounded execution timeouts; preserve backend model allowlisting; and do not accept arbitrary provider endpoints or provider model IDs. Use synthetic or properly anonymised cases. Do not log scenario content. Responses should be non-cacheable. Clearly label the workbench as an internal evaluation demo that is neither legal advice nor an autonomous decision system.

Remaining product decisions are limited to approved-scenario curation, persistence/retention policy for submitted scenarios and outputs, and the final supported viewport/browser matrix. Comparison remains limited to executions created in the current workbench session or retrieved by known execution ID; do not invent backend list/search endpoints.

## Reference notes

No external product screenshots were supplied. The HTML in `references/workbench-review.html` is an author-created proposal for composition review. It contains illustrative content, is not connected to any service, and must not be cited as current product behavior. The separate `reference-notes.md` tracks source status and future reference needs.

## Phase 2 implementation record

- Implemented the workflow, model, scenario, result, execution-retrieval, feedback, and feedback-retrieval flow in Nuxt 3/Vue 3/TypeScript with the existing FastAPI contract unchanged.
- Kept credentials in private server runtime configuration and routed browser requests through narrow Nuxt API endpoints.
- Verified one synthetic provider execution and retrieved both its persisted execution and feedback through the BFF. See `docs/engineering/workbench-architecture.md` for operational details and limitations.
- Frontend lint, typecheck, unit tests, and production build passed. Backend tests passed. The browser viewport available for rendered review was 533px wide; responsive tablet/desktop composition is defined in this brief and CSS breakpoints, but a wide-screen rendered inspection could not be captured in the available browser.
- Nuxt 3 reached end of life and the current production dependency audit reports high-severity transitive advisories; this remains an internal demo and is not production-ready.

The Phase 1 decision not to modify the backend contract, registry, schemas, or benchmark scripts remains in force.
