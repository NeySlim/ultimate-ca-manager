/** The issuing CA filter of the Windows profile list shows each CA's level (#492). */
import { it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { levelT } from '../../../lib/__tests__/enLevelT'

const mocks = vi.hoisted(() => ({
  notify: { showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() },
  list: vi.fn(async () => ({ data: [], meta: { total: 0, page: 1, per_page: 25 } })),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: levelT, i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => mocks.notify,
  useMobile: () => ({
    isMobile: false, isTablet: false, isDesktop: true, isTouch: false, isLargeScreen: true,
    screenWidth: 1440, sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
}))
vi.mock('../../../services', () => ({
  windowsProfilesService: { list: mocks.list, update: vi.fn(), remove: vi.fn() },
}))
import WindowsProfileList from '../WindowsProfileList'

const CAS = [
  { id: 1, refid: 'r', descr: 'Acme', is_root: true, type: 'root', has_private_key: true },
  { id: 2, refid: 'm', descr: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, has_private_key: true },
  { id: 3, refid: 'l', descr: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, has_private_key: true },
]

it('labels the CA filter options with their level and the parent of a same-named CA', async () => {
  render(<WindowsProfileList cas={CAS} canWrite onEdit={vi.fn()} onCreate={vi.fn()} reloadKey={0} />, { wrapper: MemoryRouter })
  const select = await screen.findByRole('combobox', { name: 'xcepWstep.issuingCa' })
  expect([...select.options].filter((o) => o.value !== '').map((o) => o.textContent)).toEqual([
    'Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)'])
})
