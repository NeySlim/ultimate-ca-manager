/** The SSL Checker estimate in Russian and Ukrainian: the 1 form also serves 21, 31…, so it names no singular pronoun. */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'
import i18next from 'i18next'

const localesDir = join(dirname(fileURLToPath(import.meta.url)), '..', 'locales')
const load = (code) => JSON.parse(readFileSync(join(localesDir, `${code}.json`), 'utf8'))

async function estimate(code, count) {
  const i18n = i18next.createInstance()
  await i18n.init({ lng: code, resources: { [code]: { translation: load(code) } }, interpolation: { escapeValue: false } })
  return i18n.t('tools.hostsEstimate', { count, duration: '5 мин' })
}

describe('tools.hostsEstimate', () => {
  it.each([['ru', 1], ['ru', 21], ['ru', 31], ['uk', 1], ['uk', 21], ['uk', 31]])('%s, %i hosts: no singular pronoun', async (code, count) => {
    const text = await estimate(code, count)
    expect(text).toMatch(new RegExp(`^${count} `))
    expect(text).not.toMatch(/(^|\s)(он|він)(\s|$)/u)
  })
})
