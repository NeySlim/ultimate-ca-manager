/** The EST label to CA mapping shows each CA's level and the parent of a same-named CA (#492). */
import { MemoryRouter } from 'react-router'
import { it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { levelT } from '../../lib/__tests__/enLevelT'

const mocks = vi.hoisted(() => ({ getConfig: vi.fn(), getAll: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: levelT, i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn() }),
}))
vi.mock('../../hooks', () => ({
  usePermission: () => ({ hasPermission: () => true, canWrite: () => true }),
  useClipboard: () => ({ copy: vi.fn() }),
}))
vi.mock('../../services', () => ({
  estService: { getConfig: mocks.getConfig, getStats: vi.fn().mockResolvedValue({ data: {} }) },
  casService: { getAll: mocks.getAll },
}))
vi.mock('../../components', async (orig) => ({
  ...(await orig()),
  ResponsiveLayout: ({ children }) => <div>{children}</div>,
}))

import ESTPage from '../ESTPage'
import './protocolViews'

const key = { has_private_key: true }
const CAS = [
  { id: 1, refid: 'r', name: 'Acme', is_root: true, type: 'root', ...key },
  { id: 2, refid: 'm', name: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
  { id: 3, refid: 'l', name: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
]

it('labels the label mapping options with their level and the parent of a same-named CA', async () => {
  mocks.getConfig.mockResolvedValue({ data: { enabled: true, labels: { web: { ca_refid: 'm', ca_name: 'Acme' } } } })
  mocks.getAll.mockResolvedValue({ data: CAS })
  render(<MemoryRouter initialEntries={['/est-config?tab=config']}><ESTPage /></MemoryRouter>)
  const box = await screen.findByRole('group', { name: 'est.labels' })
  const select = within(box).getAllByRole('combobox')[0]
  expect([...select.options].filter((o) => o.value !== '').map((o) => o.textContent)).toEqual([
    'Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)'])
})
