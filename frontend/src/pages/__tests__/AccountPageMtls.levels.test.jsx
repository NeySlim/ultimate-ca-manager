/** The issuing-CA list of the mTLS enrolment shows each CA's level (#492). */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { levelT } from '../../lib/__tests__/enLevelT'

const authState = vi.hoisted(() => ({ permissions: [] }))
const accountMocks = vi.hoisted(() => ({
  getMTLSCertificates: vi.fn(),
  downloadMTLSCertificate: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key.startsWith('cas.level.') ? levelT(key, opts) : opts?.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useAuth: () => ({ user: { id: 7, username: 'probe', role: 'viewer' } }),
  useNotification: () => ({
    showSuccess: vi.fn(),
    showError: vi.fn(),
    showConfirm: vi.fn(),
    showPrompt: vi.fn(),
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
  },
}))

vi.mock('../../services/cas.service', () => ({
  casService: {
    getAll: vi.fn().mockResolvedValue({
      data: [
        { id: 1, refid: 'r', descr: 'Acme', is_root: true, type: 'root', has_private_key: true },
        { id: 2, refid: 'm', descr: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, has_private_key: true },
        { id: 3, refid: 'l', descr: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, has_private_key: true },
      ],
    }),
  },
}))

vi.mock('../../services/user-certificates.service', () => ({
  userCertificatesService: { export: vi.fn() },
}))

// The field's options and hint in one box; the extra button sets a value the way a saved
// selection would, even one no longer listed (a native select would refuse it).
vi.mock('../../components/atelier/Form', async (orig) => ({
  ...(await orig()),
  Select: ({ label, options = [], value, onChange, hint: helperText }) => (
    <div data-testid={`field-${label}`}>
      <select aria-label={label} value={value ?? ''} onChange={(e) => onChange?.(e.target.value)}>
        <option value="">-</option>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <button onClick={() => onChange?.('ca-keyless')}>choose-keyless</button>
      {helperText && <p>{helperText}</p>}
    </div>
  ),
}))

import AccountPage from '../AccountPage'

async function openPicker() {
  authState.permissions = ['*']
  render(<MemoryRouter><AccountPage /></MemoryRouter>)
  fireEvent.click((await screen.findAllByText('common.security'))[0])
  fireEvent.click((await screen.findAllByText('account.addCertificate'))[0])
  return screen.findByTestId('field-account.mtlsIssuingCA')
}

const labels = (field) => within(field).getAllByRole('option').filter((o) => o.value !== '').map((o) => o.textContent)

describe('AccountPage mTLS issuing CA levels (#492)', () => {
  beforeEach(() => {
    accountMocks.getMTLSCertificates.mockResolvedValue({ data: [] })
  })

  it('labels the options with their level and the parent of a same-named CA', async () => {
    expect(labels(await openPicker())).toEqual(['Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)'])
  })
})
