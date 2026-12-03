/**
 * The Certificate renewal binding help gives, in every help language, what the Windows bench showed
 * of autoenrollment over the Certificate policy URL: the GPO and its two boxes, Client Authentication,
 * the renewal window, the hour before expiry, and certreq; never a minimum template validity.
 */
import fs from 'fs'
import path from 'path'
import { describe, it, expect } from 'vitest'
import { helpGuides } from '../helpGuides'
import es from '../help/es/settings'
import fr from '../help/fr/settings'
import ru from '../help/ru/settings'
import zh from '../help/zh/settings'

const ADMIN_GUIDE = fs.readFileSync(path.resolve(__dirname, '../../../../docs/ADMIN_GUIDE.md'), 'utf8')
const LANGS = [
  ['en', helpGuides.settings], ['es', es.helpGuides], ['fr', fr.helpGuides], ['ru', ru.helpGuides], ['zh', zh.helpGuides],
]
const GPO = 'Certificate Services Client - Auto-Enrollment'
const BOXES = ['Renew expired certificates, update pending certificates, and remove revoked certificates',
  'Update certificates that use certificate templates']
// The bench renewed a 1-day template (4.8 h period): no minimum validity may be promised again.
const NO_MINIMUM = {
  en: /at least 2 days/i, es: /al menos 2 d[ií]as/i, fr: /au moins 2 jours/i, ru: /(не менее|минимум)\s*2\s*дн/i, zh: /至少.{0,4}2\s*天/,
}
const textOf = (guide) => (typeof guide === 'string' ? guide : guide.content)

describe('the autoenrollment behaviour of the Certificate policy URL', () => {
  it.each(LANGS)('%s: one paragraph names the GPO, its boxes, the renewal window, events and certreq', (lang, guide) => {
    const text = textOf(guide)
    const paragraphs = text.split('\n\n').filter((p) => p.includes(GPO))
    expect(paragraphs, lang).toHaveLength(1)
    const [p] = paragraphs
    for (const box of BOXES) expect(p, lang).toContain(box)
    expect(p, lang).toContain('Client Authentication')
    expect(p, lang).toMatch(/80\s?%/)
    expect(p, lang).toMatch(/20\s?%/)
    expect(p, lang).toMatch(/80[,、]\s?82/)
    expect(p, lang).toContain('NTE_SILENT_CONTEXT')
    expect(p, lang).toContain('certreq -machine -q -enroll -cert')
    expect(p, lang).not.toContain('—')
    expect(text.indexOf(p), lang).toBeGreaterThan(text.indexOf('ADPolicyProvider_CEP_Certificate'))
  })

  it.each(LANGS)('%s: no minimum template validity is promised', (lang, guide) => {
    expect(textOf(guide), lang).not.toMatch(NO_MINIMUM[lang])
  })

  it('the admin guide gives the same facts and no minimum validity', () => {
    const [p] = ADMIN_GUIDE.split('\n').filter((l) => l.startsWith('- **Policy discovery by certificate.**'))
    for (const box of [GPO, ...BOXES]) expect(p).toContain(box)
    expect(p).toContain('80%')
    expect(p).toContain('NTE_SILENT_CONTEXT')
    expect(p).toContain('certreq -machine -q -enroll -cert')
    expect(p).not.toContain('enrolls nothing new')
    expect(ADMIN_GUIDE).not.toMatch(NO_MINIMUM.en)
  })
})
