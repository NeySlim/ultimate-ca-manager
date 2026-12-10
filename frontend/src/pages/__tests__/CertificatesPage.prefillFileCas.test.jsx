/**
 * CertificatesPage hands its CA list to the issue dialog with whether it was read (#474): a file read
 * while the page still waits for its CAs keeps the CA its AKI names once the list arrives.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { LABEL, field } from '../certificates/__tests__/issueFormTestUtils'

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
const mocks = vi.hoisted(() => ({ casGetAll: vi.fn(), prefill: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useInspector: () => ({
    openEntity: vi.fn(), closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: actual.usePersistedState,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true,
    }),
    useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
    useFavorites: () => ({ favorites: [], toggleFavorite: vi.fn(), isFavorite: () => false }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})

vi.mock('../../services', () => ({
  certificatesService: {
    getAll: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getStats: vi.fn().mockResolvedValue({ data: { valid: 0, expiring: 0, expired: 0, revoked: 0, total: 0 } }),
    prefill: (...args) => mocks.prefill(...args),
  },
  casService: { getAll: (...args) => mocks.casGetAll(...args) },
  csrsService: {},
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }), getForCA: vi.fn().mockResolvedValue({ data: [] }) },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: { allowed_key_types: null } }) },
  toolsService: {},
  truststoreService: {},
}))

vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

import CertificatesPage from '../CertificatesPage'

const CAS = [
  { id: 3, refid: 'ab12', descr: 'Services CA', has_private_key: true },
  { id: 4, refid: 'cd34', descr: 'Other CA', has_private_key: true },
]
const PEM = '-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydA==\n-----END CERTIFICATE-----'
// POST /certificates/prefill: the server names the CA by the file's AKI
const READ = {
  id: null, refid: null, cn: 'web.example.test', subject: 'O=Example,CN=web.example.test', caref: 'ab12',
  issuer_name: 'Services CA', template_id: null, cert_type: null, source: 'import',
  key_type: 'RSA 2048', key_algorithm: 'RSA', key_size: 2048, serial_number: '1234567',
  valid_from: '2026-01-01T00:00:00Z', valid_to: '2026-03-02T00:00:00Z', chain_status: null,
  extensions: {
    basic_constraints: { ca: false },
    key_usage: { usages: ['digitalSignature'] },
    extended_key_usage: { usages: [{ name: 'serverAuth', oid: '1.3.6.1.5.5.7.3.1' }] },
    subject_alt_names: { entries: [{ type: 'DNS', value: 'web.example.test' }] },
  },
}

const makeFile = (content, name) => {
  const bytes = new TextEncoder().encode(content)
  const file = new File([bytes], name)
  file.arrayBuffer = async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
  return file
}

describe('CertificatesPage: a file read before the page lists its CAs (#474)', () => {
  beforeEach(() => {
    window.localStorage.clear()
    mocks.prefill.mockReset()
    mocks.prefill.mockResolvedValue({ data: READ })
    mocks.casGetAll.mockReset()
  })

  it('keeps the CA named by the file once the CA list arrives', async () => {
    let listCas
    const held = new Promise((resolve) => { listCas = resolve })
    mocks.casGetAll.mockReturnValue(held)
    const view = render(<MemoryRouter><CertificatesPage /></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: 'certificates.issue' }))
    fireEvent.click(await screen.findByRole('button', { name: 'certificates.prefillFile.action' }))
    fireEvent.change(view.container.querySelector('[data-testid="prefill-file"] input[type="file"]'),
      { target: { files: [makeFile(PEM, 'web.pem')] } })
    await waitFor(() => expect(field(LABEL.cn).value).toBe('web.example.test'))
    expect(field(LABEL.ca).value).toBe('')
    await act(async () => { listCas({ data: CAS }) })
    await waitFor(() => expect(field(LABEL.ca).value).toBe('3'))
    expect(screen.getByTestId('duplicate-note').textContent).not.toContain('certificates.duplicate.notes.caFromFile')
  })
})
