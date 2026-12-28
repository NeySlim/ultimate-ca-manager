/**
 * Certificate Authorities Service
 */
import { apiClient, buildQueryString } from './apiClient'
import { runInBatches } from '../lib/bulkChunks'
import { OPENING_REUSE_MS, peekRead, sharedRequest } from '../lib/sharedRequest'

export const casService = {
  // `reuse`: a screen opening may take the list another one just read. `for`: the CAs where the
  // caller holds that permission (#464), for a selector of an action limited to some CAs
  async getAll({ reuse = false, for: perm } = {}) {
    const path = perm ? `/cas?for=${encodeURIComponent(perm)}` : '/cas'
    return sharedRequest(perm ? `cas:${perm}` : 'cas', () => apiClient.get(path), { reuseMs: reuse ? OPENING_REUSE_MS : 0 })
  },

  peekAll({ for: perm } = {}) {
    return peekRead(perm ? `/cas?for=${encodeURIComponent(perm)}` : '/cas')
  },

  // One PEM certificate read in the detail shape, for the creation form (#474); nothing is stored
  async prefill(pem) {
    return apiClient.post('/cas/prefill', { pem })
  },

  async getById(id) {
    return apiClient.get(`/cas/${id}`)
  },

  async create(data) {
    return apiClient.post('/cas', data)
  },

  async update(id, data) {
    return apiClient.patch(`/cas/${id}`, data)
  },

  async delete(id) {
    return apiClient.delete(`/cas/${id}`)
  },

  // The CA with its sub-CAs and their certificates (#490): what would go, then the deletion itself
  async deleteTreePreview(id) {
    return apiClient.get(`/cas/${id}/delete-tree`)
  },

  async deleteTree(id, confirm, revocationReason) {
    return apiClient.post(`/cas/${id}/delete-tree`,
      revocationReason ? { confirm, revocation_reason: revocationReason } : { confirm })
  },

  // How many final revocations the deletion of these CAs keeps for their return
  async keptRevocations(ids) {
    const res = await apiClient.get(`/cas/kept-revocations?ids=${ids.join(',')}`)
    return (res?.data ?? res)?.kept_revocations || 0
  },

  // What turning the CA/Browser Forum mode on would break (#483); changes nothing
  async cabfPreflight(id) {
    return apiClient.get(`/cas/${id}/cabf-preflight`)
  },

  // Parent whose signature cannot be verified here: linked or unlinked on an explicit confirmation
  async confirmParent(id, parentId) {
    return apiClient.post(`/cas/${id}/parent-confirmation`, { parent_id: parentId, confirm: true })
  },

  async withdrawParent(id) {
    return apiClient.delete(`/cas/${id}/parent-confirmation`, { body: { confirm: true } })
  },

  async import(formData) {
    // FormData for file upload
    return apiClient.upload('/cas/import', formData)
  },

  async export(id, format = 'pem', options = {}) {
    return apiClient.post(`/cas/${id}/export`, {
      format,
      include_key: options.includeKey ?? false,
      include_chain: options.includeChain ?? false,
      password: options.password,
      legacy: options.legacy ?? false,
      ...(options.chainVariant ? { chain_variant: options.chainVariant } : {}),
    }, { responseType: 'blob' })
  },

  async exportAll(format = 'pem', options = {}) {
    return apiClient.post(`/cas/export`, {
      format,
      include_chain: options.includeChain ?? false,
      password: options.password,
      ...(options.chainVariant ? { chain_variant: options.chainVariant } : {}),
    }, { responseType: 'blob' })
  },

  // Cross-certificates (#400)
  async getChainUsage(id) {
    return apiClient.get(`/cas/${id}/chain-usage`)
  },

  async getCrossCertificates(id) {
    return apiClient.get(`/cas/${id}/cross-certificates`)
  },

  async attachCrossCertificate(id, certificate, { served = false } = {}) {
    return apiClient.post(`/cas/${id}/cross-certificates`, { certificate, served })
  },

  async setCrossCertificateServed(id, xid, served) {
    return apiClient.patch(`/cas/${id}/cross-certificates/${xid}`, { served })
  },

  async detachCrossCertificate(id, xid) {
    return apiClient.delete(`/cas/${id}/cross-certificates/${xid}`)
  },

  async exportCrossCertificate(id, xid, format = 'pem') {
    return apiClient.get(`/cas/${id}/cross-certificates/${xid}/export${buildQueryString({ format })}`, { responseType: 'blob' })
  },

  async crossSign(issuerId, { subjectCaId, validityDays, pathLength } = {}) {
    const body = { subject_ca_id: subjectCaId }
    if (validityDays) body.validity_days = validityDays
    if (pathLength !== undefined && pathLength !== null && pathLength !== '') body.path_length = pathLength
    return apiClient.post(`/cas/${issuerId}/cross-sign`, body)
  },

  async getChainVariants(id) {
    return apiClient.get(`/cas/${id}/chain-variants`)
  },

  // Repairs of records damaged before cross-certificates existed
  async getCrossFindings() {
    return apiClient.get('/cas/cross-findings')
  },

  async convertToCross(id) {
    return apiClient.post(`/cas/${id}/convert-to-cross`, {})
  },

  async restorePrimary(id, certificate) {
    return apiClient.post(`/cas/${id}/restore-primary`, { certificate })
  },

  /**
   * Take a CA offline.
   * - mode 'password_protected': returns JSON (CA payload)
   * - mode 'file_exported': returns a Blob (encrypted .key file to save locally)
   */
  // Revoke an intermediate CA from its parent (#343): RFC 5280 reason name,
  // optional invalidity date (ISO 8601)
  /** certificates: SHA-256 fingerprints of the others of its key; undefined leaves the server's rule */
  async revoke(id, { reason = 'unspecified', invalidityDate = null, certificates } = {}) {
    const body = { reason }
    if (certificates) body.certificates = certificates
    if (invalidityDate) body.invalidity_date = invalidityDate
    return apiClient.post(`/cas/${id}/revoke`, body)
  },

  async uploadKey(id, keyPem, passphrase = null) {
    return apiClient.post(`/cas/${id}/key`, { key: keyPem, passphrase })
  },

  // Keys of an HSM provider whose public key is this keyless CA's certificate's (#458)
  async listMatchingHsmKeys(id, providerId) {
    return apiClient.get(`/cas/${id}/hsm-keys?provider_id=${encodeURIComponent(providerId)}`)
  },

  async attachHsmKey(id, providerId, keyIdentifier) {
    return apiClient.post(`/cas/${id}/hsm-key`, { provider_id: providerId, key_identifier: keyIdentifier })
  },

  async takeOffline(id, { password, mode = 'password_protected' } = {}) {
    if (mode === 'file_exported') {
      return apiClient.post(
        `/cas/${id}/offline`,
        { password, mode },
        { responseType: 'blob' }
      )
    }
    return apiClient.post(`/cas/${id}/offline`, { password, mode })
  },

  /**
   * Restore an offline CA.
   * - password_protected: pass { password }
   * - file_exported: pass { password, keyFile: File }
   */
  async restore(id, { password, keyFile } = {}) {
    if (keyFile) {
      const fd = new FormData()
      fd.append('password', password || '')
      fd.append('key_file', keyFile)
      return apiClient.upload(`/cas/${id}/restore`, fd)
    }
    return apiClient.post(`/cas/${id}/restore`, { password })
  },

  async getCertificates(id, filters = {}) {
    return apiClient.get(`/cas/${id}/certificates${buildQueryString(filters)}`)
  },

  // External-CSR lifecycle (#298)
  async downloadCsr(id) {
    return apiClient.get(`/cas/${id}/csr`, { responseType: 'blob' })
  },

  /**
   * Install the externally signed certificate.
   * - pass { pemContent } for pasted PEM
   * - pass { file } for an uploaded file (PEM or DER)
   * - pass { crossMode: 'replace' } to overwrite the current certificate of another issuer
   */
  async uploadCertificate(id, { pemContent, file, crossMode } = {}) {
    if (file) {
      const fd = new FormData()
      fd.append('file', file)
      if (crossMode) fd.append('cross_mode', crossMode)
      return apiClient.upload(`/cas/${id}/certificate`, fd)
    }
    return apiClient.post(`/cas/${id}/certificate`, {
      pem_content: pemContent,
      ...(crossMode ? { cross_mode: crossMode } : {}),
    })
  },

  // A root whose certificate serial is not positive (RFC 5280 §4.1.2.2): reissued with the same key
  async previewReissue(id) {
    return apiClient.get(`/cas/${id}/reissue-same-key`)
  },

  async reissueSameKey(id, body = {}) {
    return apiClient.post(`/cas/${id}/reissue-same-key`, body)
  },

  async downloadPreviousCertificate(id, rowId) {
    return apiClient.get(`/cas/${id}/previous-certificates/${rowId}`, { responseType: 'blob' })
  },

  // The other certificates of the CA's key: replaced ones, cross-certificates, copies held as another CA
  async getKeyCertificates(id) {
    return apiClient.get(`/cas/${id}/key-certificates`)
  },

  /** @param {{certificates: string[], reason: string}} body - SHA-256 fingerprints */
  async revokeKeyCertificates(id, body) {
    return apiClient.post(`/cas/${id}/key-certificates/revoke`, body)
  },

  async revokeCrossCertificate(id, crossId, { reason } = {}) {
    return apiClient.post(`/cas/${id}/cross-certificates/${crossId}/revoke`, { reason })
  },

  async renewCsr(id, { digest } = {}) {
    return apiClient.post(`/cas/${id}/renew-csr`, digest ? { digest } : {})
  },

  /**
   * Install an externally-generated CRL on a key-less/offline CA (#302).
   * - pass { pemContent } for pasted PEM
   * - pass { file } for an uploaded file (PEM or DER)
   * - confirmMissing: the fingerprint of the revocations the CRL lacks (409), to install it without them
   */
  async uploadCrl(id, { pemContent, file, confirmMissing } = {}) {
    if (file) {
      const fd = new FormData()
      fd.append('file', file)
      if (confirmMissing) fd.append('confirm_missing', confirmMissing)
      return apiClient.upload(`/cas/${id}/crl`, fd)
    }
    return apiClient.post(`/cas/${id}/crl`, { pem_content: pemContent, ...(confirmMissing ? { confirm_missing: confirmMissing } : {}) })
  },

  /** The revocations the CRL served lacks, as CSV: what to revoke where the key is kept. all: every one the next CRL must carry. */
  async missingRevocations(id, { all = false } = {}) {
    return apiClient.get(`/cas/${id}/crl/missing?format=csv${all ? '&all=true' : ''}`, { responseType: 'blob' })
  },

  // Bulk operations
  async bulkDelete(ids) {
    return runInBatches(ids, (batch) =>
      apiClient.post('/cas/bulk/delete', { ids: batch }))
  },
  async bulkExport(ids, format = 'pem') {
    return apiClient.post('/cas/bulk/export', { ids, format }, { responseType: 'blob' })
  },

  // Chain repair
  async getChainRepairStatus() {
    return apiClient.get('/system/chain-repair')
  },

  async runChainRepair() {
    return apiClient.post('/system/chain-repair/run')
  }
}
