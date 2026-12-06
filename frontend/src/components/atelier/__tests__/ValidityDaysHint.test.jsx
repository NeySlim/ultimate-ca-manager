/**
 * The reminder under a validity counted in days (#477): the duration in the interface's compound
 * form, rounded to the month from two months on, and the end it would have if issued now.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import i18next from 'i18next'
import en from '../../../i18n/locales/en.json'
import fr from '../../../i18n/locales/fr.json'
import { durationParts, validityDaysText } from '../../../lib/relativeTime'
import { formatDate } from '../../../lib/utils'
import { ValidityDaysHint } from '../ValidityDaysHint'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k, o) => i18n.t(k, o) }) }))

const i18n = i18next.createInstance()
i18n.init({ lng: 'en', fallbackLng: 'en', resources: { en: { translation: en }, fr: { translation: fr } }, interpolation: { escapeValue: false } })
const NOW = new Date('2026-11-08T12:00:00Z')
const DAY = 86400000
const end = (days) => formatDate(new Date(NOW.getTime() + days * DAY).toISOString(), { time: false })

beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(NOW); i18n.changeLanguage('en') })
afterEach(() => { vi.useRealTimers() })

describe('durationParts', () => {
  it.each([
    [1, { key: 'time.short.days', count: 1 }],
    [30, { key: 'time.short.days', count: 30 }],
    [365, { key: 'time.short.years', count: 1 }],
    [398, { key: 'time.short.yearsMonths', count: 1, months: 1 }],
    [3650, { key: 'time.short.years', count: 10 }],
    [60, { key: 'time.short.months', count: 2 }],
    [485, { key: 'time.short.yearsMonths', count: 1, months: 4 }],
  ])('%i days', (days, parts) => {
    expect(durationParts(days)).toEqual(parts)
  })

  it('has nothing below one day', () => {
    expect(durationParts(0)).toBeNull()
    expect(durationParts('')).toBeNull()
    expect(durationParts('abc')).toBeNull()
  })
})

describe('the reminder', () => {
  it.each([
    [1, '1 d'], [30, '30 d'], [365, '1 y'], [398, '1 y 1 mo'], [3650, '10 y'],
  ])('%i days read « ≈ %s » and the end if issued now', (days, duration) => {
    expect(validityDaysText(days, i18n.t.bind(i18n))).toBe(`≈ ${duration}, ends ${end(days)} if issued now`)
  })

  it('uses the compound form of the interface language', () => {
    i18n.changeLanguage('fr')
    expect(validityDaysText(485, i18n.t.bind(i18n))).toContain('1 a 4 mois')
    expect(validityDaysText(3650, i18n.t.bind(i18n))).toContain('10 ans')
    expect(validityDaysText(3650, i18n.t.bind(i18n))).toMatch(/^≈ 10 ans, fin le .+ si émis maintenant$/)
  })

  it('has nothing beyond a hundred years instead of failing the render', () => {
    expect(validityDaysText(36500, i18n.t.bind(i18n))).toMatch(/^≈ 99 y 11 mo, ends /)
    expect(validityDaysText(36501, i18n.t.bind(i18n))).toBe('')
    expect(validityDaysText(100000000, i18n.t.bind(i18n))).toBe('')
    render(<ValidityDaysHint id="h" days="100000000" />)
    expect(screen.queryByTestId('validity-hint')).toBeNull()
  })

  it('is drawn under a field with a whole count of days, and not otherwise', () => {
    const { rerender } = render(<ValidityDaysHint id="h" days="398" />)
    expect(screen.getByTestId('validity-hint')).toHaveTextContent(`≈ 1 y 1 mo, ends ${end(398)} if issued now`)
    expect(screen.getByTestId('validity-hint')).toHaveAttribute('id', 'h')
    for (const days of ['', '0', '-3', '1.5', 'x', null]) {
      rerender(<ValidityDaysHint id="h" days={days} />)
      expect(screen.queryByTestId('validity-hint')).toBeNull()
    }
  })
})
