import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const localesDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'locales')
const LOCALE_CODES = ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const load = (code) => JSON.parse(readFileSync(join(localesDir, `${code}.json`), 'utf8'))

const SUBJECT_ATTRS = ['commonName', 'country', 'state', 'locality', 'organization', 'orgUnit']
const DELETED_KEYS = [
  'cas.locality', 'csrs.department',
  'certificates.issueForm.subjectOu', 'certificates.issueForm.commonName',
  'templates.commonName', 'templates.organization', 'templates.country', 'templates.state',
  'common.stateProvince', 'tsa.signerGenerateCn', 'common.dnFields',
  'acme.stagingDesc', 'acme.productionDesc',
]
const NEW_SENTENCE_KEYS = ['acme.stagingOption', 'acme.productionOption', 'audit.exportLogsFailed']
// DN tokens kept inside compliance prose and the pinned-fields note, never as label suffixes
const MID_TOKEN_WHITELIST = new Set([
  'templates.validation.notices.dv', 'templates.validation.notices.ov',
  'templates.validation.notices.iv', 'templates.validation.notices.ev',
  'templates.pinnedSubjectFieldsDescription',
])

const lookup = (d, key) => key.split('.').reduce((node, part) => (node == null ? node : node[part]), d)
const END_TOKEN = /\s*[（(]\s*(CN|C|ST|L|O|OU)\s*[)）]\s*$/
const MID_TOKEN = /[（(]\s*(CN|C|ST|L|O|OU)\s*[)）]/

function* walk(o, path = '') {
  for (const [k, v] of Object.entries(o)) {
    const key = path ? `${path}.${k}` : k
    if (typeof v === 'string') yield [key, v]
    else if (v && typeof v === 'object') yield* walk(v, key)
  }
}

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

    it('dropped keys are gone', () => {
      const d = load(code)
      for (const key of DELETED_KEYS) expect(lookup(d, key)).toBeUndefined()
    })

    it('tokens live only in whitelisted prose, never at a value’s end', () => {
      for (const [key, value] of walk(load(code))) {
        expect(value, key).not.toMatch(END_TOKEN)
        if (MID_TOKEN.test(value)) expect(MID_TOKEN_WHITELIST.has(key), key).toBe(true)
      }
    })

    it('whole-sentence keys exist', () => {
      const d = load(code)
      for (const key of NEW_SENTENCE_KEYS) expect(lookup(d, key)).toEqual(expect.any(String))
    })

    it('common.commonName is not half translated', () => {
      const value = load(code).common.commonName
      if (value.startsWith('Common ')) expect(value).toBe('Common name')
    })
  })
}
