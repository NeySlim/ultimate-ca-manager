/**
 * The security key of the sign-in page, in the page's real words: the button names the account it signs in, and
 * every refusal reads the same under it, so nothing tells whether that account exists or holds a key.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router'
import i18next from 'i18next'
import { initReactI18next } from 'react-i18next'
import en from '../../i18n/locales/en.json'
import fr from '../../i18n/locales/fr.json'

const s = vi.hoisted(() => ({
  detectMethods: vi.fn(), authenticateWebAuthn: vi.fn(), loginPassword: vi.fn(), login: vi.fn(), showInfo: vi.fn(), showError: vi.fn(),
}))
vi.mock('../../i18n', () => ({ languages: [{ code: 'en', name: 'English', flag: 'EN' }] }))
vi.mock('../../contexts', () => ({
  useAuth: () => ({ login: s.login, sessionChecked: true }),
  useNotification: () => ({ showError: s.showError, showSuccess: vi.fn(), showInfo: s.showInfo }),
}))
vi.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => ({ themeFamily: 'atelier', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), resolvedMode: 'dark', themes: [] }),
}))
vi.mock('../../services/auth.service', () => ({
  authService: { getSsoProviders: vi.fn().mockResolvedValue({ data: [] }), isEmailConfigured: vi.fn().mockResolvedValue({ data: { configured: false } }), ldapLogin: vi.fn() },
}))
vi.mock('../../services/auth-methods.service', () => ({
  authMethodsService: {
    detectMethods: s.detectMethods, authenticateWebAuthn: s.authenticateWebAuthn, loginPassword: s.loginPassword, isWebAuthnSupported: () => true,
  },
}))

import LoginPage from '../LoginPage'

// The interpolation of src/i18n/index.js: React writes the value as text, nothing else escapes it
i18next.use(initReactI18next).init({
  resources: { en: { translation: en }, fr: { translation: fr } }, lng: 'en', fallbackLng: 'en', interpolation: { escapeValue: false },
})

const renderLogin = () => render(
  <MemoryRouter initialEntries={['/login']}>
    <Routes><Route path="/login" element={<LoginPage />} /><Route path="*" element={<p>console</p>} /></Routes>
  </MemoryRouter>
)
const keyButton = () => document.getElementById('login-key')
const detail = () => keyButton().querySelector('small').textContent
const refusal = () => document.getElementById('login-key-error')
const typeName = async (name) => fireEvent.change(await screen.findByLabelText('Username'), { target: { value: name } })
const REFUSED = 'No security key was accepted for "alice". The key may belong to another account, or the request was cancelled.'

describe('LoginPage: the security key', () => {
  beforeEach(async () => {
    vi.clearAllMocks()
    localStorage.clear()
    sessionStorage.clear()
    s.detectMethods.mockResolvedValue({ password: true, webauthn: true })
    await i18next.changeLanguage('en')
  })

  it('says what it does, asks for a username first, then names the account', async () => {
    renderLogin()
    await screen.findByLabelText('Username')
    expect(keyButton()).toHaveTextContent('Sign in with a security key')
    expect(detail()).toBe('Enter your username first')
    await typeName('   ')
    expect(detail()).toBe('Enter your username first')
    await typeName(' alice ')
    expect(detail()).toBe('For the account "alice"')
  })

  it('names the account remembered from the last sign-in', async () => {
    localStorage.setItem('ucm_last_username', 'bob')
    renderLogin()
    await screen.findByLabelText('Username')
    await waitFor(() => expect(detail()).toBe('For the account "bob"'))
  })

  it('speaks French with its own quotes', async () => {
    await i18next.changeLanguage('fr')
    renderLogin()
    await waitFor(() => expect(keyButton()).toHaveTextContent('Se connecter avec une clé de sécurité'))
    expect(detail()).toBe('Saisissez d’abord votre identifiant')
    fireEvent.change(document.getElementById('login-user'), { target: { value: 'alice' } })
    expect(detail()).toBe('Pour le compte «\u00a0alice\u00a0»')
  })

  it.each([['<b id="x">x</b>'], ['$t(auth.signingIn)'], ['{{username}}'], ['$&'], ['&lt;i&gt;']])('writes the name typed as it is: %s', async (name) => {
    s.authenticateWebAuthn.mockRejectedValue(Object.assign(new Error('x'), { name: 'NotAllowedError' }))
    renderLogin()
    await typeName(name)
    expect(detail()).toBe(`For the account "${name}"`)
    fireEvent.click(keyButton())
    await waitFor(() => expect(refusal()).toHaveTextContent(`No security key was accepted for "${name}".`, { normalizeWhitespace: false }))
    expect(document.getElementById('x')).toBeNull()
  })

  it('cuts a long name with an ellipsis, never through a character, and still sends it whole', async () => {
    s.authenticateWebAuthn.mockRejectedValue(new Error('x'))
    renderLogin()
    const name = '😀'.repeat(200)
    await typeName(name)
    expect(detail()).toBe(`For the account "${'😀'.repeat(39)}…"`)
    fireEvent.click(keyButton())
    await waitFor(() => expect(refusal()).toHaveTextContent(`"${'😀'.repeat(39)}…"`))
    expect(s.authenticateWebAuthn).toHaveBeenCalledWith(name)
  })

  it('says the refusal under the button, to a screen reader too, not in a toast nor in the form', async () => {
    s.authenticateWebAuthn.mockRejectedValue(Object.assign(new Error('The operation was cancelled'), { name: 'NotAllowedError' }))
    renderLogin()
    await typeName('alice')
    // The live region is there before the message: a region added with its text is not read
    expect(refusal()).toHaveAttribute('aria-live', 'assertive')
    expect(refusal()).toBeEmptyDOMElement()
    expect(keyButton().nextElementSibling).toBe(refusal())
    fireEvent.click(keyButton())
    await waitFor(() => expect(refusal()).toHaveTextContent(REFUSED))
    expect(keyButton()).toHaveAccessibleDescription(REFUSED)
    expect(document.getElementById('login-error')).toBeEmptyDOMElement()
    expect(s.showInfo).not.toHaveBeenCalled()
    expect(s.showError).not.toHaveBeenCalled()
  })

  // What the browser or the server answers may depend on the account: the page never repeats it
  it.each([
    ['cancelled or unknown key', Object.assign(new Error('The operation either timed out or was not allowed.'), { name: 'NotAllowedError' })],
    ['time out', Object.assign(new Error('signal is aborted without reason'), { name: 'AbortError' })],
    ['no credential', new Error('No credential returned from authenticator')],
    ['another site', Object.assign(new Error('The relying party ID is not a registrable domain suffix'), { name: 'SecurityError' })],
    ['refused by the server', Object.assign(new Error('WebAuthn verification failed'), { status: 401 })],
    ['malformed for the server', Object.assign(new Error('Invalid WebAuthn response format'), { status: 400 })],
    ['named by the server', Object.assign(new Error('User alice has no credential'), { status: 404 })],
  ])('gives one message whatever the failure: %s', async (_name, error) => {
    s.authenticateWebAuthn.mockRejectedValue(error)
    renderLogin()
    await typeName('alice')
    fireEvent.click(keyButton())
    await waitFor(() => expect(refusal().textContent).toBe(REFUSED))
    expect(document.body).not.toHaveTextContent(error.message)
  })

  it.each([
    ['no network', Object.assign(new Error('Cannot reach the server'), { status: 0 })],
    ['a server error', Object.assign(new Error('Service unavailable'), { status: 503 })],
  ])('keeps the message of an outage: %s', async (_name, error) => {
    s.authenticateWebAuthn.mockRejectedValue(error)
    renderLogin()
    await typeName('alice')
    fireEvent.click(keyButton())
    await waitFor(() => expect(refusal()).toHaveTextContent(error.message))
    expect(refusal()).not.toHaveTextContent('No security key')
  })

  it('drops the refusal on the next attempt, whatever the door', async () => {
    s.authenticateWebAuthn.mockRejectedValue(new Error('x'))
    s.loginPassword.mockRejectedValue(Object.assign(new Error('x'), { status: 401 }))
    renderLogin()
    await typeName('alice')
    fireEvent.click(keyButton())
    await waitFor(() => expect(refusal()).toHaveTextContent(REFUSED))
    fireEvent.change(document.getElementById('login-pass'), { target: { value: 'pw' } })
    fireEvent.click(document.getElementById('login-submit'))
    await waitFor(() => expect(document.getElementById('login-error')).not.toBeEmptyDOMElement())
    expect(refusal()).toBeEmptyDOMElement()
  })
})
