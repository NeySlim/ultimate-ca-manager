/** The reason a certificate under 36 hours is left to its protocol reads in every language (#477). */
import { describe, expect, it } from 'vitest'
import en from '../locales/en.json'

const OTHERS = ['fr', 'de', 'es', 'it', 'ja', 'pt', 'zh', 'ru', 'uk']

describe('autoRenewalWaiting_too_short', () => {
  it.each(OTHERS)('%s is translated, every plural form', async (lang) => {
    const settings = (await import(`../locales/${lang}.json`)).default.settings
    const forms = Object.keys(settings).filter((k) => k.startsWith('autoRenewalWaiting_too_short_'))
    expect(forms.length).toBeGreaterThanOrEqual(2)
    for (const key of forms) {
      expect(settings[key]).toContain('{{count}}')
      expect(settings[key]).not.toBe(en.settings[key] ?? en.settings.autoRenewalWaiting_too_short_other)
      expect(settings[key]).not.toMatch(/shorter than/)
    }
  })
})
