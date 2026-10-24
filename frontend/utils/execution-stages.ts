import type { ExecutionStage } from '~/types/workbench'

export interface OcrStageStatuses {
  ocrStatus: 'succeeded' | 'failed' | null
  ocrFailure: string | null
  evalStatus: 'succeeded' | 'failed' | null
  evalFailure: string | null
  evalNotStarted: boolean
}

/**
 * Derive the actual per-stage outcome of an OCR-first execution from the
 * PERSISTED stages only. A stage with no persisted record is reported as not
 * started — it is never treated as a model that ran or as a fabricated failure.
 */
export function ocrStageStatuses(stages: ExecutionStage[] | undefined, pipeline: string | undefined): OcrStageStatuses {
  if (pipeline !== 'ocr_first' || !stages) {
    return { ocrStatus: null, ocrFailure: null, evalStatus: null, evalFailure: null, evalNotStarted: true }
  }
  const ocr = stages.find(stage => stage.stage_role === 'ocr_extraction')
  const evalStage = stages.find(stage => stage.stage_role === 'structured_evaluation')
  return {
    ocrStatus: ocr?.status ?? null,
    ocrFailure: ocr?.failure_code ?? null,
    evalStatus: evalStage?.status ?? null,
    evalFailure: evalStage?.failure_code ?? null,
    evalNotStarted: !evalStage,
  }
}
