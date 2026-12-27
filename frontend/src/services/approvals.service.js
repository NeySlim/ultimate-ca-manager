/**
 * Approval Requests Service
 */
import { apiClient } from './apiClient'

export const approvalsService = {
  async list(status = 'pending') {
    const query = status !== 'all' ? `?status=${status}` : '?status=all'
    return apiClient.get(`/approvals${query}`)
  },

  async getById(id) {
    return apiClient.get(`/approvals/${id}`)
  },

  /** *termsDigest*: the terms the approver read, '' when they could not be told; the server refuses to issue any other. */
  async approve(id, comment, termsDigest) {
    return apiClient.post(`/approvals/${id}/approve`, { comment, terms_digest: termsDigest ?? '' })
  },

  async reject(id, comment) {
    return apiClient.post(`/approvals/${id}/reject`, { comment })
  },

  async getStats() {
    return apiClient.get('/approvals/stats')
  },
}
