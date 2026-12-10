/** The issuing-CA list of a user's mTLS enrolment shows each CA's level (#492). */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { levelT } from '../../lib/__tests__/enLevelT'

const CAS = vi.hoisted(() => [
  { id: 1, refid: 'r', descr: 'Acme', is_root: true, type: 'root', has_private_key: true },
  { id: 2, refid: 'm', descr: 'Acme', is_root: false, type: 'intermediate', parent_id: 1, has_private_key: true },
  { id: 3, refid: 'l', descr: 'Leaf', is_root: false, type: 'intermediate', parent_id: 2, has_private_key: true },
])
const users = vi.hoisted(() => ({
  getAll: vi.fn(), delete: vi.fn(), deleteMtlsCertificate: vi.fn(), getMtlsCertificates: vi.fn(),
}))
// Stable across renders: t and the notifier are loader dependencies
const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, o) => (key.startsWith('cas.level.') ? levelT(key, o) : typeof o === 'string' ? o : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: {
    showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(),
    showConfirm: () => Promise.resolve(true), showPrompt: () => {},
  },
  ws: { muteToasts: () => {}, subscribe: () => () => {}, isConnected: false },
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useAuth: () => ({ user: { id: 999 } }),
  useMobile: () => ({
    isMobile: false, isTablet: false, isDesktop: true, isLargeScreen: true, isTouch: false,
    screenWidth: 1600, sidebarOpen: true, setSidebarOpen: vi.fn(),
  }),
}))

vi.mock('../../contexts/InspectorContext', () => ({
  useInspector: () => ({
    openEntity: vi.fn(), closeWindow: vi.fn(), windows: [],
    prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn(),
  }),
  InspectorProvider: ({ children }) => children,
}))

vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  const crud = await vi.importActual('../../hooks/useCRUDPage')
  return {
    usePersistedState: persisted.usePersistedState,
    useCRUDPage: crud.useCRUDPage,
    useWebSocket: () => stable.ws,
    usePermission: () => ({
      canWrite: () => true, canDelete: () => true, canRead: () => true,
      hasPermission: () => true, isAdmin: () => true, permissions: ['*'],
    }),
  }
})

vi.mock('../../services', () => ({
  usersService: users,
  groupsService: { getAll: () => Promise.resolve({ data: [] }) },
  rolesService: {},
  casService: { getAll: () => Promise.resolve({ data: CAS }) },
  accountService: {},
  ssoService: { getProviders: () => Promise.resolve({ data: [] }) },
}))

vi.mock('../../components/UserSecurityKeys', () => ({ default: () => null }))
vi.mock('../../components/UserApiKeys', () => ({ default: () => null }))
vi.mock('../users/UserSecuritySection', () => ({ default: () => null }))

import UsersGroupsPage from '../UsersGroupsPage'

const ALICE = { id: 5, username: 'alice', email: 'alice@example.test', role: 'viewer', active: true }

describe('Users page mTLS issuing CA levels (#492)', () => {
  beforeEach(() => {
    users.getAll.mockResolvedValue({ data: [ALICE] })
    users.getMtlsCertificates.mockResolvedValue({ data: [] })
  })

  it('labels the options with their level and the parent of a same-named CA', async () => {
    render(<MemoryRouter><UsersGroupsPage /></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'alice' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'users.mtls.title' }))
    fireEvent.click(await screen.findByRole('button', { name: 'common.add' }))
    const select = await screen.findByLabelText('account.mtlsIssuingCA')
    await waitFor(() => expect([...select.options].filter((o) => o.value).map((o) => o.textContent)).toEqual([
      'Acme (Root)', 'Acme (Intermediate, level 2, parent: Acme)', 'Leaf (Intermediate, level 3)']))
  })
})
