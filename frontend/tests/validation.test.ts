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

  it('allows a validated attachment with no scenario text and rejects malformed refs', () => {
    expect(validateExecutionInput({ workflow_key: 'case_intake', model_key: 'gemma-4-31b', scenario_input: '', attachment_refs: ['a'.repeat(48)] }).ok).toBe(true)
    expect(validateExecutionInput({ workflow_key: 'case_intake', model_key: 'gemma-4-31b', scenario_input: '' }).ok).toBe(false)
    expect(validateExecutionInput({ workflow_key: 'case_intake', model_key: 'gemma-4-31b', scenario_input: 'case', attachment_refs: ['short'] }).ok).toBe(false)
  })

  it('accepts only the existing feedback contract fields and values', () => {
    expect(validateFeedbackInput({ rating: 5, categories: ['accuracy'], written_feedback: 'Clear.' }).ok).toBe(true)
    expect(validateFeedbackInput({ rating: 0, categories: ['accuracy'] }).ok).toBe(false)
    expect(validateFeedbackInput({ rating: 4, categories: ['freeform-provider'] }).ok).toBe(false)
    expect(validateFeedbackInput({ rating: 4, categories: ['safety'], evaluator_id: 'injected' }).ok).toBe(false)
    expect(validateFeedbackInput({ rating: 4, categories: ['safety'], written_feedback: 'x'.repeat(3_001) }).ok).toBe(false)
  })

  it('accepts the newly registered hyphenated model keys', () => {
    for (const model_key of ['kimi-k2-6', 'qwen-3-6-27b', 'minimax-m2-5', 'qwen-3-8-27b']) {
      expect(validateExecutionInput({ workflow_key: 'case_intake', model_key, scenario_input: 'Synthetic' }).ok).toBe(true)
    }
    expect(validateExecutionInput({ workflow_key: 'case_intake', model_key: 'moonshotai/kimi-k2.6', scenario_input: 'Synthetic' }).ok).toBe(false)
  })
})
