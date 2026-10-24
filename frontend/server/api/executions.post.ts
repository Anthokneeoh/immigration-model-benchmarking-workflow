import { defineEventHandler } from 'h3'
import {
  failJson,
  invalidBody,
  proxyBackend,
  rateLimit,
  readJsonLimited,
  tooManyRequests,
  backendTimeout,
  ensureSessionId,
} from '../utils/api'
import { validateExecutionInput } from '../utils/validation'

export default defineEventHandler(async (event) => {
  const config = useRuntimeConfig(event)
  const limit = Number(config.executionRequestsPerWindow) || 12
  if (!rateLimit(event, { bucket: 'executions', limit })) return tooManyRequests(event)

  const parsed = await readJsonLimited(event, 128 * 1024)
  const early = failJson(event, parsed)
  if (early) return early
  const validation = validateExecutionInput(parsed.value)
  if (!validation.ok) return invalidBody(event, validation.message)

  return proxyBackend(event, '/api/v1/executions', {
    method: 'POST',
    body: { ...validation.value, session_id: ensureSessionId(event) },
    timeoutMs: backendTimeout(event),
    unknownOnTimeout: true,
  })
})
