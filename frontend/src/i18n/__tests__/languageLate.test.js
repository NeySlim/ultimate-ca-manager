import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'

// Language files that answer after the bounded wait (slow link): each import resolves when the test says
const files = vi.hoisted(() => {
  const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r }); return { promise, resolve } }
  return { pt: deferred(), it: deferred(), es: deferred(), de: deferred() }
})
vi.mock('../locales/pt.json', () => files.pt.promise)
vi.mock('../locales/it.json', () => files.it.promise)
vi.mock('../locales/es.json', () => files.es.promise)
vi.mock('../locales/de.json', () => files.de.promise)

import i18n, { LANGUAGE_LOAD_TIMEOUT_MS } from '../index'

const LATE_MS = 6000

describe('a language file that arrives after the bounded wait', () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(async () => {
    vi.useRealTimers()
    vi.restoreAllMocks()
    await i18n.changeLanguage('en')
  })

  it('is applied when it arrives while its language is still the one chosen', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const changed = vi.fn()
    const pending = i18n.changeLanguage('pt')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    await pending
    expect(i18n.language).toBe('pt')
    expect(i18n.t('common.save')).toBe('Save')
    i18n.on('languageChanged', changed)
    await vi.advanceTimersByTimeAsync(LATE_MS - LANGUAGE_LOAD_TIMEOUT_MS - 1)
    files.pt.resolve({ default: { common: { save: 'Salvar (tarde)' } } })
    await vi.advanceTimersByTimeAsync(1)
    await vi.waitFor(() => expect(i18n.t('common.save')).toBe('Salvar (tarde)'))
    i18n.off('languageChanged', changed)
    expect(i18n.language).toBe('pt')
    // the interface re-renders: react-i18next listens to languageChanged
    expect(changed).toHaveBeenCalledWith('pt')
  })

  it('does not switch back to it when another language was chosen meanwhile', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const pending = i18n.changeLanguage('it')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    await pending
    await i18n.changeLanguage('en')
    await vi.advanceTimersByTimeAsync(LATE_MS - LANGUAGE_LOAD_TIMEOUT_MS - 1)
    files.it.resolve({ default: { common: { save: 'Salva (tardi)' } } })
    await vi.advanceTimersByTimeAsync(1)
    await vi.waitFor(() => expect(i18n.hasResourceBundle('it', 'translation')).toBe(true))
    expect(i18n.language).toBe('en')
    expect(i18n.t('common.save')).toBe('Save')
  })

  it('is not shown while another language asked after it is still loading', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    const changed = vi.fn()
    const first = i18n.changeLanguage('es')
    await vi.advanceTimersByTimeAsync(LANGUAGE_LOAD_TIMEOUT_MS + 1)
    await first
    i18n.on('languageChanged', changed)
    const second = i18n.changeLanguage('de')
    await vi.advanceTimersByTimeAsync(1)
    files.es.resolve({ default: { common: { save: 'Guardar (tarde)' } } })
    await vi.advanceTimersByTimeAsync(1)
    await vi.waitFor(() => expect(i18n.hasResourceBundle('es', 'translation')).toBe(true))
    expect(changed).not.toHaveBeenCalledWith('es')
    files.de.resolve({ default: { common: { save: 'Speichern' } } })
    await vi.advanceTimersByTimeAsync(1)
    await second
    i18n.off('languageChanged', changed)
    expect(i18n.language).toBe('de')
  })
})
