/**
 * The Windows enrollment help lists the three policy URLs in one item, the Certificate one with the
 * mTLS (or forwarding proxy) it needs, in every help language, and the guide lists them too.
 */
import { describe, it, expect } from 'vitest'
import { helpContent } from '../helpContent'
import { helpGuides } from '../helpGuides'
import es from '../help/es/settings'
import fr from '../help/fr/settings'
import ru from '../help/ru/settings'
import zh from '../help/zh/settings'

const LANGS = [
  ['en', helpContent.settings, helpGuides.settings],
  ['es', es.helpContent, es.helpGuides],
  ['fr', fr.helpContent, fr.helpGuides],
  ['ru', ru.helpContent, ru.helpGuides],
  ['zh', zh.helpContent, zh.helpGuides],
]
const PATHS = ['ADPolicyProvider_CEP_UsernamePassword', 'ADPolicyProvider_CEP_Kerberos', 'ADPolicyProvider_CEP_Certificate']

describe('the Windows enrollment help on the policy URLs', () => {
  it.each(LANGS)('%s: one item names the three policy URLs and mTLS', (lang, content) => {
    const items = content.sections.flatMap((s) => s.items || [])
    const found = items.filter((i) => i.text.includes('ADPolicyProvider_CEP_UsernamePassword'))
    expect(found, lang).toHaveLength(1)
    const [item] = found
    for (const path of PATHS) expect(item.text, lang).toContain(path)
    expect(item.text, lang).toContain('mTLS')
    expect(item.text, lang).not.toContain('—')
  })

  it.each(LANGS)('%s: the guide gives the Certificate policy URL with mTLS and the X.509 Certificate type', (lang, _content, guide) => {
    const text = typeof guide === 'string' ? guide : guide.content
    const start = text.indexOf('ADPolicyProvider_CEP_Certificate')
    expect(start, lang).toBeGreaterThan(-1)
    const paragraph = text.slice(text.lastIndexOf('\n\n', start), text.indexOf('\n\n', start))
    expect(paragraph, lang).toContain('mTLS')
    expect(paragraph, lang).toContain('X.509')
    expect(paragraph, lang).not.toContain('—')
  })
})
