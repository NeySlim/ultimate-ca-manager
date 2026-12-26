/** The sign-in pages' language menu: radio items of the ten languages, the current one checked, the account's own path, one menu at a time. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { tStub } from './shellTestUtils'

const i18n = vi.hoisted(() => ({ language: 'fr-FR', changeLanguage: vi.fn() }))
const persistPreference = vi.hoisted(() => vi.fn())

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: tStub, i18n }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../stores/userPreferencesStore', async (importOriginal) => ({ ...(await importOriginal()), persistPreference }))
vi.mock('../../../contexts/ThemeContext', () => ({
  useTheme: () => ({ themeFamily: 'atelier', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), resolvedMode: 'dark', themes: [] }),
}))

import { LanguageMenu } from '../LanguageMenu'
import { ThemeMenu } from '../ThemeMenu'

const NAMES = ['English', 'Français', 'Deutsch', 'Español', 'Italiano', 'Português', 'Українська', 'Русский', '中文', '日本語']

function setup() {
  const user = userEvent.setup()
  render(
    <MemoryRouter>
      <div className="auth-tools"><LanguageMenu /><ThemeMenu /></div>
    </MemoryRouter>
  )
  return user
}
const trigger = () => screen.getByRole('button', { name: 'settings.language' })
const menu = () => document.getElementById('language-menu')

beforeEach(() => {
  vi.clearAllMocks()
  i18n.language = 'fr-FR'
  localStorage.clear()
})

describe('LanguageMenu on a sign-in page', () => {
  it('opens on the ten languages, each in its own language, the current one checked and focused', async () => {
    const user = setup()
    expect(menu()).not.toBeVisible()
    await user.click(trigger())
    expect(trigger()).toHaveAttribute('aria-expanded', 'true')
    const list = screen.getByRole('menu', { name: 'settings.language' })
    const radios = within(list).getAllByRole('menuitemradio')
    expect(radios).toHaveLength(10)
    expect(radios.map(r => r.querySelector('.pop-label').textContent)).toEqual(NAMES)
    expect(radios.map(r => r.getAttribute('lang'))).toEqual(['en', 'fr', 'de', 'es', 'it', 'pt', 'uk', 'ru', 'zh', 'ja'])
    const checked = radios.filter(r => r.getAttribute('aria-checked') === 'true')
    expect(checked.map(r => r.getAttribute('lang'))).toEqual(['fr'])
    expect(checked[0]).toHaveFocus()
  })

  it('applies a choice by the account path, closes, and gives the focus back', async () => {
    const user = setup()
    await user.click(trigger())
    await user.click(screen.getByRole('menuitemradio', { name: /Deutsch/ }))
    expect(i18n.changeLanguage).toHaveBeenCalledWith('de')
    expect(localStorage.getItem('i18nextLng')).toBe('de')
    expect(persistPreference).toHaveBeenCalledWith('language', 'de')
    expect(menu()).not.toBeVisible()
    expect(trigger()).toHaveFocus()
  })

  it('moves with the arrows and closes on Escape, the focus back on the button', async () => {
    const user = setup()
    await user.click(trigger())
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('menuitemradio', { name: /Deutsch/ })).toHaveFocus()
    await user.keyboard('{End}')
    expect(screen.getByRole('menuitemradio', { name: /日本語/ })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(menu()).not.toBeVisible()
    expect(trigger()).toHaveFocus()
    expect(i18n.changeLanguage).not.toHaveBeenCalled()
  })

  it('closes on a click outside', async () => {
    const user = setup()
    await user.click(trigger())
    await user.click(document.body)
    expect(menu()).not.toBeVisible()
  })

  it('keeps one menu open at a time with the theme', async () => {
    const user = setup()
    await user.click(trigger())
    await user.click(screen.getByRole('button', { name: /^shell\.theme\.label/ }))
    expect(menu()).not.toBeVisible()
    expect(document.getElementById('theme-menu')).toBeVisible()
    await user.click(trigger())
    expect(document.getElementById('theme-menu')).not.toBeVisible()
    expect(menu()).toBeVisible()
  })
})
