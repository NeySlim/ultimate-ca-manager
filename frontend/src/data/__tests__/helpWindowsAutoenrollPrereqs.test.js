/**
 * The Certificate renewal binding help gives, in every help language, what Windows needs before
 * autoenrollment uses the Certificate policy URL: the GPO and its two boxes, the same policy ID,
 * Client Authentication and a renewal period above 8 hours.
 */
import { describe, it, expect } from 'vitest'
import { helpGuides } from '../helpGuides'
import es from '../help/es/settings'
import fr from '../help/fr/settings'
import ru from '../help/ru/settings'
import zh from '../help/zh/settings'

const LANGS = [
  ['en', helpGuides.settings], ['es', es.helpGuides], ['fr', fr.helpGuides], ['ru', ru.helpGuides], ['zh', zh.helpGuides],
]
const GPO = 'Certificate Services Client - Auto-Enrollment'
const BOXES = ['Renew expired certificates, update pending certificates, and remove revoked certificates',
  'Update certificates that use certificate templates']

describe('the autoenrollment prerequisites of the Certificate policy URL', () => {
  it.each(LANGS)('%s: one paragraph names the GPO, its two boxes, Client Authentication and 8 hours', (lang, guide) => {
    const text = typeof guide === 'string' ? guide : guide.content
    const paragraphs = text.split('\n\n').filter((p) => p.includes(GPO))
    expect(paragraphs, lang).toHaveLength(1)
    const [p] = paragraphs
    for (const box of BOXES) expect(p, lang).toContain(box)
    expect(p, lang).toContain('Client Authentication')
    expect(p, lang).toMatch(/\b8\b/)
    expect(p, lang).toMatch(/\b2\b/)
    expect(p, lang).not.toContain('—')
    expect(text.indexOf(p), lang).toBeGreaterThan(text.indexOf('ADPolicyProvider_CEP_Certificate'))
  })
})
