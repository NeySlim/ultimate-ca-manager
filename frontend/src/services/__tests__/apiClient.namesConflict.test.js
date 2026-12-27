/** A request refused for its names says, in the page's language, which name falls under which policy. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import i18next from 'i18next'
import en from '../../i18n/locales/en.json'
import fr from '../../i18n/locales/fr.json'
import { apiClient } from '../apiClient'

const body = {
  type: 'urn:ucm:problem:names-need-separate-approvals', status: 409, message: 'server text',
  details: { groups: [{ policy: 'Prod & co', names: ['a.prod.test'], more: 0 }, { policy: 'General', names: ['a.test', 'b.test', 'c.test'], more: 4 }] },
}
const answer = (sent) => ({ ok: false, status: 409, headers: new Headers({ 'content-type': 'application/problem+json' }), json: () => Promise.resolve(sent) })

describe('names that need separate approvals', () => {
  const originalFetch = global.fetch
  beforeEach(async () => {
    global.fetch = vi.fn()
    await i18next.init({ lng: 'fr', fallbackLng: 'en', resources: { en: { translation: en }, fr: { translation: fr } }, interpolation: { escapeValue: false } })
  })
  afterEach(() => { global.fetch = originalFetch })

  it('names both groups and both ways out', async () => {
    global.fetch.mockResolvedValueOnce(answer(body))
    const error = await apiClient.post('/certificates', {}).catch((e) => e)
    expect(error.status).toBe(409)
    expect(error.message).toContain('(Prod & co: a.prod.test; General: a.test, b.test, c.test (+4))')
    expect(error.message).toContain('le motif example.com couvre les deux')
  })

  it('keeps the server text of any other refusal, and of one without its groups', async () => {
    for (const sent of [{ ...body, type: 'about:blank' }, { ...body, details: undefined }]) {
      global.fetch.mockResolvedValueOnce(answer(sent))
      await expect(apiClient.post('/certificates', {})).rejects.toMatchObject({ message: 'server text' })
    }
  })
})
