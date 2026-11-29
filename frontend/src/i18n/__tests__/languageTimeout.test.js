import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'

import i18n, { loaders, loadLanguage, LANGUAGE_LOAD_TIMEOUT_MS } from '../index'

// A language file that never answers (dropped connection). A spy on the loader, not vi.mock:
// vitest serves the real module to a second import from the same module made while a mock factory is still pending.
const neverAnswers = (code) => vi.spyOn(loaders, code).mockImplementation(() => new Promise(() => {}))

describe('a language file that never answers', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(async () => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    await i18n.changeLanguage('en')
  })

  it('gives up after a bounded delay and shows English', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    neverAnswers('ja')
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
    const loader = neverAnswers('uk')
    const first = loadLanguage('uk')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    expect(await first).toBe(false)
    expect(i18n.hasResourceBundle('uk', 'translation')).toBe(false)
    const pending = i18n.changeLanguage('uk')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    await pending
    expect(i18n.language).toBe('uk')
    // not loaded, so the next switch fetched again instead of trusting a cached failure
    expect(loader).toHaveBeenCalledTimes(2)
    expect(i18n.hasResourceBundle('uk', 'translation')).toBe(false)
  })
})
