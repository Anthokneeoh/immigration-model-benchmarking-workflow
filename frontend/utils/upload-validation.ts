export const EXTENSION_CONTENT_TYPES: Record<string, string> = {
  '.pdf': 'application/pdf',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.webp': 'image/webp',
}

const MIME_ALIASES: Record<string, string> = {
  'image/jpg': 'image/jpeg',
  'image/pjpeg': 'image/jpeg',
  'image/x-png': 'image/png',
}

const FORMAT_LABELS: Record<string, string> = {
  'application/pdf': 'PDF',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'DOCX',
  'image/jpeg': 'JPEG',
  'image/png': 'PNG',
  'image/webp': 'WebP',
}

export function normalizeUploadType(value: string | undefined | null): string {
  const normalized = (value || '').split(';', 1)[0].trim().toLowerCase()
  return MIME_ALIASES[normalized] || normalized
}

export function inferUploadContentType(filename: string, mime: string | undefined | null): string | null {
  const normalized = normalizeUploadType(mime)
  if (Object.prototype.hasOwnProperty.call(FORMAT_LABELS, normalized)) return normalized
  const extension = filename.toLowerCase().match(/\.[a-z0-9]+$/)?.[0] || ''
  return EXTENSION_CONTENT_TYPES[extension] || null
}

export function detectContentFormat(bytes: Uint8Array): string | null {
  const starts = (...values: number[]) => values.every((value, index) => bytes[index] === value)
  if (starts(0x25, 0x50, 0x44, 0x46, 0x2d)) return 'application/pdf'
  if (starts(0x50, 0x4b, 0x03, 0x04)) return 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
  if (starts(0xff, 0xd8, 0xff)) return 'image/jpeg'
  if (starts(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)) return 'image/png'
  if (starts(0x52, 0x49, 0x46, 0x46) && String.fromCharCode(...bytes.slice(8, 12)) === 'WEBP') return 'image/webp'
  return null
}

export type SignatureResult = { ok: true } | { ok: false; message: string }

export function validateSignatureBytes(bytes: Uint8Array, contentType: string): SignatureResult {
  const declared = normalizeUploadType(contentType)
  const detected = detectContentFormat(bytes)
  if (!detected) {
    return { ok: false, message: 'The file content is not a recognised supported PDF, DOCX, JPEG, PNG, or WebP file.' }
  }
  if (detected !== declared) {
    return {
      ok: false,
      message: `File content appears to be ${FORMAT_LABELS[detected] || detected} but the file was declared as ${FORMAT_LABELS[declared] || declared}. Upload the correct file or rename it to match its real format.`,
    }
  }
  return { ok: true }
}
