import { describe, expect, it } from 'vitest'
import { allowedModelKeys, pruneModelKeys, resolveWorkflowModels, combinedSelectableModels, ocrPipelineEvaluatorKey, documentRouteMessages } from '../utils/model-selection'

const directModels = {
  documentation_intelligence: ['gemma-4-31b'],
  case_intake: ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'gemma-4-31b'],
  case_intelligence: ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'gemma-4-31b'],
}
const ocrPipelines = {
  documentation_intelligence: { ocr_models: ['deepseek-ocr-2'], evaluators: ['gemma-4-31b'] },
  case_intake: { ocr_models: [], evaluators: [] },
  case_intelligence: { ocr_models: [], evaluators: [] },
}

describe('workflow-aware model selection', () => {
  it('offers exactly Gemma and the OCR pipeline for Documentation Intelligence', () => {
    expect(allowedModelKeys(directModels, ocrPipelines, 'documentation_intelligence'))
      .toEqual(['gemma-4-31b', 'deepseek-ocr-2'])
  })

  it('offers the eight structured models for other workflows and no OCR model', () => {
    const keys = allowedModelKeys(directModels, ocrPipelines, 'case_intake')
    expect(keys).toHaveLength(8)
    expect(keys).not.toContain('deepseek-ocr-2')
  })

  it('prunes selections that do not belong to the new workflow', () => {
    expect(pruneModelKeys(['gemma-4-31b', 'deepseek-ocr-2'], allowedModelKeys(directModels, ocrPipelines, 'case_intake')))
      .toEqual(['gemma-4-31b'])
    expect(pruneModelKeys(['a', 'gemma-4-31b'], allowedModelKeys(directModels, ocrPipelines, 'documentation_intelligence')))
      .toEqual(['gemma-4-31b'])
  })
})


describe('rendered document strategies from live capability shape', () => {
  const liveCapabilities = {
    direct_models: { documentation_intelligence: ['gemma-4-31b'] },
    ocr_pipelines: {
      documentation_intelligence: { ocr_models: ['deepseek-ocr-2'], evaluators: ['gemma-4-31b'] },
    },
  }
  // Intentionally omits `role` to prove selection is capability-driven, not role-driven.
  const liveModels = [
    { model_key: 'gemma-4-31b', display_name: 'Gemma 4 31B' },
    { model_key: 'deepseek-ocr-2', display_name: 'DeepSeek OCR 2' },
    { model_key: 'mimo-v2-6-flash', display_name: 'Xiaomi MiMo-V2.6-Flash' },
  ]

  it('renders Gemma and the OCR-first strategy for Documentation Intelligence', () => {
    const resolved = resolveWorkflowModels(
      liveModels,
      liveCapabilities.direct_models,
      liveCapabilities.ocr_pipelines,
      'documentation_intelligence',
    )
    expect(resolved.direct.map(model => model.display_name)).toEqual(['Gemma 4 31B'])
    expect(resolved.ocr.map(model => model.display_name)).toEqual(['DeepSeek OCR 2'])
  })

  it('does not expose OCR for workflows without an OCR pipeline', () => {
    const resolved = resolveWorkflowModels(
      liveModels,
      { case_intake: ['gemma-4-31b', 'mimo-v2-6-flash'] },
      { case_intake: { ocr_models: [], evaluators: [] } },
      'case_intake',
    )
    expect(new Set(resolved.direct.map(model => model.model_key))).toEqual(new Set(['gemma-4-31b', 'mimo-v2-6-flash']))
    expect(resolved.ocr).toEqual([])
  })
})

describe('OCR-first fixed evaluator mapping and combined selectable list', () => {
  const liveCapabilities = {
    direct_models: { documentation_intelligence: ['gemma-4-31b'] },
    ocr_pipelines: {
      documentation_intelligence: { ocr_models: ['deepseek-ocr-2'], evaluators: ['gemma-4-31b'] },
    },
  }
  const liveModels = [
    { model_key: 'gemma-4-31b', display_name: 'Gemma 4 31B' },
    { model_key: 'deepseek-ocr-2', display_name: 'DeepSeek OCR 2' },
  ]

  it('renders exactly the two document strategies as one selectable list', () => {
    const list = combinedSelectableModels(
      liveModels,
      liveCapabilities.direct_models,
      liveCapabilities.ocr_pipelines,
      'documentation_intelligence',
    )
    expect(list.map(model => model.display_name)).toEqual(['Gemma 4 31B', 'DeepSeek OCR 2'])
  })

  it('resolves the fixed OCR evaluator to Gemma from the capability contract, not the user', () => {
    expect(ocrPipelineEvaluatorKey(liveCapabilities.ocr_pipelines, 'documentation_intelligence')).toBe('gemma-4-31b')
    expect(ocrPipelineEvaluatorKey(liveCapabilities.ocr_pipelines, 'case_intake')).toBe('')
    expect(ocrPipelineEvaluatorKey(liveCapabilities.ocr_pipelines, 'case_intelligence')).toBe('')
  })
})

describe('upload route message reflects the selected strategy', () => {
  const gemma = { model_key: 'gemma-4-31b', display_name: 'Gemma 4 31B' }
  const ocr = { model_key: 'deepseek-ocr-2', display_name: 'DeepSeek OCR 2' }

  it('says direct evaluation when Gemma is selected', () => {
    expect(documentRouteMessages({ hasAttachments: true, workflowKey: 'documentation_intelligence', direct: [gemma], ocr: [], evaluatorName: 'Gemma 4 31B' }))
      .toEqual(['This document will be evaluated directly by Gemma 4 31B.'])
  })

  it('says OCR-first when DeepSeek OCR 2 is selected', () => {
    expect(documentRouteMessages({ hasAttachments: true, workflowKey: 'documentation_intelligence', direct: [], ocr: [ocr], evaluatorName: 'Gemma 4 31B' }))
      .toEqual(['This document will be processed by DeepSeek OCR 2, then evaluated by Gemma 4 31B.'])
  })

  it('lists both strategies when both are selected', () => {
    expect(documentRouteMessages({ hasAttachments: true, workflowKey: 'documentation_intelligence', direct: [gemma], ocr: [ocr], evaluatorName: 'Gemma 4 31B' }))
      .toEqual([
        'This document will be evaluated directly by Gemma 4 31B.',
        'This document will be processed by DeepSeek OCR 2, then evaluated by Gemma 4 31B.',
      ])
  })

  it('is empty for non-documentation workflows or when there is no attachment', () => {
    expect(documentRouteMessages({ hasAttachments: true, workflowKey: 'case_intake', direct: [gemma], ocr: [], evaluatorName: '' })).toEqual([])
    expect(documentRouteMessages({ hasAttachments: false, workflowKey: 'documentation_intelligence', direct: [gemma], ocr: [], evaluatorName: '' })).toEqual([])
  })
})
