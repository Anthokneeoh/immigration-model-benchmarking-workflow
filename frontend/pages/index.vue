<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { ExecutionResponse, ExecutionView, FeedbackCategory, ModelOption, Scenario, Workflow } from '~/types/workbench'

useHead({
  title: 'Immigration AI Evaluation Workbench',
  meta: [
    { name: 'description', content: 'Evaluation workbench for controlled, human-reviewed immigration AI workflows.' },
    { name: 'robots', content: 'noindex, nofollow' },
  ],
})

const steps = ['Workflow', 'Models', 'Scenario', 'Results', 'Feedback']
const step = ref(0)
const loading = ref(true)
const loadError = ref('')
const workflows = ref<Workflow[]>([])
const models = ref<ModelOption[]>([])
const scenarios = ref<Scenario[]>([])
const selectedWorkflowKey = ref('')
const selectedModelKeys = ref<string[]>([])
const scenarioInput = ref('')
const executions = ref<ExecutionView[]>([])
const activeExecutionIndex = ref(0)
const running = ref(false)
const runningModelKey = ref('')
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
const selectedModels = computed(() => models.value.filter(item => selectedModelKeys.value.includes(item.model_key)))
const availableModels = computed(() => models.value.filter(item => !selectedWorkflow.value || item.workflows.includes(selectedWorkflow.value.workflow_key)))
const activeExecution = computed(() => executions.value[activeExecutionIndex.value])
const runningModel = computed(() => models.value.find(item => item.model_key === runningModelKey.value))
const pendingCount = computed(() => executions.value.filter(item => !item.response && !item.requestError).length)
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
    const [workflowResult, modelResult, scenarioResult] = await Promise.all([
      $fetch<{ items: Workflow[] }>('/api/workflows'),
      $fetch<{ items: ModelOption[] }>('/api/models'),
      $fetch<Scenario[]>('/api/scenarios'),
    ])
    workflows.value = workflowResult.items
    models.value = modelResult.items
    scenarios.value = scenarioResult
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
  if (next === 0 || (next === 1 && selectedWorkflow.value) || (next === 2 && selectedWorkflow.value && selectedModels.value.length) || (next === 3 && canGoResults.value) || (next === 4 && activeExecution.value?.response)) {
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
  if (!selectedWorkflow.value || !selectedModels.value.length || !scenarioInput.value.trim() || running.value) return
  executions.value = selectedModels.value.map(model => ({ model, elapsedMs: 0, outcomeUnknown: false }))
  activeExecutionIndex.value = 0
  feedbackReceipt.value = ''
  feedbackError.value = ''
  running.value = true
  step.value = 3
  notice.value = ''
  startedAt.value = Date.now()
  elapsedNow.value = startedAt.value
  timer = setInterval(() => { elapsedNow.value = Date.now() }, 250)

  for (const [index, model] of selectedModels.value.entries()) {
    runningModelKey.value = model.model_key
    const runStarted = Date.now()
    try {
      const response = await $fetch<ExecutionResponse>('/api/executions', {
        method: 'POST',
        body: {
          workflow_key: selectedWorkflow.value.workflow_key,
          model_key: model.model_key,
          scenario_input: scenarioInput.value.trim(),
        },
      })
      executions.value[index] = { model, response, elapsedMs: Date.now() - runStarted, outcomeUnknown: false }
    } catch (error) {
      const failure = error as { data?: { error?: { code?: string; message?: string } }; statusCode?: number }
      const data = failure.data?.error
      const unknown = data?.code === 'execution_outcome_unknown' || failure.statusCode === 504
      executions.value[index] = {
        model,
        requestError: {
          code: data?.code || (unknown ? 'execution_outcome_unknown' : 'request_failed'),
          message: data?.message || errorMessage(error, 'The execution request did not complete.'),
        },
        elapsedMs: Date.now() - runStarted,
        outcomeUnknown: unknown,
      }
    }
  }

  running.value = false
  runningModelKey.value = ''
  if (timer) clearInterval(timer)
  step.value = 3
}

function statusLabel(item: ExecutionView) {
  if (!item.response && !item.requestError) return running.value && item.model.model_key === runningModelKey.value ? 'Running' : 'Waiting'
  if (item.outcomeUnknown) return 'Outcome unknown'
  if (item.requestError) return 'Request failed'
  return item.response?.status === 'succeeded' ? 'Succeeded' : 'Failed'
}

function statusClass(item: ExecutionView) {
  if (!item.response && !item.requestError) return 'status-waiting'
  if (item.outcomeUnknown || item.requestError || item.response?.status === 'failed') return 'status-failed'
  return ''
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
          <label v-for="model in availableModels" :key="model.model_key" class="model-option">
            <input type="checkbox" :checked="selectedModelKeys.includes(model.model_key)" @change="toggleModel(model.model_key)">
            <span>{{ model.display_name }}</span>
          </label>
        </fieldset>
        <p class="selected-count" aria-live="polite">{{ selectedModels.length }} {{ selectedModels.length === 1 ? 'model' : 'models' }} selected</p>
        <div class="action-row">
          <button class="text-button" @click="moveTo(0)">Back to workflow</button>
          <button class="button" :disabled="selectedModels.length === 0" @click="moveTo(2)">Continue to scenario <span aria-hidden="true">→</span></button>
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
              <span class="field-label">Scenario input</span>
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
            <p id="scenario-help" class="field-help">Each selected model receives an independent request. Requests run one at a time, with actual elapsed time shown. A timed-out request is never automatically repeated.</p>
          </div>
          <aside class="run-summary" aria-label="Evaluation summary">
            <h3>Run summary</h3>
            <div class="summary-line"><span>Workflow</span><strong>{{ selectedWorkflow?.name || '—' }}</strong></div>
            <div class="summary-line"><span>Models</span><strong>{{ selectedModels.length }} selected</strong></div>
            <div class="summary-line"><span>Input limit</span><strong>20,000 characters</strong></div>
            <div class="summary-line"><span>Data</span><strong>Synthetic or anonymised</strong></div>
          </aside>
        </div>
        <div class="action-row">
          <button class="text-button" @click="moveTo(1)">Back to models</button>
          <button class="button" :disabled="!scenarioInput.trim() || !selectedModels.length" @click="runEvaluations">Run {{ selectedModels.length }} {{ selectedModels.length === 1 ? 'evaluation' : 'evaluations' }} <span aria-hidden="true">→</span></button>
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
          <strong>{{ runningModel?.display_name || 'Model' }} is running</strong>
          <p>Elapsed time: {{ elapsedSeconds }} seconds. No progress estimate is shown. Requests run one at a time.</p>
        </div>

        <div class="comparison-grid" aria-label="Model run comparison">
          <article
            v-for="(item, index) in executions"
            :key="item.model.model_key"
            class="comparison-item"
            :class="[{ 'is-selected': activeExecutionIndex === index }, statusClass(item) === 'status-failed' ? (item.outcomeUnknown ? 'is-unknown' : 'is-failed') : '']"
          >
            <button class="comparison-select" :aria-pressed="activeExecutionIndex === index" :disabled="running" @click="selectExecution(index)">
              <strong>{{ item.model.display_name }}</strong>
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
              <h3>{{ activeExecution.model.display_name }}</h3>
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

          <details v-if="activeExecution.response" class="execution-details">
            <summary>Execution details</summary>
            <p>Created {{ formatDate(activeExecution.response.created_at) }}. Provider and provider model identifiers are available here for traceability.</p>
            <p>Execution ID: {{ activeExecution.response.execution_id }}</p>
          </details>

          <div v-if="activeExecution.requestError" class="alert" role="alert">
            <strong>{{ activeExecution.outcomeUnknown ? 'Execution outcome unknown' : 'Request failed' }}</strong>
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
          <p>{{ activeExecution.model.display_name }} · {{ selectedWorkflow?.name }}</p>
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
