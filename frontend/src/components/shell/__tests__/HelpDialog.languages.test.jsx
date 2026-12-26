/**
 * Help is translated for the languages in HELP_TRANSLATED_LANGUAGES only; any
 * other interface language shows English, attempts no import and says so.
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { render, screen, waitFor, act } from '@testing-library/react'

const h = vi.hoisted(() => ({ lang: 'en', resolved: null, load: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, fallback) => (key === 'help.englishOnlyNotice' ? 'NOTICE' : (fallback ?? key)),
    i18n: { language: h.lang, resolvedLanguage: h.resolved || h.lang },
  }),
}))
vi.mock('../../../data/helpLoader', () => ({ loadHelpPage: (...a) => h.load(...a) }))

import { HelpDialog } from '../HelpDialog'
import { loadEnglishHelp } from '../../../data/helpData'

// The English help is a chunk of its own: loaded once, the dialog opens at once
beforeAll(async () => { await loadEnglishHelp() })
import { helpContent } from '../../../data/helpContent'
import { HELP_TRANSLATED_LANGUAGES } from '../../../data/helpLanguages'

const en = helpContent.acme.subtitle
// The help's own first words; the title above them is the page's name, in the interface's language
const shown = () => document.querySelector('.modal-head p').textContent
const open = (pageKey = 'acme') => render(<HelpDialog open onClose={() => {}} pageKey={pageKey} />)

describe('HelpDialog help languages', () => {
  beforeEach(() => {
    h.load.mockReset()
    h.resolved = null
    h.load.mockResolvedValue({ default: { helpContent: { subtitle: 'TRADUIT' } } })
  })

  it('lists exactly es, fr, ru and zh', () => {
    expect([...HELP_TRANSLATED_LANGUAGES].sort()).toEqual(['es', 'fr', 'ru', 'zh'])
  })

  it.each(['es-ES', 'fr', 'ru', 'zh-CN'])('merges the translation for %s', async (lang) => {
    h.lang = lang
    open()
    await waitFor(() => expect(shown()).toBe('TRADUIT'))
    expect(h.load).toHaveBeenCalledWith(lang.slice(0, 2), 'acme')
    expect(screen.queryByText('NOTICE')).toBeNull()
  })

  it.each(['de', 'it', 'ja', 'pt', 'uk'])('shows English with no import for %s, with the notice', async (lang) => {
    h.lang = lang
    open()
    expect(shown()).toBe(en)
    expect(screen.getByText('NOTICE')).toBeTruthy()
    await Promise.resolve()
    expect(h.load).not.toHaveBeenCalled()
  })

  it('shows English without notice for en', () => {
    h.lang = 'en'
    open()
    expect(shown()).toBe(en)
    expect(screen.queryByText('NOTICE')).toBeNull()
    expect(h.load).not.toHaveBeenCalled()
  })

  it('shows no notice when the browser language is unsupported and the interface resolves to English', () => {
    h.lang = 'nl-NL'
    h.resolved = 'en'
    open()
    expect(screen.queryByText('NOTICE')).toBeNull()
    expect(h.load).not.toHaveBeenCalled()
  })

  it('ignores a French load that resolves after switching to German', async () => {
    let resolveFr
    h.load.mockReturnValueOnce(new Promise((r) => { resolveFr = r }))
    h.lang = 'fr'
    // A page not cached by the earlier tests, so the fr load really is in flight.
    const { rerender } = open('dashboard')
    h.lang = 'de'
    rerender(<HelpDialog open onClose={() => {}} pageKey="dashboard" />)
    await act(async () => { resolveFr({ default: { helpContent: { subtitle: 'TRADUIT' } } }) })
    expect(shown()).toBe(helpContent.dashboard.subtitle)
    expect(screen.getByText('NOTICE')).toBeTruthy()
  })

  it('loads nothing for a detected language that only starts like fr when the interface resolves to English', async () => {
    h.lang = 'frr'
    h.resolved = 'en'
    open()
    await Promise.resolve()
    expect(h.load).not.toHaveBeenCalled()
    expect(shown()).toBe(en)
  })

  it('keeps a shown zh translation when a superseded fr load fails late', async () => {
    let rejectFr
    h.load.mockReturnValueOnce(new Promise((_, rej) => { rejectFr = rej }))
    h.load.mockResolvedValueOnce({ default: { helpContent: { subtitle: 'ZH-TITRE' } } })
    h.lang = 'fr'
    const { rerender } = open('settings')
    h.lang = 'zh'
    rerender(<HelpDialog open onClose={() => {}} pageKey="settings" />)
    await waitFor(() => expect(shown()).toBe('ZH-TITRE'))
    await act(async () => { rejectFr(new Error('late')) })
    expect(shown()).toBe('ZH-TITRE')
  })

  it('does not mix the previous language translation into the page while a new one loads', async () => {
    h.load.mockResolvedValueOnce({ default: { helpContent: { subtitle: 'FR-TITRE' } } })
    h.lang = 'fr'
    const { rerender } = open('security')
    await waitFor(() => expect(shown()).toBe('FR-TITRE'))
    h.load.mockReturnValueOnce(new Promise(() => {}))
    h.lang = 'zh'
    rerender(<HelpDialog open onClose={() => {}} pageKey="security" />)
    expect(shown()).toBe(helpContent.security.subtitle)
  })
})
