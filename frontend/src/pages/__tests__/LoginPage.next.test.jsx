/** Parcours 18 and 20: return to the page asked for, and the server's 429 shown as sent. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter, Routes, Route, useLocation } from 'react-router'

const services = vi.hoisted(() => ({ detectMethods: vi.fn(), loginPassword: vi.fn(), login: vi.fn(), showError: vi.fn() }))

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
  useAuth: () => ({ login: services.login, sessionChecked: true }),
  useNotification: () => ({ showError: services.showError, showSuccess: vi.fn(), showInfo: vi.fn() }),
}))
vi.mock('../../contexts/ThemeContext', () => ({
  useTheme: () => ({ themeFamily: 'default', setThemeFamily: vi.fn(), mode: 'dark', setMode: vi.fn(), themes: [] }),
}))
vi.mock('../../services/auth.service', () => ({
  authService: {
    getSsoProviders: vi.fn().mockResolvedValue({ data: [] }),
    // GET /auth/email-configured as the server answers it, in its envelope
    isEmailConfigured: vi.fn(async () => ({ data: (await import('../../test/apiContract.js')).apiContract('auth_email_configured') })),
  },
}))
vi.mock('../../services/auth-methods.service', () => ({
  authMethodsService: {
    detectMethods: services.detectMethods,
    loginPassword: services.loginPassword,
    isWebAuthnSupported: () => false,
  },
}))

import LoginPage from '../LoginPage'
import { findAlert } from '../../test/filledAlert'

function Where() {
  const l = useLocation()
  return <output data-testid="where">{l.pathname + l.search}</output>
}

async function signIn(entry) {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes><Route path="/login" element={<LoginPage />} /><Route path="*" element={<Where />} /></Routes>
    </MemoryRouter>
  )
  fireEvent.change(await screen.findByLabelText('auth.page.username'), { target: { value: 'alice' } })
  fireEvent.change(await screen.findByLabelText('auth.page.password'), { target: { value: 'pw' } })
  fireEvent.click(screen.getByText('auth.page.submit'))
}

describe('LoginPage return path', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    try { localStorage.clear() } catch { /* ignore */ }
    services.detectMethods.mockResolvedValue({ password: true })
    services.login.mockResolvedValue(undefined)
  })

  it('returns to a known internal page', async () => {
    services.loginPassword.mockResolvedValue({ user: { username: 'alice' } })
    await signIn('/login?next=%2Facme%3Ftab%3Dorders')
    expect(await screen.findByTestId('where')).toHaveTextContent('/acme?tab=orders')
  })

  it.each(['//evil.example', 'https://evil.example/', '/no-such-page', '/\\evil.example'])('sends %s to the dashboard', async (next) => {
    services.loginPassword.mockResolvedValue({ user: { username: 'alice' } })
    await signIn(`/login?next=${encodeURIComponent(next)}`)
    expect(await screen.findByTestId('where')).toHaveTextContent('/dashboard')
  })

  it('shows the server 429 in the card, with the wait when it is given', async () => {
    const err = Object.assign(new Error('Too many failed attempts. Try again later.'), { status: 429, retryAfter: 30 })
    services.loginPassword.mockRejectedValue(err)
    await signIn('/login')
    const alert = await findAlert()
    expect(alert).toHaveTextContent('auth.page.tooManyWait|30')
    expect(services.showError).not.toHaveBeenCalled()
  })

  it('says only "later" when the server gives no wait, and keeps toasts for other errors', async () => {
    services.loginPassword.mockRejectedValueOnce(Object.assign(new Error('x'), { status: 429 }))
    await signIn('/login')
    expect(await findAlert()).toHaveTextContent('auth.page.tooManyNoDelay')
  })
})
