/**
 * An interface text is read at a glance: 30 words at most, in English and in French. A list, one line
 * per step or per fact, is measured line by line instead, and named here.
 */
import { describe, it, expect } from 'vitest'
import en from '../locales/en.json'
import fr from '../locales/fr.json'

const MAX_WORDS = 30
const LISTS = [
  'acme.proxyUsageNote',
  'cas.help.text',
  'settings.smtpOauthSetup_google_steps',
  'settings.smtpOauthSetup_microsoft_steps',
  'settings.smtpOauthSetup_microsoft365_steps',
  'xcepWstep.forestWizard.stationErrors',
]

const strings = (node, path = '') => (typeof node === 'string' ? [[path, node]]
  : Object.entries(node).flatMap(([k, v]) => strings(v, path ? `${path}.${k}` : k)))
// A word carries a letter or a digit: the spaced punctuation of French is none
const words = (text) => text.split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w)).length

describe.each([['en', en], ['fr', fr]])('the length of the texts in %s', (code, locale) => {
  const texts = new Map(strings(locale))

  it(`no text exceeds ${MAX_WORDS} words`, () => {
    const long = [...texts].filter(([key, text]) => !LISTS.includes(key) && words(text) > MAX_WORDS)
      .map(([key, text]) => `${key} (${words(text)})`)
    expect(long).toEqual([])
  })

  it.each(LISTS)('%s is a list of short lines', (key) => {
    const lines = texts.get(key).split('\n')
    expect(lines.length).toBeGreaterThan(1)
    for (const line of lines) {
      expect(line.trim(), key).not.toBe('')
      expect(words(line), line).toBeLessThanOrEqual(MAX_WORDS)
    }
  })
})
