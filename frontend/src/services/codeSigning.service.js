/**
 * Code signing (#537): the profiles, the API keys bound to them and the journal of what they signed.
 * A signature itself is asked by a CI with such a key, never from here.
 */
import { apiClient, buildQueryString } from './apiClient'
import { OPENING_REUSE_MS, sharedRequest } from '../lib/sharedRequest'

const BASE = '/code-signing'

export const codeSigningService = {
  // `reuse`: a panel may take the list another one just read
  async getProfiles({ reuse = false } = {}) {
    return sharedRequest('code-signing-profiles', () => apiClient.get(`${BASE}/profiles`), { reuseMs: reuse ? OPENING_REUSE_MS : 0 })
  },

  async createProfile(data) {
    return apiClient.post(`${BASE}/profiles`, data)
  },

  async updateProfile(id, data) {
    return apiClient.put(`${BASE}/profiles/${id}`, data)
  },

  async deleteProfile(id) {
    return apiClient.delete(`${BASE}/profiles/${id}`)
  },

  // The answer holds the key, this once
  async createKey(id, data) {
    return apiClient.post(`${BASE}/profiles/${id}/keys`, data)
  },

  // Newest first. Filters: digest, profile, certificate, key, state, since, until, page, per_page
  async getSignatures(filters = {}) {
    return apiClient.get(`${BASE}/signatures${buildQueryString(filters)}`)
  },

  async getSignature(id) {
    return apiClient.get(`${BASE}/signatures/${id}`)
  },
}
