/** The guides of the duration fields (#477): an amount and a unit, 60 seconds at least, in every help language. */
import { describe, expect, it } from 'vitest'
import { helpGuides } from '../helpGuides'

const MODULES = ['certificates', 'csrs', 'templates', 'est', 'policies']
const FLOOR = { fr: '60 secondes au moins', es: '60 segundos como mínimo', ru: 'не менее 60 секунд', zh: '至少 60 秒' }
const text = (guide) => JSON.stringify(guide)

describe('duration guides', () => {
  it.each(MODULES)('en: %s names the floor and not days alone', (name) => {
    const guide = text(helpGuides[name])
    expect(guide).toContain('60 seconds at least')
    expect(guide).not.toMatch(/validity[^.]{0,40} in days|lifetime in days|\(in days\)/i)
  })

  it.each(Object.keys(FLOOR).flatMap((lang) => MODULES.map((m) => [lang, m])))('%s: %s names the floor', async (lang, name) => {
    const guide = text((await import(`../help/${lang}/${name}.js`)).default.helpGuides)
    expect(guide).toContain(FLOOR[lang])
  })
})

describe('the CA exemption of short certificates (#477)', () => {
  const LABEL = { fr: 'Certificats courts', es: 'Certificados cortos', ru: 'Короткие сертификаты', zh: '短期证书' }
  it.each(Object.entries(LABEL))('%s names it in the CA help', async (lang, label) => {
    expect(JSON.stringify((await import(`../help/${lang}/cas.js`)).default)).toContain(label)
  })
  it('en names it in the CA help', async () => {
    const { helpContent } = await import('../helpContent')
    expect(JSON.stringify(helpContent.cas)).toContain('Short certificates')
    expect(JSON.stringify(helpContent.cas)).toContain('Keep pointers')
  })
})
