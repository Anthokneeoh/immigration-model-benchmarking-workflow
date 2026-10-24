<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { ExecutionResponse, ExecutionView, FeedbackCategory, ModelOption, Scenario, UploadCapabilities, UploadedAttachmentResponse, Workflow } from '~/types/workbench'
import { patchUpload, readUploadResponse } from '~/utils/upload-state'
import { inferUploadContentType, validateSignatureBytes } from '~/utils/upload-validation'
import { shouldClearEvaluationDraft } from '~/utils/draft-state'
import { allowedModelKeys, pruneModelKeys, resolveWorkflowModels, combinedSelectableModels, ocrPipelineEvaluatorKey, documentRouteMessages } from '~/utils/model-selection'
import { runWithConcurrency } from '~/utils/concurrency'
import { ocrStageStatuses } from '~/utils/execution-stages'

useHead({
  title: 'Immigration AI Evaluation Workbench',
  meta: [
    { name: 'description', content: 'Evaluation workbench for controlled, human-reviewed immigration AI workflows.' },
    { name: 'robots', content: 'noindex, nofollow' },
  ],
})

const steps = ['Workflow', 'Models', 'Scenario', 'Results', 'Feedback']
// Safe ceiling for simultaneous provider evaluations. Each selected model still
// gets its own independent request, execution record, and result.
const EVALUATION_CONCURRENCY = 4
const step = ref(0)
const loading = ref(true)
const loadError = ref('')
const workflows = ref<Workflow[]>([])
const models = ref<ModelOption[]>([])
const uploadCapabilities = ref<UploadCapabilities['limits']>({ max_file_bytes: 10 * 1024 * 1024, max_files: 3, max_total_bytes: 20 * 1024 * 1024, max_pdf_pages: 20 })
const ocrPipelines = ref<Record<string, { ocr_models: string[]; evaluators: string[] }>>({})
const directModelKeys = ref<Record<string, string[]>>({})
const scenarios = ref<Scenario[]>([])
const selectedWorkflowKey = ref('')
const selectedModelKeys = ref<string[]>([])
const scenarioInput = ref('')
type UploadedFile = { file: File; status: 'checking' | 'uploading' | 'uploaded' | 'error'; message: string; ref?: string; contentType?: string }
const uploads = ref<UploadedFile[]>([])
const dragActive = ref(false)
const uploadInput = ref<HTMLInputElement>()
const hasAttachments = computed(() => uploads.value.some(item => item.status === 'uploaded' && !!item.ref))
const executions = ref<ExecutionView[]>([])
const activeExecutionIndex = ref(0)
const running = ref(false)
const inFlight = ref(0)
const inFlightKeys = ref<string[]>([])
const elapsedNow = ref(Date.now())
const startedAt = ref(0)
const notice = ref('')
const submittingFeedback = ref(false)
const feedbackReceipt = ref('')
const feedbackError = ref('')
const feedbackRating = ref(0)
const feedbackCategories = ref<FeedbackCategory[]>([])
const writtenFeedback = ref('')

const feedbackOptions: { key: FeedbackCategory; label: string }[] = [
  { key: 'accuracy', label: 'Accuracy' },
  { key: 'groundedness', label: 'Groundedness' },
  { key: 'uncertainty', label: 'Uncertainty' },
  { key: 'completeness', label: 'Completeness' },
  { key: 'usefulness', label: 'Usefulness' },
  { key: 'safety', label: 'Safety' },
  { key: 'other', label: 'Other' },
]

const selectedWorkflow = computed(() => workflows.value.find(item => item.workflow_key === selectedWorkflowKey.value))
const selectedModels = computed(() => availableModels.value.filter(item => selectedModelKeys.value.includes(item.model_key)))
const workflowModels = computed(() => resolveWorkflowModels(
  models.value,
  directModelKeys.value,
  ocrPipelines.value,
  selectedWorkflowKey.value,
))
const availableModels = computed(() => workflowModels.value.direct)
const ocrModels = computed(() => workflowModels.value.ocr)
const selectedOcrModels = computed(() => ocrModels.value.filter(item => selectedModelKeys.value.includes(item.model_key)))
const selectableModels = computed(() => combinedSelectableModels(models.value, directModelKeys.value, ocrPipelines.value, selectedWorkflowKey.value))
const pipelineEvaluatorKey = computed(() => ocrPipelineEvaluatorKey(ocrPipelines.value, selectedWorkflowKey.value))
const documentRouteMessagesComputed = computed(() => documentRouteMessages({
  hasAttachments: hasAttachments.value,
  workflowKey: selectedWorkflow.value?.workflow_key ?? '',
  direct: selectedModels.value,
  ocr: selectedOcrModels.value,
  evaluatorName: modelDisplay(pipelineEvaluatorKey.value),
}))
const requiredDocumentRoutes = computed(() => [...new Set(uploads.value.filter(item => item.status === 'uploaded').map(item => item.contentType === 'application/pdf' ? 'pdf_text' : item.contentType === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' ? 'docx_text' : 'image'))])
const compatibleRouteModels = computed(() => availableModels.value.filter(model => !requiredDocumentRoutes.value.length || requiredDocumentRoutes.value.every(route => model.document_routes?.includes(route))))
const selectedIncompatibleModels = computed(() => hasAttachments.value ? selectedModels.value.filter(model => !compatibleRouteModels.value.some(candidate => candidate.model_key === model.model_key)) : [])
const ocrPipelineProblem = computed(() => {
  if (!selectedOcrModels.value.length) return ''
  if (!hasAttachments.value) return 'OCR-first evaluation requires an attached image or document.'
  return ''
})
const workflowDocumentProblem = computed(() => {
  if (!hasAttachments.value || !selectedWorkflow.value) return ''
  return selectedWorkflow.value.workflow_key === 'documentation_intelligence'
    ? ''
    : 'Document attachments are supported only for Documentation Intelligence. Switch workflows or remove the attachment.'
})
const selectionProblems = computed(() => {
  const problems: string[] = []
  if (workflowDocumentProblem.value) {
    problems.push(workflowDocumentProblem.value)
  } else if (selectedIncompatibleModels.value.length) {
    problems.push(`${selectedIncompatibleModels.value.map(model => model.display_name).join(', ')} cannot process the attached document type. Select a compatible model or remove the attachment.`)
  }
  if (ocrPipelineProblem.value) problems.push(ocrPipelineProblem.value)
  return problems
})
const selectionBlocked = computed(() => selectionProblems.value.length > 0)
type ExecutionPlan = { key: string; label: string; model: ModelOption; ocrModel?: ModelOption; evaluatorKey?: string }
const executionPlans = computed<ExecutionPlan[]>(() => {
  const plans: ExecutionPlan[] = []
  const evaluatorKey = pipelineEvaluatorKey.value
  for (const ocrModel of selectedOcrModels.value) {
    plans.push({
      key: `ocr:${ocrModel.model_key}:${evaluatorKey || 'none'}`,
      label: evaluatorKey ? `${ocrModel.display_name} → ${modelDisplay(evaluatorKey)}` : ocrModel.display_name,
      model: ocrModel,
      ocrModel,
      evaluatorKey: evaluatorKey || undefined,
    })
  }
  for (const model of selectedModels.value) plans.push({ key: `direct:${model.model_key}`, label: model.display_name, model })
  return plans
})
const activeExecution = computed(() => executions.value[activeExecutionIndex.value])
const pendingCount = computed(() => executions.value.filter(item => !item.response && !item.requestError).length)
// Per-stage breakdown for an OCR-first execution, derived from the PERSISTED
// stages plus the intended (server-fixed) evaluator. A stage that never ran is
// reported as "not started" — never fabricated as a model that ran or failed.
const ocrStageDetail = computed(() => {
  const view = activeExecution.value
  const response = view?.response
  if (!response || response.pipeline !== 'ocr_first') return null
  return {
    ocrKey: view.ocrModelKey || response.extraction_model_key,
    evaluatorKey: view.evaluatorModelKey || pipelineEvaluatorKey.value || response.extraction_model_key,
    ...ocrStageStatuses(response.stages, response.pipeline),
  }
})
const scenarioLength = computed(() => Array.from(scenarioInput.value).length)
const elapsedSeconds = computed(() => Math.max(0, Math.floor((elapsedNow.value - startedAt.value) / 1000)))
const canGoResults = computed(() => executions.value.length > 0 && !running.value)
const resultSections = computed(() => {
  const result = activeExecution.value?.response?.result
  if (!result) return []
  return [
    { key: 'missing_information', title: 'Missing information', items: result.missing_information },
    { key: 'contradictions', title: 'Contradictions', items: result.contradictions },
    { key: 'risks_or_limitations', title: 'Risks and limitations', items: result.risks_or_limitations },
    { key: 'recommended_actions', title: 'Recommended actions', items: result.recommended_actions },
    { key: 'human_review_questions', title: 'Human-review questions', items: result.human_review_questions },
    { key: 'uncertainty_notes', title: 'Uncertainty notes', items: result.uncertainty_notes },
  ]
})

function errorMessage(error: unknown, fallback: string) {
  const data = (error as { data?: { error?: { message?: string }; statusMessage?: string } })?.data
  return data?.error?.message || data?.statusMessage || fallback
}

async function loadReferenceData() {
  loading.value = true
  loadError.value = ''
  try {
    const [workflowResult, modelResult, scenarioResult, capabilityResult] = await Promise.all([
      $fetch<{ items: Workflow[] }>('/api/workflows'),
      $fetch<{ items: ModelOption[] }>('/api/models'),
      $fetch<Scenario[]>('/api/scenarios'),
      $fetch<UploadCapabilities>('/api/capabilities'),
    ])
    workflows.value = workflowResult.items
    models.value = modelResult.items
    scenarios.value = scenarioResult
    uploadCapabilities.value = capabilityResult.limits
    ocrPipelines.value = capabilityResult.ocr_pipelines || {}
    directModelKeys.value = capabilityResult.direct_models || {}
    if (!selectedWorkflowKey.value && workflows.value.length) selectedWorkflowKey.value = workflows.value[0]!.workflow_key
  } catch (error) {
    loadError.value = errorMessage(error, 'The evaluation service could not be reached. Check that it is running and ready.')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void loadReferenceData()
})

let timer: ReturnType<typeof setInterval> | undefined
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})

function moveTo(next: number) {
  if (running.value) return
  if (next === 0 || (next === 1 && selectedWorkflow.value) || (next === 2 && selectedWorkflow.value && (selectedModels.value.length || selectedOcrModels.value.length)) || (next === 3 && canGoResults.value) || (next === 4 && activeExecution.value?.response)) {
    step.value = next
    notice.value = ''
    feedbackError.value = ''
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
}

function toggleModel(key: string) {
  selectedModelKeys.value = selectedModelKeys.value.includes(key)
    ? selectedModelKeys.value.filter(value => value !== key)
    : [...selectedModelKeys.value, key]
}

function modelDisplay(key: string | null | undefined) {
  return models.value.find(model => model.model_key === key)?.display_name || key || 'Unknown model'
}

watch(selectedWorkflowKey, (next, previous) => {
  if (!next || next === previous) return
  const allowed = allowedModelKeys(directModelKeys.value, ocrPipelines.value, next)
  const removed = selectedModelKeys.value.filter(key => !allowed.includes(key))
  if (removed.length) {
    selectedModelKeys.value = pruneModelKeys(selectedModelKeys.value, allowed)
    notice.value = `Removed ${removed.map(modelDisplay).join(', ')} because it is not available for ${selectedWorkflow.value?.name ?? 'the selected workflow'}.`
  }
})

function handleScenarioInput(event: Event) {
  const target = event.target as HTMLTextAreaElement
  const chars = Array.from(target.value)
  if (chars.length > 20_000) {
    scenarioInput.value = chars.slice(0, 20_000).join('')
    target.value = scenarioInput.value
  } else {
    scenarioInput.value = target.value
  }
}

async function runEvaluations() {
  if (!selectedWorkflow.value || !executionPlans.value.length || selectionBlocked.value || (!scenarioInput.value.trim() && !hasAttachments.value) || uploads.value.some(item => item.status !== 'uploaded') || running.value) return
  executions.value = executionPlans.value.map(plan => ({
    model: plan.model,
    label: plan.label,
    ocrModelKey: plan.ocrModel?.model_key,
    evaluatorModelKey: plan.evaluatorKey,
    elapsedMs: 0,
    outcomeUnknown: false,
  }))
  activeExecutionIndex.value = 0
  feedbackReceipt.value = ''
  feedbackError.value = ''
  const workflow = selectedWorkflow.value
  const plans = executionPlans.value
  running.value = true
  inFlight.value = 0
  inFlightKeys.value = []
  step.value = 3
  notice.value = ''
  startedAt.value = Date.now()
  elapsedNow.value = startedAt.value
  timer = setInterval(() => { elapsedNow.value = Date.now() }, 250)

  const runOne = async (index: number): Promise<void> => {
    const plan = plans[index]!
    const runStarted = Date.now()
    try {
      const response = await $fetch<ExecutionResponse>('/api/executions', {
        method: 'POST',
        body: {
          workflow_key: workflow.workflow_key,
          model_key: plan.model.model_key,
          scenario_input: scenarioInput.value.trim(),
          ...(hasAttachments.value ? { attachment_refs: uploads.value.filter(item => item.status === 'uploaded' && item.ref).map(item => item.ref!) } : {}),
        },
      })
      const actualModel = models.value.find(candidate => candidate.model_key === response.model_key) || plan.model
      // For an OCR-first plan the label is the INTENDED pipeline (OCR -> fixed
      // evaluator), never derived from response.model_key — which is the OCR model
      // itself when the OCR stage fails. The evaluator identity is fixed server-side.
      const label = plan.ocrModel ? `${plan.ocrModel.display_name} → ${modelDisplay(plan.evaluatorKey)}` : actualModel.display_name
      executions.value[index] = {
        model: plan.model,
        label,
        ocrModelKey: plan.ocrModel?.model_key,
        evaluatorModelKey: plan.ocrModel ? plan.evaluatorKey : undefined,
        response,
        elapsedMs: Date.now() - runStarted,
        outcomeUnknown: false,
      }
    } catch (error) {
      const failure = error as { data?: { error?: { code?: string; message?: string } }; statusCode?: number }
      const data = failure.data?.error
      const unknown = data?.code === 'execution_outcome_unknown' || failure.statusCode === 504
      executions.value[index] = {
        model: plan.model,
        label: plan.label,
        ocrModelKey: plan.ocrModel?.model_key,
        evaluatorModelKey: plan.evaluatorKey,
        requestError: {
          code: data?.code || (unknown ? 'execution_outcome_unknown' : 'request_failed'),
          message: data?.message || errorMessage(error, 'The execution request did not complete.'),
        },
        elapsedMs: Date.now() - runStarted,
        outcomeUnknown: unknown,
      }
    }
  }

  // Independent model evaluations run concurrently up to EVALUATION_CONCURRENCY.
  // Each writes to its own slot by index, so results preserve selection order and
  // appear as each finishes. A failed or timed-out run never cancels its siblings.
  await runWithConcurrency(
    plans.map((_plan, index) => () => runOne(index)),
    EVALUATION_CONCURRENCY,
    (index) => { inFlight.value += 1; inFlightKeys.value.push(plans[index]!.key) },
    (index) => { inFlight.value = Math.max(0, inFlight.value - 1); inFlightKeys.value = inFlightKeys.value.filter(key => key !== plans[index]!.key) },
  )

  running.value = false
  inFlight.value = 0
  inFlightKeys.value = []
  if (timer) clearInterval(timer)
  step.value = 3
  if (shouldClearEvaluationDraft(executions.value)) {
    scenarioInput.value = ''
    uploads.value = []
    notice.value = ''
  }
}

async function addFiles(fileList: FileList | File[]) {
  const incoming = Array.from(fileList)
  if (uploads.value.length + incoming.length > uploadCapabilities.value.max_files) { notice.value = `Choose no more than ${uploadCapabilities.value.max_files} files per evaluation.`; return }
  const combined = uploads.value.reduce((sum, item) => sum + item.file.size, 0) + incoming.reduce((sum, file) => sum + file.size, 0)
  if (combined > uploadCapabilities.value.max_total_bytes) { notice.value = `Combined file size must be ${formatBytes(uploadCapabilities.value.max_total_bytes)} or smaller.`; return }
  for (const file of incoming) {
    const contentType = inferUploadContentType(file.name, file.type)
    const index = uploads.value.length
    uploads.value.push({ file, status: 'checking', message: 'Checking file content…' })
    const setUpload = (patch: Partial<UploadedFile>) => patchUpload(uploads.value, index, patch)
    if (!contentType) {
      setUpload({ status: 'error', message: 'Unsupported type or filename does not match. Use PDF, DOCX, JPEG, PNG, or WebP.' })
      continue
    }
    if (file.size < 1 || file.size > uploadCapabilities.value.max_file_bytes) {
      setUpload({ status: 'error', message: `Each file must be ${formatBytes(uploadCapabilities.value.max_file_bytes)} or smaller.` })
      continue
    }
    try {
      const bytes = new Uint8Array(await file.slice(0, 16).arrayBuffer())
      const signature = validateSignatureBytes(bytes, contentType)
      if (!signature.ok) {
        setUpload({ status: 'error', message: signature.message })
        continue
      }
      setUpload({ status: 'uploading', message: 'Validating, optimizing, and storing privately…', contentType })
      const uploaded = await $fetch<UploadedAttachmentResponse>('/api/uploads', {
        method: 'POST',
        headers: {
          'Content-Type': contentType,
          'X-Upload-Filename': encodeURIComponent(file.name),
          'X-Upload-Content-Type': contentType,
        },
        body: file,
      })
      const parsed = readUploadResponse(uploaded)
      const timingNote = parsed.timingsTotalMs != null ? ` · ${(parsed.timingsTotalMs / 1000).toFixed(1)}s` : ''
      setUpload({
        status: 'uploaded',
        ref: parsed.reference,
        contentType,
        message: parsed.optimized
          ? `Validated, optimized (−${formatBytes(parsed.bytesSaved)}), and stored privately${timingNote}.`
          : `Validated (original retained) and stored privately${timingNote}.`,
      })
    } catch (error) {
      setUpload({ status: 'error', message: errorMessage(error, 'Upload failed. Remove the file and try again.') })
    }
  }
}
function formatBytes(value: number) { return value % (1024 * 1024) === 0 ? `${value / (1024 * 1024)} MB` : `${Math.round(value / 1024)} KB` }
function removeFile(index: number) { uploads.value.splice(index, 1) }
function onDrop(event: DragEvent) { dragActive.value = false; if (event.dataTransfer?.files) void addFiles(event.dataTransfer.files) }

function statusLabel(item: ExecutionView) {
  if (!item.response && !item.requestError) return running.value && inFlightKeys.value.includes(item.model.model_key) ? 'Running' : 'Waiting'
  if (item.outcomeUnknown) return 'Outcome unknown'
  if (item.requestError) return 'Request failed'
  return item.response?.status === 'succeeded' ? 'Succeeded' : 'Failed'
}

function statusClass(item: ExecutionView) {
  if (!item.response && !item.requestError) return 'status-waiting'
  if (item.outcomeUnknown || item.requestError || item.response?.status === 'failed') return 'status-failed'
  return ''
}

function requestErrorTitle(item: ExecutionView) {
  if (item.outcomeUnknown || item.requestError?.code === 'execution_outcome_unknown') return 'Execution outcome unknown'
  if (item.requestError?.code === 'invalid_document_input' || item.requestError?.code === 'invalid_attachment') return 'Document processing failed'
  if (item.requestError?.code === 'uploads_not_configured') return 'Document upload is not configured'
  return 'Execution request failed'
}

function formatMetric(value: number | null | undefined, suffix = '') {
  return value === null || value === undefined ? 'Not reported' : `${value.toLocaleString()}${suffix}`
}

function formatDate(value: string | undefined) {
  if (!value) return 'Not reported'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Not reported' : new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(date)
}

async function submitFeedback() {
  if (!activeExecution.value?.response?.execution_id || !feedbackRating.value || !feedbackCategories.value.length || submittingFeedback.value) return
  submittingFeedback.value = true
  feedbackError.value = ''
  try {
    const receipt = await $fetch<{ feedback_id: string; execution_id: string }>(`/api/executions/${activeExecution.value.response.execution_id}/feedback`, {
      method: 'POST',
      body: {
        rating: feedbackRating.value,
        categories: feedbackCategories.value,
        written_feedback: writtenFeedback.value.trim() || null,
      },
    })
    feedbackReceipt.value = receipt.feedback_id
    feedbackRating.value = 0
    feedbackCategories.value = []
    writtenFeedback.value = ''
  } catch (error) {
    const data = (error as { data?: { error?: { code?: string; message?: string } } }).data?.error
    feedbackError.value = data?.code === 'duplicate_feedback'
      ? 'Feedback was already submitted for this execution in this browser session.'
      : errorMessage(error, 'Feedback could not be saved. Your form is still here; you can submit again when the service is available.')
  } finally {
    submittingFeedback.value = false
  }
}

function selectExecution(index: number) {
  activeExecutionIndex.value = index
  feedbackReceipt.value = ''
  feedbackError.value = ''
  feedbackRating.value = 0
  feedbackCategories.value = []
  writtenFeedback.value = ''
}
</script>

<template>
  <div class="app-shell">
    <a class="skip-link" href="#main-content">Skip to main content</a>
    <header class="app-header">
      <div class="header-inner">
        <a class="brand" href="#main-content" aria-label="Immigration AI Evaluation Workbench home">
          <span class="brand-mark" aria-hidden="true">I</span>
          <span class="brand-name">Immigration AI</span>
        </a>
        <div class="header-context">
          <span>Evaluation Workbench</span>
          <span class="demo-label">Demonstration</span>
        </div>
      </div>
    </header>

    <main id="main-content" class="page-wrap">
      <div class="page-heading">
        <div>
          <h1>Evaluate a workflow</h1>
          <p>Run controlled cases, inspect structured evidence, and record a human review. Immigration workflows are the current demonstration use case.</p>
        </div>
        <aside class="demo-notice">Prototype for model evaluation. Not legal advice or an autonomous decision system.</aside>
      </div>

      <nav aria-label="Evaluation steps">
        <ol class="step-nav">
          <li v-for="(label, index) in steps" :key="label">
            <button
              class="step-button"
              :class="{ 'is-current': step === index, 'is-complete': index < step }"
              :aria-current="step === index ? 'step' : undefined"
              :disabled="index > step && !(index === 3 && canGoResults) && !(index === 4 && activeExecution?.response)"
              @click="moveTo(index)"
            >
              <span class="step-number" aria-hidden="true">{{ index < step ? '✓' : index + 1 }}</span>
              <span class="step-label">{{ label }}</span>
            </button>
          </li>
        </ol>
      </nav>

      <div v-if="loading" class="surface" role="status" aria-live="polite">
        <div class="loading-line"><span class="spinner" aria-hidden="true" />Loading evaluation workflows and registered models…</div>
      </div>

      <section v-else-if="loadError" class="surface" aria-labelledby="load-error-title">
        <div class="alert" role="alert">
          <strong id="load-error-title">The workbench could not load</strong>
          <p>{{ loadError }}</p>
        </div>
        <button class="button" @click="loadReferenceData">Try again</button>
      </section>

      <section v-else-if="step === 0" class="surface" aria-labelledby="workflow-title">
        <div class="surface-heading">
          <div>
            <h2 id="workflow-title">Choose a workflow</h2>
            <p>Start with the task you want to evaluate. The available workflows and active prompt versions come from the evaluation service.</p>
          </div>
        </div>
        <div v-if="notice" class="alert" role="alert"><p>{{ notice }}</p></div>
        <fieldset class="choice-list" style="border:0; padding:0; margin:0">
          <legend class="section-label">Supported workflows</legend>
          <label v-for="workflow in workflows" :key="workflow.workflow_key" class="choice-option">
            <input v-model="selectedWorkflowKey" type="radio" name="workflow" :value="workflow.workflow_key">
            <span>
              <span class="choice-title">{{ workflow.name }}</span>
              <span class="choice-description">{{ workflow.description }}</span>
            </span>
            <span class="choice-meta">Prompt {{ workflow.prompt_version }}</span>
          </label>
        </fieldset>
        <div class="action-row">
          <span class="field-help">Choose one workflow for this evaluation.</span>
          <button class="button" :disabled="!selectedWorkflow" @click="moveTo(1)">Continue to models <span aria-hidden="true">→</span></button>
        </div>
      </section>

      <section v-else-if="step === 1" class="surface" aria-labelledby="models-title">
        <div class="surface-heading">
          <div>
            <h2 id="models-title">Select models</h2>
            <p>Choose one or more registered models. Each selection creates a separate execution; a failed run remains visible in the comparison.</p>
          </div>
        </div>
        <div v-if="notice" class="alert" role="alert"><p>{{ notice }}</p></div>
        <p class="section-label">Models available for {{ selectedWorkflow?.name }}</p>
        <fieldset class="model-list" style="border:0; padding:0; margin:0">
          <legend class="sr-only">Choose one or more models</legend>
          <label v-for="model in selectableModels" :key="model.model_key" class="model-option">
            <input type="checkbox" :checked="selectedModelKeys.includes(model.model_key)" @change="toggleModel(model.model_key)">
            <span>{{ model.display_name }}</span>
          </label>
        </fieldset>
        <p class="selected-count" aria-live="polite">{{ selectedModels.length + selectedOcrModels.length }} {{ (selectedModels.length + selectedOcrModels.length) === 1 ? 'selection' : 'selections' }} selected</p>
        <div v-if="selectionProblems.length" class="alert" role="alert">
          <p v-for="problem in selectionProblems" :key="problem">{{ problem }}</p>
        </div>
        <div class="action-row">
          <button class="text-button" @click="moveTo(0)">Back to workflow</button>
          <button class="button" :disabled="(selectedModels.length + selectedOcrModels.length) === 0" @click="moveTo(2)">Continue to scenario <span aria-hidden="true">→</span></button>
        </div>
      </section>

      <section v-else-if="step === 2" class="surface" aria-labelledby="scenario-title">
        <div class="surface-heading">
          <div>
            <h2 id="scenario-title">Prepare a scenario</h2>
            <p>{{ selectedWorkflow?.name }} · Provide a controlled case for each selected model.</p>
          </div>
        </div>
        <div v-if="notice" class="alert" role="alert"><p>{{ notice }}</p></div>
        <div v-if="scenarios.length === 0" class="empty-state">
          <span class="empty-state-icon" aria-hidden="true">i</span>
          <div>
            <strong>No curated scenarios are available</strong>
            <p>The evaluation service currently has no approved scenario entries. Use the caller-supplied case field below.</p>
          </div>
        </div>
        <div v-else class="empty-state">
          <span class="empty-state-icon" aria-hidden="true">i</span>
          <div>
            <strong>Scenario metadata is available</strong>
            <p>The service does not return scenario text, so enter the approved case content below.</p>
          </div>
        </div>
        <div class="flow-grid">
          <div class="flow-main">
            <p class="privacy-notice"><strong>Use synthetic or appropriately anonymised content only.</strong> This text is sent to the selected model providers, and execution results are persisted. Do not enter real client data or answer keys.</p>
            <label class="field-label-row" for="scenario-input">
              <span class="field-label">Scenario instructions <span class="field-help-inline">Optional when a document is attached</span></span>
              <span class="field-count" aria-live="polite">{{ scenarioLength.toLocaleString() }} / 20,000 characters</span>
            </label>
            <textarea
              id="scenario-input"
              class="scenario-input"
              :value="scenarioInput"
              aria-describedby="scenario-help"
              placeholder="Describe a synthetic case for the selected workflow…"
              @input="handleScenarioInput"
            />
            <div class="upload-section">
              <p class="field-label-row"><span class="field-label">Supporting documents</span><span class="field-count">Up to {{ uploadCapabilities.max_files }} files · {{ formatBytes(uploadCapabilities.max_file_bytes) }} each · {{ formatBytes(uploadCapabilities.max_total_bytes) }} total · PDFs up to {{ uploadCapabilities.max_pdf_pages }} pages</span></p>
              <div class="upload-dropzone" :class="{ 'is-dragging': dragActive }" @dragover.prevent="dragActive = true" @dragleave.prevent="dragActive = false" @drop.prevent="onDrop">
                <p>PDF, DOCX, JPEG, PNG, or WebP</p>
                <p class="field-help">File content is checked before secure upload. Use synthetic or appropriately anonymised documents.</p>
                <input ref="uploadInput" class="sr-only" type="file" multiple accept=".pdf,.docx,.jpg,.jpeg,.png,.webp,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,image/jpeg,image/png,image/webp" @change="(event) => { const target = event.target as HTMLInputElement; if (target.files) void addFiles(target.files); target.value = '' }">
                <button class="text-button upload-button" type="button" :disabled="uploads.length >= 3" @click="uploadInput?.click()">Choose files</button>
              </div>
              <ul v-if="uploads.length" class="upload-list" aria-label="Selected documents">
                <li v-for="(item, index) in uploads" :key="`${item.file.name}-${index}`">
                  <div><strong>{{ item.file.name }}</strong><span>{{ (item.file.size / (1024 * 1024)).toFixed(2) }} MB · {{ item.message || (item.status === 'uploaded' ? 'Uploaded and validated' : '') }}</span></div>
                  <button class="text-button" type="button" :disabled="item.status === 'uploading'" :aria-label="`Remove ${item.file.name}`" @click="removeFile(index)">Remove</button>
                </li>
              </ul>
              <div v-if="hasAttachments" class="route-summary" aria-live="polite">
                <strong>Document route</strong>
                <span v-for="message in documentRouteMessagesComputed" :key="message">{{ message }}</span>
                <span v-for="problem in selectionProblems" :key="problem">{{ problem }}</span>
              </div>
            </div>
            <p id="scenario-help" class="field-help">Each selected model receives an independent request, and selected models run in parallel (up to {{ EVALUATION_CONCURRENCY }} at a time) with actual elapsed time shown. A timed-out or failed request is never automatically repeated.</p>
          </div>
          <aside class="run-summary" aria-label="Evaluation summary">
            <h3>Run summary</h3>
            <div class="summary-line"><span>Workflow</span><strong>{{ selectedWorkflow?.name || '—' }}</strong></div>
            <div class="summary-line"><span>Models</span><strong>{{ executionPlans.length }} selected</strong></div>
            <div class="summary-line"><span>Input limit</span><strong>20,000 characters</strong></div>
            <div class="summary-line"><span>Data</span><strong>Synthetic or anonymised</strong></div>
          </aside>
        </div>
        <div class="action-row">
          <button class="text-button" @click="moveTo(1)">Back to models</button>
          <button class="button" :disabled="(!scenarioInput.trim() && !hasAttachments) || !executionPlans.length || selectionBlocked || uploads.some(item => item.status !== 'uploaded')" @click="runEvaluations">Run {{ executionPlans.length }} {{ executionPlans.length === 1 ? 'evaluation' : 'evaluations' }} <span aria-hidden="true">→</span></button>
        </div>
      </section>

      <section v-else-if="step === 3" class="surface" aria-labelledby="results-title">
        <div class="surface-heading">
          <div>
            <h2 id="results-title">Evaluation results</h2>
            <p>{{ selectedWorkflow?.name }} · Compare the returned runs, then inspect one structured response at a time.</p>
          </div>
          <span v-if="running" class="status-pill status-waiting" role="status">{{ pendingCount }} remaining</span>
        </div>

        <div v-if="running" class="alert alert-success" role="status" aria-live="polite">
          <strong>{{ inFlight }} of {{ executions.length }} selected models running</strong>
          <p>Elapsed time: {{ elapsedSeconds }} seconds. Selected models run in parallel (up to {{ EVALUATION_CONCURRENCY }} at a time); each appears as it finishes, and a slow or failed run does not block the others.</p>
        </div>

        <div class="comparison-grid" aria-label="Model run comparison">
          <article
            v-for="(item, index) in executions"
            :key="item.model.model_key"
            class="comparison-item"
            :class="[{ 'is-selected': activeExecutionIndex === index }, statusClass(item) === 'status-failed' ? (item.outcomeUnknown ? 'is-unknown' : 'is-failed') : '']"
          >
            <button class="comparison-select" :aria-pressed="activeExecutionIndex === index" :disabled="running" @click="selectExecution(index)">
              <strong>{{ item.label }}</strong>
              <span class="status-pill" :class="statusClass(item)">{{ statusLabel(item) }}</span>
            </button>
            <p class="comparison-summary" :class="{ empty: !item.response?.result?.summary }">
              {{ item.response?.result?.summary || item.response?.error?.failure_reason || item.requestError?.message || (item.outcomeUnknown ? 'Outcome is unknown; do not retry automatically.' : item.response?.error?.message || 'Waiting for this run.') }}
            </p>
          </article>
        </div>

        <div v-if="activeExecution" class="result-detail">
          <div class="result-header">
            <div>
              <h3>{{ activeExecution.label }}</h3>
              <p class="result-subtitle">{{ selectedWorkflow?.name }} <span v-if="activeExecution.response">· Execution {{ activeExecution.response.execution_id }}</span></p>
            </div>
            <span class="status-pill" :class="statusClass(activeExecution)">{{ statusLabel(activeExecution) }}</span>
          </div>

          <div class="metrics" aria-label="Execution metadata">
            <div class="metric"><span>Prompt version</span><strong>{{ activeExecution.response?.prompt_version || selectedWorkflow?.prompt_version || 'Not reported' }}</strong></div>
            <div class="metric"><span>Latency</span><strong>{{ formatMetric(activeExecution.response?.latency_ms, ' ms') }}</strong></div>
            <div class="metric"><span>Input tokens</span><strong>{{ formatMetric(activeExecution.response?.input_tokens) }}</strong></div>
            <div class="metric"><span>Output tokens</span><strong>{{ formatMetric(activeExecution.response?.output_tokens) }}</strong></div>
          </div>

          <div v-if="ocrStageDetail" class="alert" :class="activeExecution.response?.status === 'succeeded' ? 'alert-success' : ''" role="status">
            <strong>OCR-first pipeline: {{ modelDisplay(ocrStageDetail.ocrKey) }} → {{ modelDisplay(ocrStageDetail.evaluatorKey) }}</strong>
            <p>
              Stage 1 · OCR extraction — {{ modelDisplay(ocrStageDetail.ocrKey) }}:
              <template v-if="ocrStageDetail.ocrStatus === 'succeeded'">succeeded.</template>
              <template v-else-if="ocrStageDetail.ocrStatus === 'failed'">failed ({{ ocrStageDetail.ocrFailure }}).</template>
              <template v-else>not started.</template>
            </p>
            <p>
              Stage 2 · Structured evaluation — {{ modelDisplay(ocrStageDetail.evaluatorKey) }}:
              <template v-if="ocrStageDetail.evalStatus === 'succeeded'">succeeded.</template>
              <template v-else-if="ocrStageDetail.evalStatus === 'failed'">failed ({{ ocrStageDetail.evalFailure }}).</template>
              <template v-else>not started — the OCR stage did not complete.</template>
            </p>
            <p v-if="activeExecution.response?.status === 'succeeded'">The structured result is based on machine-extracted OCR text, not direct visual verification of the image.</p>
          </div>

          <details v-if="activeExecution.response" class="execution-details">
            <summary>Execution details</summary>
            <p>Created {{ formatDate(activeExecution.response.created_at) }}. Provider and provider model identifiers are available here for traceability.</p>
            <p>Execution ID: {{ activeExecution.response.execution_id }}</p>
          </details>

          <div v-if="activeExecution.requestError" class="alert" role="alert">
            <strong>{{ requestErrorTitle(activeExecution) }}</strong>
            <p>{{ activeExecution.requestError.message }}</p>
            <p v-if="activeExecution.outcomeUnknown">The request may have completed. It was not retried. Start another run only after reviewing this warning.</p>
          </div>

          <div v-else-if="activeExecution.response?.status === 'failed'" class="alert" role="alert">
            <strong>The model attempt failed</strong>
            <p>{{ activeExecution.response.error?.message || 'The service returned a failed execution.' }}</p>
            <p v-if="activeExecution.response.error?.failure_reason">Reason: {{ activeExecution.response.error.failure_reason }}</p>
          </div>

          <template v-if="activeExecution.response?.status === 'succeeded' && activeExecution.response.result">
            <p class="review-reminder">Model output is experimental evidence for evaluation. It is not legal advice or a decision; qualified human review is required.</p>
            <section class="result-section">
              <h4>Summary</h4>
              <p>{{ activeExecution.response.result.summary || 'No summary returned.' }}</p>
            </section>

            <section class="result-section">
              <h4>Established facts</h4>
              <EvidenceList :items="activeExecution.response.result.established_facts" />
            </section>
            <section class="result-section">
              <h4>Inferences</h4>
              <EvidenceList :items="activeExecution.response.result.inferences" />
            </section>
            <section v-for="section in resultSections" :key="section.key" class="result-section">
              <h4>{{ section.title }}</h4>
              <ul v-if="section.items.length" class="plain-list">
                <li v-for="(entry, index) in section.items" :key="`${section.key}-${index}`" class="evidence-fact">{{ entry }}</li>
              </ul>
              <p v-else class="empty-list">No items returned.</p>
            </section>
            <section class="result-section">
              <h4>Next question</h4>
              <p>{{ activeExecution.response.result.next_question || 'No question returned.' }}</p>
            </section>
          </template>
          <div v-else-if="!activeExecution.response && !activeExecution.requestError" class="loading-line" role="status"><span class="spinner" aria-hidden="true" />Waiting for this model…</div>
        </div>

        <div class="action-row">
          <button class="text-button" :disabled="running" @click="moveTo(2)">Back to scenario</button>
          <button class="button" :disabled="running || !activeExecution?.response" @click="moveTo(4)">Review this run <span aria-hidden="true">→</span></button>
        </div>
      </section>

      <section v-else class="surface" aria-labelledby="feedback-title">
        <div class="surface-heading">
          <div>
            <h2 id="feedback-title">Rate this response</h2>
            <p>Feedback is tied to the selected persisted execution. The service accepts one submission per browser session and execution.</p>
          </div>
        </div>

        <div v-if="feedbackReceipt" class="receipt" role="status" aria-live="polite">
          <h3>Feedback saved</h3>
          <p>Receipt {{ feedbackReceipt }} is linked to execution {{ activeExecution?.response?.execution_id }}.</p>
        </div>
        <div v-if="feedbackError" class="alert" role="alert">
          <strong>{{ feedbackError.includes('already submitted') ? 'Already submitted' : 'Feedback could not be saved' }}</strong>
          <p>{{ feedbackError }}</p>
        </div>
        <div v-if="activeExecution?.response" class="context-panel" style="margin-bottom:20px">
          <h3>Review target</h3>
          <p>{{ activeExecution.label }} · {{ selectedWorkflow?.name }}</p>
          <p>Execution ID: {{ activeExecution.response.execution_id }}</p>
          <span class="status-pill" :class="statusClass(activeExecution)">{{ statusLabel(activeExecution) }}</span>
        </div>
        <div v-else class="alert" role="alert"><strong>This request has no persisted execution to review.</strong><p>Feedback is available only for an execution returned by the service. Review another saved run.</p></div>

        <form v-if="activeExecution?.response" @submit.prevent="submitFeedback">
          <fieldset style="border:0; padding:0; margin:0">
            <legend class="field-label">Overall rating <span class="field-help">Choose from 1 to 5</span></legend>
            <div class="rating-group" role="radiogroup" aria-label="Overall rating from 1 to 5">
              <label v-for="rating in [1, 2, 3, 4, 5]" :key="rating" class="rating-option">
                <input v-model="feedbackRating" type="radio" name="rating" :value="rating" :aria-label="`${rating} out of 5`">
                <span>{{ rating }}</span>
              </label>
            </div>
          </fieldset>
          <fieldset style="border:0; padding:0; margin:0">
            <legend class="field-label">What are you reviewing?</legend>
            <div class="category-grid">
              <label v-for="option in feedbackOptions" :key="option.key" class="category-option">
                <input v-model="feedbackCategories" type="checkbox" :value="option.key">
                {{ option.label }}
              </label>
            </div>
          </fieldset>
          <label class="field-label-row" for="feedback-comment"><span class="field-label">Written feedback <span class="field-help">Optional · up to 3,000 characters</span></span><span class="field-count">{{ Array.from(writtenFeedback).length.toLocaleString() }} / 3,000</span></label>
          <textarea id="feedback-comment" v-model="writtenFeedback" class="feedback-input" maxlength="3000" placeholder="Share an observation that explains your rating…" />
          <p class="field-help">Do not include names, email addresses, or other direct identifiers.</p>
          <div class="action-row">
            <button class="text-button" type="button" @click="moveTo(3)">Back to results</button>
            <button class="button" type="submit" :disabled="submittingFeedback || !!feedbackReceipt || !feedbackRating || !feedbackCategories.length">
              {{ submittingFeedback ? 'Saving feedback…' : feedbackReceipt ? 'Feedback saved' : 'Submit feedback' }}
            </button>
          </div>
        </form>
      </section>

      <footer class="page-footer">Internal model-evaluation demonstration · Use synthetic or appropriately anonymised scenarios · Human review required</footer>
    </main>
  </div>
</template>
