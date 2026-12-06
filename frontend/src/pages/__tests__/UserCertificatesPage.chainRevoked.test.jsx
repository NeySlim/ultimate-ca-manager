/** User certificates under a revoked CA (#479): the row carries the mark, a tab lists them. */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

// `t` keeps its identity across renders, like the real hook: the page loaders
// list it in their dependencies.
// Stable across renders: t and showError are loader dependencies, a fresh one reloads in a loop
const stable = vi.hoisted(() => ({
  mobile: false,
  notify: {
    showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {},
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
    getStats: vi.fn().mockResolvedValue({ data: { total: 2, valid: 1, expiring: 0, expired: 0, revoked: 0, chain_revoked: 1 } }),
    getById: vi.fn().mockResolvedValue({ data: {} }),
    export: vi.fn(),
    revoke: vi.fn(),
    delete: vi.fn(),
  },
}))

import UserCertificatesPage from '../UserCertificatesPage'

const later = new Date(Date.now() + 90 * 864e5).toISOString()
const rows = [
  { id: 1, name: 'bravo', common_name: 'bravo', subject: 'CN=bravo', status: 'valid', valid_to: later,
    chain_status: { status: 'revoked', revoked_ca: { id: 3, refid: 'r', name: 'Sub', revoked_at: null, revoke_reason: 'cACompromise' } } },
  { id: 2, name: 'alpha', common_name: 'alpha', subject: 'CN=alpha', status: 'valid', valid_to: later, chain_status: null },
]

describe('user certificates under a revoked CA', () => {
  it('marks the row and offers a tab that asks for them', async () => {
    getAll.mockResolvedValue({ data: { items: rows, total: 2 } })
    render(<MemoryRouter><UserCertificatesPage /></MemoryRouter>)
    await screen.findAllByText('bravo')
    expect(document.querySelectorAll('[data-testid="chain-revoked-mark"]')).toHaveLength(1)
    fireEvent.click(screen.getByText('certificates.views.chainRevoked'))
    await waitFor(() => expect(getAll.mock.calls.at(-1)[0]).toMatchObject({ status: ['chain_revoked'] }))
  })
})
