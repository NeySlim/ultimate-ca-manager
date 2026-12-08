/**
 * Hints that stay in view whatever their length, in the product's 10 languages: a range a field
 * accepts, and every warning of what cannot be undone, of a claim UCM does not check or of a value
 * another party overwrites. None of them waits behind a « ? ».
 */
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, cleanup } from '@testing-library/react'
import i18next from 'i18next'

const LOCALES = ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const resources = Object.fromEntries(await Promise.all(LOCALES.map(async (code) =>
  [code, { translation: (await import(`../../i18n/locales/${code}.json`)).default }])))
const real = i18next.createInstance()
await real.init({ lng: 'en', fallbackLng: false, resources, interpolation: { escapeValue: false } })

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, values) => real.t(key, values), i18n: { language: real.language, on: vi.fn(), off: vi.fn() } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

import AuditSection from '../settings/AuditSection'

afterEach(async () => { cleanup(); await real.changeLanguage('en') })

const str = (code, key) => key.split('.').reduce((o, k) => o[k], resources[code].translation)
// Drawn in the page, not in a bubble (closed or open)
const inView = (text) => screen.getAllByText(text).some((el) => !el.closest('.help-tip'))

describe.each(LOCALES)('in %s', (code) => {
  it('the log retention keeps its range and its daily deletion under the field', async () => {
    await real.changeLanguage(code)
    render(<AuditSection settings={{ audit_retention_days: 0 }} updateSetting={vi.fn()} hasPermission={() => true}
      syslogConfig={{ enabled: false, host: '', port: 514, categories: [] }} updateSyslogConfig={vi.fn()} handleTestSyslog={vi.fn()} />)
    expect(inView(str(code, 'settings.logRetentionHelp'))).toBe(true)
  })
})
