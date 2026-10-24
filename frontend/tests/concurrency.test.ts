import { describe, expect, it } from 'vitest'
import { runWithConcurrency } from '../utils/concurrency'

const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

describe('runWithConcurrency (bounded parallel evaluation runner)', () => {
  it('overlaps tasks up to the limit and preserves input order', async () => {
    let inFlight = 0
    let maxInFlight = 0
    const tasks = Array.from({ length: 4 }, (_, i) => () => sleep(60).then(() => i * 10))
    const start = Date.now()
    const results = await runWithConcurrency(
      tasks,
      2,
      () => { inFlight += 1; maxInFlight = Math.max(maxInFlight, inFlight) },
      () => { inFlight -= 1 },
    )
    const wall = Date.now() - start
    // Serial would be ~240ms (4 x 60ms); bounded-2 should be ~2 batches (~120ms).
    expect(wall).toBeLessThan(200)
    expect(maxInFlight).toBeGreaterThan(1) // proves actual overlap
    expect(maxInFlight).toBeLessThanOrEqual(2) // proves the bound
    expect(inFlight).toBe(0) // no leaked in-flight counters
    expect(results.map(item => item.value)).toEqual([0, 10, 20, 30])
    expect(results.map(item => item.index)).toEqual([0, 1, 2, 3])
  })

  it('never exceeds the limit with a large task list', async () => {
    let inFlight = 0
    let maxInFlight = 0
    const tasks = Array.from({ length: 20 }, () => () => sleep(5))
    await runWithConcurrency(
      tasks,
      3,
      () => { inFlight += 1; maxInFlight = Math.max(maxInFlight, inFlight) },
      () => { inFlight -= 1 },
    )
    expect(maxInFlight).toBeLessThanOrEqual(3)
    expect(inFlight).toBe(0)
  })

  it('isolates a failing task without cancelling or reordering siblings', async () => {
    const results = await runWithConcurrency(
      [
        () => sleep(10).then(() => 'a'),
        () => { throw new Error('boom') },
        () => sleep(10).then(() => 'c'),
      ],
      3,
    )
    expect(results.map(item => item.index)).toEqual([0, 1, 2])
    expect(results[0].value).toBe('a')
    expect(results[0].error).toBeUndefined()
    expect(results[1].error).toBeInstanceOf(Error)
    expect((results[1].error as Error).message).toBe('boom')
    expect(results[2].value).toBe('c')
  })

  it('clamps the effective limit to the task count (no idle workers)', async () => {
    let started = 0
    const results = await runWithConcurrency(
      [() => Promise.resolve(1)],
      8,
      () => { started += 1 },
    )
    expect(results.map(item => item.value)).toEqual([1])
    expect(started).toBe(1)
  })
})
