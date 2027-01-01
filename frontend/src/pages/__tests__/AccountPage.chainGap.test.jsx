/**
 * The export of one's own mTLS certificate: an incomplete chain said in the dialog, or with the file when
 * nothing could say it before; its key offered only when UCM holds it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const authState = vi.hoisted(() => ({ permissions: [] }))
const accountMocks = vi.hoisted(() => ({
  getMTLSCertificates: vi.fn(),
  downloadMTLSCertificate: vi.fn(),
  deleteMTLSCertificate: vi.fn(),
  createMTLSCertificate: vi.fn(),
  getUserCertificate: vi.fn(),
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
    createMTLSCertificate: accountMocks.createMTLSCertificate,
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
  userCertificatesService: { export: vi.fn(), getById: (...a) => accountMocks.getUserCertificate(...a) },
}))
// The blob as the client hands it over, saved nowhere
vi.mock('../../lib/exportDownload', async (original) => ({ ...(await original()), downloadExport: (request) => request }))
vi.mock('../../lib/utils', async (original) => ({ ...(await original()), downloadBlob: vi.fn() }))

import AccountPage from '../AccountPage'

const GAP = { position: 'upper', missing_issuer: 'CN=Example Root' }
const file = () => Object.assign(new Blob(['p12']), { chainGap: GAP })
const openSecurity = async () => {
  render(<MemoryRouter><AccountPage /></MemoryRouter>)
  fireEvent.click((await screen.findAllByText('common.security'))[0])
}
const openExport = async () => {
  await openSecurity()
  fireEvent.click(await screen.findByRole('button', { name: 'common.export Laptop' }))
  return waitFor(() => { const d = document.querySelector('dialog[open]'); expect(d).not.toBeNull(); return d })
}

describe('The chain of one\'s own mTLS certificate', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    authState.permissions = ['*']
    accountMocks.downloadMTLSCertificate.mockImplementation(async () => file())
    accountMocks.getUserCertificate.mockResolvedValue({ data: { id: 42, chain_gap: GAP } })
    accountMocks.getMTLSCertificates.mockResolvedValue({
      data: [{ id: 42, name: 'Laptop', enabled: true, valid_until: '2030-01-01T00:00:00Z', has_private_key: true }],
    })
  })

  const exportP12 = (dialog) => {
    fireEvent.click(within(dialog).getByRole('radio', { name: /PKCS#12|pkcs12/i }))
    dialog.querySelectorAll('input[type=password]').forEach((el) => fireEvent.change(el, { target: { value: 'Export-pass-123' } }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'export.download' }))
  }

  it('is said in the export dialog, and not again after the download', async () => {
    const dialog = await openExport()
    await waitFor(() => expect(dialog.querySelector('#export-chain-gap')).toHaveTextContent('export.chainGap.upper'))
    expect(accountMocks.getUserCertificate).toHaveBeenCalledWith(42)
    exportP12(dialog)
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('userCertificates.exportSuccess'))
    expect(notify.showWarning).not.toHaveBeenCalled()
  })

  it.each([[true, true], [false, false]])('with its key only when UCM holds it (#534): %s', async (has_private_key, offered) => {
    accountMocks.getMTLSCertificates.mockResolvedValue({ data: [{ id: 42, name: 'Laptop', enabled: true, valid_until: '2030-01-01T00:00:00Z', has_private_key }] })
    const dialog = await openExport()
    expect(Boolean(within(dialog).queryByRole('checkbox', { name: 'export.includeKey' }))).toBe(offered)
    expect(within(dialog).getByRole('radio', { name: /PKCS#12/ }).disabled).toBe(!offered)
  })

  it('is said after the download to an account that may not read the certificate beforehand', async () => {
    authState.permissions = ['read:certificates']
    accountMocks.getUserCertificate.mockRejectedValue(new Error('403'))
    exportP12(await openExport())
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('export.chainGap.upper'))
  })

  it('is said with the PKCS#12 of a certificate just generated', async () => {
    accountMocks.createMTLSCertificate.mockResolvedValue({ data: { id: 43, name: 'Laptop', certificate: 'PEM', private_key: 'KEY' } })
    notify.showPrompt.mockResolvedValue('s3cret')
    await openSecurity()
    fireEvent.click((await screen.findAllByText('account.addCertificate'))[0])
    await screen.findAllByText('account.mtlsImport')
    fireEvent.submit(document.querySelector('dialog[open] form'))
    const password = await waitFor(() => { const el = document.querySelector('#mtls-p12-password'); expect(el).not.toBeNull(); return el })
    fireEvent.change(password, { target: { value: 'Export-pass-123' } })
    fireEvent.click(screen.getByRole('button', { name: 'export.formatOptions.pkcs12' }))
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('export.chainGap.upper'))
  })
})
