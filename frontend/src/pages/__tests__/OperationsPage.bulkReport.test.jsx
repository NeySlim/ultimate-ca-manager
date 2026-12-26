/**
 * Operations reports each item a bulk route refused, by name and with the server's reason, as the
 * Certificates and Authorities lists do (#486); a bulk deletion of CAs goes deepest first.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const mocks = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), certBulkDelete: vi.fn(), caBulkDelete: vi.fn(), selection: [],
}))

vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: mocks.showSuccess, showError: mocks.showError, showInfo: vi.fn(), showWarning: mocks.showWarning,
    showConfirm: vi.fn().mockResolvedValue(false), showPrompt: vi.fn().mockResolvedValue(null),
  }),
  useMobile: () => ({
    isMobile: false, isTablet: false, isDesktop: true, isTouch: false,
    isLargeScreen: true, screenWidth: 1440, sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
  useInspector: () => ({ openEntity: vi.fn(), closeWindow: vi.fn(), windows: [], prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn() }),
}))

vi.mock('../../hooks', () => ({
  usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true, isAdmin: () => true }),
}))

vi.mock('../../services', () => ({
  opnsenseService: { test: vi.fn(), import: vi.fn() },
  casService: {
    getAll: vi.fn().mockResolvedValue({ data: [
      { id: 1, descr: 'Root', type: 'root' }, { id: 2, descr: 'Issuing', type: 'intermediate', parent_id: 1 },
    ] }),
    bulkDelete: (...a) => mocks.caBulkDelete(...a),
  },
  certificatesService: {
    getAll: vi.fn(() => Promise.resolve({ data: [{ id: 1, cn: 'a.example.com', status: 'expired' }, { id: 2, cn: 'b.example.com' }], meta: { total: 2 } })),
    bulkDelete: (...a) => mocks.certBulkDelete(...a),
  },
  csrsService: { getAll: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }), bulkSign: vi.fn() },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  usersService: { getAll: vi.fn().mockResolvedValue({ data: [] }), bulkDelete: vi.fn() },
}))

vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

// The list stands in for the Atelier table: one button ticks the records, the selection bar follows
vi.mock('../../components/atelier', async (orig) => ({
  ...(await orig()),
  TableView: ({ selection, batch }) => (
    <div>
      <button onClick={() => mocks.selection.forEach((id) => selection.onToggle(id))}>select</button>
      {batch}
    </div>
  ),
}))

import OperationsPage from '../OperationsPage'

const deleteSelection = async (type) => {
  render(<MemoryRouter><OperationsPage /></MemoryRouter>)
  fireEvent.click(await screen.findByRole('link', { name: 'operations.bulkActions' }))
  fireEvent.click(await screen.findByText('select'))
  fireEvent.click(await screen.findByRole('button', { name: 'common.delete' }))
  const dialog = (await screen.findByText(`bulk.ask.delete.${type}:2`)).closest('dialog')
  fireEvent.click(within(dialog).getByRole('button', { name: 'common.delete' }))
}

describe('OperationsPage: the report of a bulk action', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('names each refused certificate with the reason the server gave', async () => {
    localStorage.setItem('ucm-ops-resource-type', 'certificates')
    mocks.selection = [1, 2]
    mocks.certBulkDelete.mockResolvedValue({ data: { success: [1], failed: [{ id: 2, error: 'Cannot delete a valid certificate: revoke it first' }] } })
    await deleteSelection('certificates')
    await waitFor(() => expect(mocks.certBulkDelete).toHaveBeenCalledWith([1, 2]))
    const report = (await screen.findByText('bulk.reportTitle')).closest('dialog')
    expect(report.querySelector('[data-refused="2"]')).toHaveTextContent('b.example.com')
    expect(report.querySelector('[data-refused="2"]')).toHaveTextContent('Cannot delete a valid certificate: revoke it first')
    expect(mocks.showSuccess).toHaveBeenCalledWith('operations.bulkSuccess:1')
  })

  it('deletes a sub-CA before its parent, ticked parent first', async () => {
    localStorage.setItem('ucm-ops-resource-type', 'cas')
    mocks.selection = [1, 2]
    mocks.caBulkDelete.mockResolvedValue({ data: { success: [2, 1], failed: [] } })
    await deleteSelection('cas')
    await waitFor(() => expect(mocks.caBulkDelete).toHaveBeenCalledWith([2, 1]))
    expect(screen.queryByText('bulk.reportTitle')).toBeNull()
  })
})
