/**
 * The SCEP wizard's late keys use the words of their neighbours: the challenge password validity is a
 * « срок » / « строк » in Russian and Ukrainian, and Japanese writes its asides in half-width brackets.
 */
import { describe, it, expect } from 'vitest'
import ja from '../locales/ja.json'
import ru from '../locales/ru.json'
import uk from '../locales/uk.json'

describe('SCEP wizard terms', () => {
  it.each([['ru', ru, /срок/i], ['uk', uk, /строк/i]])('%s: the moved validity is named as the range names it', (lang, locale, word) => {
    expect(locale.scep.wizard.validityRange, lang).toMatch(word)
    expect(locale.scep.wizard.validityMoved, lang).toMatch(word)
  })

  it('ja: the root CA asides use the brackets of the issuing CA label', () => {
    const w = ja.scep.wizard
    expect(w.rootCertIssuing).toContain('(')
    for (const key of ['rootCertRootHidden', 'rootCertRootOutside']) {
      expect(w[key], key).toContain('(')
      expect(w[key], key).not.toMatch(/[（）]/)
    }
  })
})
