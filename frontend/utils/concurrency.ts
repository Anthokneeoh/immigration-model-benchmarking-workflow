export interface ConcurrencyResult<T> {
  index: number
  value: T | undefined
  error: unknown
}

/**
 * Run async tasks with a bounded number of concurrent in-flight operations.
 *
 * - At most `limit` tasks run at the same time (never unbounded fan-out).
 * - `results` is returned in the ORIGINAL input order, regardless of completion
 *   order, so a UI can update per-item slots as each finishes.
 * - A task that throws is isolated: its result records the error and its
 *   siblings continue (no cross-cancellation).
 * - `onStart`/`onEnd` fire around each task so a caller can track in-flight
 *   counts for progress UI.
 */
export async function runWithConcurrency<T>(
  tasks: readonly ((index: number) => Promise<T>)[],
  limit: number,
  onStart?: (index: number) => void,
  onEnd?: (index: number) => void,
): Promise<ConcurrencyResult<T>[]> {
  const results: ConcurrencyResult<T>[] = new Array<ConcurrencyResult<T>>(tasks.length)
  const effectiveLimit = Math.max(1, Math.min(limit, tasks.length))
  let next = 0

  const worker = async (): Promise<void> => {
    while (next < tasks.length) {
      const index = next
      next += 1
      onStart?.(index)
      try {
        const value = await tasks[index]!(index)
        results[index] = { index, value, error: undefined }
      } catch (error) {
        results[index] = { index, value: undefined, error }
      } finally {
        onEnd?.(index)
      }
    }
  }

  const workers: Promise<void>[] = []
  for (let i = 0; i < effectiveLimit; i += 1) workers.push(worker())
  await Promise.all(workers)
  return results
}
