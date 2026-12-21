/**
 * User certificates: the list shows the answer to its latest request; a slower earlier one
 * (the list asked on opening) never replaces the search typed meanwhile, nor its error.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, act, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

// `t` keeps its identity across renders, like the real hook: the page loaders
// list it in their dependencies.
// Stable across renders: t and showError are loader dependencies, a fresh one reloads in a loop
const stable = vi.hoisted(() => ({
  mobile: false,
  notify: {
    showSuccess: () => {}, showError: vi.fn(), showInfo: () => {}, showWarning: () => {},
    showConfirm: () => Promise.resolve(false),
  },
}))

vi.mock('react-i18next', () => {
  const translation = {
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  }
  return {
    useTranslation: () => translation,
    Trans: ({ children }) => children,
    initReactI18next: { type: '3rdParty', init: () => {} },
  }
})

vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({
    isMobile: stable.mobile, isTablet: false, isDesktop: true, isTouch: false, isLargeScreen: true,
    screenWidth: 1280, sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
}))

vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: stable.mobile }) }))

vi.mock('../../contexts/InspectorContext', () => ({
  useInspector: () => ({ openEntity: vi.fn(), closeWindow: vi.fn(), windows: [] }),
}))

vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: actual.usePersistedState,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true,
    }),
  }
})

const getAll = vi.fn()
vi.mock('../../services', () => ({
  userCertificatesService: {
    getAll: (...a) => getAll(...a),
    getStats: vi.fn().mockResolvedValue({ data: { total: 1, valid: 1, expiring: 0, expired: 0, revoked: 0 } }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    export: vi.fn(),
    revoke: vi.fn(),
    delete: vi.fn(),
  },
}))

import UserCertificatesPage from '../UserCertificatesPage'

const row = (id, name) => ({ id, name, common_name: name, subject: `CN=${name}`, status: 'valid', valid_to: new Date(Date.now() + 864e5).toISOString() })
const answer = (name) => ({ data: { items: [row(1, name)], total: 1 } })

describe('user certificates: stale answers', () => {
  let calls
  beforeEach(() => {
    window.localStorage.clear()
    stable.notify.showError.mockClear()
    calls = []
    getAll.mockReset()
    getAll.mockImplementation(() => new Promise((resolve, reject) => calls.push({ resolve, reject })))
  })
  const typeSearch = () => {
    render(<MemoryRouter><UserCertificatesPage /></MemoryRouter>)
    fireEvent.change(document.getElementById('user-certs-search'), { target: { value: 'wanted' } })
  }

  it('keeps the search results when the opening list arrives after them', async () => {
    typeSearch()
    expect(calls.length).toBeGreaterThanOrEqual(2)
    const [first, last] = [calls[0], calls.at(-1)]
    await act(async () => last.resolve(answer('wanted-cert')))
    await act(async () => first.resolve(answer('other-cert')))
    expect(screen.getAllByText('wanted-cert').length).toBeGreaterThan(0)
    expect(screen.queryByText('other-cert')).not.toBeInTheDocument()
  })

  it('shows no error from an earlier request that fails after the latest', async () => {
    typeSearch()
    const [first, last] = [calls[0], calls.at(-1)]
    await act(async () => last.resolve(answer('wanted-cert')))
    await act(async () => first.reject(new Error('slow and failed')))
    expect(stable.notify.showError).not.toHaveBeenCalled()
    expect(screen.getAllByText('wanted-cert').length).toBeGreaterThan(0)
  })

  it('stays loading while the latest request is in flight, whatever an earlier one does', async () => {
    typeSearch()
    await act(async () => calls[0].resolve(answer('other-cert')))
    expect(screen.getByText('table.loadingRows')).toBeInTheDocument()
    expect(screen.queryByText('other-cert')).not.toBeInTheDocument()
  })
})
