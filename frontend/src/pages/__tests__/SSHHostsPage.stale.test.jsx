/**
 * SSH hosts: a request superseded by a later one reports no failure and applies nothing.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, waitFor, fireEvent, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const authState = vi.hoisted(() => ({ permissions: [] }))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, o) => (o && o.action ? `${o.action} ${o.name}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(),
  showConfirm: vi.fn(() => Promise.resolve(true)),
}))

vi.mock('../../contexts', () => ({
  useNotification: () => notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ permissions: authState.permissions }),
}))

const svc = vi.hoisted(() => ({
  getAll: vi.fn(), getTokens: vi.fn(), revoke: vi.fn(), setAutoRenew: vi.fn(), createToken: vi.fn(), revokeToken: vi.fn(), cas: vi.fn(),
}))
vi.mock('../../services', () => ({
  sshHostsService: {
    getAll: (...a) => svc.getAll(...a), getTokens: (...a) => svc.getTokens(...a), revoke: (...a) => svc.revoke(...a),
    setAutoRenew: (...a) => svc.setAutoRenew(...a), createToken: (...a) => svc.createToken(...a), revokeToken: (...a) => svc.revokeToken(...a),
  },
  sshCasService: { getAll: (...a) => svc.cas(...a) },
}))

import SSHHostsPage from '../SSHHostsPage'

describe('SSHHostsPage: stale answers', () => {
  let calls
  beforeEach(() => {
    vi.clearAllMocks()
    authState.permissions = ['*']
    calls = []
    svc.getAll.mockReset()
    svc.getAll.mockImplementation(() => new Promise((resolve, reject) => calls.push({ resolve, reject })))
    svc.getTokens.mockResolvedValue({ data: [] })
    svc.cas.mockResolvedValue({ data: [] })
  })
  const open = () => render(<MemoryRouter initialEntries={['/ssh/hosts']}><SSHHostsPage /></MemoryRouter>)

  it('reports no failure of an earlier request that fails after the latest', async () => {
    open()
    await waitFor(() => expect(calls).toHaveLength(1))
    fireEvent.change(document.getElementById('ssh-host-search'), { target: { value: 'wanted' } })
    await waitFor(() => expect(calls).toHaveLength(2))
    await act(async () => calls[1].resolve({ data: [], meta: { total: 0 } }))
    await act(async () => calls[0].reject(new Error('slow and failed')))
    expect(notify.showError).not.toHaveBeenCalled()
  })

  it('still reports the failure of the latest request', async () => {
    open()
    await waitFor(() => expect(calls).toHaveLength(1))
    await act(async () => calls[0].reject(new Error('down')))
    expect(notify.showError).toHaveBeenCalledWith('down')
  })
})
