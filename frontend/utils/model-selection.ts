export interface OcrPipelineCapability {
  ocr_models: string[]
  evaluators: string[]
}

export function allowedModelKeys(
  directModels: Record<string, string[]> | undefined,
  ocrPipelines: Record<string, OcrPipelineCapability> | undefined,
  workflowKey: string,
): string[] {
  const direct = directModels?.[workflowKey] ?? []
  const ocr = ocrPipelines?.[workflowKey]?.ocr_models ?? []
  return [...new Set([...direct, ...ocr])]
}

export function pruneModelKeys(selected: readonly string[], allowed: readonly string[]): string[] {
  const allowedSet = new Set(allowed)
  return selected.filter(key => allowedSet.has(key))
}

export interface SelectableModelLike {
  model_key: string
  display_name: string
  role?: 'structured' | 'ocr'
}

export function resolveWorkflowModels<T extends SelectableModelLike>(
  models: readonly T[],
  directModels: Record<string, string[]> | undefined,
  ocrPipelines: Record<string, OcrPipelineCapability> | undefined,
  workflowKey: string,
): { direct: T[]; ocr: T[] } {
  const directKeys = directModels?.[workflowKey] ?? []
  const ocrKeys = ocrPipelines?.[workflowKey]?.ocr_models ?? []
  const ocrSet = new Set(ocrKeys)
  return {
    direct: models.filter(model => directKeys.includes(model.model_key) && !ocrSet.has(model.model_key)),
    ocr: models.filter(model => ocrSet.has(model.model_key)),
  }
}

export function combinedSelectableModels<T extends SelectableModelLike>(
  models: readonly T[],
  directModels: Record<string, string[]> | undefined,
  ocrPipelines: Record<string, OcrPipelineCapability> | undefined,
  workflowKey: string,
): T[] {
  const { direct, ocr } = resolveWorkflowModels(models, directModels, ocrPipelines, workflowKey)
  return [...direct, ...ocr]
}

// The OCR-first strategy's structured evaluator is fixed server-side; the
// capability contract exposes it so the UI can label the pipeline without
// presenting it as a user-selectable model.
export function ocrPipelineEvaluatorKey(
  ocrPipelines: Record<string, OcrPipelineCapability> | undefined,
  workflowKey: string,
): string {
  return ocrPipelines?.[workflowKey]?.evaluators?.[0] ?? ''
}

// Concise, strategy-determined upload-route messages for Documentation
// Intelligence. Derived from the selected strategy, never from file-type
// compatibility alone.
export function documentRouteMessages<T extends SelectableModelLike>(args: {
  hasAttachments: boolean
  workflowKey: string
  direct: readonly T[]
  ocr: readonly T[]
  evaluatorName: string
}): string[] {
  const { hasAttachments, workflowKey, direct, ocr, evaluatorName } = args
  if (!hasAttachments || workflowKey !== 'documentation_intelligence') return []
  const messages: string[] = []
  if (direct.length) messages.push(`This document will be evaluated directly by ${direct.map(model => model.display_name).join(', ')}.`)
  if (ocr.length) messages.push(`This document will be processed by ${ocr.map(model => model.display_name).join(', ')}, then evaluated by ${evaluatorName}.`)
  return messages
}
