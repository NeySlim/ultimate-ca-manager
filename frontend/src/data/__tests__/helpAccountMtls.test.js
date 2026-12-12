/**
 * The My Account guide on mTLS certificates, in its five languages, names the ways Add Certificate
 * offers and the row actions with the words of the interface in that language.
 */
import { describe, it, expect } from 'vitest'
import { helpGuides } from '../helpGuides'

const section = (guide) => {
  const text = Object.values(guide).filter((v) => typeof v === 'string').join('\n')
  const at = text.search(/### [^\n]*mTLS/)
  expect(at, 'mTLS section').toBeGreaterThanOrEqual(0)
  const end = text.indexOf('\n## ', at)
  return text.slice(at, end < 0 ? undefined : end)
}

describe('My Account mTLS help', () => {
  it.each(['en', 'fr', 'es', 'ru', 'zh'])('in %s, uses the labels of the page', async (lang) => {
    const locale = (await import(`../../i18n/locales/${lang}.json`)).default
    const guide = lang === 'en' ? helpGuides.account : (await import(`../help/${lang}/account.js`)).default.helpGuides
    const text = section(guide)
    const { account, common } = locale
    for (const label of [account.addCertificate, account.mtlsGenerate, account.mtlsImport, account.mtlsAssign,
      common.export, common.delete]) {
      expect(text, label).toContain(`**${label}**`)
    }
  })
})
