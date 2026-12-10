/** The certificates CA filter shows each CA's level (#492). */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { levelT } from '../../lib/__tests__/enLevelT'

const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (key.startsWith('cas.level.') ? levelT(key, opts) : opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: {
    showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {},
    showConfirm: () => Promise.resolve(false), showPrompt: () => Promise.resolve(null),
  },
}))
const m = vi.hoisted(() => ({ auth: {}, certs: [], casGetAll: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useInspector: () => ({ openEntity: vi.fn(), closeWindow: vi.fn(), windows: [], opened: [], prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn() }),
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

const CERT = (id, caref) => ({ id, common_name: `c${id}.example.com`, cn: `c${id}.example.com`, caref, status: 'valid', valid_to: '2030-01-01T00:00:00Z' })
const page = () => render(<MemoryRouter initialEntries={['/certificates']}><CertificatesPage /></MemoryRouter>)

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  m.certs = [CERT(1, 'r3'), CERT(2, 'r5')]
})

describe('certificates CA filter levels (#492)', () => {
  it('labels the options with their level and the parent of a same-named CA', async () => {
    m.auth = { permissions: ['read:certificates', 'write:certificates'], caScopes: {} }
    const key = { has_private_key: true }
    m.casGetAll.mockResolvedValue({ data: [
      { id: 1, refid: 'r', descr: 'Acme', is_root: true, type: 'root', ...key },
      { id: 2, refid: 'm', descr: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, ...key },
      { id: 3, refid: 'l', descr: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, ...key },
    ] })
    page()
    const filter = await screen.findByRole('combobox', { name: 'certificates.filterByCa' })
    await waitFor(() => expect(within(filter).getAllByRole('option').map((o) => o.textContent)).toEqual(
      expect.arrayContaining(['Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)'])))
  })
})
