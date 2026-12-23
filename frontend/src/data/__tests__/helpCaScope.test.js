/**
 * The English help and the guides explain the CA scope (#464) with the words the console shows:
 * the No access role, the Scope: CA section and its controls, and what a link outside the scope
 * opens.
 */
import { describe, it, expect } from 'vitest'
import fs from 'fs'
import path from 'path'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'
import en from '../../i18n/locales/en.json'

const strings = (node, out = []) => {
  if (typeof node === 'string') out.push(node)
  else if (Array.isArray(node)) node.forEach((n) => strings(n, out))
  else if (node && typeof node === 'object' && Object.getPrototypeOf(node) === Object.prototype) {
    Object.entries(node).forEach(([k, v]) => { if (k !== 'icon') strings(v, out) })
  }
  return out
}
const helpOf = (key) => strings([helpContent[key], helpGuides[key]]).join('\n')
const docsDir = path.resolve(__dirname, '../../../../docs')

describe('English help of the CA scope', () => {
  it.each([
    ['rbac', [en.rbac.scope.title, en.rbac.scope.allCas, en.rbac.scope.selectedCas, en.rbac.scope.addChildren]],
    ['usersGroups', [en.rbac.scope.title, en.rbac.scope.addChildren]],
    ['certificates', [en.overview.link.gone.replace('{{id}}', 'N')]],
  ])('%s names what the console shows', (key, labels) => {
    const text = helpOf(key)
    for (const label of labels) expect(text, label).toContain(label)
  })

  it('names the role editor\'s save button as the console labels it, in every help language', async () => {
    expect(helpOf('rbac')).toContain(en.common.saveChanges)
    expect(helpOf('rbac')).not.toMatch(/Save changes/)
    for (const lang of ['fr', 'ru', 'zh', 'es']) {
      const help = (await import(`../help/${lang}/rbac.js`)).default
      const locale = JSON.parse(fs.readFileSync(path.resolve(__dirname, `../../i18n/locales/${lang}.json`), 'utf8'))
      expect(strings(help).join('\n'), lang).toContain(locale.common.saveChanges)
    }
  })

  it('says a child role\'s grid names the parent\'s CAs, with the console\'s label, in every help language', async () => {
    for (const lang of ['en', 'fr', 'ru', 'zh', 'es']) {
      const text = lang === 'en' ? helpOf('rbac') : strings((await import(`../help/${lang}/rbac.js`)).default).join('\n')
      const locale = JSON.parse(fs.readFileSync(path.resolve(__dirname, `../../i18n/locales/${lang}.json`), 'utf8'))
      expect(text, lang).toContain(`**${locale.rbac.inheritedCas.replace('{{cas}}', '').trim()}**`)
    }
  })

  it('says a built-in role can be a parent, with the console\'s label, in every help language (#516)', async () => {
    for (const lang of ['en', 'fr', 'ru', 'zh', 'es']) {
      const help = lang === 'en' ? helpContent.rbac : (await import(`../help/${lang}/rbac.js`)).default
      const locale = JSON.parse(fs.readFileSync(path.resolve(__dirname, `../../i18n/locales/${lang}.json`), 'utf8'))
      expect(strings(help), lang).toContain(locale.rbac.inheritsFrom)
      const text = lang === 'en' ? helpOf('rbac') : strings(help).join('\n')
      expect(text, lang).toContain(`**${locale.rbac.inheritsFrom}**`)
    }
  })

  // The grid names the CAs of every ancestor that limits a permission, not the parent's only
  it.each([
    ['en', 'the CAs of the roles above it'], ['fr', 'les AC des rôles au-dessus de lui'], ['ru', 'ЦС ролей над ней'],
    ['zh', '其上各角色的 CA'], ['es', 'las CA de los roles por encima de él'],
  ])('%s: the inherited CAs are those of the roles above the child', async (lang, phrase) => {
    const text = lang === 'en' ? helpOf('rbac') : strings((await import(`../help/${lang}/rbac.js`)).default).join('\n')
    expect(text).toContain(phrase)
  })

  it('tells the SSO help that a limited account\'s base role is No access, in every help language', async () => {
    for (const lang of ['en', 'fr', 'ru', 'zh', 'es']) {
      const text = lang === 'en' ? helpOf('sso') : strings((await import(`../help/${lang}/sso.js`)).default).join('\n')
      const locale = JSON.parse(fs.readFileSync(path.resolve(__dirname, `../../i18n/locales/${lang}.json`), 'utf8'))
      expect(text, lang).toContain(`**${locale.common.noAccess}**`)
    }
  })

  it('defines the No access role among the system roles', () => {
    const terms = helpContent.rbac.sections.flatMap((sec) => (sec.definitions || []).map((d) => d.term))
    expect(terms).toContain(en.common.noAccess)
    for (const key of ['rbac', 'usersGroups']) expect(helpGuides[key].content, key).toContain(`- **${en.common.noAccess}**: `)
  })

  it('tells the account page that a key holds the CA scope of its owner', () => {
    expect(helpOf('account')).toMatch(/some CAs only[^.]*on those CAs/)
  })
})

describe('guides of the CA scope', () => {
  const guide = (file) => fs.readFileSync(path.join(docsDir, file), 'utf8')

  it('lists No access among the roles of the user guide', () => {
    expect(guide('USER_GUIDE.md').split('\n').some((l) => l.startsWith(`| **${en.common.noAccess}** |`))).toBe(true)
  })

  it('has an access control guide, linked from the index and the user guide', () => {
    const rbac = guide('RBAC.md')
    for (const label of [en.common.noAccess, en.rbac.scope.title, en.rbac.scope.addChildren]) expect(rbac, label).toContain(label)
    expect(guide('README.md')).toContain('(./RBAC.md)')
    expect(guide('USER_GUIDE.md')).toContain('(RBAC.md)')
  })
})
