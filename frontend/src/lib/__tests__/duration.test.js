/**
 * A duration typed as an amount and a unit (#477): its seconds, the unit a stored value reads
 * in, the bounds, and the request field it becomes (days as validity_days, the rest in seconds).
 */
import { describe, it, expect } from 'vitest'
import i18next from 'i18next'
import en from '../../i18n/locales/en.json'
import fr from '../../i18n/locales/fr.json'
import {
  daysView, durationBody, durationFromStored, durationHintText, durationProblem, durationSeconds, durationWords,
} from '../duration'
import { formatDate } from '../utils'

const i18n = i18next.createInstance()
i18n.init({ lng: 'en', fallbackLng: 'en', resources: { en: { translation: en }, fr: { translation: fr } }, interpolation: { escapeValue: false } })
const t = i18n.t.bind(i18n)
const d = (amount, unit) => ({ amount: String(amount), unit })

describe('durationSeconds', () => {
  it.each([
    [d(59, 'seconds'), 59], [d(1, 'minutes'), 60], [d(3, 'hours'), 10800], [d(30, 'days'), 2592000], [d(2, 'years'), 63072000],
    [d(' 12 ', 'hours'), 43200],
  ])('%j is %i s', (value, seconds) => { expect(durationSeconds(value)).toBe(seconds) })

  it('has no seconds for an amount that is not a whole number, or an unknown unit', () => {
    for (const amount of ['', '1.5', '-3', 'x', '1e3']) expect(durationSeconds(d(amount, 'hours'))).toBeNull()
    expect(durationSeconds(d(3, 'months'))).toBeNull()
    expect(durationSeconds(null)).toBeNull()
  })
})

describe('durationProblem', () => {
  it('refuses under 60 seconds, accepts 60', () => {
    expect(durationProblem(d(59, 'seconds'))).toBe('tooShort')
    expect(durationProblem(d(60, 'seconds'))).toBeNull()
    expect(durationProblem(d(1, 'minutes'))).toBeNull()
  })
  it('refuses zero, an unreadable amount, and beyond the ceiling', () => {
    expect(durationProblem(d(0, 'days'))).toBe('invalid')
    expect(durationProblem(d('', 'days'))).toBe('invalid')
    // No ceiling of ten years (#497): only an end at 9999-12-31T23:59:59Z or later
    expect(durationProblem(d(3651, 'days'))).toBeNull()
    expect(durationProblem(d(10 ** 7, 'days'))).toBe('tooLong')
    expect(durationProblem(d(2, 'days'), { max: 86400 })).toBe('tooLong')
  })
})

describe('durationBody', () => {
  it('sends days as validity_days and nothing else', () => {
    expect(durationBody(d(30, 'days'))).toEqual({ validity_days: 30 })
  })
  it.each([
    [d(1, 'hours'), 3600], [d(90, 'minutes'), 5400], [d(120, 'seconds'), 120], [d(1, 'years'), 31536000],
  ])('sends %j as validity_seconds only', (value, seconds) => {
    expect(durationBody(value)).toEqual({ validity_seconds: seconds })
  })
  it('renames its fields, and is empty when unreadable', () => {
    expect(durationBody(d(2, 'hours'), { days: 'max_validity_days', seconds: 'max_validity_seconds' })).toEqual({ max_validity_seconds: 7200 })
    expect(durationBody(d(2, 'days'), { days: 'max_validity_days', seconds: 'max_validity_seconds' })).toEqual({ max_validity_days: 2 })
    expect(durationBody(d('x', 'hours'))).toEqual({})
  })
})

describe('durationFromStored: the unit is read back from the value', () => {
  it.each([
    [[1, 3600], d(1, 'hours')], [[1, 5400], d(90, 'minutes')], [[1, 61], d(61, 'seconds')], [[2, 172800], d(2, 'days')],
    [[730, null], d(730, 'days')], [[30, undefined], d(30, 'days')], [[397, ''], d(397, 'days')],
  ])('%j reads %j', ([days, seconds], want) => { expect(durationFromStored(days, seconds)).toEqual(want) })

  it('reads two years saved as days', () => {
    expect(durationFromStored(730, null)).toEqual(d(730, 'days'))
  })
  it('stores the ceiling of the days beside the seconds', () => {
    expect([60, 86400, 86401, 3600].map(daysView)).toEqual([1, 1, 2, 1])
  })
})

describe('the reminder of a duration', () => {
  const NOW = Date.parse('2026-11-08T12:00:00Z')
  it('is in hours and minutes under two days, the end with its hour', () => {
    expect(durationWords(3600, t)).toBe('1 hour')
    expect(durationWords(5400, t)).toBe('1 hour and 30 minutes')
    expect(durationWords(150, t)).toBe('2 minutes and 30 seconds')
    expect(durationWords(129600, t)).toBe('36 hours')
    expect(durationHintText(3600, t, { now: NOW }))
      .toBe(`≈ 1 hour, ends ${formatDate(new Date(NOW + 3600000).toISOString(), { time: true })} if issued now`)
  })
  it('is in days, months and years from two days on, the end without its hour', () => {
    expect(durationWords(86400, t)).toBe('1 day')
    expect(durationWords(398 * 86400, t)).toBe('1 year and 1 month')
    expect(durationHintText(30 * 86400, t, { now: NOW }))
      .toBe(`≈ 30 days, ends ${formatDate(new Date(NOW + 30 * 86400000).toISOString(), { time: false })} if issued now`)
  })
  it('speaks the interface language', async () => {
    await i18n.changeLanguage('fr')
    expect(durationWords(5400, t)).toBe('1 heure et 30 minutes')
    await i18n.changeLanguage('en')
  })
  it('is empty when unreadable', () => {
    expect(durationHintText(null, t)).toBe('')
    expect(durationHintText(0, t)).toBe('')
    expect(durationHintText(36501 * 86400, t)).toBe('')
  })
})
