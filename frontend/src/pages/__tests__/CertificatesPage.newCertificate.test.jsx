/**
 * CertificatesPage: a certificate just issued is easy to find (#368).
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react'
import { MemoryRouter, Routes, Route, useLocation } from 'react-router'

// Stable across renders: t and showError are loader dependencies, a fresh one reloads in a loop
const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: {
    showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {},
    showConfirm: () => Promise.resolve(false), showPrompt: () => Promise.resolve(null),
  },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

let mockIsMobile = false
const openEntity = vi.fn()
const create = vi.fn()

vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: mockIsMobile, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useInspector: () => ({
    openEntity, closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: actual.usePersistedState,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true, canAny: () => true, canOnCa: () => true,
    }),
    useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
    useFavorites: () => ({ favorites: [], toggleFavorite: vi.fn(), isFavorite: () => false }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})

const getAll = vi.fn()
const getById = vi.fn()
vi.mock('../../services', () => ({
  certificatesService: {
    getAll: (...args) => getAll(...args),
    getStats: vi.fn().mockResolvedValue({ data: { valid: 3, expiring: 0, expired: 0, revoked: 1, total: 4 } }),
    revoke: vi.fn().mockResolvedValue({ data: {} }),
    create: (...args) => create(...args),
    getById: (...args) => getById(...args),
  },
  casService: { getAll: vi.fn().mockResolvedValue({ data: [{ id: 1, refid: 'ca-1', descr: 'CA 1', has_private_key: true }] }) },
  truststoreService: { addFromCA: vi.fn().mockResolvedValue({ data: {} }) },
}))


// The form itself is not under test: a stub that submits what the real one would
vi.mock('../certificates/IssueCertificateForm', () => ({
  IssueCertificateForm: ({ onSubmit, onSent }) => (
    <button type="button" onClick={async () => onSent(await onSubmit({ cn: 'new.example.com' }))}>submit-issue</button>
  ),
}))

// Stub Smart Import: a button that fires onImportComplete with a given result
let importResult = null
vi.mock('../../components/SmartImport', () => ({
  SmartImportModal: ({ isOpen, onImportComplete }) =>
    isOpen ? <button onClick={() => onImportComplete(importResult)}>fire-import-complete</button> : null,
}))

import CertificatesPage from '../CertificatesPage'
import { certificateColumns } from '../certificates/certificateRows'

const renderPage = () => render(
  <MemoryRouter><CertificatesPage /></MemoryRouter>
)

const issue = async () => {
  await waitFor(() => expect(getAll).toHaveBeenCalled())
  fireEvent.click(screen.getByRole('button', { name: 'certificates.issue' }))
  fireEvent.click(await screen.findByText('submit-issue'))
  await waitFor(() => expect(create).toHaveBeenCalled())
}

describe('CertificatesPage — finding a new certificate (#368)', () => {
  beforeEach(() => {
    window.localStorage.clear()
    mockIsMobile = false
    openEntity.mockReset()
    create.mockReset()
    getAll.mockReset()
    getAll.mockResolvedValue({ data: [], meta: { total: 0 } })
    importResult = null
  })

  it('?action=create opens the issue form and leaves the address clean', async () => {
    const Where = () => <p data-testid="where">{useLocation().pathname + useLocation().search}</p>
    render(
      <MemoryRouter initialEntries={['/certificates?action=create&status=valid']}><CertificatesPage /><Where /></MemoryRouter>
    )
    expect(await screen.findByText('submit-issue')).toBeTruthy()
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/certificates?status=valid'))
  })

  it('opens no form without the parameter', async () => {
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    expect(screen.queryByText('submit-issue')).toBeNull()
  })

  it('offers a sortable creation date column', () => {
    const column = certificateColumns((key) => key).find(col => col.id === 'created')
    expect(column).toBeDefined()
    expect(column.sort).toBe('created')
    expect(column.label).toBe('certificates.creationColumn')
  })

  it('opens the certificate it has just issued', async () => {
    create.mockResolvedValue({ data: { id: 99, cn: 'new.example.com' } })
    renderPage()
    await issue()
    // The result screen first, then the certificate on demand
    fireEvent.click(await screen.findByRole('button', { name: 'certificates.issueForm.resultViewCertificate' }))
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 99))
  })

  it('opens nothing while the request waits for approval', async () => {
    create.mockResolvedValue({ data: {
      approval_required: true, approval_id: 7, policy_name: 'P', status: 'pending_approval',
    } })
    renderPage()
    await issue()
    await waitFor(() => expect(create).toHaveBeenCalled())
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('Smart Import of a single certificate opens it', async () => {
    importResult = { imported_ids: { cas: [], certificates: [13], csrs: [] } }
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    fireEvent.click(screen.getAllByText('common.import')[0])
    fireEvent.click(await screen.findByText('fire-import-complete'))
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 13))
  })

  it('Smart Import of a single CA opens it', async () => {
    importResult = { imported_ids: { cas: [21], certificates: [], csrs: [] } }
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    fireEvent.click(screen.getAllByText('common.import')[0])
    fireEvent.click(await screen.findByText('fire-import-complete'))
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('ca', 21))
  })

  it('Smart Import of several objects opens nothing', async () => {
    importResult = { imported_ids: { cas: [21], certificates: [13], csrs: [] } }
    renderPage()
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    fireEvent.click(screen.getAllByText('common.import')[0])
    fireEvent.click(await screen.findByText('fire-import-complete'))
    await waitFor(() => expect(screen.queryByText('fire-import-complete')).not.toBeInTheDocument())
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('a deep link opens the certificate even when filters hide its row', async () => {
    // Mobile follows /certificates/:id after a creation made on another page
    mockIsMobile = true
    render(
      <MemoryRouter initialEntries={['/certificates/401']}>
        <Routes>
          <Route path="/certificates/:id" element={<CertificatesPage />} />
          <Route path="/certificates" element={<CertificatesPage />} />
        </Routes>
      </MemoryRouter>
    )
    // The inspector, full screen on a phone, reads and shows it
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('certificate', 401))
  })
})
