/**
 * write:cas reads every CA (#504): a group holding it draws read:cas on every CA, in its dialog
 * (disabled, named as included) and in its panel, and the Scope: CA parts leave it out. The draft
 * keeps the group's own read:cas limit until the server stores it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const m = vi.hoisted(() => ({
  getAll: vi.fn(), effective: vi.fn(), groupById: vi.fn(), create: vi.fn(), update: vi.fn(), roles: [], groups: [],
}))
const stable = vi.hoisted(() => ({
  i18n: { t: (k, o) => (o ? `${k} ${JSON.stringify(o)}` : k), i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} } },
  notify: { showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() },
}))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false }),
  useAuth: () => ({ user: { id: 1 } }),
}))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  const crud = await vi.importActual('../../hooks/useCRUDPage')
  return {
    usePersistedState: persisted.usePersistedState,
    useCRUDPage: crud.useCRUDPage,
    useWebSocket: () => ({ muteToasts: () => {} }),
    usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
  }
})
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
const CAS = [
  { id: 3, refid: 'r3', descr: 'Root A', parent_id: null },
  { id: 5, refid: 'r5', descr: 'Issuing A', parent_id: 3 },
  { id: 9, refid: 'r9', descr: 'Root B', parent_id: null },
]
vi.mock('../../services', () => ({
  usersService: {
    getAll: (...a) => m.getAll(...a), update: (...a) => m.update(...a), getApiKeys: () => Promise.resolve({ data: [] }),
    getSecurityKeys: () => Promise.resolve({ data: [] }), getMtlsCertificates: () => Promise.resolve({ data: [] }),
  },
  groupsService: {
    getAll: () => Promise.resolve({ data: m.groups }),
    getById: (...a) => m.groupById(...a), create: (...a) => m.create(...a), update: (...a) => m.update(...a),
    getAvailablePermissions: () => Promise.resolve({
      data: ['read:cas', 'write:cas', 'read:certificates'], meta: { scopable: ['read:cas', 'read:certificates'] },
    }),
  },
  rolesService: {
    listRoles: () => Promise.resolve({ data: m.roles }),
    getEffectivePermissions: (...a) => m.effective(...a),
    listPermissions: () => Promise.resolve({ data: ['read:certificates', 'write:certificates', 'read:templates'] }),
  },
  casService: { getAll: () => Promise.resolve({ data: CAS }) },
  accountService: {},
  ssoService: { getProviders: () => Promise.resolve({ data: [] }) },
}))

import UsersGroupsPage from '../UsersGroupsPage'

const GROUP = { id: 70, name: 'ca-writers', description: '', permissions: ['write:cas'], scoped_permissions: ['read:cas'],
  ca_ids: [], member_count: 0, members: [] }
const page = (route = '/users?tab=groups') => render(<MemoryRouter initialEntries={[route]}><UsersGroupsPage /></MemoryRouter>)
const dockOf = (container) => container.querySelector('aside#inspector')
const box = (action) => `groups.grant {"action":"groups.actions.${action}","resource":"rbac.categories.certificateAuthorities"}`
const limit = (action) => `rbac.scope.limit {"action":"groups.actions.${action}","resource":"rbac.categories.certificateAuthorities"}`
const INCLUDED = 'rbac.scope.includedIn'

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  m.getAll.mockResolvedValue({ data: [] })
  m.roles = []
  m.groups = [GROUP]
  m.effective.mockResolvedValue({ data: [], meta: {} })
  m.groupById.mockResolvedValue({ data: GROUP })
  m.update.mockResolvedValue({})
})

async function editDialog() {
  const { container } = page()
  fireEvent.click(await screen.findByRole('button', { name: GROUP.name }))
  fireEvent.click(within(dockOf(container)).getByRole('button', { name: 'common.edit' }))
  const dialog = await waitFor(() => { const d = document.querySelector('dialog'); expect(d).toBeTruthy(); return d })
  await within(dialog).findByRole('table', { name: 'groups.permissions' })
  return dialog
}

describe('a group holding write:cas', () => {
  it('its panel draws read:cas on every CA and limits nothing', async () => {
    const { container } = page()
    fireEvent.click(await screen.findByRole('button', { name: GROUP.name }))
    fireEvent.click(within(dockOf(container)).getByRole('tab', { name: 'groups.permissions' }))
    const table = await within(dockOf(container)).findByRole('table', { name: 'groups.permissions' })
    const cas = within(table).getByRole('rowheader', { name: 'rbac.categories.certificateAuthorities' }).closest('tr')
    const read = [...cas.querySelectorAll('td')][0].textContent
    expect(read).toContain('users.allowed')
    expect(read).not.toContain('rbac.scope.selectedCas')
    fireEvent.click(within(dockOf(container)).getByRole('tab', { name: 'rbac.scope.title' }))
    const dock = dockOf(container)
    expect(within(dock).getByText('rbac.scope.noneLimited')).toBeInTheDocument()
    expect(within(dock).queryByText('rbac.scope.noCa')).toBeNull()
    expect(within(dock).queryByTestId('group-ca-scope')?.textContent || '').not.toContain('rbac.categories.certificateAuthorities')
  })

  it('its dialog draws read:cas included, disabled, with no warning that no CA is chosen', async () => {
    const dialog = await editDialog()
    const read = within(dialog).getByRole('checkbox', { name: box('read') })
    expect(read).toBeChecked()
    expect(read).toBeDisabled()
    expect(read).toHaveAttribute('title', expect.stringContaining(INCLUDED))
    expect(read.closest('td').querySelector('.sr-only')).toHaveTextContent(INCLUDED)
    expect(within(dialog).getByRole('button', { name: limit('read') })).toHaveAttribute('aria-pressed', 'false')
    expect(within(dialog).queryByText('rbac.scope.noCa')).toBeNull()
  })

  it('unchecking write:cas in the dialog gives the group\'s read:cas limit back, and Save sends the draft', async () => {
    const dialog = await editDialog()
    fireEvent.click(within(dialog).getByRole('checkbox', { name: box('write') }))
    const read = within(dialog).getByRole('checkbox', { name: box('read') })
    expect(read).not.toBeDisabled()
    expect(within(dialog).getByRole('button', { name: limit('read') })).toHaveAttribute('aria-pressed', 'true')
    expect(within(dialog).getByText('rbac.scope.noCa')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('checkbox', { name: box('write') }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(GROUP.id, {
      name: GROUP.name, description: '', permissions: ['write:cas'], scoped_permissions: ['read:cas'], ca_ids: [],
    }))
  })
})
