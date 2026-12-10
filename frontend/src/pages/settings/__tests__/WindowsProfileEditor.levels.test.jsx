/** The Windows profile editor's issuing and policy CA lists show each CA's level (#492). */
import { it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { levelT } from '../../../lib/__tests__/enLevelT'

const mocks = vi.hoisted(() => ({ notify: { showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() } }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: levelT, i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => mocks.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))
vi.mock('../../../services', () => ({
  windowsProfilesService: { get: vi.fn(), getSettings: vi.fn().mockResolvedValue({ data: { default_profile: { id: 1, name: 'default' } } }) },
  adConnectorsService: { list: vi.fn().mockResolvedValue({ data: [] }) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [{ id: 1, name: 'Workstation', autoenroll_enabled: true, is_active: true }] }) },
}))
import WindowsProfileEditor from '../WindowsProfileEditor'

const key = { has_private_key: true }
const CAS = [
  { id: 1, refid: 'r', descr: 'Acme', is_root: true, type: 'root', ...key },
  { id: 2, refid: 'm', descr: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
  { id: 3, refid: 'l', descr: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
]

it('labels the issuing CA options with their level and the parent of a same-named CA', async () => {
  render(<MemoryRouter><WindowsProfileEditor profile={null} cas={CAS} canWrite canUploadKeytab onSaved={vi.fn()} onCancel={vi.fn()} /></MemoryRouter>)
  await screen.findByText('Workstation')
  const field = screen.getByLabelText('xcepWstep.issuingCa').closest('.field')
  expect(within(field).getAllByRole('option').filter((o) => o.value).map((o) => o.textContent)).toEqual([
    'Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)'])
})
