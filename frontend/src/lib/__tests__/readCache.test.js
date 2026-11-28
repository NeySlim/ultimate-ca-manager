/**
 * The tab's memory of its last reads (C2): what is kept, under which key, for how long, and what
 * forgets it. The pages show it while they read again; apiClient fills and empties it.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import {
  beginRead, keepRead, peekRead, readRoute, setReadAccount, setLiveEvents, resetReads, duringWrite,
  READ_MAX_AGE_MS, READ_MAX_ENTRIES,
} from '../sharedRequest'

const ALICE = { key: 'alice', grant: 'admin' }

function keep(endpoint, value, options) {
  keepRead(beginRead(endpoint, options), value)
}

describe('read memory', () => {
  beforeEach(() => {
    resetReads()
    setReadAccount(ALICE)
    setLiveEvents(true)
  })
  afterEach(() => vi.useRealTimers())

  // I16: key = account + full URL
  it('keeps an answer under its full URL: another filter, page or sort is another entry', () => {
    keep('/certificates?page=1&status=valid&sort_by=cn', { data: ['valid'] })
    expect(peekRead('/certificates?page=1&status=valid&sort_by=cn')).toEqual({ data: ['valid'] })
    expect(peekRead('/certificates?page=1&status=revoked&sort_by=cn')).toBeUndefined()
    expect(peekRead('/certificates?page=1&status=valid&sort_by=valid_to')).toBeUndefined()
    expect(peekRead('/certificates')).toBeUndefined()
  })

  it('a write that ends after a reset still holds the memory back during the next write', async () => {
    let endFirst
    const first = duringWrite(() => new Promise((resolve) => { endFirst = resolve }))
    resetReads()
    setReadAccount(ALICE)
    setLiveEvents(true)
    endFirst()
    await first
    let endSecond
    const second = duringWrite(() => new Promise((resolve) => { endSecond = resolve }))
    keep('/cas', { data: [1] })
    expect(peekRead('/cas')).toBeUndefined()
    endSecond()
    await second
  })

  it('gives each reader its own copy', () => {
    keep('/cas', { data: [{ id: 1 }] })
    peekRead('/cas').data.push({ id: 2 })
    expect(peekRead('/cas').data).toHaveLength(1)
  })

  // I16: explicit inclusion list; never a secret, token, export or download
  it.each([
    ['/settings/general'],
    ['/auth/verify'],
    ['/certificates/12'],
    ['/certificates/12/export?format=pkcs12'],
    ['/cas/3/csr'],
    ['/account/api-keys'],
    ['/acme/eab-credentials'],
    ['/system/backup/list'],
    ['/certificates?page=2&per_page=100'],
    ['/dashboard/activity?limit=20&offset=20'],
    // No socket event tells this tab of another author's change to these
    ['/acme/accounts?per_page=100&page=1'],
    ['/acme/orders'],
    ['/acme/history?page=1&per_page=25'],
    ['/csrs?page=1&per_page=25'],
    ['/csrs/history?page=1&per_page=1'],
    ['/templates'],
    ['/hsm/providers'],
    ['/system/compliance-profiles'],
    ['/acme/stats'],
  ])('never keeps %s', (endpoint) => {
    expect(readRoute(endpoint)).toBeNull()
    keep(endpoint, { data: 'x' })
    expect(peekRead(endpoint)).toBeUndefined()
  })

  it('never keeps a blob, even on a listed route', () => {
    keep('/cas', { data: 'x' }, { responseType: 'blob' })
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('keeps nothing without an account, and shows nothing to another one', () => {
    setReadAccount(null)
    keep('/cas', { data: [1] })
    setReadAccount(ALICE)
    expect(peekRead('/cas')).toBeUndefined()
    keep('/cas', { data: [1] })
    setReadAccount({ key: 'bob', grant: 'admin' })
    expect(peekRead('/cas')).toBeUndefined()
  })

  // I19: events name a resource
  it('forgets on `ucm:data-changed` the answers of its resource, and those only', () => {
    keep('/certificates', { data: ['c'] })
    keep('/crl', { data: ['t'] })
    keep('/dashboard/stats', { data: { total: 1 } })
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'certificate' } }))
    expect(peekRead('/certificates')).toBeUndefined()
    expect(peekRead('/dashboard/stats')).toBeUndefined()
    expect(peekRead('/crl')).toEqual({ data: ['t'] })
  })

  it('forgets everything on a change that names no known resource', () => {
    keep('/crl', { data: ['t'] })
    window.dispatchEvent(new Event('ucm:data-changed'))
    expect(peekRead('/crl')).toBeUndefined()
    keep('/crl', { data: ['t'] })
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'key_recovery' } }))
    expect(peekRead('/crl')).toBeUndefined()
  })

  it('does not store an answer to a read sent before a change of its resource', () => {
    const token = beginRead('/certificates')
    window.dispatchEvent(new CustomEvent('ucm:data-changed', { detail: { type: 'certificate' } }))
    keepRead(token, { data: ['before'] })
    expect(peekRead('/certificates')).toBeUndefined()
  })

  // I19: events reach the tab only through its socket
  it('shows nothing while the socket is down, and forgets everything when it comes back', () => {
    keep('/cas', { data: [1] })
    setLiveEvents(false)
    expect(peekRead('/cas')).toBeUndefined()
    setLiveEvents(true)
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('never shows what was read before the first connection: its events were not heard', () => {
    resetReads()
    setReadAccount(ALICE)
    keep('/cas', { data: [1] })
    expect(peekRead('/cas')).toBeUndefined()
    setLiveEvents(true)
    expect(peekRead('/cas')).toBeUndefined()
  })

  // I20: age and size
  it('shows an answer for 5 minutes at most', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-28T10:00:00Z'))
    keep('/cas', { data: [1] })
    vi.setSystemTime(Date.now() + READ_MAX_AGE_MS)
    expect(peekRead('/cas')).toEqual({ data: [1] })
    vi.setSystemTime(Date.now() + 1)
    expect(peekRead('/cas')).toBeUndefined()
  })

  it('keeps a bounded number of answers, the oldest going first', () => {
    expect(READ_MAX_ENTRIES).toBe(50)
    for (let i = 0; i <= READ_MAX_ENTRIES; i += 1) keep(`/certificates?search=n${i}`, { data: [i] })
    expect(peekRead('/certificates?search=n0')).toBeUndefined()
    expect(peekRead('/certificates?search=n1')).toEqual({ data: [1] })
    expect(peekRead(`/certificates?search=n${READ_MAX_ENTRIES}`)).toEqual({ data: [READ_MAX_ENTRIES] })
  })
})
