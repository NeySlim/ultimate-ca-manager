/**
 * Database Admin Service
 * Manage backend (SQLite ↔ PostgreSQL): status, test, switch, migrate.
 */
import { apiClient } from './apiClient'
import { connectionTest } from './connectionTest'

export const databaseService = {
  async getStatus() {
    return apiClient.get('/database/status')
  },

  testConnection: connectionTest(async (databaseUrl) => {
    return apiClient.post('/database/test', { database_url: databaseUrl })
  }),

  // proof: { password } or, for an account without one, { code }, checked again by the server
  async switchBackend(databaseUrl, proof = {}) {
    return apiClient.post('/database/switch', { database_url: databaseUrl, ...proof })
  },

  async migrateData(databaseUrl, proof = {}) {
    return apiClient.post('/database/migrate', { database_url: databaseUrl, ...proof })
  },
}
