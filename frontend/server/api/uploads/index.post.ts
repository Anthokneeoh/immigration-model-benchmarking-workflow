import { defineEventHandler, setResponseStatus } from 'h3'
import { apiError, ensureSessionId, isRecord, noStore, rateLimit, tooManyRequests } from '../../utils/api'

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024
const supported = new Map<string, string[]>([
  ['application/pdf', ['.pdf']],
  ['application/vnd.openxmlformats-officedocument.wordprocessingml.document', ['.docx']],
  ['image/jpeg', ['.jpg', '.jpeg']],
  ['image/png', ['.png']],
  ['image/webp', ['.webp']],
])

export default defineEventHandler(async (event) => {
  noStore(event)
  if (!rateLimit(event, { bucket: 'uploads', limit: 10 })) return tooManyRequests(event)

  const config = useRuntimeConfig(event)
  const base = String(config.evaluationBackendUrl || '')
  const token = String(config.evaluationBackendToken || '')
  if (!base || !token) return apiError(event, 503, 'demo_not_configured', 'The evaluation demonstration is not configured yet.')

  const request = event.node?.req
  if (!request) {
    return apiError(event, 500, 'server_runtime_unavailable', 'The upload request could not be read by the server.')
  }

  const rawFilename = String(request.headers['x-upload-filename'] || '').trim()
  let filename = ''
  try {
    filename = decodeURIComponent(rawFilename).trim()
  } catch {
    return apiError(event, 422, 'invalid_upload', 'Provide a valid file name.')
  }
  const declaredType = String(request.headers['x-upload-content-type'] || request.headers['content-type'] || '')
    .split(';')[0]
    .trim()
    .toLowerCase()

  const extensions = supported.get(declaredType)
  if (!filename || filename.length > 180 || !extensions || !extensions.some(ext => filename.toLowerCase().endsWith(ext))) {
    return apiError(event, 422, 'invalid_upload', 'Choose a PDF, DOCX, JPEG, PNG, or WebP file with a matching extension.')
  }

  const declaredLength = Number(request.headers['content-length'] || 0)
  if (declaredLength > MAX_UPLOAD_BYTES) {
    return apiError(event, 413, 'upload_too_large', 'Each file must be 10 MB or smaller.')
  }

  const chunks: Buffer[] = []
  let total = 0
  let tooLarge = false
  try {
    for await (const chunk of request) {
      const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk)
      total += buffer.byteLength
      if (total > MAX_UPLOAD_BYTES) {
        tooLarge = true
      } else if (!tooLarge) {
        chunks.push(buffer)
      }
    }
  } catch {
    return apiError(event, 400, 'invalid_upload_stream', 'The uploaded file stream could not be read.')
  }

  if (tooLarge) {
    return apiError(event, 413, 'upload_too_large', 'Each file must be 10 MB or smaller.')
  }
  if (total === 0) {
    return apiError(event, 422, 'empty_upload', 'Uploaded file is empty.')
  }

  let url: URL
  try {
    const normalizedBase = base.endsWith('/') ? base : `${base}/`
    url = new URL('api/v1/uploads', normalizedBase)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw new Error('invalid')
  } catch {
    return apiError(event, 503, 'demo_not_configured', 'The evaluation demonstration has an invalid backend configuration.')
  }

  const fileBuffer = Buffer.concat(chunks)
  const sessionId = ensureSessionId(event)

  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Accept': 'application/json',
        'Content-Type': declaredType,
        'X-Session-ID': sessionId,
        'X-Upload-Filename': encodeURIComponent(filename),
        'X-Upload-Content-Type': declaredType,
      },
      body: fileBuffer,
      signal: AbortSignal.timeout(35_000),
      redirect: 'error',
      cache: 'no-store',
    })

    const text = await response.text()
    let data: unknown
    try {
      data = text ? JSON.parse(text) as unknown : null
    } catch {
      return apiError(event, 502, 'invalid_backend_response', 'The evaluation service returned an unreadable upload response.')
    }

    if (!response.ok) {
      const detail = isRecord(data) && isRecord(data.detail) ? data.detail : undefined
      const code = typeof detail?.code === 'string' ? detail.code : 'invalid_upload'
      const message = typeof detail?.message === 'string' ? detail.message : 'The uploaded file could not be validated and stored.'
      return apiError(event, response.status, code, message)
    }

    setResponseStatus(event, 201)
    return data
  } catch (error) {
    const timedOut = error instanceof Error && (error.name === 'TimeoutError' || error.name === 'AbortError')
    return apiError(
      event,
      timedOut ? 504 : 502,
      timedOut ? 'upload_timeout' : 'backend_unavailable',
      timedOut
        ? 'The document upload timed out before storage completed. Please try again.'
        : 'The evaluation service is unavailable. Check that it is running and ready.',
    )
  }
})
