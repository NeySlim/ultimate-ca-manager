/**
 * Templates Service
 */
import { apiClient, buildQueryString, createCRUDService } from './apiClient'
import { peekRead } from '../lib/sharedRequest'

export const templatesService = {
  ...createCRUDService('templates'),

  peekAll(params) {
    return peekRead(`/templates${buildQueryString(params)}`)
  },

  async duplicate(id) {
    return apiClient.post(`/templates/${id}/duplicate`)
  },

  async export(id) {
    return apiClient.get(`/templates/${id}/export`, {
      responseType: 'blob'
    })
  },

  async exportAll() {
    return apiClient.get('/templates/export', {
      responseType: 'blob'
    })
  },

  async import(formData) {
    return apiClient.upload('/templates/import', formData)
  },

  async bulkDelete(ids) {
    return apiClient.post('/templates/bulk/delete', { ids })
  },

  // CA-Template pinning methods
  async getForCA(caId) {
    return apiClient.get(`/templates?ca_id=${caId}`)
  },

  /** Every template with its pin status, inactive ones included, so a pin can still be removed. */
  async getAllForCA(caId) {
    return apiClient.get(`/templates?ca_id=${caId}&active=false`)
  },

  async pinToCA(caId, templateId) {
    return apiClient.post(`/cas/${caId}/templates/${templateId}/pin`)
  },

  async unpinFromCA(caId, templateId) {
    return apiClient.delete(`/cas/${caId}/templates/${templateId}/pin`)
  },

  async getForCAWithPinStatus(caId) {
    return apiClient.get(`/cas/${caId}/templates`)
  }
}
