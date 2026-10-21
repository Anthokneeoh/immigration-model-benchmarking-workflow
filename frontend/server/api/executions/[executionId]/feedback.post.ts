import { defineEventHandler, getRouterParam } from 'h3'
import {
  ensureSessionId,
  failJson,
  invalidBody,
  proxyBackend,
  rateLimit,
  readJsonLimited,
  tooManyRequests,
  apiError,
} from '../../../utils/api'
import { validateFeedbackInput } from '../../../utils/validation'

export default defineEventHandler(async (event) => {
  const config = useRuntimeConfig(event)
  const limit = Number(config.feedbackRequestsPerWindow) || 30
  if (!rateLimit(event, { bucket: 'feedback', limit })) return tooManyRequests(event)

  const executionId = getRouterParam(event, 'executionId') || ''
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(executionId)) {
    return apiError(event, 400, 'invalid_execution_id', 'The execution identifier is invalid.')
  }

  const parsed = await readJsonLimited(event, 20 * 1024)
  const early = failJson(event, parsed)
  if (early) return early
  const validation = validateFeedbackInput(parsed.value)
  if (!validation.ok) return invalidBody(event, validation.message)

  return proxyBackend(event, `/api/v1/executions/${encodeURIComponent(executionId)}/feedback`, {
    method: 'POST',
    body: {
      rating: validation.value.rating,
      categories: validation.value.categories,
      written_feedback: validation.value.written_feedback,
      session_id: ensureSessionId(event),
    },
  })
})
