/**
 * Certificates Service
 */
import i18next from 'i18next'
import { apiClient, buildQueryString } from './apiClient'
import { runInBatches } from '../lib/bulkChunks'
import { privateKeyPem } from '../lib/pem'
import { peekRead } from '../lib/sharedRequest'

/** The list's query: an empty ca_tag, which buildQueryString drops, asks for the certificates without a tag (#499). */
function listQuery(filters) {
  const query = buildQueryString(filters)
  return filters.ca_tag?.includes('') ? `${query}${query ? '&' : '?'}ca_tag=` : query
}

export const certificatesService = {
  async getAll(filters = {}) {
    return apiClient.get(`/certificates${listQuery(filters)}`)
  },

  peekAll(filters = {}) {
    return peekRead(`/certificates${listQuery(filters)}`)
  },

  async getStats() {
    return apiClient.get('/certificates/stats')
  },

  peekStats() {
    return peekRead('/certificates/stats')
  },

  // One PEM certificate read in the detail shape, for the issue form (#474); nothing is stored
  async prefill(pem) {
    return apiClient.post('/certificates/prefill', { pem })
  },

  async getById(id) {
    return apiClient.get(`/certificates/${id}`)
  },

  async create(data) {
    return apiClient.post('/certificates', data)
  },

  async rename(id, descr) {
    return apiClient.patch(`/certificates/${id}`, { descr })
  },

  // An empty comment removes it (#454)
  async updateComment(id, comment) {
    return apiClient.patch(`/certificates/${id}`, { comment })
  },

  // revokeRelated: also revoke the other member of a hybrid pair (server default: true)
  async revoke(id, reason, { revokeRelated, revokePrevious } = {}) {
    return apiClient.post(`/certificates/${id}/revoke`, {
      reason,
      ...(revokeRelated !== undefined && { revoke_related: !!revokeRelated }),
      ...(revokePrevious !== undefined && { revoke_previous: !!revokePrevious }),
    })
  },

  // The certificates a renewal in place replaced, latest first
  async getVersions(id) {
    return apiClient.get(`/certificates/${id}/versions`)
  },

  async cancelPlannedRevocation(id) {
    return apiClient.delete(`/certificates/${id}/planned-revocation`)
  },

  async unhold(id) {
    return apiClient.post(`/certificates/${id}/unhold`)
  },

  // A revocation no CRL or OCSP answer carried (#450); acknowledgeUnknown for one older than the record of it
  async liftLocalRevocation(id, { acknowledgeUnknown = false } = {}) {
    return apiClient.post(`/certificates/${id}/lift-local-revocation`, {
      confirm: true,
      ...(acknowledgeUnknown && { acknowledge_unknown_publication: true }),
    })
  },

  async renew(id, body = {}) {
    return apiClient.post(`/certificates/${id}/renew`, body)
  },

  async export(id, format = 'pem', options = {}) {
    return apiClient.post(`/certificates/${id}/export`, {
      format,
      include_key: options.includeKey ?? false,
      include_chain: options.includeChain ?? false,
      include_root: options.includeRoot ?? false,
      password: options.password,
      legacy: options.legacy ?? false,
      ...(options.chainVariant ? { chain_variant: options.chainVariant } : {}),
    }, { responseType: 'blob' })
  },

  /** The private key alone, as text: for the clipboard, never kept. Same route, right and audit entry as its download. Throws on an answer that is not a key. */
  async exportKeyPem(id) {
    const key = privateKeyPem(await apiClient.post(`/certificates/${id}/export`, { format: 'key' }))
    if (!key) throw new Error(i18next.t('acme.copyKeyNotReceived'))
    return key
  },

  async exportAll(format = 'pem', options = {}) {
    return apiClient.post(`/certificates/export`, {
      format,
      include_chain: options.includeChain ?? false,
      password: options.password
    }, { responseType: 'blob' })
  },

  async delete(id) {
    return apiClient.delete(`/certificates/${id}`)
  },

  async import(formData) {
    // FormData for file upload
    return apiClient.upload('/certificates/import', formData)
  },

  async uploadKey(id, keyPem, passphrase = null) {
    return apiClient.post(`/certificates/${id}/key`, { 
      key: keyPem,
      passphrase 
    })
  },

  // Bulk operations, split at the server's cap of 100 ids per request; relatedOf(id)
  // names the other member of a hybrid pair so both land in the same request
  async bulkRevoke(ids, reason = 'unspecified', { revokeRelated, relatedOf } = {}) {
    return runInBatches(ids, (batch) =>
      apiClient.post('/certificates/bulk/revoke', {
        ids: batch,
        reason,
        ...(revokeRelated !== undefined && { revoke_related: !!revokeRelated }),
      }), { relatedOf })
  },
  async bulkRenew(ids, { relatedOf, body } = {}) {
    return runInBatches(ids, (batch) =>
      apiClient.post('/certificates/bulk/renew', { ids: batch, ...body }), { relatedOf })
  },
  async bulkDelete(ids) {
    return runInBatches(ids, (batch) =>
      apiClient.post('/certificates/bulk/delete', { ids: batch }))
  },
  async bulkExport(ids, format = 'pem') {
    return apiClient.post('/certificates/bulk/export', { ids, format }, { responseType: 'blob' })
  },

  async getComplianceStats() {
    return apiClient.get('/certificates/compliance')
  },

  async submitToCT(certId) {
    return apiClient.post(`/certificates/${certId}/submit-ct`)
  },

  async getLintStatus() {
    return apiClient.get('/certificates/lint/status')
  },

  async lint(certId, profile = 'rfc5280') {
    return apiClient.get(`/certificates/${certId}/lint?profile=${profile}`)
  }
}
