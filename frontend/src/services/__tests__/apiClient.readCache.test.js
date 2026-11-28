/**
 * apiClient fills the tab's read memory and empties it: every write of the tab (answered, refused
 * or lost), every 401, the end of a restore and a page shown again from the back-forward cache.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { apiClient, holdSignOut, resetLoginRedirect } from '../apiClient'
import { peekRead, setLiveEvents, setReadAccount } from '../../lib/sharedRequest'

const json = (body, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  headers: new Headers({ 'content-type': 'application/json' }),
  json: () => Promise.resolve(body),
})

// A fetch the test answers when it chooses
function deferred() {
  let resolve
  let reject
  const promise = new Promise((ok, ko) => { resolve = ok; reject = ko })
  return { promise, resolve, reject }
}

describe('apiClient and the read memory', () => {
  const originalFetch = global.fetch
  const originalLocation = window.location

  beforeEach(() => {
    global.fetch = vi.fn()
    delete window.location
    window.location = { pathname: '/certificates', search: '', hash: '', href: '' }
    setReadAccount({ key: 'alice', grant: 'admin' })
    setLiveEvents(true)
  })

  afterEach(() => {
    resetLoginRedirect()
    global.fetch = originalFetch
    window.location = originalLocation
    vi.restoreAllMocks()
  })

  async function kept(endpoint = '/certificates?page=1', body = { data: ['old'] }) {
    global.fetch.mockResolvedValueOnce(json(body))
    await apiClient.get(endpoint)
    expect(peekRead(endpoint)).toEqual(body)
  }

  it('keeps the answer of a listed route, in this tab only (no web storage)', async () => {
    const stored = vi.spyOn(Storage.prototype, 'setItem')
    await kept()
    expect(stored).not.toHaveBeenCalled()
  })

  // I18
  it.each([
    ['post', (c) => c.post('/certificates/1/revoke', { reason: 'keyCompromise' })],
    ['put', (c) => c.put('/templates/1', {})],
    ['patch', (c) => c.patch('/certificates/1', { descr: 'x' })],
    ['delete', (c) => c.delete('/certificates/1')],
    ['upload', (c) => c.upload('/certificates/import', new FormData())],
    ['request with a method', (c) => c.request('/certificates/1/renew', { method: 'POST' })],
  ])('a %s that succeeds forgets before its caller goes on', async (_, write) => {
    await kept()
    global.fetch.mockResolvedValueOnce(json({ data: {} }))
    await write(apiClient)
    expect(peekRead('/certificates?page=1')).toBeUndefined()
  })

  it('a write lost on the way (network error) forgets too', async () => {
    await kept()
    global.fetch.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await expect(apiClient.post('/certificates/1/revoke', {})).rejects.toMatchObject({ status: 0 })
    expect(peekRead('/certificates?page=1')).toBeUndefined()
  })

  it('nothing kept is shown while a write is under way', async () => {
    await kept()
    const write = deferred()
    global.fetch.mockReturnValueOnce(write.promise)
    const sent = apiClient.post('/certificates/1/revoke', {})
    expect(peekRead('/certificates?page=1')).toBeUndefined()
    write.resolve(json({ data: {} }))
    await sent
  })

  it('a read answered while a write is under way is not kept after it', async () => {
    const write = deferred()
    global.fetch.mockReturnValueOnce(write.promise)
    const sent = apiClient.post('/certificates/1/revoke', {})
    global.fetch.mockResolvedValueOnce(json({ data: ['during'] }))
    await apiClient.get('/certificates?page=1')
    write.resolve(json({ data: {} }))
    await sent
    expect(peekRead('/certificates?page=1')).toBeUndefined()
  })

  it('a read answered while a write is under way is neither shown during it nor after it', async () => {
    const write = deferred()
    global.fetch.mockReturnValueOnce(write.promise)
    const sent = apiClient.post('/certificates/1/revoke', {})
    global.fetch.mockResolvedValueOnce(json({ data: [{ id: 1, status: 'valid' }] }))
    await apiClient.get('/certificates?page=1')
    expect(peekRead('/certificates?page=1')).toBeUndefined()
    write.resolve(json({ data: {} }))
    await sent
    expect(peekRead('/certificates?page=1')).toBeUndefined()
  })

  it('an upload under way keeps nothing a read answers', async () => {
    const write = deferred()
    global.fetch.mockReturnValueOnce(write.promise)
    const sent = apiClient.upload('/certificates/import', new FormData())
    global.fetch.mockResolvedValueOnce(json({ data: ['during'] }))
    await apiClient.get('/certificates?page=1')
    expect(peekRead('/certificates?page=1')).toBeUndefined()
    write.resolve(json({ data: {} }))
    await sent
  })

  it('a read sent before a write and answered after it is never kept', async () => {
    const read = deferred()
    global.fetch.mockReturnValueOnce(read.promise)
    const reading = apiClient.get('/certificates?page=1')
    global.fetch.mockResolvedValueOnce(json({ data: {} }))
    await apiClient.post('/certificates/1/revoke', {})
    read.resolve(json({ data: ['before the revocation'] }))
    await reading
    expect(peekRead('/certificates?page=1')).toBeUndefined()
  })

  // I17
  it.each([[403], [404], [500]])('a read answered %i drops the answer kept for it', async (status) => {
    await kept('/cas', { data: [{ id: 1 }] })
    global.fetch.mockResolvedValueOnce(json({ detail: 'no' }, status))
    await expect(apiClient.get('/cas')).rejects.toMatchObject({ status })
    expect(peekRead('/cas')).toBeUndefined()
  })

  // I15
  it('a 401 on any route forgets everything', async () => {
    await kept('/cas', { data: [{ id: 1 }] })
    // The 401 of /settings/general, then the session check that finds the session gone
    global.fetch.mockResolvedValueOnce(json({ detail: 'expired' }, 401))
    global.fetch.mockResolvedValueOnce(json({ data: { authenticated: false } }))
    await expect(apiClient.get('/settings/general')).rejects.toMatchObject({ status: 401 })
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('a 401 of a download forgets everything', async () => {
    await kept('/cas', { data: [{ id: 1 }] })
    global.fetch.mockResolvedValueOnce({ ok: false, status: 401, headers: new Headers() })
    await expect(apiClient.download('/certificates/1/export')).rejects.toThrow()
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('the end of a restore forgets everything', async () => {
    await kept('/cas', { data: [{ id: 1 }] })
    holdSignOut(false)
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('a page shown again from the back-forward cache forgets everything; a fresh load keeps', async () => {
    await kept('/cas', { data: [{ id: 1 }] })
    const shown = (persisted) => {
      const event = new Event('pageshow')
      Object.defineProperty(event, 'persisted', { value: persisted })
      window.dispatchEvent(event)
    }
    shown(false)
    expect(peekRead('/cas')).toEqual({ data: [{ id: 1 }] })
    shown(true)
    expect(peekRead('/cas')).toBeUndefined()
  })
})
