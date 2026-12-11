/**
 * No ceiling of ten years, and « No expiry » (#497): a duration ends before 9999-12-31T23:59:59Z,
 * the instant reserved for a certificate without expiry, which every screen reads as « No expiry ».
 */
import { describe, it, expect } from 'vitest'
import i18next from 'i18next'
import en from '../../i18n/locales/en.json'
import { NO_EXPIRY_ISO, expiryText, isNoExpiry, maxDurationSeconds } from '../expiry'
import { durationErrorText, durationProblem } from '../duration'
import { daysRemaining, formatDate } from '../utils'
import { relativeShort, relativeDue, dueTone } from '../relativeTime'
import { daysUntil, relativeTime } from '../overviewTime'
import { lifetimeSeconds } from '../shortLived'
import { originalDurationDays, originalDurationSeconds, RENEW_MAX_DAYS } from '../renewalPrompt'
import { duplicateCertificate } from '../duplicateCertificate'
import { sshPresetWithin, sshPresetsFor } from '../sshValidity'

const i18n = i18next.createInstance()
i18n.init({ lng: 'en', fallbackLng: 'en', resources: { en: { translation: en } }, interpolation: { escapeValue: false } })
const t = i18n.t.bind(i18n)
const d = (amount, unit) => ({ amount: String(amount), unit })
const forever = { valid_from: '2026-12-11T00:00:00Z', valid_to: NO_EXPIRY_ISO }

describe('the no-expiry instant', () => {
  it('is read from every form a date takes', () => {
    for (const v of [NO_EXPIRY_ISO, '9999-12-31T23:59:59', '9999-12-31', new Date(NO_EXPIRY_ISO), Date.parse(NO_EXPIRY_ISO)]) {
      expect(isNoExpiry(v)).toBe(true)
    }
    for (const v of [null, '', '9999-12-31T23:59:58Z', '2099-01-01T00:00:00Z']) expect(isNoExpiry(v)).toBe(false)
  })

  it('reads « No expiry » in dates, days left and relative words', () => {
    i18next.init({ lng: 'en', resources: { en: { translation: en } } })
    expect(formatDate(NO_EXPIRY_ISO)).toBe('No expiry')
    expect(expiryText(NO_EXPIRY_ISO, t, () => 'date')).toBe('No expiry')
    expect(daysRemaining(NO_EXPIRY_ISO)).toBeNull()
    expect(relativeShort(NO_EXPIRY_ISO, t)).toBe('No expiry')
    expect(relativeDue(NO_EXPIRY_ISO, t)).toBe('No expiry')
    expect(dueTone(NO_EXPIRY_ISO)).toBe('')
    expect(daysUntil(NO_EXPIRY_ISO)).toBeNull()
    expect(relativeTime(NO_EXPIRY_ISO)).toBeNull()
    expect(lifetimeSeconds(forever)).toBeNull()
  })

  it('renews and duplicates without expiry', () => {
    expect(originalDurationDays(forever)).toBeNull()
    expect(originalDurationSeconds(forever)).toBeNull()
    const { initialData } = duplicateCertificate({ ...forever, id: 1, cn: 'forever.example', caref: 'x' }, { t })
    expect(initialData.no_expiry).toBe(true)
    expect(initialData.validity_days).toBeUndefined()
  })
})

describe('durations past ten years', () => {
  it('are accepted up to the end of 9999, refused from it', () => {
    expect(durationProblem(d(20, 'years'))).toBeNull()
    expect(durationProblem(d(100, 'years'))).toBeNull()
    expect(durationProblem(d(10 ** 7, 'days'))).toBe('tooLong')
    expect(durationErrorText(d(10 ** 7, 'days'), t)).toBe('The validity must end before 31 December 9999')
    expect(durationErrorText(d(400, 'days'), t, { maxDays: 365 })).toBe('At most 365 days')
    expect(RENEW_MAX_DAYS).toBeGreaterThan(3650)
    expect(maxDurationSeconds()).toBeGreaterThan(7000 * 365 * 86400)
  })
})

describe('SSH validity presets', () => {
  it('follow max_ttl, « No expiry » only without one', () => {
    const values = (ca) => sshPresetsFor(ca).map((p) => p.value)
    expect(values({ max_ttl: 0 })).toEqual(['1h', '8h', '24h', '7d', '30d', '90d', '365d', 'never', 'custom'])
    expect(values({ max_ttl: 86400 })).toEqual(['1h', '8h', '24h', 'custom'])
    expect(values({ max_ttl: 100 * 365 * 86400 })).not.toContain('never')
    expect(sshPresetWithin('365d', { max_ttl: 86400 })).toBe('24h')
    expect(sshPresetWithin('never', { max_ttl: 0 })).toBe('never')
  })
})
