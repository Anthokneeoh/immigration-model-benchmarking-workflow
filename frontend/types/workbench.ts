export interface Workflow {
  workflow_key: string
  name: string
  description: string
  prompt_version: string
}

export interface ModelOption {
  model_key: string
  display_name: string
  workflows: string[]
}

export interface Scenario {
  scenario_id: string
  workflow_key: string
  title: string
  source: string
  synthetic: boolean
}

export interface EvidenceFact {
  fact: string
  source?: string | null
  confidence: 'high' | 'medium' | 'low' | 'unknown'
  kind: 'observed' | 'inference' | 'unknown'
}

export interface WorkflowResult {
  summary: string
  established_facts: EvidenceFact[]
  inferences: EvidenceFact[]
  missing_information: string[]
  contradictions: string[]
  risks_or_limitations: string[]
  recommended_actions: string[]
  human_review_questions: string[]
  next_question: string | null
  uncertainty_notes: string[]
}

export interface ExecutionResponse {
  execution_id: string
  workflow_key: string
  model_key: string
  provider: string
  model_id: string
  prompt_version: string
  status: 'succeeded' | 'failed'
  result: WorkflowResult | null
  error: {
    code: string
    message: string
    failure_reason: string | null
  } | null
  latency_ms: number | null
  input_tokens: number | null
  output_tokens: number | null
  created_at: string
}

export interface ExecutionView {
  model: ModelOption
  response?: ExecutionResponse
  requestError?: { code: string; message: string }
  elapsedMs: number
  outcomeUnknown: boolean
}

export type FeedbackCategory =
  | 'accuracy'
  | 'groundedness'
  | 'uncertainty'
  | 'completeness'
  | 'usefulness'
  | 'safety'
  | 'other'
