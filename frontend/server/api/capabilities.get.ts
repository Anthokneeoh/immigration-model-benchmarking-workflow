import { defineEventHandler } from 'h3'
import { proxyBackend, rateLimit, tooManyRequests } from '../utils/api'

export default defineEventHandler((event) => {
  const config = useRuntimeConfig(event)
  const limit = Number(config.metadataRequestsPerWindow) || 120
  if (!rateLimit(event, { bucket: 'metadata', limit })) return tooManyRequests(event)
  return proxyBackend(event, '/api/v1/capabilities')
})
