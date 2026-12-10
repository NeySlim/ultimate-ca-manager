/** The CA filter and the bulk signing CA list of the operations page show each CA's level (#492). */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { levelT } from '../../lib/__tests__/enLevelT'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key.startsWith('cas.level.') ? levelT(key, opts) : opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

let mockIsMobile = false
const openEntity = vi.fn()

vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(),
    showConfirm: vi.fn().mockResolvedValue(false), showPrompt: vi.fn().mockResolvedValue(null),
  }),
  useMobile: () => ({
    isMobile: mockIsMobile, isTablet: false, isDesktop: !mockIsMobile, isTouch: false,
    isLargeScreen: !mockIsMobile, screenWidth: mockIsMobile ? 375 : 1440,
    sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
  useInspector: () => ({
    openEntity, closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../hooks', () => ({
  usePermission: () => ({
    canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true,
    isAdmin: () => true,
  }),
}))

const bulkSign = vi.hoisted(() => vi.fn())
vi.mock('../../services', () => ({
  opnsenseService: { test: vi.fn(), import: vi.fn() },
  casService: { getAll: vi.fn().mockResolvedValue({ data: [
    { id: 1, descr: 'Acme', is_root: true, type: 'root', has_private_key: true },
    { id: 2, descr: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, has_private_key: true },
    { id: 3, descr: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, has_private_key: true },
  ] }), bulkDelete: vi.fn() },
  certificatesService: { getAll: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }) },
  csrsService: { getAll: vi.fn().mockResolvedValue({ data: [{ id: 7, cn: 'req.example.com' }], meta: { total: 1 } }), bulkSign },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  usersService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))

vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

// Stubs for the layout and the table: a tab button, and a selection button that shows the bulk actions.
// The list stands in for the Atelier table: one button ticks the records, the selection bar follows
vi.mock('../../components/atelier', async (orig) => ({
  ...(await orig()),
  TableView: ({ selection, batch, search }) => (
    <div>
      {search}
      <button onClick={() => ([7]).forEach((id) => selection.onToggle(id))}>select-csr</button>
      {batch}
    </div>
  ),
}))

import OperationsPage from '../OperationsPage'

const EXPECTED = ['Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)']

describe('OperationsPage CA lists show levels (#492)', () => {
  beforeEach(() => { mockIsMobile = false })

  it('labels the CA filter of the certificates', async () => {
    localStorage.setItem('ucm-ops-resource-type', 'certificates')
    render(<MemoryRouter><OperationsPage /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('link', { name: 'operations.bulkActions' }))
    const filter = await screen.findByLabelText('common.certificateAuthority')
    expect([...filter.options].filter((o) => o.value).map((o) => o.textContent)).toEqual(EXPECTED)
  })

  it('labels the CA list of the bulk CSR signing', async () => {
    localStorage.setItem('ucm-ops-resource-type', 'csrs')
    render(<MemoryRouter><OperationsPage /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('link', { name: 'operations.bulkActions' }))
    fireEvent.click(await screen.findByText('select-csr'))
    fireEvent.click(await screen.findByText('common.sign'))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog.querySelector('#ops-sign-ca')).getAllByRole('option').filter((o) => o.value !== '').map((o) => o.textContent)).toEqual(EXPECTED)
  })
})
