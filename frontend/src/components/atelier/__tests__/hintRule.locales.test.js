/**
 * The short or long rule on the product's own hints, in its 10 languages: a format note of one or two
 * short sentences stays in view, an explanation of several lines waits in the bubble.
 */
import { describe, it, expect } from 'vitest'
import { isShortHint } from '../hintRule'

const LOCALES = ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']
const strings = Object.fromEntries(await Promise.all(LOCALES.map(async (code) =>
  [code, (await import(`../../../i18n/locales/${code}.json`)).default])))
const text = (code, key) => key.split('.').reduce((o, k) => o[k], strings[code])

describe.each(LOCALES)('the hint rule in %s', (code) => {
  it.each(['tools.runHint', 'policies.notificationEmailsHelp'])('keeps %s in view', (key) => {
    expect(isShortHint(text(code, key))).toBe(true)
  })

  it.each(['cas.namedUrlsHint', 'certificates.hybrid.toggleHint'])('sends %s to the bubble', (key) => {
    expect(isShortHint(text(code, key))).toBe(false)
  })
})
