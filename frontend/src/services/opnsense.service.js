/**
 * OpnSense Import Service
 */
import { apiClient } from './apiClient'
import { connectionTest } from './connectionTest'

// The verdict is read on the raw answer, before the method unwraps its data
const postTest = connectionTest((config) => apiClient.post('/import/opnsense/test', config))

export const opnsenseService = {
  async test(config) {
    const response = await postTest(config)
    return response.data || response
  },

  async import(config) {
    const response = await apiClient.post('/import/opnsense/import', config)
    return response.data || response
  }
}
