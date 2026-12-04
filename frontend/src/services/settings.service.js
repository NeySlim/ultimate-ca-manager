/**
 * Settings Service
 */
import { apiClient, buildQueryString } from './apiClient'
import { connectionTest } from './connectionTest'
import { OPENING_REUSE_MS, sharedRequest } from '../lib/sharedRequest'

export const settingsService = {
  // `reuse`: a panel opening may take the settings the page just read
  async getAll({ reuse = false } = {}) {
    return sharedRequest('settings/general', () => apiClient.get('/settings/general'),
      { reuseMs: reuse ? OPENING_REUSE_MS : 0 })
  },

  async updateBulk(settings) {
    return apiClient.patch('/settings/general', settings)
  },

  async getBackupSchedule() {
    return apiClient.get('/settings/backup/schedule')
  },

  async getPublicEndpoints() {
    return apiClient.get('/settings/public-endpoints')
  },

  async preflightPublicEndpoints() {
    return apiClient.post('/settings/public-endpoints/preflight', {})
  },

  async getEmailSettings() {
    return apiClient.get('/settings/email')
  },

  async updateEmailSettings(data) {
    return apiClient.patch('/settings/email', data)
  },

  testEmail: connectionTest(async (email) => {
    return apiClient.post('/settings/email/test', { email })
  }),

  async getSmtpOAuthAuthorizeUrl(redirectUri) {
    return apiClient.post('/settings/email/oauth/authorize-url', redirectUri ? { redirect_uri: redirectUri } : {})
  },

  async revokeSmtpOAuth() {
    return apiClient.post('/settings/email/oauth/revoke', {})
  },

  async getSmtpOAuthProviders() {
    return apiClient.get('/settings/email/oauth/providers')
  },

  // Expiry Alerts
  async getExpiryAlerts() {
    return apiClient.get('/system/alerts/expiry')
  },

  async updateExpiryAlerts(data) {
    return apiClient.put('/system/alerts/expiry', data)
  },

  async checkExpiryAlerts() {
    return apiClient.post('/system/alerts/expiry/check')
  },

  // Webhooks
  async getWebhooks() {
    return apiClient.get('/webhooks')
  },

  async createWebhook(data) {
    return apiClient.post('/webhooks', data)
  },

  async updateWebhook(id, data) {
    return apiClient.put(`/webhooks/${id}`, data)
  },

  async deleteWebhook(id) {
    return apiClient.delete(`/webhooks/${id}`)
  },

  async toggleWebhook(id) {
    return apiClient.post(`/webhooks/${id}/toggle`)
  },

  testWebhook: connectionTest(async (id) => {
    return apiClient.post(`/webhooks/${id}/test`)
  }),

  async getWebhookDeliveries(id, { page = 1, perPage = 25, status } = {}) {
    // URLSearchParams stringifies whatever it is given, so an explicit null
    // used to reach the wire as the literal "null".
    return apiClient.get(`/webhooks/${id}/deliveries${buildQueryString({ page, per_page: perPage, status })}`)
  },

  async retryWebhookDelivery(id, deliveryId) {
    return apiClient.post(`/webhooks/${id}/deliveries/${deliveryId}/retry`)
  },

  // Encryption
  async getEncryptionStatus() {
    return apiClient.get('/system/security/encryption-status')
  },

  async enableEncryption() {
    return apiClient.post('/system/security/enable-encryption')
  },

  async disableEncryption() {
    return apiClient.post('/system/security/disable-encryption')
  },

  // New data key, every stored value re-encrypted under it; 202 while nodes lag (run again)
  async rotateDataKey() {
    return apiClient.post('/system/security/rotate-encryption-key')
  },

  // Where the session key comes from and how its rotation applies (never the key itself)
  async getSecretsStatus() {
    return apiClient.get('/system/security/secrets-status')
  },

  // Encryption on: stored under the data key, no restart; off: environment file and restart
  async rotateSessionKey() {
    return apiClient.post('/system/security/rotate-secrets', {})
  },

  // Encrypts only the keys still stored in the clear; encrypted ones are skipped
  async encryptAllKeys() {
    return apiClient.post('/system/security/encrypt-all-keys', { dry_run: false })
  },

  async downloadMasterKey() {
    return apiClient.get('/system/security/master-key/download', {
      responseType: 'blob'
    })
  },

  // Security Anomalies
  async getSecurityAnomalies() {
    return apiClient.get('/system/security/anomalies')
  },

  // Syslog
  async getSyslogConfig() {
    return apiClient.get('/system/audit/syslog')
  },

  async updateSyslogConfig(data) {
    return apiClient.put('/system/audit/syslog', data)
  },

  testSyslog: connectionTest(async () => {
    return apiClient.post('/system/audit/syslog/test')
  }),

  // Certificate Transparency
  async getCTSettings() {
    return apiClient.get('/settings/ct')
  },

  async updateCTSettings(data) {
    return apiClient.patch('/settings/ct', data)
  },

  // Generic certificate auto-renewal
  async getAutoRenewalSettings() {
    return apiClient.get('/settings/auto-renewal')
  },

  async updateAutoRenewalSettings(data) {
    return apiClient.patch('/settings/auto-renewal', data)
  },

  async runAutoRenewalNow() {
    return apiClient.post('/settings/auto-renewal/run')
  }
}
