/** The server's 429 banner on LDAP and WebAuthn 2FA, and its removal by any other failure. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const s = vi.hoisted(() => ({
  detectMethods: vi.fn(), loginPassword: vi.fn(), authenticateWebAuthn: vi.fn(), login2FAWebAuthn: vi.fn(), ldapLogin: vi.fn(),
  getSsoProviders: vi.fn(), login: vi.fn(), showError: vi.fn(), showInfo: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, o) => (o && (o.seconds ?? o.count) != null ? `${key}|${o.seconds ?? o.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../i18n', () => ({ languages: [{ code: 'en', name: 'English', flag: 'EN' }] }))
vi.mock('../../contexts', () => ({
  useAuth: () => ({ login: s.login, sessionChecked: true }),
  useNotification: () => ({ showError: s.showError, showSuccess: vi.fn(), showInfo: s.showInfo }),
}))
vi.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => ({ themeFamily: 'default', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), themes: [] }),
}))
vi.mock('../../services/auth.service', () => ({
  authService: {
    getSsoProviders: s.getSsoProviders, ldapLogin: s.ldapLogin,
    // GET /auth/email-configured as the server answers it, in its envelope
    isEmailConfigured: vi.fn(async () => ({ data: (await import('../../test/apiContract.js')).apiContract('auth_email_configured') })),
  },
}))
vi.mock('../../services/auth-methods.service', () => ({
  authMethodsService: {
    detectMethods: s.detectMethods, loginPassword: s.loginPassword,
    login2FAWebAuthn: s.login2FAWebAuthn, authenticateWebAuthn: s.authenticateWebAuthn, isWebAuthnSupported: () => true,
  },
}))

import LoginPage from '../LoginPage'
import { SESSION_LOCKED_PROBLEM } from '../../lib/sessionLock'
import { apiContract } from '../../test/apiContract.js'
import { findAlert } from '../../test/filledAlert'

const tooMany = () => Object.assign(new Error('Too many failed attempts.'), { status: 429, retryAfter: 30 })

function renderLogin() {
  render(<MemoryRouter initialEntries={['/login']}><LoginPage /></MemoryRouter>)
}
async function typeUsername() {
  fireEvent.change(await screen.findByLabelText('auth.page.username'), { target: { value: 'alice' } })
}
async function submitPassword() {
  fireEvent.change(await screen.findByLabelText('auth.page.password'), { target: { value: 'pw' } })
  fireEvent.click(screen.getByText('auth.page.submit'))
}
async function submitLdap() {
  fireEvent.click(await screen.findByText(/^Corporate LDAP · /))
  fireEvent.change(await screen.findByLabelText('auth.page.username'), { target: { value: 'alice' } })
  fireEvent.change(screen.getByLabelText('auth.page.password'), { target: { value: 'pw' } })
  fireEvent.submit(screen.getByLabelText('auth.page.password').closest('form'))
}

describe('LoginPage 429 banner across methods', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    try { localStorage.clear() } catch { /* ignore */ }
    s.detectMethods.mockResolvedValue({ password: true, webauthn: true })
    s.getSsoProviders.mockResolvedValue({ data: [{ id: 2, name: 'corp', display_name: 'Corporate LDAP', provider_type: 'ldap' }] })
  })

  it('shows the server 429 of an LDAP login as a banner, not a toast', async () => {
    s.ldapLogin.mockRejectedValue(tooMany())
    renderLogin()
    await submitLdap()
    const alert = await findAlert()
    expect(alert).toHaveTextContent('auth.page.tooManyWait|30')
    expect(s.showError).not.toHaveBeenCalled()
  })

  it('removes a password 429 banner when an LDAP attempt fails otherwise', async () => {
    s.loginPassword.mockRejectedValueOnce(tooMany())
    s.ldapLogin.mockRejectedValue(new Error('Invalid LDAP credentials'))
    renderLogin()
    await typeUsername()
    await submitPassword()
    await findAlert()
    await submitLdap()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Invalid LDAP credentials'))
    expect(screen.getByRole('alert')).not.toHaveTextContent('auth.page.tooManyWait')
  })

  it('drops a password 429 banner when an LDAP login reaches the second factor', async () => {
    s.loginPassword.mockRejectedValueOnce(tooMany())
    s.ldapLogin.mockResolvedValue({ data: { requires_2fa: true, methods: ['totp'] } })
    renderLogin()
    await typeUsername()
    await submitPassword()
    await findAlert()
    await submitLdap()
    await screen.findByText('auth.twoFactorTitle')
    expect(screen.queryByRole('alert')).toBeEmptyDOMElement() // the live region stays, empty
  })

  async function reachKeyStep() {
    s.loginPassword.mockResolvedValue({ requires_2fa: true, methods: ['webauthn'] })
    renderLogin()
    await typeUsername()
    await submitPassword()
    await screen.findByText('auth.twoFactorTitle')
  }

  it('shows the server 429 of the security key check as a banner', async () => {
    s.login2FAWebAuthn.mockRejectedValue(tooMany())
    await reachKeyStep()
    fireEvent.click(screen.getByText('auth.twoFactorUseSecurityKey'))
    expect(await findAlert()).toHaveTextContent('auth.page.tooManyWait')
    expect(s.showError).not.toHaveBeenCalled()
  })

  it('keeps the cancelled case as an info toast and clears a previous banner', async () => {
    s.login2FAWebAuthn.mockRejectedValueOnce(tooMany()).mockRejectedValue(Object.assign(new Error('x'), { name: 'NotAllowedError' }))
    await reachKeyStep()
    fireEvent.click(screen.getByText('auth.twoFactorUseSecurityKey'))
    await findAlert()
    fireEvent.click(screen.getByText('auth.twoFactorUseSecurityKey'))
    await waitFor(() => expect(s.showInfo).toHaveBeenCalledWith('auth.twoFactorKeyCancelled'))
    expect(screen.queryByRole('alert')).toBeEmptyDOMElement() // the live region stays, empty
  })

  it('shows the server 429 of a passkey sign-in, and a later ordinary failure removes it', async () => {
    // GET /auth/methods counts no credential before sign-in
    s.detectMethods.mockResolvedValue(apiContract('auth_methods'))
    s.authenticateWebAuthn.mockRejectedValueOnce(tooMany()).mockRejectedValue(new Error('no'))
    renderLogin()
    await typeUsername()
    fireEvent.click(await screen.findByText('auth.page.keyButton'))
    expect(await findAlert()).toHaveTextContent('auth.page.tooManyWait')
    fireEvent.click(await screen.findByText('auth.page.keyButton'))
    await waitFor(() => expect(s.authenticateWebAuthn).toHaveBeenCalledTimes(2))
    // An ordinary refusal of the key is said under its button, never in the browser's or the server's words
    await waitFor(() => expect(document.getElementById('login-key-error')).toHaveTextContent('auth.page.keyRefused'))
    expect(screen.getByRole('alert')).toBeEmptyDOMElement()
  })

  it('names a session locked in another tab, any other 401 in the one message of a refused key', async () => {
    s.authenticateWebAuthn.mockRejectedValueOnce(Object.assign(new Error('Session locked'), { status: 401, data: { type: SESSION_LOCKED_PROBLEM } }))
    renderLogin()
    await typeUsername()
    const key = () => document.getElementById('login-key')
    fireEvent.click(key())
    await waitFor(() => expect(document.getElementById('login-key-error')).toHaveTextContent('auth.page.lockedTitle'))
    // The focus is back on the button the refusal is about
    await waitFor(() => expect(document.activeElement).toBe(key()))
    s.authenticateWebAuthn.mockRejectedValueOnce(Object.assign(new Error('Unknown credential'), { status: 401 }))
    fireEvent.click(key())
    await waitFor(() => expect(document.getElementById('login-key-error')).toHaveTextContent('auth.page.keyRefused'))
  })

  it('drops a password 429 banner when the next attempt reaches the second factor', async () => {
    // Without a delay, so the next attempt is not held
    s.loginPassword.mockRejectedValueOnce(Object.assign(new Error('x'), { status: 429 })).mockResolvedValue({ requires_2fa: true, methods: ['totp'] })
    renderLogin()
    await typeUsername()
    await submitPassword()
    await findAlert()
    fireEvent.change(screen.getByLabelText('auth.page.password'), { target: { value: 'pw' } })
    fireEvent.click(screen.getByText('auth.page.submit'))
    await screen.findByText('auth.twoFactorTitle')
    expect(screen.queryByRole('alert')).toBeEmptyDOMElement() // the live region stays, empty
  })
})
