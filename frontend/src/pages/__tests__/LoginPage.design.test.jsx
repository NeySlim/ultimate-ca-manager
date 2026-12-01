/**
 * Sign-in and lock screen as the design has them: the forgotten-password link read from the
 * server's answer, the role named on the locked account, the focus after a refusal, the
 * messages chosen by the response's status, and the wait of a 429 counted down.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act, cleanup } from '@testing-library/react'
import { MemoryRouter, Routes, Route } from 'react-router'
import { saveLock, markJustLocked } from '../../lib/sessionLock'

const s = vi.hoisted(() => ({
  loginPassword: vi.fn(), login2FA: vi.fn(), login: vi.fn(), getSsoProviders: vi.fn(), detectMethods: vi.fn(),
  isEmailConfigured: vi.fn(), ldapLogin: vi.fn(), showSuccess: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, o) => (o && Object.keys(o).length ? `${key}|${Object.values(o).join('|')}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn() },
  }),
}))
vi.mock('../../i18n', () => ({ languages: [{ code: 'en', name: 'English', flag: 'EN' }] }))
vi.mock('../../contexts', () => ({
  useAuth: () => ({ login: s.login, sessionChecked: true }),
  useNotification: () => ({ showError: vi.fn(), showSuccess: s.showSuccess, showInfo: vi.fn() }),
}))
vi.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => ({ themeFamily: 'atelier', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), resolvedMode: 'dark', themes: [] }),
}))
vi.mock('../../services/auth.service', () => ({
  authService: { getSsoProviders: s.getSsoProviders, isEmailConfigured: s.isEmailConfigured, ldapLogin: s.ldapLogin },
}))
vi.mock('../../services/auth-methods.service', () => ({
  authMethodsService: {
    detectMethods: s.detectMethods, loginPassword: s.loginPassword, login2FA: s.login2FA,
    isWebAuthnSupported: () => false,
  },
}))

import LoginPage from '../LoginPage'
import { findAlert } from '../../test/filledAlert'
import { apiContract } from '../../test/apiContract.js'

const renderLogin = (entry = '/login') => render(
  <MemoryRouter initialEntries={[entry]}>
    <Routes><Route path="/login" element={<LoginPage />} /><Route path="*" element={<p>console</p>} /></Routes>
  </MemoryRouter>
)
const refusal = (status, message, extra = {}) => Object.assign(new Error(message), { status, ...extra })

async function submit(username = 'alice', password = 'bad') {
  fireEvent.change(await screen.findByLabelText('auth.page.username'), { target: { value: username } })
  fireEvent.change(screen.getByLabelText('auth.page.password'), { target: { value: password } })
  fireEvent.click(screen.getByRole('button', { name: 'auth.page.submit' }))
}

describe('LoginPage, as designed', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    sessionStorage.clear()
    s.detectMethods.mockResolvedValue({ password: true, webauthn: false, mtls: false })
    s.getSsoProviders.mockResolvedValue({ data: [] })
    s.isEmailConfigured.mockResolvedValue({ data: { configured: false } })
    s.login.mockResolvedValue(undefined)
  })
  afterEach(() => { vi.useRealTimers() })

  it('offers the forgotten-password link when the server answers that email is configured', async () => {
    s.isEmailConfigured.mockResolvedValue({ success: true, data: { configured: true } })
    renderLogin()
    expect(await screen.findByRole('link', { name: 'auth.forgotPassword' })).toHaveAttribute('href', '/forgot-password')
  })

  it('offers no forgotten-password link when email is not configured', async () => {
    renderLogin()
    await screen.findByLabelText('auth.page.username')
    await waitFor(() => expect(s.isEmailConfigured).toHaveBeenCalled())
    expect(screen.queryByRole('link', { name: 'auth.forgotPassword' })).toBeNull()
  })

  it('names the role of the locked account, not its code', async () => {
    saveLock({ username: 'administrateur', name: 'Administrateur fictif', role: 'admin', method: 'password' })
    renderLogin('/login?next=%2Fcertificates')
    expect(await screen.findByText('Administrateur fictif')).toBeInTheDocument()
    const card = screen.getByText('Administrateur fictif').closest('.auth-user')
    expect(card.querySelector('strong + span')).toHaveTextContent(/^users\.admin · administrateur$/)
  })

  it('keeps a custom role as it is named', async () => {
    saveLock({ username: 'c.durand', name: 'Claire Durand', role: 'PKI desk', method: 'password' })
    renderLogin()
    expect((await screen.findByText('Claire Durand')).closest('.auth-user')).toHaveTextContent('PKI desk · c.durand')
  })

  it('focuses nothing when the page opens', async () => {
    localStorage.setItem('ucm_last_username', 'alice')
    renderLogin()
    expect(await screen.findByLabelText('auth.page.username')).toHaveValue('alice')
    await act(async () => {})
    expect(document.activeElement).toBe(document.body)
  })

  it('after a refusal, empties the password and focuses it once it is enabled again', async () => {
    s.loginPassword.mockRejectedValue(refusal(401, 'Invalid credentials'))
    renderLogin()
    await submit()
    expect(await findAlert()).toHaveTextContent('auth.page.refused')
    const pass = screen.getByLabelText('auth.page.password')
    expect(pass).toHaveValue('')
    await waitFor(() => expect(document.activeElement).toBe(pass))
    expect(pass).not.toBeDisabled()
  })

  it('says a refused attempt in its own words, not the server English', async () => {
    s.loginPassword.mockRejectedValue(refusal(401, 'Invalid credentials'))
    renderLogin()
    await submit()
    const alert = await findAlert()
    expect(alert).toHaveTextContent('auth.page.refused')
    expect(alert).not.toHaveTextContent('Invalid credentials')
  })

  it('counts down the wait of a 429 and keeps the button off until it ends', async () => {
    s.loginPassword.mockRejectedValue(refusal(429, 'Too many requests', { retryAfter: 3 }))
    renderLogin()
    await submit()
    const alert = await findAlert()
    expect(alert).toHaveTextContent('auth.page.tooManyWait|3')
    expect(screen.getByText('auth.page.retryIn|3')).toBeInTheDocument()
    const button = screen.getByRole('button', { name: 'auth.page.submit' })
    expect(button).toBeDisabled()
    await waitFor(() => expect(screen.getByText('auth.page.retryIn|2')).toBeInTheDocument(), { timeout: 2000 })
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('auth.page.canRetry'), { timeout: 4000 })
    expect(screen.queryByText(/auth\.page\.retryIn/)).toBeNull()
    expect(screen.getByRole('button', { name: 'auth.page.submit' })).not.toBeDisabled()
  }, 8000)

  it('ends the countdown on the sentence alone, without the warning sign', async () => {
    s.loginPassword.mockRejectedValue(refusal(429, 'Too many requests', { retryAfter: 1 }))
    renderLogin()
    await submit()
    expect((await findAlert()).querySelector('svg')).not.toBeNull()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('auth.page.canRetry'), { timeout: 3000 })
    expect(screen.getByRole('alert').querySelector('svg')).toBeNull()
  }, 6000)

  it('says the sign-in under way to assistive technology only: the card keeps its size', async () => {
    let answer
    s.loginPassword.mockReturnValue(new Promise((_, reject) => { answer = reject }))
    renderLogin()
    await screen.findByLabelText('auth.page.username')
    // Mounted before the attempt, so that its change is read
    const status = document.getElementById('login-progress')
    expect(status).toHaveClass('sr-only')
    expect(status).toHaveAttribute('aria-live', 'polite')
    expect(status).toHaveTextContent('')
    await submit()
    await waitFor(() => expect(status).toHaveTextContent('auth.signingIn'))
    expect(screen.getAllByText('auth.signingIn')).toEqual([status])
    await act(async () => { answer(refusal(401, 'Invalid credentials')) })
    await waitFor(() => expect(status).toHaveTextContent(''))
  })

  it('a 429 without a delay asks to wait and leaves the button on', async () => {
    s.loginPassword.mockRejectedValue(refusal(429, 'Too many requests'))
    renderLogin()
    await submit()
    expect(await findAlert()).toHaveTextContent('auth.page.tooManyNoDelay')
    expect(screen.queryByText(/auth\.page\.retryIn/)).toBeNull()
    expect(screen.getByRole('button', { name: 'auth.page.submit' })).not.toBeDisabled()
  })

  it('says a refused second-factor code in its own words and focuses the code again', async () => {
    s.loginPassword.mockResolvedValue({ requires_2fa: true, methods: ['totp'] })
    s.login2FA.mockRejectedValue(refusal(401, 'Invalid verification code'))
    renderLogin()
    await submit('alice', 'right')
    const code = await screen.findByLabelText('auth.totpCode')
    fireEvent.change(code, { target: { value: '123456' } })
    // A browser drops the focus of the field disabled while the code is checked; jsdom does not
    screen.getByRole('button', { name: 'auth.verify' }).focus()
    fireEvent.click(screen.getByRole('button', { name: 'auth.verify' }))
    expect(await findAlert()).toHaveTextContent('auth.invalidTotpCode')
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText('auth.totpCode')))
    expect(screen.getByLabelText('auth.totpCode')).toHaveValue('')
  })

  it('keeps one label on the reveal button, its state in aria-pressed, no tooltip', async () => {
    renderLogin()
    const reveal = await screen.findByRole('button', { name: 'auth.page.showPassword' })
    expect(reveal).not.toHaveAttribute('title')
    fireEvent.click(reveal)
    expect(screen.getByRole('button', { name: 'auth.page.showPassword' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('arriving from an inactivity lock, focuses the title and says the screen locked', async () => {
    saveLock({ username: 'alice', name: 'Alice Martin', role: 'operator', method: 'password' })
    markJustLocked()
    renderLogin('/login?next=%2Fcertificates')
    const title = await screen.findByRole('heading', { name: 'auth.page.lockedTitle' })
    await waitFor(() => expect(document.activeElement).toBe(title))
    expect(screen.getByText('auth.page.lockedAnnounce')).toBeInTheDocument()
  })

  it('arriving from a lock made by hand, says the session was locked, not that it expired', async () => {
    saveLock({ username: 'alice', name: 'Alice Martin', role: 'operator', method: 'password', reason: 'manual' })
    markJustLocked()
    renderLogin('/login?next=%2Fcertificates')
    const title = await screen.findByRole('heading', { name: 'auth.page.lockedTitle' })
    await waitFor(() => expect(document.activeElement).toBe(title))
    expect(screen.getByText('auth.page.lockedAnnounceManual')).toBeInTheDocument()
    expect(screen.queryByText('auth.page.lockedAnnounce')).toBeNull()
  })

  it('a lock screen opened by its address focuses nothing and says nothing', async () => {
    saveLock({ username: 'alice', name: 'Alice Martin', role: 'operator', method: 'password' })
    renderLogin('/login?next=%2Fcertificates')
    await screen.findByRole('heading', { name: 'auth.page.lockedTitle' })
    await act(async () => {})
    expect(document.activeElement).toBe(document.body)
    expect(screen.queryByText('auth.page.lockedAnnounce')).toBeNull()
  })

  it('"another account" leaves the lock screen on the username field', async () => {
    saveLock({ username: 'alice', name: 'Alice Martin', role: 'operator', method: 'password' })
    renderLogin()
    fireEvent.click(await screen.findByRole('button', { name: 'auth.page.switchAccount' }))
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText('auth.page.username')))
    expect(screen.getByLabelText('auth.page.username')).toHaveValue('')
  })

  it('welcomes the account by name and role once signed in', async () => {
    s.loginPassword.mockResolvedValue({ user: { username: 'alice', full_name: 'Alice Martin', role: 'operator' } })
    renderLogin()
    await submit('alice', 'right')
    await waitFor(() => expect(s.showSuccess).toHaveBeenCalledWith('auth.page.signedIn|Alice Martin|common.operator'))
  })

  it('welcomes an account holding a custom role by that role, as its lock screen names it', async () => {
    // The sign-in answer of a viewer holding a custom role, as the server gives it
    const answer = apiContract('auth_login_password')
    s.loginPassword.mockResolvedValue({ ...answer, user: { ...answer.user, username: 'c.durand', full_name: 'Claire Durand', role: 'viewer', custom_role_name: 'PKI desk' } })
    renderLogin()
    await submit('c.durand', 'right')
    await waitFor(() => expect(s.showSuccess).toHaveBeenCalledWith('auth.page.signedIn|Claire Durand|PKI desk'))
  })

  it('draws the design chevron on "Sign in" and its padlock on "Unlock"', async () => {
    const drawing = (name) => [...screen.getByRole('button', { name }).querySelectorAll('svg path, svg rect')]
      .map(el => el.getAttribute('d') || `rect ${el.getAttribute('width')}x${el.getAttribute('height')}`)
    renderLogin()
    await screen.findByLabelText('auth.page.username')
    expect(drawing('auth.page.submit')).toEqual(['m9 5 7 7-7 7'])
    cleanup()
    saveLock({ username: 'alice', name: 'Alice Martin', role: 'operator', method: 'password' })
    renderLogin()
    await screen.findByLabelText('auth.page.username')
    expect(drawing('auth.page.unlock')).toEqual(['rect 14x11', 'M8 10V7a4 4 0 0 1 8 0v3m-4 5v2'])
  })

  it('names the screen in the tab title', async () => {
    renderLogin()
    await screen.findByLabelText('auth.page.username')
    // the title is set by an effect, which a loaded runner may run after the field shows
    await waitFor(() => expect(document.title).toBe('auth.page.signInTitle · UCM'))
  })
})
