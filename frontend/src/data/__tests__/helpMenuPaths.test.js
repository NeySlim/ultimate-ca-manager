/** The help, in the five languages it is written in, leads through the side menu: no « Modules » menu, no pinned page. */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'
import { menuOf } from '../../navigation/registry'

const pages = import.meta.glob('../help/*/*.js', { eager: true })
const locales = import.meta.glob('../../i18n/locales/{en,es,fr,ru,zh}.json', { eager: true, import: 'default' })
const MODULES_MENU = { en: /\bModules\s*(→|›|>)|under Modules\b/, es: /Módulos\s*(→|›|>)|en Módulos\b/, fr: /\bModules\s*(→|›|>)|dans les Modules\b/, ru: /Модули\s*(→|›|>)|«Модули»/, zh: /模块\s*(→|›|>)|“模块/ }
const PINS = { en: /\byour pins|pinned page/i, es: /módulos fijados|página fijada/i, fr: /vos épingles|page épinglée/i, ru: /Закреплённ(ые модули|ая страница)/, zh: /固定项|已固定页面/ }

const texts = (node, out = []) => {
  if (typeof node === 'string') out.push(node)
  else if (Array.isArray(node)) node.forEach((n) => texts(n, out))
  else if (node && typeof node === 'object') Object.entries(node).forEach(([k, v]) => { if (k !== 'icon') texts(v, out) })
  return out
}
const all = (lang) => (lang === 'en' ? [...texts(helpContent), ...texts(helpGuides)]
  : Object.entries(pages).filter(([p]) => p.includes(`/${lang}/`)).flatMap(([, m]) => texts(m.default)))
const word = (lang, key) => key.split('.').reduce((o, k) => o?.[k], locales[`../../i18n/locales/${lang}.json`])

describe('the paths of the help', () => {
  for (const lang of Object.keys(MODULES_MENU)) {
    it(`${lang}: names no menu nor pin the console no longer has`, () => {
      const lines = all(lang).flatMap((s) => s.split('\n'))
      expect(lines.length).toBeGreaterThan(500)
      expect(lines.filter((s) => MODULES_MENU[lang].test(s) || PINS[lang].test(s))).toEqual([])
    })

    it(`${lang}: finds Windows and Deployment in their group of the menu, under their names there`, () => {
      const group = menuOf().groups.find((g) => g.id === 'protocols')
      for (const id of ['windows', 'deployment']) {
        const entry = group.entries.find((e) => e.id === id)
        const path = new RegExp(`${word(lang, group.labelKey)}\\s*(→|›)\\s*${word(lang, entry.labelKey)}`)
        expect(all(lang).some((s) => path.test(s)), String(path)).toBe(true)
      }
    })
  }
})
