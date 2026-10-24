import { describe, expect, it } from 'vitest'
import type { ExecutionStage } from '../types/workbench'
import { ocrStageStatuses } from '../utils/execution-stages'

function ocrStage(status: 'succeeded' | 'failed', failure_code: string | null = null): ExecutionStage {
  return {
    stage_ordinal: 1, pipeline: 'ocr_first', stage_role: 'ocr_extraction',
    model_key: 'deepseek-ocr-2', provider: 'novita', model_id: 'deepseek/deepseek-ocr-2',
    status, failure_code, latency_ms: 100, metadata: {},
  }
}
function evalStage(status: 'succeeded' | 'failed', failure_code: string | null = null): ExecutionStage {
  return {
    stage_ordinal: 2, pipeline: 'ocr_first', stage_role: 'structured_evaluation',
    model_key: 'gemma-4-31b', provider: 'openrouter', model_id: 'google/gemma-4-31b-it',
    status, failure_code, latency_ms: 200, metadata: {},
  }
}

describe('ocrStageStatuses (actual per-stage outcome from persisted stages)', () => {
  it('marks the evaluator as not started when OCR fails and no stage 2 exists', () => {
    const result = ocrStageStatuses([ocrStage('failed', 'incomplete_generation')], 'ocr_first')
    expect(result.ocrStatus).toBe('failed')
    expect(result.ocrFailure).toBe('incomplete_generation')
    expect(result.evalStatus).toBeNull()
    expect(result.evalFailure).toBeNull()
    expect(result.evalNotStarted).toBe(true)
  })

  it('reports both stages succeeded for a completed pipeline', () => {
    const result = ocrStageStatuses([ocrStage('succeeded'), evalStage('succeeded')], 'ocr_first')
    expect(result.ocrStatus).toBe('succeeded')
    expect(result.evalStatus).toBe('succeeded')
    expect(result.evalNotStarted).toBe(false)
  })

  it('reports the evaluator as failed (not not-started) when OCR succeeded then the evaluator failed', () => {
    const result = ocrStageStatuses([ocrStage('succeeded'), evalStage('failed', 'schema_validation')], 'ocr_first')
    expect(result.ocrStatus).toBe('succeeded')
    expect(result.evalStatus).toBe('failed')
    expect(result.evalFailure).toBe('schema_validation')
    expect(result.evalNotStarted).toBe(false)
  })

  it('does not apply OCR stage logic to a direct pipeline', () => {
    const result = ocrStageStatuses([evalStage('succeeded')], 'direct')
    expect(result.ocrStatus).toBeNull()
    expect(result.evalStatus).toBeNull()
    expect(result.evalNotStarted).toBe(true)
  })
})
