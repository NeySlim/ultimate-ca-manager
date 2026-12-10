/**
 * The CA picker of the bulk CSR signing lists the CAs able to sign and counts
 * the others (#426).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key === 'cas.level.option' ? opts.name : opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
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
    { id: 1, descr: 'Signing CA', has_private_key: true },
    { id: 2, descr: 'Keyless root', certificate_only: true, has_private_key: false },
    { id: 3, descr: 'Offline CA', has_private_key: true, offline: true },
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
  TableView: ({ selection, batch }) => (
    <div>
      <button onClick={() => ([7]).forEach((id) => selection.onToggle(id))}>select-csr</button>
      {batch}
    </div>
  ),
}))

import OperationsPage from '../OperationsPage'

describe('OperationsPage bulk CSR signing CA picker (#426)', () => {
  beforeEach(() => {
    mockIsMobile = false
    localStorage.setItem('ucm-ops-resource-type', 'csrs')
  })

  it('offers only the CA that can sign and counts the others', async () => {
    render(<MemoryRouter><OperationsPage /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('link', { name: 'operations.bulkActions' }))
    fireEvent.click(await screen.findByText('select-csr'))
    fireEvent.click(await screen.findByText('common.sign'))
    const dialog = await screen.findByRole('dialog')
    const options = within(dialog.querySelector('#ops-sign-ca')).getAllByRole('option').filter((o) => o.value !== '').map((o) => o.textContent)
    expect(options).toEqual(['Signing CA'])
    expect(dialog).toHaveTextContent('cas.notListedForSigning:2')
  })

  it('signs for a duration in hours as validity_seconds (#477)', async () => {
    bulkSign.mockResolvedValue({ data: { success: [7], failed: [] } })
    render(<MemoryRouter><OperationsPage /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('link', { name: 'operations.bulkActions' }))
    fireEvent.click(await screen.findByText('select-csr'))
    fireEvent.click(await screen.findByText('common.sign'))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(dialog.querySelector('#ops-sign-ca'), { target: { value: '1' } })
    fireEvent.change(within(dialog).getByRole('combobox', { name: 'common.duration.unit' }), { target: { value: 'hours' } })
    fireEvent.change(within(dialog).getByLabelText('account.mtlsValidityDays'), { target: { value: '2' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.sign' }))
    await waitFor(() => expect(bulkSign).toHaveBeenCalled())
    expect(bulkSign.mock.calls[0].slice(1)).toEqual([1, { validity_seconds: 7200 }])
  })
})
