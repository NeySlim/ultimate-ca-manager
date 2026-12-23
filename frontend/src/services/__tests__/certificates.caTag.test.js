/** #499: an empty ca_tag asks for the certificates without a tag, so it reaches the server. */
import { describe, it, expect, vi, beforeEach } from 'vitest'

const api = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../apiClient', async (actual) => ({ ...(await actual()), apiClient: api }))

import { certificatesService } from '../certificates.service'

const asked = async (filters) => { await certificatesService.getAll(filters); return api.get.mock.calls.at(-1)[0] }

describe('certificatesService.getAll: ca_tag', () => {
  beforeEach(() => api.get.mockReset())

  it('sends each tag, and the empty one', async () => {
    expect(await asked({ page: 1, ca_tag: ['Prod', 'A, B'] })).toBe('/certificates?page=1&ca_tag=Prod&ca_tag=A%2C+B')
    expect(await asked({ page: 1, ca_tag: [''] })).toBe('/certificates?page=1&ca_tag=')
    expect(await asked({ ca_tag: ['', 'Prod'] })).toBe('/certificates?ca_tag=Prod&ca_tag=')
    expect(await asked({ page: 1, search: '' })).toBe('/certificates?page=1')
    expect(await asked()).toBe('/certificates')
  })
})
