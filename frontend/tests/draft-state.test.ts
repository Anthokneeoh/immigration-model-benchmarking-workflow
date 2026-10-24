import { describe, expect, it } from 'vitest'
import { shouldClearEvaluationDraft } from '../utils/draft-state'

describe('evaluation draft lifecycle', () => {
  it('clears the draft only when every execution succeeded', () => {
    expect(shouldClearEvaluationDraft([
      { response: { status: 'succeeded' } },
      { response: { status: 'succeeded' } },
    ])).toBe(true)
  })

  it('keeps the draft when any execution failed, errored, or is unresolved', () => {
    expect(shouldClearEvaluationDraft([])).toBe(false)
    expect(shouldClearEvaluationDraft([{ response: { status: 'succeeded' } }, { response: { status: 'failed' } }])).toBe(false)
    expect(shouldClearEvaluationDraft([{ response: { status: 'succeeded' }, requestError: { code: 'x' } }])).toBe(false)
    expect(shouldClearEvaluationDraft([{ response: { status: 'succeeded' }, outcomeUnknown: true }])).toBe(false)
    expect(shouldClearEvaluationDraft([{}])).toBe(false)
  })

  it('applies batch-success semantics across a full concurrent batch regardless of completion order', () => {
    // A fully successful batch (completed in any order) clears the draft.
    expect(shouldClearEvaluationDraft([
      { response: { status: 'succeeded' } },
      { response: { status: 'succeeded' } },
      { response: { status: 'succeeded' } },
    ])).toBe(true)
    // A failed sibling in any position keeps the draft.
    expect(shouldClearEvaluationDraft([
      { response: { status: 'succeeded' } },
      { response: { status: 'failed' } },
      { response: { status: 'succeeded' } },
    ])).toBe(false)
    // A still-running sibling (no response yet) keeps the draft.
    expect(shouldClearEvaluationDraft([
      { response: { status: 'succeeded' } },
      {},
      { response: { status: 'succeeded' } },
    ])).toBe(false)
  })
})
