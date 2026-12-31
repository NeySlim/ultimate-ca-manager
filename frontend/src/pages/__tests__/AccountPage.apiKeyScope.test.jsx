/**
 * Account page: the Certificates Only preset never asks for more than the account holds,
 * so an operator without the SSH scopes still gets a key instead of a 403.
 */
import { describe, it, expect, vi, beforeEach, afterEach, beforeAll } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const m = vi.hoisted(() => ({ createApiKey: vi.fn(), getCurrentUser: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../services', () => ({
  accountService: {
    getProfile: vi.fn().mockResolvedValue({ data: { username: 'alice' } }),
    getApiKeys: vi.fn().mockResolvedValue({ data: [] }),
    getWebAuthnCredentials: vi.fn().mockResolvedValue({ data: [] }),
    getMTLSCertificates: vi.fn().mockResolvedValue({ data: [] }),
    createApiKey: m.createApiKey,
  },
  authService: { getCurrentUser: m.getCurrentUser },
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  userCertificatesService: {},
}))

const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn(),
}))
const auth = vi.hoisted(() => ({
  user: { id: 1, username: 'alice', role: 'operator' }, isAuthenticated: true, sessionChecked: true,
  permissions: [], caScopes: {},
}))
const env = vi.hoisted(() => ({
  mobile: { isMobile: false, isDesktop: true, screenWidth: 1280, sidebarOpen: true, setSidebarOpen: () => {} },
  windows: { openEntity: () => {}, closeWindow: () => {}, windows: [], prefs: {}, updatePrefs: () => {} },
}))

vi.mock('../../contexts', () => ({
  useAuth: () => auth,
  useNotification: () => notify,
  useMobile: () => env.mobile,
  useInspector: () => env.windows,
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => auth, AuthProvider: ({ children }) => children }))
vi.mock('../../contexts/NotificationContext', () => ({
  useNotification: () => notify, NotificationProvider: ({ children }) => children,
}))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => env.mobile, MobileProvider: ({ children }) => children }))
vi.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn(), resolvedTheme: 'dark', themes: [], colors: {} }),
  ThemeProvider: ({ children }) => children,
}))
vi.mock('../../contexts/InspectorContext', () => ({
  useInspector: () => env.windows, InspectorProvider: ({ children }) => children,
}))
// A native select stands in for the portal one; the help card reads translated arrays
vi.mock('../../components', async (orig) => ({
  ...(await orig()),
  HelpCard: () => null,
  Modal: ({ open, children }) => (open ? <div>{children}</div> : null),
  Input: ({ label, helperText: _helperText, ...props }) => <input aria-label={label} {...props} />,
}))

const described = vi.hoisted(() => [])
vi.mock('../../lib/rbacPermissions', async (orig) => {
  const real = await orig()
  return { ...real, describePermissions: (t, perms) => { described.push([...perms]); return real.describePermissions(t, perms) } }
})

import AccountPage from '../AccountPage'

beforeAll(() => {
  global.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} }
})

async function createKeyOf(scope) {
  render(<MemoryRouter><AccountPage /></MemoryRouter>)
  fireEvent.click((await screen.findAllByText('account.apiKeys'))[0])
  fireEvent.click((await screen.findAllByText('account.createKey'))[0])
  fireEvent.change(await screen.findByLabelText('account.apiKeyName'), { target: { value: 'ci' } })
  fireEvent.change(screen.getByLabelText('account.permissionScope'), { target: { value: scope } })
  fireEvent.submit(screen.getByLabelText('account.apiKeyName').closest('form'))
  await waitFor(() => expect(m.createApiKey).toHaveBeenCalledTimes(1))
  return m.createApiKey.mock.calls[0][0].permissions
}

const createCertificatesKey = () => createKeyOf('certificates')

describe('AccountPage: the wildcard presets (#536)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.createApiKey.mockResolvedValue({ data: { id: 1, key: 'k' } })
    notify.showPrompt.mockResolvedValue('pw')
    auth.permissions = ['read:certificates', 'read:cas', 'export:audit']
    auth.caScopes = { 'read:private_keys': [3], 'read:cas': [3], 'write:certificates': [3], 'write:csrs': [] }
  })
  afterEach(() => { auth.caScopes = {}; auth.permissions = [] })

  it.each([
    ['read', ['read:certificates', 'read:cas', 'read:private_keys']],
    ['readwrite', ['read:certificates', 'read:cas', 'read:private_keys', 'write:certificates']],
    ['full', ['read:certificates', 'read:cas', 'export:audit', 'read:private_keys', 'write:certificates']],
  ])('%s names what the account holds, on every CA or on some', async (scope, expected) => {
    expect(await createKeyOf(scope)).toEqual(expected)
  })

  it('names what the account holds now, not at sign-in: its role can change meanwhile', async () => {
    m.getCurrentUser.mockResolvedValueOnce({ data: { permissions: ['read:certificates'], ca_scopes: { 'write:csrs': [4], 'read:csrs': [] } } })
    expect(await createKeyOf('full')).toEqual(['read:certificates', 'write:csrs'])
  })

  it('says which permissions the key gets, never everything', async () => {
    render(<MemoryRouter><AccountPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByText('account.apiKeys'))[0])
    fireEvent.click((await screen.findAllByText('account.createKey'))[0])
    await screen.findByLabelText('account.permissionScope')
    expect(described.at(-1)).toEqual(['read:certificates', 'read:cas', 'export:audit', 'read:private_keys', 'write:certificates'])
  })

  it('creates nothing when the account holds none of them, and says so', async () => {
    auth.permissions = ['write:certificates']
    auth.caScopes = {}
    render(<MemoryRouter><AccountPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByText('account.apiKeys'))[0])
    fireEvent.click((await screen.findAllByText('account.createKey'))[0])
    fireEvent.change(await screen.findByLabelText('account.apiKeyName'), { target: { value: 'ci' } })
    fireEvent.change(screen.getByLabelText('account.permissionScope'), { target: { value: 'read' } })
    expect(await screen.findByText('account.scopeHoldsNothing')).toBeInTheDocument()
    const form = screen.getByLabelText('account.apiKeyName').closest('form')
    expect(form.querySelector('button[type="submit"]')).toBeDisabled()
    fireEvent.submit(form)
    await new Promise((resolve) => { setTimeout(resolve, 50) })
    expect(notify.showPrompt).not.toHaveBeenCalled()
  })

  it('an administrator still gets the wildcard', async () => {
    auth.permissions = ['*']
    auth.caScopes = {}
    expect(await createKeyOf('read')).toEqual(['read:*'])
  })
})

describe('AccountPage: Certificates Only API key', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.createApiKey.mockResolvedValue({ data: { id: 1, key: 'k' } })
    notify.showPrompt.mockResolvedValue('pw')
  })

  it('sends the password asked again: a key outlives a password change', async () => {
    auth.permissions = ['read:certificates']
    await createCertificatesKey()
    expect(notify.showPrompt).toHaveBeenCalledWith('account.confirmWithPassword', expect.objectContaining({ type: 'password' }))
    expect(m.createApiKey.mock.calls[0][0].password).toBe('pw')
  })

  it('creates nothing when the prompt is cancelled', async () => {
    notify.showPrompt.mockResolvedValue(null)
    render(<MemoryRouter><AccountPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByText('account.apiKeys'))[0])
    fireEvent.click((await screen.findAllByText('account.createKey'))[0])
    fireEvent.change(await screen.findByLabelText('account.apiKeyName'), { target: { value: 'ci' } })
    fireEvent.submit(screen.getByLabelText('account.apiKeyName').closest('form'))
    await waitFor(() => expect(notify.showPrompt).toHaveBeenCalled())
    expect(m.createApiKey).not.toHaveBeenCalled()
  })

  it('asks for no SSH scope the account lacks', async () => {
    auth.permissions = ['read:certificates', 'write:certificates', 'read:cas', 'read:crl', 'read:ssh']
    expect(await createCertificatesKey()).toEqual(
      ['read:certificates', 'write:certificates', 'read:cas', 'read:crl', 'read:ssh'])
  })

  it('keeps the permissions the account holds on some CAs only: the server limits the key to them', async () => {
    auth.permissions = ['read:certificates', 'read:crl']
    auth.caScopes = { 'write:certificates': [3], 'read:cas': [3], 'write:ssh': [] }
    try {
      expect(await createCertificatesKey()).toEqual(
        ['read:certificates', 'write:certificates', 'read:cas', 'read:crl'])
    } finally {
      auth.caScopes = {}
    }
  })

  it('keeps the SSH scopes an account holds through a wildcard', async () => {
    auth.permissions = ['read:*', 'write:*']
    expect(await createCertificatesKey()).toEqual([
      'read:certificates', 'write:certificates', 'read:cas', 'read:crl', 'read:ssh', 'write:ssh', 'read:ssh_cas',
    ])
  })
})

describe('AccountPage: API key creation', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    notify.showPrompt.mockResolvedValue('pw')
  })

  it('creates one key for a double click, Create key disabled meanwhile', async () => {
    let release
    m.createApiKey.mockReturnValue(new Promise((r) => { release = r }))
    render(<MemoryRouter><AccountPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByText('account.apiKeys'))[0])
    fireEvent.click((await screen.findAllByText('account.createKey'))[0])
    fireEvent.change(await screen.findByLabelText('account.apiKeyName'), { target: { value: 'ci' } })
    const form = screen.getByLabelText('account.apiKeyName').closest('form')
    const button = form.querySelector('button[type="submit"]')
    fireEvent.click(button)
    fireEvent.click(button)
    fireEvent.submit(form)
    // The password prompt resolves first: one submit still reaches the service
    await waitFor(() => expect(m.createApiKey).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(button).toBeDisabled())
    expect(button).toHaveAttribute('aria-busy', 'true')
    release({ data: { id: 1, key: 'k' } })
    await waitFor(() => expect(screen.getByText('account.apiKeyCreatedTitle')).toBeInTheDocument())
    expect(m.createApiKey).toHaveBeenCalledTimes(1)
  })
})

describe('AccountPage: API key source networks', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.createApiKey.mockResolvedValue({ data: { id: 1, key: 'k' } })
    notify.showPrompt.mockResolvedValue('pw')
  })

  async function createWith(networks) {
    render(<MemoryRouter><AccountPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByText('account.apiKeys'))[0])
    fireEvent.click((await screen.findAllByText('account.createKey'))[0])
    fireEvent.change(await screen.findByLabelText('account.apiKeyName'), { target: { value: 'console' } })
    if (networks !== undefined) {
      fireEvent.change(screen.getByLabelText('account.allowedNetworks'), { target: { value: networks } })
    }
    fireEvent.submit(screen.getByLabelText('account.apiKeyName').closest('form'))
    await waitFor(() => expect(m.createApiKey).toHaveBeenCalledTimes(1))
    return m.createApiKey.mock.calls[0][0].allowed_networks
  }

  it('sends the networks typed, one per line or comma', async () => {
    expect(await createWith('192.0.2.0/24,\n 2001:db8::1 \n\n')).toEqual(['192.0.2.0/24', '2001:db8::1'])
  })

  it('sends an empty list when the field is left empty: any address', async () => {
    expect(await createWith()).toEqual([])
  })

  it('offers the Instance management preset only to an account holding read:instance', async () => {
    auth.permissions = ['read:certificates']
    render(<MemoryRouter><AccountPage /></MemoryRouter>)
    fireEvent.click((await screen.findAllByText('account.apiKeys'))[0])
    fireEvent.click((await screen.findAllByText('account.createKey'))[0])
    await screen.findByLabelText('account.apiKeyName')
    expect(screen.queryByText('account.scopeInstance')).toBeNull()
  })
})
