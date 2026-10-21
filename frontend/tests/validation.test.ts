import { describe, expect, it } from 'vitest'
import { validateExecutionInput, validateFeedbackInput } from '../server/utils/validation'

describe('workbench request validation', () => {
  it('accepts a bounded scenario while trimming surrounding whitespace', () => {
    expect(validateExecutionInput({
      workflow_key: 'case_intake',
      model_key: 'gemma-4-31b',
      scenario_input: '  Synthetic test case.  ',
    })).toEqual({
      ok: true,
      value: { workflow_key: 'case_intake', model_key: 'gemma-4-31b', scenario_input: 'Synthetic test case.' },
    })
  })

  it('rejects provider overrides, blank inputs, and text beyond the backend limit', () => {
    expect(validateExecutionInput({
      workflow_key: 'case_intake', model_key: 'gemma-4-31b', model_id: 'arbitrary/provider', scenario_input: 'case',
    }).ok).toBe(false)
    expect(validateExecutionInput({ workflow_key: 'case_intake', model_key: 'gemma-4-31b', scenario_input: '   ' }).ok).toBe(false)
    expect(validateExecutionInput({ workflow_key: 'case_intake', model_key: 'gemma-4-31b', scenario_input: 'x'.repeat(20_001) }).ok).toBe(false)
  })

  it('counts Unicode code points for the character limit', () => {
    expect(validateExecutionInput({
      workflow_key: 'case_intake', model_key: 'gemma-4-31b', scenario_input: '🙂'.repeat(20_000),
    }).ok).toBe(true)
  })

  it('accepts only the existing feedback contract fields and values', () => {
    expect(validateFeedbackInput({ rating: 5, categories: ['accuracy'], written_feedback: 'Clear.' }).ok).toBe(true)
    expect(validateFeedbackInput({ rating: 0, categories: ['accuracy'] }).ok).toBe(false)
    expect(validateFeedbackInput({ rating: 4, categories: ['freeform-provider'] }).ok).toBe(false)
    expect(validateFeedbackInput({ rating: 4, categories: ['safety'], evaluator_id: 'injected' }).ok).toBe(false)
    expect(validateFeedbackInput({ rating: 4, categories: ['safety'], written_feedback: 'x'.repeat(3_001) }).ok).toBe(false)
  })
})
