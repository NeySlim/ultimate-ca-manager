/**
 * The list view of the Authorities ticks rows (#486): Export PEM, and Delete for delete:cas held on
 * every CA (cas/bulk/delete is not ca_scoped). The ids go deepest first, as the route refuses a CA
 * that still has sub-CAs; each refusal is reported with the server's reason, then the list, its
 * selection and the tab counters are read again. The tree has no selection.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router'
import { ca, smallHierarchy } from '../cas/__tests__/caFixtures'

const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : opts?.name ? `${key} ${opts.name}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
}))
const m = vi.hoisted(() => ({
  global: null, getAll: vi.fn(), bulkDelete: vi.fn(), bulkExport: vi.fn(),
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const mobile = { isMobile: false, isDesktop: true, isTablet: false, isLargeScreen: true, screenWidth: 1600 }
vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: m.showSuccess, showError: m.showError, showInfo: m.showInfo, showWarning: m.showWarning, showConfirm: () => Promise.resolve(false),
  }),
  useMobile: () => mobile,
  useInspector: () => ({ openEntity: vi.fn(), opened: [] }),
}))
vi.mock('../../contexts/InspectorContext', () => ({ useInspector: () => ({ openEntity: vi.fn(), opened: [] }) }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => vi.fn() }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => ({ visible: false }) }))
vi.mock('../../hooks', () => ({
  usePermission: () => ({
    canWrite: () => true, canDelete: () => true, canRead: () => true,
    hasPermission: (p) => (m.global ? m.global.includes(p) : true),
  }),
  useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
  useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
}))
vi.mock('../../services', () => ({
  casService: {
    getAll: (...a) => m.getAll(...a),
    peekAll: () => undefined,
    getChainRepairStatus: () => Promise.resolve({ data: null }),
    getCrossFindings: () => Promise.resolve({ data: { findings: [] } }),
    getCrossCertificates: () => Promise.resolve({ data: [] }),
    bulkDelete: (...a) => m.bulkDelete(...a),
    bulkExport: (...a) => m.bulkExport(...a),
  },
  crlService: { getOcspStatus: () => Promise.resolve({ data: { enabled: true } }) },
}))
vi.mock('../../components/cas/ManageTemplatePinsModal', () => ({ ManageTemplatePinsModal: () => null }))
vi.mock('../../components/cas/RestorePrimaryModal', () => ({ RestorePrimaryModal: () => null }))
vi.mock('../cas/CASide', () => ({ CASide: ({ ca: shown }) => <aside data-testid="ca-side"><h2>{shown.name}</h2></aside> }))
vi.mock('../certificates/IssueCertificateDialog', () => ({ IssueCertificateDialog: () => null }))
vi.mock('../cas/CreateCAModal', () => ({ CreateCAModal: () => null }))
vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

import CAsPage from '../CAsPage'

const renderList = async () => {
  window.localStorage.setItem('ucm-ca-view-mode', 'list')
  render(<MemoryRouter initialEntries={['/cas']}><Routes><Route path="/cas" element={<CAsPage />} /></Routes></MemoryRouter>)
  return screen.findByRole('table')
}
const rowOf = (table, name) => within(table).getByRole('button', { name }).closest('tr')
const tick = (table, ...names) => names.forEach((name) => fireEvent.click(within(rowOf(table, name)).getByRole('checkbox')))
const bar = () => screen.queryByRole('group', { name: 'table.selection' })
const dialogOf = async (text) => (await screen.findByText(text)).closest('dialog')

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  m.global = null
  m.getAll.mockResolvedValue({ data: smallHierarchy() })
})

describe('the list of the Authorities and its selection', () => {
  it('sends a root and its sub-CAs ticked together deepest first, then reads the list again', async () => {
    m.bulkDelete.mockResolvedValue({ data: { success: [3, 2, 1], failed: [] } })
    const table = await renderList()
    // Ticked from the top down, as the list shows them
    tick(table, 'Example Root', 'Services', 'Internal')
    expect(bar()).toHaveTextContent('table.selectedCount:3')
    fireEvent.click(within(bar()).getByRole('button', { name: 'common.delete' }))
    const confirm = await dialogOf('operations.confirmDelete:3')
    // After the confirmation, the authorities are gone: the next read has the other three
    m.getAll.mockResolvedValue({ data: smallHierarchy().filter((c) => ![1, 2, 3].includes(c.id)) })
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.delete' }))
    await waitFor(() => expect(m.bulkDelete).toHaveBeenCalledWith([3, 2, 1]))
    await waitFor(() => expect(m.getAll).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(bar()).toBeNull())
    // The tab counters follow the list read again
    const tabs = screen.getByRole('group', { name: 'cas.viewsLabel' })
    await waitFor(() => expect(within(tabs).getAllByRole('button')[0]).toHaveTextContent('3'))
  })

  it('reports each refused authority by name with the reason the server gave', async () => {
    m.bulkDelete.mockResolvedValue({ data: { success: [4], failed: [{ id: 6, error: '3 certificate(s) issued by it' }] } })
    const table = await renderList()
    tick(table, 'Second Root', 'Legacy')
    fireEvent.click(within(bar()).getByRole('button', { name: 'common.delete' }))
    const confirm = await dialogOf('operations.confirmDelete:2')
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.delete' }))
    await waitFor(() => expect(m.bulkDelete).toHaveBeenCalledWith([4, 6]))
    const report = await dialogOf('bulk.reportTitle')
    const refused = report.querySelector('[data-refused="6"]')
    expect(refused).toHaveTextContent('Second Root')
    expect(refused).toHaveTextContent('3 certificate(s) issued by it')
  })

  it('offers Export without delete:cas on every CA, and no Delete', async () => {
    m.global = ['read:cas']
    m.bulkExport.mockResolvedValue(Object.assign(new Blob(['pem']), { exportedCount: 1 }))
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    const table = await renderList()
    tick(table, 'Services')
    expect(within(bar()).queryByRole('button', { name: 'common.delete' })).toBeNull()
    fireEvent.click(within(bar()).getByRole('button', { name: 'operations.exportPem' }))
    await waitFor(() => expect(m.bulkExport).toHaveBeenCalledWith([2], 'pem'))
  })

  it('drops from the selection an authority a search hides', async () => {
    const table = await renderList()
    tick(table, 'Services', 'Second Root')
    expect(bar()).toHaveTextContent('table.selectedCount:2')
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'Second' } })
    await waitFor(() => expect(bar()).toHaveTextContent('table.selectedCount:1'))
  })

  it('keeps the tree free of checkboxes', async () => {
    m.getAll.mockResolvedValue({ data: [ca(1, { name: 'Example Root' })] })
    render(<MemoryRouter initialEntries={['/cas']}><Routes><Route path="/cas" element={<CAsPage />} /></Routes></MemoryRouter>)
    await screen.findByRole('tree')
    expect(screen.queryByRole('checkbox')).toBeNull()
  })
})
