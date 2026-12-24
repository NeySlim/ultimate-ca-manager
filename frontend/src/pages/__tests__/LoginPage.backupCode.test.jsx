/**
 * LoginPage 2FA step: a backup code is left as typed or pasted, and reaches the server in its stored form.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const services = vi.hoisted(() => ({
  detectMethods: vi.fn(),
  loginPassword: vi.fn(),
  login2FA: vi.fn(),
  login: vi.fn(),
  showError: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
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
    login2FA: services.login2FA,
    isWebAuthnSupported: () => true,
  },
}))

import LoginPage from '../LoginPage'

async function reachBackupCode() {
  services.loginPassword.mockResolvedValue({ requires_2fa: true, methods: ['totp'] })
  services.login2FA.mockResolvedValue({ user: { username: 'alice' } })
  render(<MemoryRouter initialEntries={['/login']}><LoginPage /></MemoryRouter>)
  fireEvent.change(await screen.findByLabelText('auth.page.username'), { target: { value: 'alice' } })
  fireEvent.change(await screen.findByLabelText('auth.page.password'), { target: { value: 'pw' } })
  fireEvent.click(screen.getByText('auth.page.submit'))
  fireEvent.click(await screen.findByText('auth.useBackupCode'))
  return screen.getByLabelText('auth.backupCode')
}

describe('LoginPage: backup code at the 2FA step', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    try { localStorage.clear() } catch { /* ignore */ }
    services.detectMethods.mockResolvedValue({ password: true })
  })

  it.each(['1a2b-3c4d-5e6f-7a8b', '1A2B3C4D5E6F7A8B', ' 1a2b 3c4d 5e6f 7a8b ', '1A2B–3C4D‑5E6F—7A8B'])('sends %j as it is stored', async (typed) => {
    const field = await reachBackupCode()
    fireEvent.change(field, { target: { value: typed } })
    expect(field).toHaveValue(typed)
    fireEvent.click(screen.getByText('auth.verify'))
    await waitFor(() => expect(services.login2FA).toHaveBeenCalledWith('1A2B-3C4D-5E6F-7A8B'))
  })

  it('does not send an incomplete code', async () => {
    fireEvent.change(await reachBackupCode(), { target: { value: '1A2B-3C4D' } })
    fireEvent.click(screen.getByText('auth.verify'))
    expect(await screen.findByText('auth.backupCodeRequired')).toBeInTheDocument()
    expect(services.login2FA).not.toHaveBeenCalled()
  })

  it('goes back to the authenticator code with an empty digit field', async () => {
    fireEvent.change(await reachBackupCode(), { target: { value: '1A2B' } })
    fireEvent.click(screen.getByText('auth.useTotpCode'))
    const field = screen.getByLabelText('auth.totpCode')
    expect(field).toHaveValue('')
    fireEvent.change(field, { target: { value: '12ab34' } })
    expect(field).toHaveValue('1234')
  })
})
