import { describe, expect, it } from 'vitest'
import { nextTick, ref, watch } from 'vue'
import { patchUpload, readUploadResponse, type UploadStatus } from '../utils/upload-state'

const validReference = `${'a'.repeat(32)}.${'b'.repeat(32)}`

describe('upload response handling', () => {
  it('accepts a ready response and reports measured optimization savings', () => {
    expect(readUploadResponse({
      attachment_ref: validReference,
      status: 'ready',
      optimization_status: 'optimized',
      bytes_saved: 898,
    })).toEqual({ reference: validReference, optimized: true, bytesSaved: 898 })
  })

  it('treats unchanged-original uploads as valid but not optimized', () => {
    expect(readUploadResponse({
      attachment_ref: validReference,
      status: 'ready',
      optimization_status: 'unchanged_original',
      bytes_saved: 0,
    })).toEqual({ reference: validReference, optimized: false, bytesSaved: 0 })
  })

  it('rejects responses without a usable attachment reference or ready state', () => {
    expect(() => readUploadResponse(null)).toThrow('unexpected response')
    expect(() => readUploadResponse({ status: 'ready' })).toThrow('usable attachment reference')
    expect(() => readUploadResponse({ attachment_ref: 'short', status: 'ready' })).toThrow('usable attachment reference')
    expect(() => readUploadResponse({ attachment_ref: validReference, status: 'uploading' })).toThrow('not ready')
  })
})

describe('upload list reactivity', () => {
  it('patches entries so Vue watchers observe status transitions', async () => {
    const raw: { status: UploadStatus; message: string; ref?: string } = { status: 'checking', message: 'Checking file content…' }
    const list = ref([raw])
    let observed = 0
    watch(() => list.value[0]?.status, () => { observed += 1 }, { flush: 'sync' })

    // Reproduces the defect: mutating the raw object after push is invisible to Vue.
    raw.status = 'uploading'
    await nextTick()
    expect(observed).toBe(0)

    patchUpload(list.value, 0, { status: 'uploaded', ref: validReference })
    await nextTick()
    expect(observed).toBe(1)
    expect(list.value[0]).toMatchObject({ status: 'uploaded', ref: validReference })
  })

  it('ignores patches for entries that have been removed', () => {
    const list: Array<{ status: UploadStatus; message: string; ref?: string }> = []
    patchUpload(list, 0, { status: 'uploaded', ref: validReference })
    expect(list).toHaveLength(0)
  })
})
