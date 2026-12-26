/**
 * While a forced password change or 2FA enrolment is pending, no page mounts
 * behind the prompt (the server refuses their requests), and a login URL is
 * left so a logout from the prompt does not land back on it.
 */
import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Link, MemoryRouter, useLocation } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, o) => (o?.permission ? `${k}|${o.permission}` : k), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: () => {} }, Trans: ({ i18nKey }) => i18nKey,
}))
const auth = vi.hoisted(() => ({ value: {} }))

vi.mock('../../contexts', () => ({
  useAuth: () => auth.value,
  AuthProvider: ({ children }) => children,
  ThemeProvider: ({ children }) => children,
  NotificationProvider: ({ children }) => children,
  MobileProvider: ({ children }) => children,
  InspectorProvider: ({ children }) => children,
}))
// usePermission reads the session from AuthContext itself
vi.mock('../../contexts/AuthContext', async () => ({
  ...(await vi.importActual('../../contexts/AuthContext')),
  useAuth: () => auth.value,
}))
vi.mock('../../hooks/useWebSocket', () => ({ WebSocketProvider: ({ children }) => children }))
vi.mock('../../components', async () => {
  const { Outlet } = await vi.importActual('react-router')
  return {
    AppShell: () => <div>app-shell<Outlet /></div>,
    ErrorBoundary: ({ children }) => children,
    LoadingSpinner: () => null,
    SessionWarning: () => null,
    ForcePasswordChange: () => <div>password-prompt</div>,
    ForceEnroll2FA: () => <div>enrol-prompt</div>,
    SafeModeOverlay: () => null,
  }
})
vi.mock('../../pages/LoginPage', () => ({ default: () => <div>login-page</div> }))
vi.mock('../../pages/OverviewPage', () => ({ default: () => <div>dashboard-page</div> }))
vi.mock('../../pages/GuidePage', () => ({ default: () => <div>guide-page</div> }))

import { AppRoutes } from '../../App'

function Where() {
  const l = useLocation()
  return <div data-testid="where">{l.pathname + l.search + l.hash}</div>
}

function renderAt(path, state) {
  auth.value = { isAuthenticated: true, loading: false, sessionChecked: true, permissions: ['*'], ...state }
  return render(<MemoryRouter initialEntries={[path]}><AppRoutes /><Where /></MemoryRouter>)
}

describe('AppRoutes under the forced gates', () => {
  it.each([
    [{ forcePasswordChange: true }, 'password-prompt'],
    [{ mustEnroll2fa: true }, 'enrol-prompt'],
  ])('mounts no page under %o', async (gate, prompt) => {
    renderAt('/dashboard', gate)
    expect(await screen.findByText(prompt)).toBeTruthy()
    expect(screen.queryByText('app-shell')).toBeNull()
  })

  it('leaves a login URL while the prompt is up', async () => {
    renderAt('/login/sso-complete', { forcePasswordChange: true })
    expect((await screen.findByTestId('where')).textContent).toBe('/')
    expect(screen.queryByText('login-page')).toBeNull()
  })

  it('sends a signed-out visitor to login carrying the page asked for', async () => {
    renderAt('/acme?tab=orders', { isAuthenticated: false })
    await screen.findByText('login-page')
    expect(screen.getByTestId('where').textContent).toBe('/login?next=%2Facme%3Ftab%3Dorders')
  })

  it('sends a signed-out reader of the guide to login carrying the section', async () => {
    renderAt('/guide/cas#cas-overview', { isAuthenticated: false })
    await screen.findByText('login-page')
    expect(screen.getByTestId('where').textContent).toBe('/login?next=%2Fguide%2Fcas%23cas-overview')
  })

  it('opens the guide outside the console\'s frame, signed in', async () => {
    renderAt('/guide/cas', {})
    expect(await screen.findByText('guide-page')).toBeTruthy()
    expect(screen.queryByText('app-shell')).toBeNull()
  })

  it('comes back to the guide\'s section after signing in', async () => {
    renderAt('/login?next=%2Fguide%2Fcas%23cas-overview', {})
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/guide/cas#cas-overview'))
  })

  it('mounts the pages once nothing is pending', async () => {
    renderAt('/dashboard', {})
    expect(await screen.findByText('dashboard-page')).toBeTruthy()
  })
})

describe('AppRoutes: a page the account may not open', () => {
  it.each([
    ['/hsm', [], 'forbiddenPage.permission|read:hsm'],
    ['/approvals', ['read:hsm'], 'forbiddenPage.permission|read:approvals'],
    ['/users', ['read:hsm'], 'forbiddenPage.admin'],
    ['/settings', [], 'forbiddenPage.admin'],
  ])('%s says what is missing, keeps its address and offers the overview', async (path, permissions, said) => {
    renderAt(path, { permissions })
    expect(await screen.findByTestId('forbidden-page')).toHaveTextContent(said)
    expect(screen.getByTestId('where').textContent).toBe(path)
    expect(screen.queryByRole('button', { name: 'common.back' })).toBeNull()
    fireEvent.click(screen.getByRole('link', { name: 'forbiddenPage.home' }))
    expect(await screen.findByText('dashboard-page')).toBeTruthy()
  })

  it('says nothing of the object its address names', async () => {
    renderAt('/truststore/4711?tab=secret', { permissions: [] })
    expect((await screen.findByTestId('forbidden-page')).textContent).not.toMatch(/4711|secret/)
  })

  it('goes back to the page it was opened from', async () => {
    auth.value = { isAuthenticated: true, loading: false, sessionChecked: true, permissions: [] }
    render(<MemoryRouter initialEntries={['/dashboard']}><AppRoutes /><Link to="/hsm">to-hsm</Link><Where /></MemoryRouter>)
    fireEvent.click(await screen.findByText('to-hsm'))
    fireEvent.click(await screen.findByRole('button', { name: 'common.back' }))
    expect(await screen.findByText('dashboard-page')).toBeTruthy()
    expect(screen.getByTestId('where').textContent).toBe('/dashboard')
  })
})

describe('AppRoutes: the sign-in page once signed in', () => {
  it('goes to the page its next names', async () => {
    // A page this test mocks: a lazy one keeps the old location until it loads
    renderAt('/login?next=%2Fdashboard%3Ftab%3Dqueue')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/dashboard?tab=queue'))
  })

  it('goes to the landing page for a next it refuses', async () => {
    renderAt('/login?next=%2F%2Fevil.example')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/'))
  })
})
