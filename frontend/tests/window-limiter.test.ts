import { describe, expect, it } from 'vitest'
import { removeExpiredWindows, takeWindowSlot, type WindowEntry } from '../server/utils/window-limiter'

describe('fixed-window request limiter', () => {
  it('allows the configured number of requests, then rejects until expiry', () => {
    const windows = new Map<string, WindowEntry>()

    expect(takeWindowSlot(windows, 'exec:127.0.0.1', 2, 60_000, 1_000)).toBe(true)
    expect(takeWindowSlot(windows, 'exec:127.0.0.1', 2, 60_000, 2_000)).toBe(true)
    expect(takeWindowSlot(windows, 'exec:127.0.0.1', 2, 60_000, 3_000)).toBe(false)
    expect(takeWindowSlot(windows, 'exec:127.0.0.1', 2, 60_000, 61_000)).toBe(true)
  })

  it('keeps separate clients independent and prunes expired entries', () => {
    const windows = new Map<string, WindowEntry>()
    takeWindowSlot(windows, 'meta:a', 1, 100, 10)

    expect(takeWindowSlot(windows, 'meta:b', 1, 100, 10)).toBe(true)
    removeExpiredWindows(windows, 110)
    expect(windows.size).toBe(0)
  })
})
