/**
 * TSAPage: the page says when the CA certificate signs (strict verifiers refuse
 * those tokens) and when the policy OID is still OpenSSL's example, and shows
 * the request total the stats API returns.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts?.total !== undefined ? `${key}:${opts.total}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useAuth: () => ({ user: { id: 1, username: 'op', role: 'operator' } }),
  useNotification: () => ({
    showSuccess: vi.fn(),
    showError: vi.fn(),
    showInfo: vi.fn(),
  }),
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

// usePermission reads `permissions` from AuthContext; write:settings guards
// the save button, exactly as the sibling settings on this page.
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ permissions: ['read:settings', 'write:settings', 'read:cas'] }),
}))

vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  WebSocketProvider: ({ children }) => children,
  EventType: {},
  ConnectionState: { DISCONNECTED: 'disconnected' },
}))

const config = vi.hoisted(() => ({ current: {} }))

vi.mock('../../services/tsa.service', () => ({
  tsaService: {
    getConfig: vi.fn(() => Promise.resolve({ data: config.current })),
    updateConfig: vi.fn().mockResolvedValue({ data: {} }),
    getStats: vi.fn().mockResolvedValue({ data: { total: 17, successful: 15, failed: 2 } }),
    getSignerCandidates: vi.fn().mockResolvedValue({ data: [] }),
  },
}))

vi.mock('../../services/cas.service', () => ({
  casService: {
    getAll: vi.fn().mockResolvedValue({
      data: [{ id: 1, refid: 'ca-tsa-probe', name: 'TSA CA' }],
    }),
  },
}))

import TSAPage from '../TSAPage'

const CA_SIGNS = {
  enabled: true, ca_refid: 'ca-tsa-probe', policy_oid: '1.2.3.4.1',
  require_dedicated_cert: false, signer_cert_refid: '', signer: { configured: false },
}
// A fresh install: strict by default, a CA chosen, no dedicated signer yet
const STRICT_NO_SIGNER = { ...CA_SIGNS, require_dedicated_cert: true }
const DEDICATED = {
  enabled: true, ca_refid: 'ca-tsa-probe', policy_oid: '1.3.6.1.4.1.55555.1',
  require_dedicated_cert: false, signer_cert_refid: 'cert-tsa-signer',
  signer: {
    configured: true, usable: true, refid: 'cert-tsa-signer', subject: 'CN=Signer',
    not_after: '2027-01-01T00:00:00+00:00', chain_len: 2, chain_to_root: true,
  },
}

async function openSettingsTab() {
  render(<MemoryRouter initialEntries={['/tsa-config?tab=config']}><TSAPage /></MemoryRouter>)
  await screen.findByText('tsa.signingCertDesc')
  await screen.findByText('tsa.signingCertDesc')
}

describe('TSAPage warnings and stats', () => {
  beforeEach(() => { vi.clearAllMocks() })

  it('warns while the CA certificate signs and the policy is the example OID', async () => {
    config.current = CA_SIGNS
    await openSettingsTab()
    expect(screen.getByText('tsa.caSignerWarning')).toBeInTheDocument()
    expect(screen.getByText('tsa.policyPlaceholderWarning')).toBeInTheDocument()
  })

  it('says what is missing when the strict mode is on without a dedicated signer', async () => {
    config.current = STRICT_NO_SIGNER
    await openSettingsTab()
    expect(screen.getByText('tsa.strictNoSigner')).toBeInTheDocument()
    expect(screen.queryByText('tsa.caSignerWarning')).not.toBeInTheDocument()
  })

  it('does not claim the CA signs once a dedicated signer is saved', async () => {
    config.current = { ...DEDICATED, require_dedicated_cert: true }
    await openSettingsTab()
    expect(screen.queryByText('tsa.strictNoSigner')).not.toBeInTheDocument()
    expect(screen.queryByText('tsa.caSignerWarning')).not.toBeInTheDocument()
  })

  it('drops both warnings with a dedicated signer and an own policy OID', async () => {
    config.current = DEDICATED
    await openSettingsTab()
    expect(screen.queryByText('tsa.caSignerWarning')).not.toBeInTheDocument()
    expect(screen.queryByText('tsa.policyPlaceholderWarning')).not.toBeInTheDocument()
  })

  it.each([
    ['without a CA nor a signer', { ...CA_SIGNS, ca_refid: '' }, 'tsa.needsCa', 'warn'],
    ['strict without a signer', STRICT_NO_SIGNER, 'tsa.needsSigner', 'warn'],
    ['with the CA that signs', CA_SIGNS, 'common.active', 'good'],
    ['with a dedicated signer and no CA', { ...DEDICATED, ca_refid: '' }, 'common.active', 'good'],
    ['turned off', { ...CA_SIGNS, enabled: false }, 'common.disabled', 'muted'],
  ])('says whether it can answer: %s', async (_, given, label, tone) => {
    config.current = given
    render(<MemoryRouter><TSAPage /></MemoryRouter>)
    const name = await screen.findByText('tsa.serviceName', { selector: '.entity-name .entity-label' })
    const pill = name.closest('tr, article').querySelector('.badge, .pill')
    expect(pill).toHaveTextContent(label)
    expect(pill).toHaveClass(tone)
  })

  it('shows the total the stats API returns in the service detail', async () => {
    config.current = DEDICATED
    render(<MemoryRouter><TSAPage /></MemoryRouter>)
    fireEvent.click(await screen.findByText('tsa.serviceName', { selector: '.entity-name .entity-label' }))
    expect(await screen.findByText('tsa.summaryTotals:17')).toBeInTheDocument()
  })
})
