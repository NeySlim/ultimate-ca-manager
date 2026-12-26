/** The bar over the page: the search, notifications, help and account; on a phone the menu's button and the brand first. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { ROLES, canFor, tStub } from './shellTestUtils'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: tStub, i18n: { language: 'en', changeLanguage: vi.fn() } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'probe', role: 'viewer' }, logout: vi.fn(), authMethod: 'password' }),
}))
vi.mock('../../../contexts/ThemeContext', () => ({
  useTheme: () => ({ themeFamily: 'atelier', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), resolvedMode: 'dark', themes: [] }),
}))
vi.mock('../../../services/dashboard.service', () => ({ dashboardService: { getQueue: vi.fn().mockResolvedValue({ data: { items: [] } }) } }))
vi.mock('../../../services/audit.service', () => ({ default: { getLogs: vi.fn().mockResolvedValue({ data: [] }) } }))
vi.mock('../../../services', () => ({ certificatesService: {} }))

import { TopBar } from '../TopBar'

function setup(props = {}) {
  const user = userEvent.setup()
  const handlers = { onOpenSearch: vi.fn(), onOpenHelp: vi.fn() }
  render(<MemoryRouter><TopBar can={canFor(ROLES.admin)} hasHelp {...handlers} {...props} /></MemoryRouter>)
  return { user, ...handlers }
}
async function tabOrder(user) {
  const seen = []
  for (;;) {
    await user.tab()
    if (document.activeElement === document.body) return seen
    seen.push(document.activeElement.getAttribute('aria-label'))
  }
}
beforeEach(() => localStorage.clear())

describe('TopBar', () => {
  it('holds the search, notifications, help and account, in this order, and no menu, language or theme', async () => {
    const { user } = setup()
    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(await tabOrder(user)).toEqual(['shell.search', 'shell.bell.label', 'common.help', 'shell.accountLabel|probe'])
    for (const id of ['menu-button', 'language-button', 'theme-button']) expect(document.getElementById(id), id).toBeNull()
  })
  it('on a phone opens with the menu and the brand', async () => {
    const onOpenMenu = vi.fn()
    const { user } = setup({ onOpenMenu })
    expect((await tabOrder(user)).slice(0, 3)).toEqual(['shell.menu.open', 'UCM', 'shell.search'])
    await user.click(screen.getByRole('button', { name: 'shell.menu.open' }))
    expect(onOpenMenu).toHaveBeenCalledTimes(1)
  })
  it('opens the search and the help of the page', async () => {
    const { user, onOpenSearch, onOpenHelp } = setup()
    await user.click(screen.getByRole('button', { name: 'shell.search' }))
    expect(onOpenSearch).toHaveBeenCalledTimes(1)
    await user.click(screen.getByRole('button', { name: 'common.help' }))
    expect(onOpenHelp).toHaveBeenCalledWith()
  })
  it('hides the help button on a page without help', () => {
    setup({ hasHelp: false })
    expect(screen.queryByRole('button', { name: 'common.help' })).toBeNull()
  })
})
