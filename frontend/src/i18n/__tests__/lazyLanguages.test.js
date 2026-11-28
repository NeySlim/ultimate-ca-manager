import { describe, it, expect, afterEach, vi } from 'vitest'
import i18n, { loadLanguage, i18nReady } from '../index'
import fr from '../locales/fr.json'
import en from '../locales/en.json'

const KEY = 'common.save'

describe('languages load on demand', () => {
  afterEach(async () => {
    vi.restoreAllMocks()
    await i18n.changeLanguage('en')
    i18n.removeResourceBundle('fr', 'translation')
  })

  it('has only English until another language is asked for', async () => {
    i18n.removeResourceBundle('fr', 'translation')
    expect(i18n.hasResourceBundle('en', 'translation')).toBe(true)
    expect(i18n.hasResourceBundle('fr', 'translation')).toBe(false)
  })

  it('shows the translation, never the raw key, right after a switch resolves', async () => {
    i18n.removeResourceBundle('fr', 'translation')
    await i18n.changeLanguage('fr')
    const shown = i18n.t(KEY)
    expect(shown).not.toBe(KEY)
    expect(shown).toBe(fr.common.save)
  })

  it('loads the stored language before the first render', async () => {
    await i18nReady
    expect(i18n.hasResourceBundle(i18n.language.split('-')[0], 'translation')).toBe(true)
  })

  it('falls back to English, without throwing, when a language fails to load', async () => {
    i18n.removeResourceBundle('fr', 'translation')
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    // jsdom cannot make the dynamic import fail: simulate it through addResourceBundle
    vi.spyOn(i18n, 'addResourceBundle').mockImplementation(() => { throw new Error('boom') })
    expect(await loadLanguage('fr')).toBe(false)
    await expect(i18n.changeLanguage('fr')).resolves.toBeTypeOf('function')
    expect(i18n.t(KEY)).not.toBe(KEY)
  })

  it('keeps the chosen language after a failed load and loads it at the next switch', async () => {
    i18n.removeResourceBundle('fr', 'translation')
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const add = vi.spyOn(i18n, 'addResourceBundle').mockImplementationOnce(() => { throw new Error('boom') })
    await i18n.changeLanguage('fr')
    expect(i18n.language).toBe('fr')
    expect(i18n.t(KEY)).toBe(en.common.save)
    add.mockRestore()
    await i18n.changeLanguage('fr')
    expect(i18n.t(KEY)).toBe(fr.common.save)
  })

  it('two switches in a row end on the last one asked, whichever loads first', async () => {
    await loadLanguage('de')
    i18n.removeResourceBundle('fr', 'translation')
    // French still to fetch, German already there: the German answer comes first
    const first = i18n.changeLanguage('fr')
    const second = i18n.changeLanguage('de')
    await Promise.all([first, second])
    expect(i18n.language).toBe('de')
  })
})
