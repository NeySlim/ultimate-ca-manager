/**
 * An account holding write:certificates on some CAs only (#464): the CSR signing dialog asks for
 * the CAs where it may issue and lists those of its scope; Import shows on a write:csrs held on
 * some CAs.
 */
import { describe, it, expect, vi, beforeEach, beforeAll } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

beforeAll(() => {
  global.ResizeObserver = global.ResizeObserver || class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Element.prototype.hasPointerCapture = Element.prototype.hasPointerCapture || (() => false)
  Element.prototype.setPointerCapture = Element.prototype.setPointerCapture || (() => {})
  Element.prototype.releasePointerCapture = Element.prototype.releasePointerCapture || (() => {})
  Element.prototype.scrollIntoView = Element.prototype.scrollIntoView || (() => {})
})

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (key === 'cas.level.option' ? opts.name : opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

let mockIsMobile = false
const openEntity = vi.fn()
const showWarning = vi.fn()
const showError = vi.fn()
const navigate = vi.fn()

vi.mock('react-router', async () => {
  const actual = await vi.importActual('react-router')
  // The page's own moves are observed; the dock's URL writes (a location object, a step back) go through
  return { ...actual, useNavigate: () => { const real = actual.useNavigate(); return (to, o) => (typeof to === 'string' ? navigate(to, o) : real(to, o)) } }
})

vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: vi.fn(), showError, showInfo: vi.fn(), showWarning,
    showConfirm: vi.fn().mockResolvedValue(false), showPrompt: vi.fn().mockResolvedValue(null),
  }),
  useMobile: () => ({
    isMobile: mockIsMobile, isTablet: false, isDesktop: !mockIsMobile, isTouch: false,
    isLargeScreen: !mockIsMobile, screenWidth: mockIsMobile ? 375 : 1440,
    sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
  useInspector: () => ({
    openEntity, closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
}))

vi.mock('../../contexts/MobileContext', () => ({
  useMobile: () => ({
    isMobile: mockIsMobile, isTablet: false, isDesktop: !mockIsMobile, isTouch: false,
    isLargeScreen: !mockIsMobile, screenWidth: mockIsMobile ? 375 : 1440,
    sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
}))

const auth = vi.hoisted(() => ({ value: {} }))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => auth.value }))
vi.mock('../../hooks', async () => {
  const common = await vi.importActual('../../hooks/useCommon')
  const permission = await vi.importActual('../../hooks/usePermission')
  return { useModals: common.useModals, usePermission: permission.usePermission }
})

const getAll = vi.fn()
const getById = vi.fn()
const casGetAll = vi.fn()

vi.mock('../../services', () => ({
  csrsService: {
    getAll: (...a) => getAll(...a),
    getHistory: vi.fn().mockResolvedValue({ data: [] }),
    getById: (...a) => getById(...a),
    upload: vi.fn(), create: vi.fn(), sign: vi.fn(), delete: vi.fn(), download: vi.fn(), downloadKey: vi.fn(), uploadKey: vi.fn(),
  },
  casService: { getAll: (...a) => casGetAll(...a) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  mscaService: {
    getEnabled: vi.fn().mockResolvedValue({ data: [] }),
    getTemplates: vi.fn().mockResolvedValue({ data: [] }),
    signCSR: vi.fn(),
    getPendingRequests: vi.fn().mockResolvedValue({ data: [] }),
  },
  ekuService: { getKnown: vi.fn().mockResolvedValue({ data: { ekus: [] } }) },
}))

import CSRsPage from '../CSRsPage'
import { openRow } from '../../test/atelierRows'
import { apiContract } from '../../test/apiContract'

const SESSION = apiContract('auth_verify_scoped')
const PENDING_CSR = { id: 11, common_name: 'pending.example.com', cn: 'pending.example.com', has_private_key: false }
const CAS = [3, 5, 9].map((id) => ({ id, refid: `r${id}`, descr: `CA ${id}`, has_private_key: true }))

describe('CSRsPage of an account limited to some CAs', () => {
  beforeEach(() => {
    getAll.mockReset().mockResolvedValue({ data: [PENDING_CSR] })
    getById.mockReset().mockResolvedValue({ data: { ...PENDING_CSR } })
    // A server that would not filter: the dialog still lists the scope's CAs only
    casGetAll.mockReset().mockResolvedValue({ data: CAS })
    auth.value = { permissions: SESSION.permissions, caScopes: { ...SESSION.ca_scopes, 'write:csrs': [3] } }
  })

  it('signs on the CAs of its write:certificates scope only', async () => {
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    await waitFor(() => expect(getAll).toHaveBeenCalled())
    // Import opens Smart Import, whose routes are global: none for a limited account
    expect(screen.queryByRole('button', { name: 'common.import' })).toBeNull()
    await openRow('pending.example.com')
    fireEvent.click(await screen.findByText('csrs.sign'))
    const field = (await screen.findByLabelText('common.certificateAuthority')).closest('.field')
    await waitFor(() => expect(within(field).getAllByRole('option').filter((o) => o.value !== '').map((o) => o.textContent)).toEqual(['CA 3']))
    expect(casGetAll).toHaveBeenCalledWith({ for: 'write:certificates' })
  })

  it('recalls under the signing validity in days its duration and end (#477)', async () => {
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    await openRow('pending.example.com')
    fireEvent.click(await screen.findByText('csrs.sign'))
    const input = await screen.findByLabelText('csrs.validityPeriod')
    const hint = within(input.closest('.field')).getByTestId('validity-hint')
    expect(hint.textContent).toBe('common.validityDaysHint')
    expect(input.getAttribute('aria-describedby').split(' ')).toContain(hint.id)
    fireEvent.change(input, { target: { value: '' } })
    expect(within(input.closest('.field')).queryByTestId('validity-hint')).toBeNull()
    expect(input.getAttribute('aria-describedby') || '').not.toContain(hint.id)
  })

  it('read:private_keys on some CAs offers the key of an own pending request, the server judging it', async () => {
    const keyed = { ...PENDING_CSR, has_private_key: true }
    getAll.mockReset().mockResolvedValue({ data: [keyed] })
    getById.mockReset().mockResolvedValue({ data: keyed })
    auth.value = { permissions: SESSION.permissions, caScopes: { ...SESSION.ca_scopes, 'read:csrs': [3], 'write:csrs': [3], 'read:private_keys': [3] } }
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    await openRow('pending.example.com')
    fireEvent.click(await screen.findByRole('button', { name: 'csrs.module.moreActions' }))
    expect(await screen.findByRole('menuitem', { name: /csrs\.downloadKey/ })).toBeInTheDocument()
  })

  it('without read:private_keys on any CA, no key download', async () => {
    const keyed = { ...PENDING_CSR, has_private_key: true }
    getAll.mockReset().mockResolvedValue({ data: [keyed] })
    getById.mockReset().mockResolvedValue({ data: keyed })
    auth.value = { permissions: SESSION.permissions, caScopes: { ...SESSION.ca_scopes, 'read:csrs': [3], 'write:csrs': [3] } }
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    await openRow('pending.example.com')
    fireEvent.click(await screen.findByRole('button', { name: 'csrs.module.moreActions' }))
    await screen.findByRole('menuitem', { name: /csrs\.rekey/ })
    expect(screen.queryByRole('menuitem', { name: /csrs\.downloadKey/ })).toBeNull()
  })

  it('an account signing on every CA reads the whole list', async () => {
    auth.value = { permissions: ['read:cas', 'read:csrs', 'write:csrs', 'read:certificates', 'write:certificates'], caScopes: {} }
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    await waitFor(() => expect(casGetAll).toHaveBeenCalledWith())
    expect(screen.getAllByRole('button', { name: 'common.import' }).length).toBeGreaterThan(0)
  })

  it('the empty pending list offers Import to an account reading and writing certificates on every CA only', async () => {
    getAll.mockReset().mockResolvedValue({ data: [] })
    const { unmount } = render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    expect(await screen.findByText('csrs.module.emptyTitle')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /csrs\.importCSR/ })).toBeNull()
    unmount()
    auth.value = { permissions: ['read:cas', 'read:csrs', 'write:csrs', 'read:certificates', 'write:certificates'], caScopes: {} }
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    expect(await screen.findByRole('button', { name: /csrs\.importCSR/ })).toBeInTheDocument()
  })

  it('a CA list the server refuses is no error: the page loads, the dialog offers no CA', async () => {
    showError.mockReset()
    casGetAll.mockReset().mockRejectedValue(Object.assign(new Error('Forbidden'), { status: 403 }))
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    await waitFor(() => expect(casGetAll).toHaveBeenCalled())
    await openRow('pending.example.com')
    expect(showError).not.toHaveBeenCalled()
  })

  it('write:certificates on every CA without read:cas asks for the CAs it may sign on', async () => {
    auth.value = { permissions: ['read:csrs', 'write:csrs', 'read:certificates', 'write:certificates'], caScopes: { 'read:cas': [] } }
    render(<MemoryRouter initialEntries={['/csrs']}><CSRsPage /></MemoryRouter>)
    await waitFor(() => expect(casGetAll).toHaveBeenCalledWith({ for: 'write:certificates' }))
  })
})
