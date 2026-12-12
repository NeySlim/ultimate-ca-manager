/**
 * The badge of an own mTLS certificate names its state: a revoked certificate reads Revoked,
 * whatever its enrolment switch or its end date, not Disabled.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const authState = vi.hoisted(() => ({ permissions: [] }))
const accountMocks = vi.hoisted(() => ({
  getMTLSCertificates: vi.fn(),
  downloadMTLSCertificate: vi.fn(),
  deleteMTLSCertificate: vi.fn(),
}))
const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(),
  showConfirm: vi.fn(), showPrompt: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useAuth: () => ({ user: { id: 7, username: 'probe', role: 'viewer' } }),
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn(), resolvedTheme: 'dark', themes: ['light', 'dark'] }),
  useInspector: () => ({
    openEntity: vi.fn(),
    closeWindow: vi.fn(),
    windows: [],
    prefs: { sameWindow: true, closeOnNav: true },
    updatePrefs: vi.fn(),
  }),
  AuthProvider: ({ children }) => children,
  ThemeProvider: ({ children }) => children,
  NotificationProvider: ({ children }) => children,
  MobileProvider: ({ children }) => children,
  InspectorProvider: ({ children }) => children,
}))

// usePermission reads `permissions` from AuthContext directly.
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ permissions: authState.permissions }),
}))

vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  WebSocketProvider: ({ children }) => children,
  EventType: {},
  ConnectionState: { DISCONNECTED: 'disconnected' },
}))

vi.mock('../../services/account.service', () => ({
  accountService: {
    getProfile: vi.fn().mockResolvedValue({
      data: { username: 'probe', email: 'probe@test.local' },
    }),
    getApiKeys: vi.fn().mockResolvedValue({ data: [] }),
    getWebAuthnCredentials: vi.fn().mockResolvedValue({ data: [] }),
    getMTLSCertificates: accountMocks.getMTLSCertificates,
    getAvailableMTLSCertificates: vi.fn().mockResolvedValue({ data: [] }),
    createMTLSCertificate: vi.fn().mockResolvedValue({ data: {} }),
    downloadMTLSCertificate: accountMocks.downloadMTLSCertificate,
    deleteMTLSCertificate: accountMocks.deleteMTLSCertificate,
  },
}))

vi.mock('../../services/cas.service', () => ({
  casService: {
    getAll: vi.fn().mockResolvedValue({
      data: [
        { id: 1, refid: 'ca-mtls-probe', descr: 'Configured mTLS CA', has_private_key: true },
        { id: 2, refid: 'ca-root-probe', descr: 'Root CA', has_private_key: true },
      ],
    }),
  },
}))

vi.mock('../../services/user-certificates.service', () => ({
  userCertificatesService: { export: vi.fn() },
}))

import AccountPage from '../AccountPage'

const ROW = { name: 'Badge probe', valid_until: '2030-01-01T00:00:00Z' }

async function badgeOf(cert) {
  accountMocks.getMTLSCertificates.mockResolvedValue({ data: [{ id: 42, ...ROW, ...cert }] })
  render(<MemoryRouter><AccountPage /></MemoryRouter>)
  const securityTabs = await screen.findAllByText('common.security')
  fireEvent.click(securityTabs[0])
  const title = await screen.findByText(ROW.name)
  let row = title
  while (row && !within(row).queryByRole('button', { name: `common.delete ${ROW.name}` })) row = row.parentElement
  return row
}

describe('The badge of an own mTLS certificate', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    authState.permissions = ['*']
  })

  it('reads Revoked for a revoked certificate, its enrolment disabled', async () => {
    const row = await badgeOf({ enabled: false, revoked: true })
    expect(within(row).getByText('common.revoked')).toBeTruthy()
    expect(within(row).queryByText('common.disabled')).toBeNull()
  })

  it('reads Revoked for a revoked certificate past its end', async () => {
    const row = await badgeOf({ enabled: true, revoked: true, valid_until: '2020-01-01T00:00:00Z' })
    expect(within(row).getByText('common.revoked')).toBeTruthy()
  })

  it('reads Disabled for an enrolment switched off, not revoked', async () => {
    const row = await badgeOf({ enabled: false, revoked: false })
    expect(within(row).getByText('common.disabled')).toBeTruthy()
    expect(within(row).queryByText('common.revoked')).toBeNull()
  })

  it('reads Active for a valid certificate', async () => {
    const row = await badgeOf({ enabled: true, revoked: false })
    expect(within(row).getByText('common.active')).toBeTruthy()
  })
})

describe('The Client Certificates section', () => {
  it('carries no Experimental badge: mTLS is stable', async () => {
    authState.permissions = ['*']
    await badgeOf({ enabled: true, revoked: false })
    expect(screen.getByText('account.clientCertificates')).toBeTruthy()
    expect(screen.queryByText('common.experimental')).toBeNull()
  })
})
