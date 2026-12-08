import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

// 只守一条不变量：六个主题属性的 common.* 文案不带 DN token 后缀（半角/全角括号都算）。
// token 由 dnLabel 在运行时拼接，不允许写死进 locale。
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
