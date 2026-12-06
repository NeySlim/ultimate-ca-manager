/** #474: "Re-key" of a CSR is now Duplicate, the word of a certificate's Duplicate, in every language. */
import { describe, it, expect } from 'vitest'
import en from '../locales/en.json'
import fr from '../locales/fr.json'
import ru from '../locales/ru.json'
import zh from '../locales/zh.json'
import es from '../locales/es.json'
import de from '../locales/de.json'
import it_ from '../locales/it.json'
import pt from '../locales/pt.json'
import ja from '../locales/ja.json'
import uk from '../locales/uk.json'

const LOCALES = { en, fr, ru, zh, es, de, it: it_, pt, ja, uk }

describe('Duplicate labels', () => {
  it('names the CSR action Duplicate', () => {
    expect(en.csrs.rekey).toBe('Duplicate')
    expect(fr.csrs.rekey).toBe('Dupliquer')
    expect(en.csrs.rekeyTitle).toBe('Duplicate CSR')
  })

  it.each(Object.entries(LOCALES))('%s: the CSR and certificate actions share one word, without "key" in it', (_, loc) => {
    expect(loc.csrs.rekey).toBe(loc.certificates.duplicate.action)
    expect(loc.csrs.rekey).not.toMatch(/key|clé|ключ|密钥|clave|Schlüssel|chiave|chave|鍵/i)
  })

  // Every text of the duplicate and template-from-certificate flows is translated, none left in English
  const leaves = (node, path = '') => Object.entries(node).flatMap(([k, v]) =>
    (typeof v === 'object' ? leaves(v, `${path}${k}.`) : [[`${path}${k}`, v]]))
  const of = (loc) => [
    ...leaves(loc.certificates.duplicate, 'certificates.duplicate.'),
    ...leaves(loc.templates.fromCertificate, 'templates.fromCertificate.'),
    ...['keyUsage', 'keyUsageHint', 'keyUsageNeedsAgreement', 'titleDuplicate', 'subtitleDuplicate']
      .map((k) => [`certificates.issueForm.${k}`, loc.certificates.issueForm[k]]),
    ['approvals.summaryKeyUsage', loc.approvals.summaryKeyUsage],
  ]
  const english = Object.fromEntries(of(en))
  it.each(Object.entries(LOCALES).filter(([name]) => name !== 'en'))('%s: no duplicate text left in English', (_, loc) => {
    expect(of(loc).filter(([k, v]) => v === english[k]).map(([k]) => k)).toEqual([])
  })
})
