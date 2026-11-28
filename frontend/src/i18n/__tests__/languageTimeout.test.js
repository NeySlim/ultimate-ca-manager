import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'

// Language files that never answer (dropped connection): the import promises stay pending. One
// language per test, so a file of the first test arriving late cannot reach the second one.
vi.mock('../locales/ja.json', () => new Promise(() => {}))
vi.mock('../locales/uk.json', () => new Promise(() => {}))

import i18n, { loadLanguage, LANGUAGE_LOAD_TIMEOUT_MS } from '../index'

describe('a language file that never answers', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(async () => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    await i18n.changeLanguage('en')
  })

  it('gives up after a bounded delay and shows English', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    let done = false
    const pending = i18n.changeLanguage('ja').then(() => { done = true })
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS - 1)
    expect(done).toBe(false)
    await vi.advanceTimersByTimeAsync(2)
    await pending
    expect(done).toBe(true)
    expect(i18n.t('common.save')).toBe('Save')
  })

  it('keeps the chosen language and retries at the next switch', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const first = loadLanguage('uk')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    expect(await first).toBe(false)
    expect(i18n.hasResourceBundle('uk', 'translation')).toBe(false)
    const pending = i18n.changeLanguage('uk')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    await pending
    expect(i18n.language).toBe('uk')
    // not loaded, so the next switch tries again instead of trusting a cached failure
    expect(i18n.hasResourceBundle('uk', 'translation')).toBe(false)
  })
})
