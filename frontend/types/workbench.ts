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
  modalities?: string[]
  document_routes?: string[]
  role?: 'structured' | 'ocr'
  capability_note?: string | null
}

export interface UploadCapabilities {
  limits: { max_file_bytes: number; max_files: number; max_total_bytes: number; max_pdf_pages: number }
  routes: Record<string, Record<string, string[]>>
  direct_models?: Record<string, string[]>
  ocr_pipelines?: Record<string, { ocr_models: string[]; evaluators: string[] }>
}

export interface UploadedAttachmentResponse {
  attachment_ref: string
  attachment_id: string
  filename: string
  content_type: string
  file_kind: 'pdf' | 'docx' | 'image'
  original_size_bytes: number
  stored_size_bytes: number
  bytes_saved: number
  optimization_status: 'optimized' | 'unchanged_original' | 'not_applicable'
  optimization_method: string
  status: 'uploading' | 'ready' | 'failed' | 'orphaned_remote' | 'expired'
  expires_at: string
  timings_ms?: Record<string, number>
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

export interface ExecutionStage {
  stage_ordinal: number
  pipeline: 'direct' | 'ocr_first'
  stage_role: 'ocr_extraction' | 'structured_evaluation'
  model_key: string
  provider: string
  model_id: string
  status: 'succeeded' | 'failed'
  failure_code: string | null
  latency_ms: number | null
  metadata: Record<string, unknown>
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
  pipeline?: 'direct' | 'ocr_first'
  extraction_model_key?: string | null
  extraction_model_id?: string | null
  extraction_provider?: string | null
  extraction_latency_ms?: number | null
  stages?: ExecutionStage[]
  latency_ms: number | null
  input_tokens: number | null
  output_tokens: number | null
  created_at: string
}

export interface ExecutionView {
  model: ModelOption
  label: string
  ocrModelKey?: string
  evaluatorModelKey?: string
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
