/**
 * TrustStorePage: adding one CA (managed or via Smart Import) opens its detail; the page's dock shows an anchor.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { pickAction } from '../../test/moreActions'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
  }),
}))

let mockIsMobile = false
const openEntity = vi.fn()
let mockCanRead = true

vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(),
    showConfirm: vi.fn().mockResolvedValue(false),
  }),
  useMobile: () => ({ isMobile: mockIsMobile }),
  useInspector: () => ({ openEntity, closeWindow: vi.fn(), windows: [] }),
}))

// TrustStorePage imports these two directly by path — same spies
vi.mock('../../contexts/InspectorContext', () => ({
  useInspector: () => ({ openEntity, closeWindow: vi.fn(), windows: [] }),
}))
vi.mock('../../contexts/MobileContext', () => ({
  useMobile: () => ({ isMobile: mockIsMobile }),
}))

vi.mock('../../hooks', async () => {
  const modals = await vi.importActual('../../hooks/useCommon')
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    useModals: modals.useModals,
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, hasPermission: () => true,
      canRead: (resource) => (resource === 'cas' ? mockCanRead : true),
      canAny: (perm) => (perm === 'read:cas' ? mockCanRead : true),
      canOnCa: (perm) => (perm === 'read:cas' ? mockCanRead : true),
    }),
  }
})

const getAll = vi.fn()
const getById = vi.fn()
const add = vi.fn()
const exportCA = vi.fn()
vi.mock('../../services', () => ({
  truststoreService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getStats: vi.fn().mockResolvedValue({ data: { total: 0, root_ca: 0, intermediate_ca: 0, expired: 0, valid: 0 } }),
    add: (...args) => add(...args),
    getById: (...args) => getById(...args),
  },
  casService: {
    getAll: (...args) => getAll(...args),
    export: (...args) => exportCA(...args),
  },
}))

vi.mock('../../components', () => ({
  Button: ({ children, ...props }) => <button {...props}>{children}</button>,
  Input: (props) => <input {...props} />,
  Badge: ({ children }) => <span>{children}</span>,
  Modal: ({ open, children }) => (open ? <div>{children}</div> : null),
  Textarea: (props) => <textarea {...props} />,
  HelpCard: ({ children }) => <div>{children}</div>,
}))
// Stub Smart Import: a button that fires onImportComplete with a given result
let importResult = null
vi.mock('../../components/SmartImport', () => ({
  SmartImportModal: ({ isOpen, onImportComplete }) =>
    isOpen ? <button onClick={() => onImportComplete(importResult)}>fire-import-complete</button> : null,
}))

import TrustStorePage from '../TrustStorePage'

const renderPage = () => render(<MemoryRouter><TrustStorePage /></MemoryRouter>)

describe('TrustStorePage — opens detail after add/import', () => {
  beforeEach(() => {
    mockIsMobile = false
    mockCanRead = true
    openEntity.mockReset()
    getAll.mockReset()
    add.mockReset()
    exportCA.mockReset()
    getAll.mockResolvedValue({ data: [
      { id: 1, descr: 'CA One', is_root: true },
      { id: 2, descr: 'CA Two', is_root: true },
    ] })
    // A blob export: apiClient answers the Blob itself, no envelope
    exportCA.mockResolvedValue(new Blob(['PEM-DATA'], { type: 'application/x-pem-file' }))
    getById.mockReset().mockImplementation((id) => Promise.resolve({ data: { id, name: `Anchor ${id}` } }))
    importResult = null
  })

  it('adding one managed CA opens the entry truststoreService.add returned', async () => {
    add.mockResolvedValue({ data: { id: 101 } })
    renderPage()
    fireEvent.click(await screen.findByText('trustStore.add'))
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    fireEvent.click((await screen.findByText('CA One')).closest('label').querySelector('input'))
    fireEvent.click(screen.getByText('trustStore.addSelected:1'))
    await waitFor(() => expect(add).toHaveBeenCalledTimes(1))
    expect(add.mock.calls[0][0].certificate_pem).toBe('PEM-DATA')
    // The page's own dock shows the entry
    await waitFor(() => expect(getById).toHaveBeenCalledWith(101))
    expect(await screen.findByRole('heading', { name: 'Anchor 101' })).toBeTruthy()
  })

  it('adding two managed CAs opens nothing', async () => {
    add.mockResolvedValue({ data: { id: 101 } })
    renderPage()
    fireEvent.click(await screen.findByText('trustStore.add'))
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    fireEvent.click((await screen.findByText('CA One')).closest('label').querySelector('input'))
    fireEvent.click(screen.getByText('CA Two').closest('label').querySelector('input'))
    fireEvent.click(screen.getByText('trustStore.addSelected:2'))
    await waitFor(() => expect(add).toHaveBeenCalledTimes(2))
    expect(getById).not.toHaveBeenCalled()
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('Smart Import of a single CA opens it', async () => {
    importResult = { imported_ids: { cas: [55], certificates: [], csrs: [] } }
    renderPage()
    pickAction(await screen.findByRole('button', { name: 'atelier.pageActions' }), 'common.import')
    fireEvent.click(await screen.findByText('fire-import-complete'))
    await waitFor(() => expect(openEntity).toHaveBeenCalledWith('ca', 55))
  })

  it('Smart Import opening a CA is blocked without read permission', async () => {
    mockCanRead = false
    importResult = { imported_ids: { cas: [55], certificates: [], csrs: [] } }
    renderPage()
    pickAction(await screen.findByRole('button', { name: 'atelier.pageActions' }), 'common.import')
    fireEvent.click(await screen.findByText('fire-import-complete'))
    await waitFor(() => expect(screen.queryByText('fire-import-complete')).not.toBeInTheDocument())
    expect(openEntity).not.toHaveBeenCalled()
  })
})

const Where = () => { const l = useLocation(); return <span data-testid="where">{l.pathname + l.search}</span> }

describe('TrustStorePage: the work-queue link /truststore/:id opens the anchor', () => {
  beforeEach(() => {
    mockIsMobile = false
    openEntity.mockReset()
    getById.mockReset().mockImplementation((id) => Promise.resolve({ data: { id, name: `Anchor ${id}` } }))
  })

  it('opens the detail of the anchor named in the link, then keeps it as the dock\'s item', async () => {
    render(
      <MemoryRouter initialEntries={['/truststore/7']}>
        <Routes>
          <Route path="/truststore/:id" element={<TrustStorePage />} />
          <Route path="/truststore" element={<TrustStorePage />} />
        </Routes>
        <Where />
      </MemoryRouter>
    )
    // The anchor is read by id (the filters may hide it) and shown in the page's dock
    await waitFor(() => expect(getById).toHaveBeenCalledWith(7))
    expect(await screen.findByRole('heading', { name: 'Anchor 7' })).toBeTruthy()
    expect(getById).toHaveBeenCalledTimes(1)
    expect(openEntity).not.toHaveBeenCalled()
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/truststore?item=7'))
  })
})
