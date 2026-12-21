/**
 * SSH certificates: a request superseded by a later one reports no failure and applies nothing.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

// Stable across renders: t and showError are loader dependencies, a fresh one reloads in a loop
const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (opts?.keyId ? `${key}:${opts.keyId}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: {
    showSuccess: () => {}, showError: vi.fn(), showInfo: () => {}, showWarning: () => {},
    showConfirm: () => Promise.resolve(false),
  },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))

vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks')
  return {
    ...actual,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true,
    }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})

const getAll = vi.fn()
const getStats = vi.fn()
const casGetAll = vi.fn()
vi.mock('../../services', () => ({
  sshCertificatesService: {
    getAll: (...a) => getAll(...a),
    getStats: (...a) => getStats(...a),
    getById: vi.fn(),
    sign: vi.fn(),
    importCertificate: vi.fn(),
  },
  sshCasService: { getAll: (...a) => casGetAll(...a) },
}))

import SSHCertificatesPage from '../SSHCertificatesPage'

describe('SSHCertificatesPage: stale answers', () => {
  let calls
  beforeEach(() => {
    stable.notify.showError.mockClear()
    calls = []
    getAll.mockReset()
    getAll.mockImplementation(() => new Promise((resolve, reject) => calls.push({ resolve, reject })))
    getStats.mockResolvedValue({ data: {} })
    casGetAll.mockResolvedValue({ data: [] })
  })

  it('reports no failure of an earlier request that fails after the latest', async () => {
    render(<MemoryRouter><SSHCertificatesPage /></MemoryRouter>)
    await waitFor(() => expect(calls).toHaveLength(1))
    fireEvent.change(document.getElementById('ssh-cert-search'), { target: { value: 'wanted' } })
    await waitFor(() => expect(calls).toHaveLength(2))
    await act(async () => calls[1].resolve({ data: [], meta: { total: 0 } }))
    await act(async () => calls[0].reject(new Error('slow and failed')))
    expect(stable.notify.showError).not.toHaveBeenCalled()
  })

  it('still reports the failure of the latest request', async () => {
    render(<MemoryRouter><SSHCertificatesPage /></MemoryRouter>)
    await waitFor(() => expect(calls).toHaveLength(1))
    await act(async () => calls[0].reject(new Error('down')))
    expect(stable.notify.showError).toHaveBeenCalledWith('down')
  })
})
