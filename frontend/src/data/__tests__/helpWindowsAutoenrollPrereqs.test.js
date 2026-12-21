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
// Unticked on the policy server entry, the bench saw no request and no error (Kerberos entry)
const AUTO_FLAG = 'Enable for automatic enrollment and renewal'
const textOf = (guide) => (typeof guide === 'string' ? guide : guide.content)
// The paragraphs on autoenrollment, not the list of the labels a French Windows shows
const autoenrollParagraphs = (text) => text.split('\n\n').filter((p) => p.includes(GPO) && !p.includes('- **Group Policy Management**'))
// Without the autoenrollment policy the bench saw no request at UCM: Windows does not read the policy.
const NO_REQUEST = {
  en: 'no request reaches UCM', es: 'ninguna solicitud llega a UCM', fr: 'aucune requête n’atteint UCM',
  ru: 'ни один запрос не доходит до UCM', zh: '没有任何请求到达 UCM',
}
const READS_POLICY = {
  en: /reads the policy and requests nothing/, es: /lee la directiva y no solicita/, fr: /lit la stratégie et ne demande rien/,
  ru: /читает политику и ничего не запрашивает/, zh: /读取策略但不请求/,
}

describe('the autoenrollment behaviour of the Certificate policy URL', () => {
  it.each(LANGS)('%s: one paragraph names the GPO, its boxes, the renewal window, events and certreq', (lang, guide) => {
    const text = textOf(guide)
    const paragraphs = autoenrollParagraphs(text)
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

  it.each(LANGS)('%s: without the autoenrollment policy no request reaches UCM', (lang, guide) => {
    const [p] = autoenrollParagraphs(textOf(guide))
    expect(p, lang).toContain(NO_REQUEST[lang])
    expect(p, lang).not.toMatch(READS_POLICY[lang])
  })

  it('the admin guide says no request reaches UCM without the autoenrollment policy', () => {
    const lines = ADMIN_GUIDE.split('\n')
    const step7 = lines.find((l) => l.startsWith('7. **Check** from a domain-joined client of each forest'))
    const cert = lines.find((l) => l.startsWith('- **Policy discovery by certificate.**'))
    for (const p of [step7, cert]) expect(p).toContain('no request reaches UCM')
    expect(ADMIN_GUIDE).not.toMatch(/Windows reads the policy/)
  })

  it.each(LANGS)('%s: the entry box for automatic enrollment is named in the paragraph', (lang, guide) => {
    const [p] = autoenrollParagraphs(textOf(guide))
    expect(p, lang).toContain(AUTO_FLAG)
  })

  it('the admin guide names the entry box for automatic enrollment', () => {
    const lines = ADMIN_GUIDE.split('\n')
    const step7 = lines.find((l) => l.startsWith('7. **Check** from a domain-joined client of each forest'))
    const cert = lines.find((l) => l.startsWith('- **Policy discovery by certificate.**'))
    for (const p of [step7, cert]) expect(p).toContain(`**${AUTO_FLAG}**`)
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
