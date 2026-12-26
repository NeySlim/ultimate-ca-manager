/**
 * Shared mocks for Page Rendering smoke tests.
 * Import this file at the top of each split test file.
 */
import { vi, beforeAll } from 'vitest'
import { configure } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

// A section or a tab is imported when it opens: on a loaded host more than the default second
configure({ asyncUtilTimeout: 5000 })

// Fix ResizeObserver to be constructable
beforeAll(() => {
  global.ResizeObserver = class ResizeObserver {
    constructor(cb) { this._cb = cb }
    observe() {}
    unobserve() {}
    disconnect() {}
  }
})

// The notifications every page sees: one set of spies, so a test can read what it was told
export const notificationSpies = {
  showSuccess: vi.fn(),
  showError: vi.fn(),
  showWarning: vi.fn(),
  showInfo: vi.fn(),
  notifications: [],
  removeNotification: vi.fn(),
}

// ── Mock all services (prevent real API calls) ─────────────────────
const mockApiClientInstance = {
  get: vi.fn().mockResolvedValue({ data: [] }),
  post: vi.fn().mockResolvedValue({ data: {} }),
  put: vi.fn().mockResolvedValue({ data: {} }),
  patch: vi.fn().mockResolvedValue({ data: {} }),
  delete: vi.fn().mockResolvedValue({ data: {} }),
  upload: vi.fn().mockResolvedValue({ data: {} }),
  request: vi.fn().mockResolvedValue({ data: {} }),
  setCsrfToken: vi.fn(),
  clearCsrfToken: vi.fn(),
}

vi.mock('../../services/apiClient', () => ({
  apiClient: mockApiClientInstance,
  buildQueryString: vi.fn().mockReturnValue(''),
  holdSignOut: vi.fn(),
  createCRUDService: (_endpoint) => ({
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    create: vi.fn().mockResolvedValue({ data: {} }),
    update: vi.fn().mockResolvedValue({ data: {} }),
    delete: vi.fn().mockResolvedValue({ data: {} }),
  }),
}))

// Mock i18next
// One `t` and one `i18n` for every render, as react-i18next gives: a hook that lists `t`
// in its dependencies does not run again at each render
const stableTranslation = vi.hoisted(() => ({
  // A DNS credential key falls back to the server text, as i18next does for a missing key
  t: (key, opts) => (key.startsWith('dnsProviderFields.') && opts?.defaultValue !== undefined ? opts.defaultValue : key),
  i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => stableTranslation,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

// Mock WebSocket hook
vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({
    subscribe: vi.fn(() => vi.fn()),
    isConnected: false,
    connectionState: 'disconnected',
  }),
  EventType: {},
  ConnectionState: { DISCONNECTED: 'disconnected' },
  default: () => ({
    subscribe: vi.fn(() => vi.fn()),
    isConnected: false,
  }),
}))

// Mock services that fetch data on mount
vi.mock('../../services/certificates.service', () => ({
  certificatesService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    create: vi.fn().mockResolvedValue({ data: {} }),
    revoke: vi.fn().mockResolvedValue({ data: {} }),
    download: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
vi.mock('../../services/cas.service', () => ({
  casService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    getHierarchy: vi.fn().mockResolvedValue({ data: [] }),
    create: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
vi.mock('../../services/csrs.service', () => ({
  csrsService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    sign: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
vi.mock('../../services/dashboard.service', () => ({
  dashboardService: {
    getStats: vi.fn().mockResolvedValue({ data: { total_certificates: 0, total_cas: 0, total_csrs: 0, expiring_soon: 0, expired: 0 } }),
    getRecentActivity: vi.fn().mockResolvedValue({ data: [] }),
    getExpiringCerts: vi.fn().mockResolvedValue({ data: [] }),
    getCertTrend: vi.fn().mockResolvedValue({ data: [] }),
    getStatusDistribution: vi.fn().mockResolvedValue({ data: [] }),
    getSystemHealth: vi.fn().mockResolvedValue({ data: { status: 'healthy', checks: {} } }),
  }
}))
vi.mock('../../services/acme.service', () => ({
  acmeService: {
    getStats: vi.fn().mockResolvedValue({ data: {} }),
    getAccounts: vi.fn().mockResolvedValue({ data: [] }),
    getOrders: vi.fn().mockResolvedValue({ data: [] }),
  }
}))
vi.mock('../../services/templates.service', () => ({
  templatesService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
// No settings read is answered: a test that needs one sets the service's real method itself
vi.mock('../../services/settings.service', () => ({
  settingsService: {
    ...Object.fromEntries(['getAll', 'getEmailSettings', 'getExpiryAlerts', 'getSmtpOAuthProviders', 'getSyslogConfig', 'getBackupSchedule', 'getCTSettings',
      'getAutoRenewalSettings', 'getEncryptionStatus', 'getSecretsStatus', 'getPublicEndpoints'].map((name) => [name, vi.fn().mockResolvedValue({ data: {} })])),
    ...Object.fromEntries(['getWebhooks', 'getSecurityAnomalies'].map((name) => [name, vi.fn().mockResolvedValue({ data: [] })])),
  }
}))
vi.mock('../../services/users.service', () => ({
  usersService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    getGroups: vi.fn().mockResolvedValue({ data: [] }),
    getRoles: vi.fn().mockResolvedValue({ data: [] }),
    getPasswordPolicy: vi.fn().mockResolvedValue({ data: { min_length: 8 } }),
  }
}))
vi.mock('../../services/audit.service', async () => {
  const { apiContract } = await import('../../test/apiContract.js')
  return {
    default: {
      getLogs: vi.fn().mockResolvedValue({ data: [] }),
      getStats: vi.fn().mockResolvedValue({ data: {} }),
      // GET /audit/actions as the server answers it; the export is the file itself (CSV text)
      getActions: vi.fn().mockResolvedValue({ data: apiContract('audit_actions') }),
      exportLogs: vi.fn().mockResolvedValue(''),
    },
  }
})
vi.mock('../../services/scep.service', () => ({
  scepService: {
    getConfig: vi.fn().mockResolvedValue({ data: {} }),
    getChallengeStates: vi.fn().mockResolvedValue({ data: [] }),
  }
}))
vi.mock('../../services/crl.service', () => ({
  crlService: {
    getCRLs: vi.fn().mockResolvedValue({ data: [] }),
    getOCSP: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
vi.mock('../../services/system.service', () => ({
  systemService: {
    getVersion: vi.fn().mockResolvedValue({ data: { version: '2.0.4' } }),
    getServiceStatus: vi.fn().mockResolvedValue({ data: { is_docker: false } }),
    listBackups: vi.fn().mockResolvedValue({ data: { items: [], meta: { total: 0, pages: 1, page: 1 } } }),
    getHttpsCertInfo: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
vi.mock('../../services/account.service', () => ({
  accountService: {
    getProfile: vi.fn().mockResolvedValue({ data: { username: 'admin', email: 'admin@test.com' } }),
    getApiKeys: vi.fn().mockResolvedValue({ data: [] }),
    getSessions: vi.fn().mockResolvedValue({ data: [] }),
  }
}))
vi.mock('../../services/auth.service', () => ({
  authService: {
    login: vi.fn().mockResolvedValue({ data: {} }),
    logout: vi.fn().mockResolvedValue({ data: {} }),
    verify: vi.fn().mockResolvedValue({ data: { authenticated: true, user: { username: 'admin' } } }),
    verifySession: vi.fn().mockResolvedValue({ data: { authenticated: true, user: { username: 'admin' } } }),
    getCurrentUser: vi.fn().mockResolvedValue({ data: { user: { username: 'admin' } } }),
    isEmailConfigured: vi.fn().mockResolvedValue({ configured: false }),
    ldapLogin: vi.fn().mockResolvedValue({ data: {} }),
    getSsoProviders: vi.fn().mockResolvedValue({ data: [] }),
    forgotPassword: vi.fn().mockResolvedValue({ data: {} }),
    resetPassword: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
vi.mock('../../services/auth-methods.service', () => ({
  authMethodsService: {
    getAvailableMethods: vi.fn().mockResolvedValue({ data: { methods: ['password'] } }),
    checkUsername: vi.fn().mockResolvedValue({ data: { methods: ['password'] } }),
    detectMethods: vi.fn().mockResolvedValue({ password: true, mtls: false, webauthn: false, sso_providers: [] }),
    loginPassword: vi.fn().mockResolvedValue({}),
    login2FA: vi.fn().mockResolvedValue({}),
    loginMTLS: vi.fn().mockResolvedValue({}),
    authenticateWebAuthn: vi.fn().mockResolvedValue({}),
    isWebAuthnSupported: vi.fn().mockReturnValue(false),
  }
}))
vi.mock('../../services/opnsense.service', () => ({
  opnsenseService: {
    // Mirror the REAL service interface (test/import) so payload assertions
    // are possible; the old getConfig/sync mocks matched no real method.
    test: vi.fn().mockResolvedValue({ stats: { cas: 0, certificates: 0 }, items: [] }),
    import: vi.fn().mockResolvedValue({ imported: { cas: 0, certificates: 0 }, skipped: 0 }),
  }
}))
vi.mock('../../services/truststore.service', () => ({
  truststoreService: {
    getAll: vi.fn().mockResolvedValue({ data: [] }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
  }
}))
vi.mock('../../services/search.service', () => ({
  searchService: {
    search: vi.fn().mockResolvedValue({ data: [] }),
  }
}))

// Mock contexts
vi.mock('../../contexts', () => ({
  useAuth: () => ({
    user: { id: 1, username: 'admin', email: 'admin@test.com', role: 'admin' },
    isAuthenticated: true,
    isLoading: false,
    loading: false,
    sessionChecked: true,
    login: vi.fn(),
    logout: vi.fn(),
    checkAuth: vi.fn(),
    checkSession: vi.fn(),
  }),
  useNotification: () => notificationSpies,
  useTheme: () => ({
    theme: 'dark',
    setTheme: vi.fn(),
    resolvedTheme: 'dark',
    themes: [],
  }),
  useMobile: () => ({
    isMobile: false,
    isTablet: false,
    isDesktop: true,
    isTouch: false,
    isLargeScreen: true,
    // ResponsiveLayout gates its content area on screenWidth >= 768; without
    // it the mock rendered every page down the mobile menu-only path.
    screenWidth: 1280,
    breakpoints: { lg: 1024 },
    forceDesktop: false,
    setForceDesktop: vi.fn(),
    sidebarOpen: true,
    setSidebarOpen: vi.fn(),
  }),
  AuthProvider: ({ children }) => children,
  ThemeProvider: ({ children }) => children,
  NotificationProvider: ({ children }) => children,
  MobileProvider: ({ children }) => children,
  useInspector: () => ({
    openEntity: vi.fn(),
    closeWindow: vi.fn(),
    windows: [],
    prefs: { sameWindow: true, closeOnNav: true },
    updatePrefs: vi.fn(),
  }),
  InspectorProvider: ({ children }) => children,
}))

// The theme every page sees, with what the Appearance section reads (#485): a test can read the spies
const themeSwatch = { dark: { surface: 'var(--raised)', accent: 'var(--accent)' }, light: { surface: 'var(--raised)', accent: 'var(--accent)' } }
export const themeSpies = {
  theme: 'dark',
  setTheme: vi.fn(),
  resolvedTheme: 'dark',
  themes: [{ id: 'atelier', nameKey: 'themes.atelier', accent: 'var(--accent)' }, { id: 'aurore', nameKey: 'themes.aurore', accent: 'var(--accent)' }],
  themeFamilies: {
    atelier: { id: 'atelier', nameKey: 'themes.atelier', swatch: themeSwatch },
    aurore: { id: 'aurore', nameKey: 'themes.aurore', swatch: themeSwatch },
  },
  colors: {},
  themeFamily: 'atelier', setThemeFamily: vi.fn(), mode: 'system', setMode: vi.fn(), ownFamily: null, followInstance: vi.fn(),
  instanceTheme: { family: 'atelier', mode: 'system' }, setInstanceTheme: vi.fn(),
}
vi.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => themeSpies,
  ThemeProvider: ({ children }) => children,
}))

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 1, username: 'admin', email: 'admin@test.com', role: 'admin' },
    isAuthenticated: true,
    isLoading: false,
    loading: false,
    sessionChecked: true,
    login: vi.fn(),
    logout: vi.fn(),
    checkAuth: vi.fn(),
    checkSession: vi.fn(),
  }),
  AuthProvider: ({ children }) => children,
}))

vi.mock('../../contexts/NotificationContext', () => ({
  useNotification: () => notificationSpies,
  NotificationProvider: ({ children }) => children,
}))

vi.mock('../../contexts/MobileContext', () => ({
  useMobile: () => ({
    isMobile: false,
    isTablet: false,
    isDesktop: true,
    isTouch: false,
    isLargeScreen: true,
    screenWidth: 1280,
    sidebarOpen: true,
    setSidebarOpen: vi.fn(),
  }),
  MobileProvider: ({ children }) => children,
}))

vi.mock('../../contexts/InspectorContext', () => ({
  useInspector: () => ({
    openEntity: vi.fn(),
    closeWindow: vi.fn(),
    windows: [],
    prefs: { sameWindow: true, closeOnNav: true },
    updatePrefs: vi.fn(),
  }),
  InspectorProvider: ({ children }) => children,
}))

// ── Shared test wrapper ────────────────────────────────────────────
export function TestWrapper({ children, route = '/' }) {
  return (
    <MemoryRouter initialEntries={[route]}>
      {children}
    </MemoryRouter>
  )
}
