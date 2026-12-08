import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

// One invariant: the common.* names of the six subject attributes carry no DN token suffix,
// in ASCII or full-width brackets; dnLabel appends the token at run time.
const localesDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'locales')
const LOCALE_CODES = ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const load = (code) => JSON.parse(readFileSync(join(localesDir, `${code}.json`), 'utf8'))

const SUBJECT_ATTRS = ['commonName', 'country', 'state', 'locality', 'organization', 'orgUnit']
const lookup = (d, key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), d)
const END_TOKEN = /\s*[（(]\s*(CN|C|ST|L|O|OU)\s*[)）]\s*$/

for (const code of LOCALE_CODES) {
  describe(`${code}.json DN tokens`, () => {
    it('subject attribute names carry no token suffix', () => {
      const d = load(code)
      for (const attr of SUBJECT_ATTRS) {
        const value = lookup(d, `common.${attr}`)
        expect(typeof value).toBe('string')
        expect(value).not.toMatch(END_TOKEN)
      }
    })
  })
}
