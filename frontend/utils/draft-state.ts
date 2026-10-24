export interface ExecutionOutcomeLike {
  response?: { status: 'succeeded' | 'failed' }
  requestError?: unknown
  outcomeUnknown?: boolean
}

/**
 * Clear the evaluation draft only when every model/pipeline in the batch
 * completed successfully. Failed or unresolved executions keep the user's
 * inputs so they can be corrected and retried.
 */
export function shouldClearEvaluationDraft(executions: ExecutionOutcomeLike[]): boolean {
  return executions.length > 0 && executions.every(execution =>
    execution.response?.status === 'succeeded' && !execution.requestError && !execution.outcomeUnknown,
  )
}
