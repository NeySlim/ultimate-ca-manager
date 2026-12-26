/**
 * Menus, palette and routes of an account whose permissions hold on some CAs only (#464): a module
 * whose routes the server filters by CA opens for it; one the server keeps for holders on every
 * CA (discovery) stays closed, as the server would refuse it.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { apiContract } from '../../test/apiContract'

const auth = vi.hoisted(() => ({ value: {} }))
vi.mock('../../contexts', () => ({
  useAuth: () => auth.value,
  AuthProvider: ({ children }) => children,
  ThemeProvider: ({ children }) => children,
  NotificationProvider: ({ children }) => children,
  MobileProvider: ({ children }) => children,
  InspectorProvider: ({ children }) => children,
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => auth.value }))
vi.mock('../../hooks/useWebSocket', () => ({ WebSocketProvider: ({ children }) => children }))
vi.mock('../../components', async () => {
  const { Outlet } = await vi.importActual('react-router')
  return {
    AppShell: () => <Outlet />,
    ErrorBoundary: ({ children }) => children,
    LoadingSpinner: () => null,
    SessionWarning: () => null,
    ForcePasswordChange: () => null,
    ForceEnroll2FA: () => null,
    SafeModeOverlay: () => null,
  }
})
vi.mock('../../pages/OverviewPage', () => ({ default: () => <div>dashboard-page</div> }))
vi.mock('../pages', async () => {
  const actual = await vi.importActual('../pages')
  const stubs = Object.fromEntries(Object.keys(actual.pages)
    .map(id => [id, () => <div data-testid="module-page">{id}</div>]))
  return { ...actual, pages: stubs }
})

import { AppRoutes } from '../../App'
import { visibleModules, paletteCommands } from '../registry'
import { usePermission } from '../../hooks/usePermission'
import { renderHook } from '@testing-library/react'

const SCOPES = { 'read:approvals': [3], 'read:key_recovery': [3], 'read:certificates': [3], 'write:certificates': [3] }
const signedIn = (caScopes) => ({ isAuthenticated: true, loading: false, sessionChecked: true, permissions: ['read:templates'], caScopes })
const canOf = (value) => {
  auth.value = value
  return renderHook(() => usePermission()).result.current
}

describe('navigation of an account limited to some CAs', () => {
  it('approvals and key recovery are listed; discovery, held on every CA only, is not', () => {
    const ids = visibleModules(canOf(signedIn(SCOPES))).map(m => m.id)
    expect(ids).toContain('approvals')
    expect(ids).toContain('keyRecovery')
    expect(ids).not.toContain('discovery')
    expect(visibleModules(canOf(signedIn({}))).map(m => m.id)).not.toContain('approvals')
  })

  it('the palette offers to issue on a CA of the scope', () => {
    const can = canOf(signedIn(apiContract('auth_verify_scoped').ca_scopes))
    expect(paletteCommands(can).map(c => c.id)).toContain('new-cert')
    expect(paletteCommands(canOf(signedIn({}))).map(c => c.id)).not.toContain('new-cert')
  })

  it('the route of a module filtered by CA opens; one kept for every CA says it is refused', async () => {
    const Where = () => <div data-testid="where">{useLocation().pathname}</div>
    auth.value = signedIn(SCOPES)
    const first = render(<MemoryRouter initialEntries={['/approvals']}><AppRoutes /><Where /></MemoryRouter>)
    expect((await screen.findByTestId('module-page')).textContent).toBe('approvals')
    first.unmount()
    const second = render(<MemoryRouter initialEntries={['/discovery']}><AppRoutes /><Where /></MemoryRouter>)
    expect(await screen.findByTestId('forbidden-page')).toBeTruthy()
    expect(screen.queryByTestId('module-page')).toBeNull()
    second.unmount()
    auth.value = signedIn({})
    render(<MemoryRouter initialEntries={['/key-recovery']}><AppRoutes /><Where /></MemoryRouter>)
    expect(await screen.findByTestId('forbidden-page')).toBeTruthy()
    expect(screen.queryByTestId('module-page')).toBeNull()
  })
})
