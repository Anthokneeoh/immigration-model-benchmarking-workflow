import { defineEventHandler } from 'h3'
import { apiError } from '../../utils/api'

export default defineEventHandler((event) => {
  return apiError(
    event,
    410,
    'direct_upload_disabled',
    'Browser direct upload finalization is disabled. Submit files to POST /api/uploads for server-side validation, optimization, and storage.',
  )
})
