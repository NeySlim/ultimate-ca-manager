/**
 * French sentences of the sectioned pages, as the mockup writes them: a full stop at the
 * end, the typographic apostrophe, and a space before the colon of a label.
 */
import { describe, it, expect } from 'vitest'
import fr from '../../../i18n/locales/fr.json'
import en from '../../../i18n/locales/en.json'
import ru from '../../../i18n/locales/ru.json'
import zh from '../../../i18n/locales/zh.json'

// The frames of Mon compte, Outils and Opérations
const SENTENCES = [
  'account.personalDetails', 'account.manageAccountSecurity', 'tools.sslCheckerDesc', 'tools.csrDecoderDesc',
  'tools.certDecoderDesc', 'tools.keyMatcherDesc', 'tools.converterDesc', 'operations.importHeaderDesc',
  'operations.exportHeaderDesc', 'operations.bulkHeaderDesc',
]
// Legends and labels of the same frames: typographic apostrophe, « et » rather than « & »
const LEGENDS = [
  'settings.auditLogging', 'settings.emailTemplate', 'settings.expiryAlerts', 'settings.anomalyDetection',
  'settings.adminAllowlistTitle', 'settings.smtpAuthMethod', 'settings.about.title', 'settings.syslogCatUsers',
  'settings.syslogCatSystem',
]
const readIn = (locale, key) => key.split('.').reduce((node, part) => node?.[part], locale)
const read = (key) => readIn(fr, key)

describe('French settings sentences', () => {
  it.each(SENTENCES)('%s ends with a full stop and uses the typographic apostrophe', (key) => {
    expect(read(key)).toMatch(/\.$/)
    expect(read(key)).not.toContain("'")
  })

  it.each(LEGENDS)('%s keeps the typographic apostrophe and no ampersand', (key) => {
    expect(read(key)).not.toContain("'")
    expect(read(key)).not.toContain('&')
  })

  it.each(SENTENCES)('%s ends with a full stop in English, Russian and Chinese too', (key) => {
    expect(readIn(en, key)).toMatch(/\.$/)
    expect(readIn(ru, key)).toMatch(/\.$/)
    expect(readIn(zh, key)).toMatch(/。$/)
  })

  it('separates a label from its value with a space before the colon', () => {
    expect(fr.work.sep).toBe(' : ')
  })
})
