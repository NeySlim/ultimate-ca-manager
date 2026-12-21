/**
 * Operations bulk list: it shows the answer to its latest request. Changing the resource type
 * (or the search) while an earlier request is in flight never shows that request's rows.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts?.ids ? `${key} ${opts.ids}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const mocks = vi.hoisted(() => ({ bulkDelete: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showSuccess: vi.fn(), showInfo: vi.fn(), admin: true }))

vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: mocks.showSuccess, showError: mocks.showError, showInfo: mocks.showInfo, showWarning: mocks.showWarning,
    showConfirm: vi.fn().mockResolvedValue(false), showPrompt: vi.fn().mockResolvedValue(null),
  }),
  useMobile: () => ({
    isMobile: false, isTablet: false, isDesktop: true, isTouch: false,
    isLargeScreen: true, screenWidth: 1440, sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
  useInspector: () => ({
    openEntity: vi.fn(),closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../hooks', () => ({
  usePermission: () => ({
    canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true,
    isAdmin: () => mocks.admin,
  }),
}))

const pending = vi.hoisted(() => ({ certs: [], csrs: [] }))
const listCall = (bucket) => (params) => (params?.per_page === 1
  ? Promise.resolve({ data: [], meta: { total: 0 } })
  : new Promise((resolve, reject) => bucket.push({ params, resolve, reject })))
vi.mock('../../services', () => ({
  opnsenseService: { test: vi.fn(), import: vi.fn() },
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }), bulkDelete: vi.fn() },
  certificatesService: { getAll: (p) => listCall(pending.certs)(p) },
  csrsService: { getAll: (p) => listCall(pending.csrs)(p), bulkSign: vi.fn() },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  usersService: { getAll: vi.fn().mockResolvedValue({ data: [] }), bulkDelete: vi.fn() },
}))

vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

// The list stands in for the Atelier table: its search box, its rows and its loading state
vi.mock('../../components/atelier', async (orig) => ({
  ...(await orig()),
  TableView: ({ search, rows, rowLabel, loading }) => (
    <div>
      {search}
      <output data-testid="loading">{String(loading)}</output>
      <ul>{rows.map((r) => <li key={r.id}>{rowLabel(r)}</li>)}</ul>
    </div>
  ),
}))

import OperationsPage from '../OperationsPage'

const rowsOf = (...names) => ({ data: names.map((n, i) => ({ id: i + 1, descr: n, common_name: n, subject: `CN=${n}` })), meta: { total: names.length } })
const open = () => render(<MemoryRouter initialEntries={['/operations?tab=bulk']}><OperationsPage /></MemoryRouter>)
const loading = () => screen.getByTestId('loading').textContent

describe('OperationsPage stale bulk answers', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.admin = true
    pending.certs.length = 0
    pending.csrs.length = 0
    localStorage.setItem('ucm-ops-resource-type', 'certificates')
  })
  const switchToCsrs = async () => {
    open()
    await screen.findByTestId('loading')
    await vi.waitFor(() => expect(pending.certs).toHaveLength(1))
    fireEvent.click(within(screen.getByRole('group', { name: 'operations.selectResource' })).getByRole('button', { name: /common\.csrsShort/ }))
    await vi.waitFor(() => expect(pending.csrs).toHaveLength(1))
  }

  it('never shows the rows of the previous type under the new one', async () => {
    await switchToCsrs()
    await act(async () => pending.csrs[0].resolve(rowsOf('a-request')))
    await act(async () => pending.certs[0].resolve(rowsOf('a-certificate')))
    expect(screen.getByText('a-request')).toBeInTheDocument()
    expect(screen.queryByText('a-certificate')).not.toBeInTheDocument()
  })

  it('stays loading while the latest request is in flight, whatever an earlier one does', async () => {
    await switchToCsrs()
    await act(async () => pending.certs[0].resolve(rowsOf('a-certificate')))
    expect(loading()).toBe('true')
    expect(screen.queryByText('a-certificate')).not.toBeInTheDocument()
  })

  it('shows no error from an earlier request that fails after the latest', async () => {
    await switchToCsrs()
    await act(async () => pending.csrs[0].resolve(rowsOf('a-request')))
    await act(async () => pending.certs[0].reject(new Error('slow and failed')))
    expect(mocks.showError).not.toHaveBeenCalled()
    expect(screen.getByText('a-request')).toBeInTheDocument()
  })

  it('keeps the search results when the list asked before the search arrives after them', async () => {
    open()
    await vi.waitFor(() => expect(pending.certs).toHaveLength(1))
    fireEvent.change(await screen.findByRole('searchbox'), { target: { value: 'wanted' } })
    await vi.waitFor(() => expect(pending.certs).toHaveLength(2))
    await act(async () => pending.certs[1].resolve(rowsOf('wanted-one')))
    await act(async () => pending.certs[0].resolve(rowsOf('other-one')))
    expect(screen.getByText('wanted-one')).toBeInTheDocument()
    expect(screen.queryByText('other-one')).not.toBeInTheDocument()
  })
})
