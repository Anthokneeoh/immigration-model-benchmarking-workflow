import { describe, expect, it } from 'vitest'
import { detectContentFormat, inferUploadContentType, validateSignatureBytes } from '../utils/upload-validation'

const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46])
const jpegProgressive = new Uint8Array([0xff, 0xd8, 0xff, 0xe1, 0x00, 0x10, 0x45, 0x78])
const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00])
const webp = new Uint8Array([0x52, 0x49, 0x46, 0x46, 0x20, 0x00, 0x00, 0x00, 0x57, 0x45, 0x42, 0x50])
const pdf = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d, 0x31, 0x2e, 0x37])
const docx = new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0x14, 0x00, 0x06, 0x00])

describe('upload content detection', () => {
  it('detects supported signatures', () => {
    expect(detectContentFormat(jpeg)).toBe('image/jpeg')
    expect(detectContentFormat(png)).toBe('image/png')
    expect(detectContentFormat(webp)).toBe('image/webp')
    expect(detectContentFormat(pdf)).toBe('application/pdf')
    expect(detectContentFormat(docx)).toBe('application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    expect(detectContentFormat(new Uint8Array([1, 2, 3, 4]))).toBeNull()
  })

  it('infers a supported content type from MIME aliases and extensions', () => {
    expect(inferUploadContentType('passport.jpg', 'image/jpg')).toBe('image/jpeg')
    expect(inferUploadContentType('PASSPORT.JPG', '')).toBe('image/jpeg')
    expect(inferUploadContentType('scan.PNG', 'image/png')).toBe('image/png')
    expect(inferUploadContentType('bill.png', 'image/x-png')).toBe('image/png')
    expect(inferUploadContentType('packet.PDF', 'application/octet-stream')).toBe('application/pdf')
    expect(inferUploadContentType('notes.txt', 'text/plain')).toBeNull()
  })

  it('accepts baseline, progressive, and EXIF-style JPEG signatures and valid PNG/WebP', () => {
    expect(validateSignatureBytes(jpeg, 'image/jpeg')).toEqual({ ok: true })
    expect(validateSignatureBytes(jpegProgressive, 'image/jpeg')).toEqual({ ok: true })
    expect(validateSignatureBytes(png, 'image/png')).toEqual({ ok: true })
    expect(validateSignatureBytes(webp, 'image/webp')).toEqual({ ok: true })
  })

  it('reports the detected format on mismatches and rejects unknown payloads', () => {
    const mismatch = validateSignatureBytes(png, 'image/jpeg')
    expect(mismatch.ok).toBe(false)
    if (!mismatch.ok) expect(mismatch.message).toContain('appears to be PNG')
    const unknown = validateSignatureBytes(new Uint8Array([0x00, 0x01, 0x02]), 'image/png')
    expect(unknown.ok).toBe(false)
    if (!unknown.ok) expect(unknown.message).toContain('not a recognised supported')
  })
})
