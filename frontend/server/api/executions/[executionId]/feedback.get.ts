import { defineEventHandler, getRouterParam } from 'h3'
import { apiError, proxyBackend, rateLimit, tooManyRequests } from '../../../utils/api'

export default defineEventHandler((event) => {
  const config = useRuntimeConfig(event)
  const limit = Number(config.metadataRequestsPerWindow) || 120
  if (!rateLimit(event, { bucket: 'metadata', limit })) return tooManyRequests(event)

  const executionId = getRouterParam(event, 'executionId') || ''
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(executionId)) {
    return apiError(event, 400, 'invalid_execution_id', 'The execution identifier is invalid.')
  }

  return proxyBackend(event, `/api/v1/executions/${encodeURIComponent(executionId)}/feedback`)
})
