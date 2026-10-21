import type { FeedbackCategory } from '../../types/workbench'
import { hasOnlyKeys, isRecord } from './api'

const feedbackCategories = new Set<FeedbackCategory>([
  'accuracy', 'groundedness', 'uncertainty', 'completeness', 'usefulness', 'safety', 'other',
])

type Validation<T> = { ok: true; value: T } | { ok: false; message: string }

export interface ExecutionInput {
  workflow_key: string
  model_key: string
  scenario_input: string
}

export interface FeedbackInput {
  rating: number
  categories: FeedbackCategory[]
  written_feedback: string | null
}

export function validateExecutionInput(value: unknown): Validation<ExecutionInput> {
  if (!isRecord(value) || !hasOnlyKeys(value, ['workflow_key', 'model_key', 'scenario_input'])) {
    return { ok: false, message: 'Choose a listed workflow and model and provide scenario text.' }
  }
  const { workflow_key, model_key, scenario_input } = value
  if (typeof workflow_key !== 'string' || !/^[a-z][a-z0-9_]{1,63}$/.test(workflow_key)) {
    return { ok: false, message: 'Choose one of the workflows shown in the workbench.' }
  }
  if (typeof model_key !== 'string' || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(model_key)) {
    return { ok: false, message: 'Choose one of the registered models shown in the workbench.' }
  }
  if (typeof scenario_input !== 'string' || !scenario_input.trim()) {
    return { ok: false, message: 'Enter synthetic or appropriately anonymised scenario text.' }
  }
  if ([...scenario_input].length > 20_000) {
    return { ok: false, message: 'Scenario text must be 20,000 characters or fewer.' }
  }
  return { ok: true, value: { workflow_key, model_key, scenario_input: scenario_input.trim() } }
}

export function validateFeedbackInput(value: unknown): Validation<FeedbackInput> {
  if (!isRecord(value) || !hasOnlyKeys(value, ['rating', 'categories', 'written_feedback'])) {
    return { ok: false, message: 'Provide a rating, one or more feedback categories, and an optional comment.' }
  }
  const { rating, categories, written_feedback } = value
  if (!Number.isInteger(rating) || Number(rating) < 1 || Number(rating) > 5) {
    return { ok: false, message: 'Choose a rating from 1 to 5.' }
  }
  if (!Array.isArray(categories) || categories.length < 1 || categories.length > 7 || categories.some(item => typeof item !== 'string' || !feedbackCategories.has(item as FeedbackCategory))) {
    return { ok: false, message: 'Choose at least one listed feedback category.' }
  }
  if (written_feedback !== undefined && written_feedback !== null && (typeof written_feedback !== 'string' || [...written_feedback].length > 3_000)) {
    return { ok: false, message: 'Written feedback must be 3,000 characters or fewer.' }
  }
  return {
    ok: true,
    value: {
      rating: Number(rating),
      categories: categories as FeedbackCategory[],
      written_feedback: typeof written_feedback === 'string' && written_feedback.trim() ? written_feedback.trim() : null,
    },
  }
}
