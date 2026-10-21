export default defineNuxtConfig({
  compatibilityDate: '2025-01-01',
  devtools: { enabled: false },
  css: ['~/assets/css/main.css'],
  modules: ['@nuxt/eslint'],
  eslint: {
    config: {
      stylistic: false,
    },
  },
  runtimeConfig: {
    evaluationBackendUrl: 'http://127.0.0.1:8000',
    evaluationBackendToken: '',
    executionTimeoutMs: 190_000,
    requestLimitWindowMs: 60_000,
    executionRequestsPerWindow: 12,
    metadataRequestsPerWindow: 120,
    feedbackRequestsPerWindow: 30,
  },
  routeRules: {
    '/api/**': { cors: false },
  },
  nitro: {
    compressPublicAssets: true,
  },
})
