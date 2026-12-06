/**
 * Short-lived certificates (#477): 7 days at most from notBefore to notAfter inclusive (BR 1.6.1),
 * and « expiring » only in the last third of their life (D7).
 */
import { describe, it, expect } from 'vitest'
import { inLastThird, isShortLived, lifetimeSeconds, shortLivedStatus } from '../shortLived'

const T0 = Date.parse('2026-12-06T11:45:00Z')
const iso = (ms) => new Date(ms).toISOString()
const cert = (seconds, extra = {}) => ({ valid_from: iso(T0), valid_to: iso(T0 + seconds * 1000), status: 'expiring', ...extra })

describe('isShortLived', () => {
  it('counts notAfter in the period: 604 799 s apart is short, 604 800 s apart is not', () => {
    expect(lifetimeSeconds(cert(3600))).toBe(3601)
    expect(isShortLived(cert(604799))).toBe(true)
    expect(isShortLived(cert(604800))).toBe(false)
    expect(isShortLived(cert(30 * 86400))).toBe(false)
  })
  it('is false without dates', () => {
    expect(isShortLived({})).toBe(false)
    expect(lifetimeSeconds({ valid_from: 'x', valid_to: iso(T0) })).toBeNull()
  })
})

describe('the last third of a short life', () => {
  // An hour and a quarter from notBefore: issued at 12:00 for an hour
  const hour = cert(4500)
  it('is not reached in the first two thirds, reached after, and gone once expired', () => {
    expect(inLastThird(hour, T0 + 60000)).toBe(false)
    expect(inLastThird(hour, T0 + 2999000)).toBe(false)
    expect(inLastThird(hour, T0 + 3001000)).toBe(true)
    expect(inLastThird(hour, T0 + 4501000)).toBe(false)
  })
  it('keeps a short certificate the server calls expiring valid until its last third', () => {
    expect(shortLivedStatus(hour, T0 + 60000)).toBe('valid')
    expect(shortLivedStatus(hour, T0 + 3600000)).toBe('expiring')
  })
  it('leaves the status of a longer certificate, and any other status, as the server gives it', () => {
    expect(shortLivedStatus(cert(20 * 86400), T0 + 60000)).toBe('expiring')
    expect(shortLivedStatus(cert(4500, { status: 'expired' }), T0 + 60000)).toBe('expired')
  })
})
