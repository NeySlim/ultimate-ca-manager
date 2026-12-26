/** The Review step: a duration sent in seconds that falls on whole days reads those days; the usages are always said. */
import { describe, expect, it } from 'vitest'
import { describeRequest } from '../describeRequest'

const t = (key, opts) => (opts && opts.days !== undefined ? `${opts.days} days` : key)
const rowsOf = (body, ctx = {}) => describeRequest({ kind: 'issue', body: { cn: 'a.example', ...body } }, { t, cas: [], ...ctx }).rows
const lines = (rows, id) => rows.find((r) => r.id === id)?.lines.map((l) => l.text)

describe('the Review step', () => {
  it.each([
    [{ validity_seconds: 365 * 86400 }, '365 days'],
    [{ validity_seconds: 2 * 86400 }, '2 days'],
    [{ validity_days: 30 }, '30 days'],
  ])('%j reads %s', (body, text) => {
    expect(lines(rowsOf(body), 'validity')).toEqual([text])
  })

  it('says the usages the type gives when the request names none, and the chosen ones otherwise', () => {
    const ctx = { defaultEkus: ['1.3.6.1.5.5.7.3.1'], appliedUsages: ['digitalSignature', 'keyEncipherment'] }
    const given = rowsOf({ validity_days: 30 }, ctx)
    expect(lines(given, 'ekus')).toEqual(['1.3.6.1.5.5.7.3.1'])
    expect(lines(given, 'keyUsage')).toEqual(['digitalSignature', 'keyEncipherment'])
    // Nothing of them is sent, so no field of the body is claimed
    expect(given.filter((r) => ['ekus', 'keyUsage'].includes(r.id)).flatMap((r) => r.fields)).toEqual([])
    expect(lines(rowsOf({ validity_days: 30, key_usage: ['keyAgreement'] }, ctx), 'keyUsage')).toEqual(['keyAgreement'])
  })
})
