import { randomBytes } from 'node:crypto'
import type { H3Event } from 'h3'
import {
  getRequestIP,
  getCookie,
  setCookie,
  setResponseHeader,
  setResponseStatus,
} from 'h3'
import { removeExpiredWindows, takeWindowSlot } from './window-limiter'

type RateLimit = { bucket: string; limit: number }
type JsonResult = { value?: unknown; error?: { status: number; code: string; message: string } }

const rateWindows = new Map<string, { count: number; expiresAt: number }>()

export function noStore(event: H3Event) {
  setResponseHeader(event, 'Cache-Control', 'no-store, private')
  setResponseHeader(event, 'Pragma', 'no-cache')
}

export function rateLimit(event: H3Event, limit: RateLimit): boolean {
  const config = useRuntimeConfig(event)
  const now = Date.now()
  const windowMs = Number(config.requestLimitWindowMs) || 60_000
  const ip = getRequestIP(event, { xForwardedFor: false }) || 'unknown-client'
  const key = `${limit.bucket}:${ip}`
  const accepted = takeWindowSlot(rateWindows, key, limit.limit, windowMs, now)

  if (rateWindows.size > 5_000) {
    removeExpiredWindows(rateWindows, now)
  }
  return accepted
}

export function tooManyRequests(event: H3Event) {
  setResponseHeader(event, 'Retry-After', 60)
  return apiError(event, 429, 'rate_limited', 'Too many requests. Wait a moment and try again.')
}

export function apiError(event: H3Event, status: number, code: string, message: string) {
  noStore(event)
  setResponseStatus(event, status)
  return { error: { code, message } }
}

export async function readJsonLimited(event: H3Event, maxBytes: number): Promise<JsonResult> {
  const request = event.node?.req
  if (!request) {
    return { error: { status: 500, code: 'server_runtime_unavailable', message: 'The request could not be read by the server.' } }
  }
  const contentType = (request.headers['content-type'] || '').split(';')[0].trim().toLowerCase()
  if (contentType !== 'application/json') {
    return { error: { status: 415, code: 'unsupported_content_type', message: 'Send this request as JSON.' } }
  }
  const contentEncoding = request.headers['content-encoding']
  if (contentEncoding && contentEncoding !== 'identity') {
    return { error: { status: 415, code: 'unsupported_content_encoding', message: 'Compressed request bodies are not supported.' } }
  }
  const declaredLength = Number(request.headers['content-length'] || 0)
  if (declaredLength > maxBytes) {
    return { error: { status: 413, code: 'payload_too_large', message: 'The request is larger than this demonstration accepts.' } }
  }

  try {
    let total = 0
    let tooLarge = false
    const chunks: Buffer[] = []
    for await (const chunk of request) {
      const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk)
      total += buffer.byteLength
      if (total > maxBytes) tooLarge = true
      else if (!tooLarge) chunks.push(buffer)
    }
    if (tooLarge) {
      return { error: { status: 413, code: 'payload_too_large', message: 'The request is larger than this demonstration accepts.' } }
    }
    if (total === 0) {
      return { error: { status: 400, code: 'empty_body', message: 'A JSON request body is required.' } }
    }
    return { value: JSON.parse(Buffer.concat(chunks).toString('utf8')) as unknown }
  } catch {
    return { error: { status: 400, code: 'invalid_json', message: 'The request body must contain valid JSON.' } }
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function hasOnlyKeys(value: Record<string, unknown>, allowed: string[]): boolean {
  return Object.keys(value).every(key => allowed.includes(key))
}

export function ensureSessionId(event: H3Event): string {
  const cookieName = 'iw_demo_session'
  const existing = getCookie(event, cookieName)
  if (existing && /^[a-f0-9]{48}$/.test(existing)) return existing

  const sessionId = randomBytes(24).toString('hex')
  setCookie(event, cookieName, sessionId, {
    httpOnly: true,
    sameSite: 'strict',
    secure: process.env.NODE_ENV === 'production',
    path: '/api',
    maxAge: 60 * 60 * 24 * 2,
  })
  return sessionId
}

function safeBackendError(status: number, body: unknown) {
  const detail = isRecord(body) && isRecord(body.detail) ? body.detail : undefined
  const code = typeof detail?.code === 'string' ? detail.code : 'backend_error'
  const message = typeof detail?.message === 'string'
    ? detail.message
    : status === 401
      ? 'The evaluation service is not configured for this demonstration.'
      : status === 413
        ? 'The scenario is larger than the evaluation service accepts.'
        : status === 422
          ? 'The request did not match the evaluation service requirements.'
          : status === 503
            ? 'The evaluation service cannot save a run right now. No model request was started.'
            : 'The evaluation service could not complete this request.'
  return { error: { code, message } }
}

export async function proxyBackend(
  event: H3Event,
  backendPath: string,
  options: { method?: 'GET' | 'POST'; body?: unknown; timeoutMs?: number; unknownOnTimeout?: boolean } = {},
) {
  noStore(event)
  const config = useRuntimeConfig(event)
  const base = String(config.evaluationBackendUrl || '')
  const token = String(config.evaluationBackendToken || '')
  if (!base || !token) return apiError(event, 503, 'demo_not_configured', 'The evaluation demonstration is not configured yet.')

  let url: URL
  try {
    const normalizedBase = base.endsWith('/') ? base : `${base}/`
    url = new URL(backendPath.replace(/^\//, ''), normalizedBase)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw new Error('invalid')
  } catch {
    return apiError(event, 503, 'demo_not_configured', 'The evaluation demonstration has an invalid backend configuration.')
  }

  const timeoutMs = options.timeoutMs ?? 12_000
  try {
    const response = await fetch(url, {
      method: options.method || 'GET',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/json',
        ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: AbortSignal.timeout(timeoutMs),
      redirect: 'error',
      cache: 'no-store',
    })

    const text = await response.text()
    let data: unknown
    try {
      data = text ? JSON.parse(text) as unknown : null
    } catch {
      return apiError(event, 502, 'invalid_backend_response', 'The evaluation service returned an unreadable response.')
    }
    if (!response.ok) {
      setResponseStatus(event, response.status)
      return safeBackendError(response.status, data)
    }
    return data
  } catch (error) {
    const timedOut = error instanceof Error && (error.name === 'TimeoutError' || error.name === 'AbortError')
    if (timedOut && options.unknownOnTimeout) {
      return apiError(event, 504, 'execution_outcome_unknown', 'No response arrived before the time limit. The run may still have completed; it was not retried.')
    }
    return apiError(event, timedOut ? 504 : 502, timedOut ? 'backend_timeout' : 'backend_unavailable', timedOut
      ? 'The evaluation service did not respond before the time limit.'
      : 'The evaluation service is unavailable. Check that it is running and ready.')
  }
}

export function backendTimeout(event: H3Event) {
  const config = useRuntimeConfig(event)
  return Math.min(Math.max(Number(config.executionTimeoutMs) || 190_000, 5_000), 195_000)
}

export function failJson(event: H3Event, result: JsonResult) {
  if (!result.error) return undefined
  return apiError(event, result.error.status, result.error.code, result.error.message)
}

export function invalidBody(event: H3Event, message: string) {
  return apiError(event, 422, 'invalid_request', message)
}
