/**
 * Certificate Signing Requests Service
 */
import { apiClient, buildQueryString } from './apiClient'
import { runInBatches } from '../lib/bulkChunks'

// A count of days stays validity_days; an object already names its field (#477)
const validityFields = (validity) => (validity && typeof validity === 'object' ? validity : { validity_days: validity })

export const csrsService = {
  async getAll(filters = {}) {
    return apiClient.get(`/csrs${buildQueryString(filters)}`)
  },

  async getHistory(filters = {}) {
    return apiClient.get(`/csrs/history${buildQueryString(filters)}`)
  },

  async getById(id) {
    return apiClient.get(`/csrs/${id}`)
  },

  async create(data) {
    return apiClient.post('/csrs', data)
  },

  async upload(pemData) {
    return apiClient.post('/csrs/upload', { pem: pemData })
  },

  async import(formData) {
    return apiClient.upload('/csrs/import', formData)
  },

  async export(id) {
    return apiClient.get(`/csrs/${id}/export`, {
      responseType: 'blob'
    })
  },

  // extra_sans: { san_dns, san_ip, san_email, san_uri } added to the request's names;
  // options: { override_unique_subject } once the operator confirmed a taken subject
  // validity: a count of days, or the fields of a duration ({ validity_days } or { validity_seconds })
  async sign(id, ca_id, validity, cert_type = 'server', extra_ekus = [], extra_sans = {}, options = {}) {
    const payload = { ca_id, ...validityFields(validity), cert_type, ...extra_sans, ...options }
    if (Array.isArray(extra_ekus) && extra_ekus.length) payload.extra_ekus = extra_ekus
    return apiClient.post(`/csrs/${id}/sign`, payload)
  },

  // The names a certificate signed from *pem* with the sign body's cert_type, template_id
  // and added names will carry, as the signature computes them ({ sans: ['DNS:x', ...] })
  async previewSans(pem, body = {}) {
    return apiClient.post('/csrs/preview-sans', { ...body, pem })
  },

  // A signed request back in the pending list, to be signed again
  async resubmit(id) {
    return apiClient.post(`/csrs/${id}/resubmit`)
  },

  async delete(id) {
    return apiClient.delete(`/csrs/${id}`)
  },

  async uploadKey(id, keyPem, passphrase = null) {
    return apiClient.post(`/csrs/${id}/key`, { 
      key: keyPem,
      passphrase 
    })
  },

  async download(id) {
    return apiClient.get(`/csrs/${id}/export`, {
      responseType: 'blob'
    })
  },

  // Private key of a CSR generated in UCM (read:private_keys). A password
  // travels in the POST body only, never the query string.
  async downloadKey(id, password = null) {
    if (password) {
      return apiClient.post(`/csrs/${id}/export`, { format: 'key', password }, {
        responseType: 'blob'
      })
    }
    return apiClient.get(`/csrs/${id}/export?format=key`, {
      responseType: 'blob'
    })
  },

  // Bulk operations
  async bulkSign(ids, ca_id, validity = 365) {
    return runInBatches(ids, (batch) =>
      apiClient.post('/csrs/bulk/sign', { ids: batch, ca_id, ...validityFields(validity) }))
  },
  async bulkDelete(ids) {
    return runInBatches(ids, (batch) =>
      apiClient.post('/csrs/bulk/delete', { ids: batch }))
  }
}
