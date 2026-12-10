/**
 * The EAB restrictions and quotas labels are translated in every locale, keep their
 * interpolation variables, and name "no type" as the built-in help of that language does.
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const dir = dirname(fileURLToPath(import.meta.url))
const load = (code) => JSON.parse(readFileSync(join(dir, '..', 'locales', `${code}.json`), 'utf8')).acme.eab
const OTHERS = ['de', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const KEYS = ['limitsTitle', 'limitsSub', 'editLimitsTitle', 'validationTypes', 'validationTypesHelp', 'allTypes',
  'typeNone', 'profiles', 'profilesHelp', 'allProfiles', 'noProfiles', 'nothingAllowed', 'nothingAllowedShort',
  'quotas', 'quotasHelp', 'addQuota', 'removeQuota', 'quotaCount', 'quotaWindow', 'quotaCountInvalid',
  'quotaWindowInvalid', 'quotaWindowHint', 'quotaUsage', 'noQuota', 'limitsSaved', 'limitsSaveFailed']
// The help of en, fr, ru, zh and es names a certificate without CA/B Forum policy this way
const HELP_NONE = { fr: 'Sans type', ru: 'Без типа', zh: '无类型', es: 'Sin tipo' }
const vars = (s) => (String(s).match(/\{\{\w+\}\}/g) || []).sort()

describe('acme.eab restrictions and quotas (10 locales)', () => {
  const en = load('en')

  it.each(OTHERS)('%s: translated, not copied from English', (code) => {
    const bundle = load(code)
    // "{{used}} / {{count}} in {{window}}" is also German and Italian
    const copied = KEYS.filter((k) => k !== 'quotaUsage' && bundle[k] === en[k])
    expect(copied, `${code} copies English`).toEqual([])
  })

  it.each(OTHERS)('%s: keeps the interpolation variables and has no em dash', (code) => {
    const bundle = load(code)
    for (const key of [...KEYS, 'quotaUsageTyped']) {
      expect(vars(bundle[key]), `${key} in ${code}`).toEqual(vars(en[key]))
      expect(bundle[key], `${key} in ${code}`).not.toContain('—')
    }
  })

  it.each(Object.entries(HELP_NONE))('%s: "no type" reads as in the help', (code, word) => {
    expect(load(code).typeNone).toBe(word)
  })
})
