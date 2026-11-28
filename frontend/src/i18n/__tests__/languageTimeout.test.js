import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'

// A language file that never answers (dropped connection): the import promise stays pending
vi.mock('../locales/ja.json', () => new Promise(() => {}))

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
    const first = loadLanguage('ja')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    expect(await first).toBe(false)
    expect(i18n.hasResourceBundle('ja', 'translation')).toBe(false)
    const pending = i18n.changeLanguage('ja')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    await pending
    expect(i18n.language).toBe('ja')
    // not loaded, so the next switch tries again instead of trusting a cached failure
    expect(i18n.hasResourceBundle('ja', 'translation')).toBe(false)
  })
})
