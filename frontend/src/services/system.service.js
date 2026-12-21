/**
 * System Service
 */
import { apiClient, buildQueryString } from './apiClient'
import { OPENING_REUSE_MS, sharedRequest } from '../lib/sharedRequest'

export const systemService = {
  // Version/Updates
  async getVersion() {
    return apiClient.get('/system/updates/version')
  },

  // Backup Management
  async listBackups(params = {}) {
    return apiClient.get(`/system/backups${buildQueryString(params)}`)
  },

  async bulkDeleteBackups(filenames) {
    return apiClient.post('/system/backups/bulk-delete', { filenames })
  },

  async runBackupRetention() {
    return apiClient.post('/system/backups/run-retention')
  },

  async backup(password) {
    // Returns JSON with backup info (file saved on server)
    return apiClient.post('/system/backup', { password })
  },

  async downloadBackup(filename) {
    // Download saved backup file
    return apiClient.download(`/system/backup/${encodeURIComponent(filename)}/download`)
  },

  async downloadLogBundle() {
    // Diagnostic log bundle (ZIP): ucm.log + error.log + journal + system.txt
    return apiClient.download('/system/logs/bundle')
  },

  async getApplicationLog(params = {}) {
    // Tail of the application log, redacted and parsed into records
    return apiClient.get(`/system/logs${buildQueryString(params)}`)
  },

  async deleteBackup(filename) {
    return apiClient.delete(`/system/backup/${encodeURIComponent(filename)}`)
  },

  // The archive travels as multipart form data, never read into memory or encoded.
  async restore(file, password, { onProgress } = {}) {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('password', password)
    
    return apiClient.upload('/system/restore', formData, { onProgress })
  },

  // Database Management
  async getDatabaseStats() {
    return apiClient.get('/system/database/stats')
  },

  async optimizeDatabase() {
    return apiClient.post('/system/database/optimize')
  },

  async integrityCheck() {
    return apiClient.post('/system/database/integrity-check')
  },

  async exportDatabase() {
    return apiClient.get('/system/database/export', {
      responseType: 'blob'
    })
  },

  async resetDatabase() {
    return apiClient.post('/system/database/reset')
  },

  // HTTPS Certificate Management
  async getHttpsCertInfo() {
    return apiClient.get('/system/https/cert-info')
  },

  async regenerateHttpsCert(data) {
    return apiClient.post('/system/https/regenerate', data)
  },

  async unbindHttpsCert() {
    return apiClient.post('/system/https/unbind')
  },

  async applyHttpsCert(certData) {
    return apiClient.post('/system/https/apply', certData)
  },

  async getHttpsNameCheck(certId) {
    return apiClient.get(`/system/https/name-check?cert_id=${encodeURIComponent(certId)}`)
  },

  // Logs
  async getLogs(limit = 100) {
    return apiClient.get(`/system/logs?lines=${limit}`)
  },

  // Service Management
  // `reuse`: a screen opening may take the answer another one just got (Settings sections)
  async getServiceStatus({ reuse = false } = {}) {
    return sharedRequest('system/service/status', () => apiClient.get('/system/service/status'),
      { reuseMs: reuse ? OPENING_REUSE_MS : 0 })
  },

  async getFipsPreflight() {
    return apiClient.get('/system/fips-preflight')
  },

  async getComplianceProfiles() {
    return apiClient.get('/system/compliance-profiles')
  },

  async getCompliancePreflight(profile, caId) {
    return apiClient.get(`/system/compliance-preflight${buildQueryString({ profile, ca: caId })}`)
  },

  async restartService() {
    return apiClient.post('/system/service/restart')
  },

  // Scheduler
  async getSchedulerTasks() {
    return apiClient.get('/system/scheduler')
  },

  async runSchedulerTask(name) {
    return apiClient.post(`/system/scheduler/${encodeURIComponent(name)}/run`)
  }
}
