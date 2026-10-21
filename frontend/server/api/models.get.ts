import { defineEventHandler } from 'h3'
import { apiError, isRecord, proxyBackend, rateLimit, tooManyRequests } from '../utils/api'

export default defineEventHandler(async (event) => {
  const config = useRuntimeConfig(event)
  const limit = Number(config.metadataRequestsPerWindow) || 120
  if (!rateLimit(event, { bucket: 'metadata', limit })) return tooManyRequests(event)
  const response = await proxyBackend(event, '/api/v1/models')
  if (isRecord(response) && isRecord(response.error)) return response
  if (!isRecord(response) || !Array.isArray(response.items)) return apiError(event, 502, 'invalid_backend_response', 'The evaluation service returned an unreadable model list.')
  const items = response.items.flatMap((item) => {
    if (!isRecord(item) || typeof item.model_key !== 'string' || typeof item.display_name !== 'string' || !Array.isArray(item.workflows)) return []
    return [{
      model_key: item.model_key,
      display_name: item.display_name,
      workflows: item.workflows.filter((workflow): workflow is string => typeof workflow === 'string'),
    }]
  })
  return { items }
})
