/** The Review step of a renewal: a duration sent in seconds that falls on whole days reads those days. */
import { describe, expect, it } from 'vitest'
import { describeRequest } from '../describeRequest'

const t = (key, opts) => (opts && opts.days !== undefined ? `${opts.days} days` : key)
const certificate = { valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-04-01T00:00:00Z', caref: 'x' }
const validity = (body) => describeRequest({ kind: 'renew', body }, { t, certificate, cas: [] }).rows
  .find((r) => r.id === 'validity').lines[0].text

describe('renewal review', () => {
  it.each([
    [{ validity_seconds: 365 * 86400 }, '365 days'],
    [{ validity_seconds: 2 * 86400 }, '2 days'],
    [{ validity_days: 30 }, '30 days'],
  ])('%j reads %s, not the original 90 days', (body, text) => {
    expect(validity(body)).toBe(text)
  })

  it('without a duration, the original', () => {
    expect(validity({})).toBe('90 days')
  })
})
