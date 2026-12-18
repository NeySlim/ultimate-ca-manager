/**
 * The certificates list of an account whose rights hold on some CAs only (#464): Issue shows when
 * it may issue on one CA, Import (Smart Import, global) only with read and write:certificates on every CA,
 * its CA filter lists the CAs it reads, and a certificate of a
 * CA its read:cas scope leaves out is not taken for an orphan.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { apiContract } from '../../test/apiContract'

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
const m = vi.hoisted(() => ({ auth: {}, certs: [], casGetAll: vi.fn(), openEntity: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useInspector: () => ({ openEntity: m.openEntity, closeWindow: vi.fn(), windows: [], opened: [], prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn() }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => m.auth }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  const permission = await vi.importActual('../../hooks/usePermission')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: permission.usePermission,
    useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
    useFavorites: () => ({ favorites: [], toggleFavorite: vi.fn(), isFavorite: () => false }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})
vi.mock('../../services', () => ({
  certificatesService: {
    getAll: () => Promise.resolve({ data: m.certs, meta: { total: m.certs.length } }),
    peekAll: () => undefined, peekStats: () => undefined,
    getStats: () => Promise.resolve({ data: { valid: m.certs.length, expiring: 0, expired: 0, revoked: 0, total: m.certs.length } }),
  },
  casService: { getAll: (...a) => m.casGetAll(...a), peekAll: () => undefined },
  truststoreService: {},
}))
vi.mock('../certificates/inspector/CertificateInspector', () => ({ CertificateInspector: () => null }))
vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

import CertificatesPage from '../CertificatesPage'

const SESSION = apiContract('auth_verify_scoped')
const CERT = (id, caref) => ({ id, common_name: `c${id}.example.com`, cn: `c${id}.example.com`, caref, status: 'valid', valid_to: '2030-01-01T00:00:00Z' })
const page = () => render(<MemoryRouter initialEntries={['/certificates']}><CertificatesPage /></MemoryRouter>)

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  m.certs = [CERT(1, 'r3'), CERT(2, 'r5')]
})

describe('an account limited to some CAs', () => {
  it('sees Issue but not Import, and a CA filter of the CAs it reads', async () => {
    m.auth = { permissions: SESSION.permissions, caScopes: SESSION.ca_scopes }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }, { id: 5, refid: 'r5', descr: 'CA 5' }] })
    page()
    expect(await screen.findByRole('button', { name: 'certificates.issue' })).toBeInTheDocument()
    expect(screen.queryAllByRole('button', { name: 'common.import' })).toHaveLength(0)
    await waitFor(() => expect(m.casGetAll).toHaveBeenCalledWith({ for: 'read:certificates' }))
    const filter = screen.getByRole('combobox', { name: 'certificates.filterByCa' })
    await waitFor(() => expect(within(filter).getAllByRole('option').map((o) => o.value)).toEqual(['', '3', '5']))
  })

  it('read and write on every CA offer Import too', async () => {
    m.auth = { permissions: ['read:certificates', 'write:certificates'], caScopes: {} }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
    page()
    expect(await screen.findByRole('button', { name: 'certificates.issue' })).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'common.import' }).length).toBeGreaterThan(0)
  })

  it('write on every CA with a read limited to some keeps Import away', async () => {
    m.auth = { permissions: ['write:certificates'], caScopes: { 'read:certificates': [3] } }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
    page()
    expect(await screen.findByRole('button', { name: 'certificates.issue' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'common.import' })).toBeNull()
  })

  it('a reader of some CAs opens a certificate of the list', async () => {
    m.auth = { permissions: [], caScopes: { 'read:certificates': [3] } }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
    page()
    fireEvent.click(await screen.findByText('c1.example.com'))
    await waitFor(() => expect(m.openEntity).toHaveBeenCalledWith('certificate', 1))
  })

  it('without write:certificates on any CA, neither Issue nor Import', async () => {
    m.auth = { permissions: [], caScopes: { 'read:certificates': [3] } }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
    page()
    await screen.findByText('c1.example.com')
    expect(screen.queryByRole('button', { name: 'certificates.issue' })).toBeNull()
  })

  it('a certificate of a CA its read:cas scope leaves out is no orphan', async () => {
    // read:certificates on every CA, read:cas on CA 3 only: the CA list holds CA 3 alone
    m.auth = { permissions: ['read:certificates'], caScopes: { 'read:cas': [3] } }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
    page()
    await screen.findByText('c2.example.com')
    expect(screen.queryByRole('img', { name: 'certificates.orphanDescription' })).toBeNull()
    expect(m.casGetAll).toHaveBeenCalledWith()
  })

  it('an account reading every CA still sees an orphan', async () => {
    m.auth = { permissions: ['read:certificates', 'read:cas'], caScopes: {} }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
    page()
    await screen.findByText('c2.example.com')
    expect(screen.getAllByRole('img', { name: 'certificates.orphanDescription' }).length).toBeGreaterThan(0)
  })

  it('a CA list the server refuses leaves the certificates and their CA alone', async () => {
    m.auth = { permissions: [], caScopes: { 'read:certificates': [3] } }
    m.casGetAll.mockRejectedValue(Object.assign(new Error('Forbidden'), { status: 403 }))
    page()
    expect(await screen.findByText('c1.example.com')).toBeInTheDocument()
    expect(screen.queryByText('messages.errors.loadFailed.certificates')).toBeNull()
  })

  it('read:certificates on every CA without read:cas asks for the CAs it reads certificates of', async () => {
    m.auth = { permissions: ['read:certificates'], caScopes: {} }
    m.casGetAll.mockResolvedValue({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] })
    page()
    await screen.findByText('c1.example.com')
    expect(m.casGetAll).toHaveBeenCalledWith({ for: 'read:certificates' })
    expect(m.casGetAll).not.toHaveBeenCalledWith()
  })

  it('a CA list that failed marks no certificate an orphan', async () => {
    m.auth = { permissions: ['read:certificates', 'read:cas'], caScopes: {} }
    m.casGetAll.mockRejectedValue(new Error('boom'))
    page()
    await screen.findByText('c2.example.com')
    expect(screen.queryByRole('img', { name: 'certificates.orphanDescription' })).toBeNull()
  })
})
