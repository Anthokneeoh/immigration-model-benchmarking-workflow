export type UploadStatus = 'checking' | 'uploading' | 'uploaded' | 'error'

export interface UploadStateItem {
  status: UploadStatus
  message: string
  ref?: string
}

/**
 * Replace an upload list entry so Vue's array proxy observes the change.
 * Mutating a raw object after pushing it into a reactive array does not
 * invalidate templates or computed values.
 */
export function patchUpload<T extends UploadStateItem>(list: T[], index: number, patch: Partial<T>): void {
  const current = list[index]
  if (!current) return
  list[index] = { ...current, ...patch }
}

export interface ParsedUploadResponse {
  reference: string
  optimized: boolean
  bytesSaved: number
  timingsTotalMs?: number
}

/**
 * Validate the backend upload contract before the UI marks a file as usable.
 * A successful HTTP status alone is not enough: the reference and ready state
 * must be present, otherwise evaluation could be enabled without an attachment.
 */
export function readUploadResponse(payload: unknown): ParsedUploadResponse {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new Error('The upload service returned an unexpected response.')
  }
  const record = payload as Record<string, unknown>
  const reference = record.attachment_ref
  if (typeof reference !== 'string' || reference.length < 32 || reference.length > 100) {
    throw new Error('The upload service did not return a usable attachment reference.')
  }
  if (record.status !== 'ready') {
    throw new Error('The uploaded file is not ready for evaluation. Please try again.')
  }
  const bytesSaved = typeof record.bytes_saved === 'number' && Number.isFinite(record.bytes_saved) && record.bytes_saved > 0
    ? record.bytes_saved
    : 0
  const timings = record.timings_ms
  const timingsTotalMs = timings && typeof timings === 'object' && typeof (timings as Record<string, unknown>).total === 'number'
    ? (timings as Record<string, unknown>).total as number
    : undefined
  return {
    reference,
    optimized: record.optimization_status === 'optimized' && bytesSaved > 0,
    bytesSaved,
    timingsTotalMs,
  }
}
