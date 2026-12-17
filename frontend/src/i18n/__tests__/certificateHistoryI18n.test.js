/**
 * The History tab scope and the replaced-resource notice are translated in every
 * locale and keep their interpolation variables.
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const dir = dirname(fileURLToPath(import.meta.url))
const load = (code) => JSON.parse(readFileSync(join(dir, '..', 'locales', `${code}.json`), 'utf8'))
const OTHERS = ['de', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const pick = (b) => ({ scope: b.inspector.history.scope, resourceReplaced: b.audit.resourceReplaced })
const vars = (s) => (String(s).match(/\{\{\w+\}\}/g) || []).sort()

describe('certificate history texts (10 locales)', () => {
  const en = pick(load('en'))

  it.each(OTHERS)('%s: translated, not copied from English', (code) => {
    const b = pick(load(code))
    for (const key of Object.keys(en)) {
      expect(b[key], `${key} in ${code}`).toBeTruthy()
      expect(b[key], `${key} in ${code}`).not.toBe(en[key])
      expect(vars(b[key]), `${key} in ${code}`).toEqual(vars(en[key]))
      expect(b[key], `${key} in ${code}`).not.toContain('—')
    }
  })

  it('fr: the scope names this certificate', () => {
    expect(pick(load('fr')).scope).toBe(
      'Les {{count}} dernières entrées du journal d’audit pour ce certificat, et les dates de la fiche du certificat.')
  })
})
