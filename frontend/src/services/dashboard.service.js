/**
 * Dashboard Service
 */
import { apiClient, buildQueryString } from './apiClient'
import { peekRead } from '../lib/sharedRequest'

export const dashboardService = {
  async getStats() {
    return apiClient.get('/dashboard/stats')
  },

  peekStats() {
    return peekRead('/dashboard/stats')
  },

  async getRecentCAs(limit = 5) {
    // Use the CAs endpoint with pagination
    return apiClient.get(`/cas${buildQueryString({ page: 1, per_page: limit })}`)
  },

  async getExpiringCerts(days = 30) {
    // Use the certificates endpoint with expiring filter
    return apiClient.get(`/certificates${buildQueryString({ status: 'expiring', per_page: 10 })}`)
  },

  async getNextExpirations(limit = 6) {
    return apiClient.get(`/dashboard/expiring-certs${buildQueryString({ limit })}`)
  },

  async getActivityLog(limit = 20, offset = 0) {
    return apiClient.get(`/dashboard/activity${buildQueryString({ limit, offset })}`)
  },

  peekActivityLog(limit = 20, offset = 0) {
    return peekRead(`/dashboard/activity${buildQueryString({ limit, offset })}`)
  },

  async getCertificateTrend(days = 7) {
    return apiClient.get(`/dashboard/certificate-trend${buildQueryString({ days })}`)
  },

  peekCertificateTrend(days = 7) {
    return peekRead(`/dashboard/certificate-trend${buildQueryString({ days })}`)
  },

  /** Work queue: `kinds` restricts the items (repeated `kind`), `counts` keeps the full totals. */
  async getQueue(kinds = []) {
    return apiClient.get(`/dashboard/queue${buildQueryString({ kind: kinds })}`)
  },

  async getSystemStatus() {
    return apiClient.get('/dashboard/system-status')
  }
}
