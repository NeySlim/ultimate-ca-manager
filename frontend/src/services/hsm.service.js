/**
 * HSM Service
 */
import { apiClient, buildQueryString } from './apiClient'
import { connectionTest } from './connectionTest'

export const hsmService = {
  async getProviders() {
    return apiClient.get('/hsm/providers')
  },

  async getProvider(id) {
    return apiClient.get(`/hsm/providers/${id}`)
  },

  async getStatus() {
    return apiClient.get('/system/hsm-status')
  },

  async getKeys(providerId) {
    return apiClient.get(`/hsm/keys?provider_id=${providerId}`)
  },

  async getSigningKeys({ providerId = null, unused = true } = {}) {
    const params = {}
    if (providerId) params.provider_id = providerId
    if (unused) params.unused = true
    return apiClient.get(`/hsm/keys${buildQueryString(params)}`)
  },

  async deleteProvider(id) {
    return apiClient.delete(`/hsm/providers/${id}`)
  },

  testProvider: connectionTest(async (id) => {
    return apiClient.post(`/hsm/providers/${id}/test`)
  }),

  // One login attempt on a suspended provider: the module counts it
  retryProvider: connectionTest(async (id) => {
    return apiClient.post(`/hsm/providers/${id}/retry`)
  }),

  async syncKeys(id) {
    return apiClient.post(`/hsm/providers/${id}/sync`)
  },

  async createProvider(data) {
    return apiClient.post('/hsm/providers', data)
  },

  async updateProvider(id, data) {
    return apiClient.put(`/hsm/providers/${id}`, data)
  },

  async addKey(providerId, keyData) {
    return apiClient.post(`/hsm/providers/${providerId}/keys`, keyData)
  },

  async deleteKey(id) {
    return apiClient.delete(`/hsm/keys/${id}`)
  },

  async installDependencies() {
    return apiClient.post('/hsm/dependencies/install')
  }
}
