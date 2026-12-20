/**
 * The assistant's half of the renewal table: `contracts/auto_renewal_coverage.json` gives each case's
 * reason and renewal date; `backend/tests/test_auto_renewal_coverage_cases.py` holds the scheduler to
 * the same cases, so the sentence the assistant shows is the scheduler's own answer.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

import { autoRenewalCoverage, COVERAGE_REASONS } from '../autoRenewalCoverage'

const here = dirname(fileURLToPath(import.meta.url))
const table = JSON.parse(readFileSync(join(here, '../../../../contracts/auto_renewal_coverage.json'), 'utf8'))
const cases = table.cases.map((raw) => ({
  ...raw,
  certificate: { ...table.defaults.certificate, ...(raw.certificate || {}) },
  settings: raw.settings === null ? null : { ...table.defaults.settings, ...(raw.settings || {}) },
}))

describe('10 autoRenewalCoverage', () => {
  it.each(cases.map((c) => [c.id, c]))('10 gives the reason of case %s', (_, c) => {
    const out = autoRenewalCoverage(c.certificate, c.settings)
    expect(out.reason).toBe(c.reason)
    if (c.renew_from) expect(out.renewFrom.toISOString()).toBe(c.renew_from)
  })

  it('10 covers the nine reasons, in their order', () => {
    expect(COVERAGE_REASONS).toEqual(['acme_client', 'windows', 'no_key', 'source_excluded', 'too_short', 'no_expiry', 'covered', 'disabled', 'unknown'])
    expect(new Set(cases.map((c) => c.reason))).toEqual(new Set(COVERAGE_REASONS))
  })

  it('10 says covered exactly where the scheduler retains the certificate', () => {
    for (const c of cases.filter((x) => 'renewable' in x && !x.drift)) {
      expect(c.reason === 'covered', c.id).toBe(c.renewable)
    }
    // The checkbox is offered where turning the setting on would renew this certificate
    for (const c of cases.filter((x) => 'renewable_when_enabled' in x)) {
      expect(c.reason === 'disabled', c.id).toBe(c.renewable_when_enabled)
    }
  })

  it('10 names the expiry for a disabled setting and the source left out', () => {
    const c = cases.find((x) => x.id === 'disabled')
    expect(autoRenewalCoverage(c.certificate, c.settings).expires.toISOString()).toBe('2027-01-01T00:00:00.000Z')
    const s = cases.find((x) => x.id === 'source_excluded_disabled')
    const out = autoRenewalCoverage(s.certificate, s.settings)
    expect(out).toMatchObject({ source: 'scep', enabled: false })
  })

  it('10 says a renewal window already open is due, not a date in the past', () => {
    const DAY = 86400000
    const now = Date.now()
    const settings = { enabled: true, days_before_expiry: 30, renewal_sources: ['manual'], min_lifetime_seconds: 129600 }
    const cert = (daysLeft) => ({ has_private_key: true, source: 'manual', valid_from: new Date(now - 345 * DAY).toISOString(), valid_to: new Date(now + daysLeft * DAY).toISOString() })
    expect(autoRenewalCoverage(cert(20), settings, now)).toMatchObject({ reason: 'covered', due: true })
    expect(autoRenewalCoverage(cert(265), settings, now)).toMatchObject({ reason: 'covered', due: false })
  })
})
