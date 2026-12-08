/**
 * Accounts and groups with the CA scope (#464): the « No access » role in the list, the filter and
 * the form, with its warning when nothing else grants a permission; a group's permissions in three
 * states and its CAs, created and read; an account's permissions held on some CAs only, named.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { apiContract } from '../../test/apiContract.js'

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
      data: ['read:certificates', 'write:certificates', 'read:templates'], meta: { scopable: ['read:certificates', 'write:certificates'] },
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

const ME = { id: 1, username: 'admin', email: 'admin@example.com', role: 'admin', active: true, sso_identities: [] }
const NOBODY = { id: 2, username: 'nobody', email: 'n@example.com', role: 'none', active: true, sso_identities: [] }
const DESK = { id: 4, username: 'desk', email: 'd@example.com', role: 'none', custom_role_id: 12, custom_role_name: 'Scoped desk 3', active: true, sso_identities: [] }
const SCOPED_GROUP = apiContract('groups_detail_scoped')

const page = (route = '/users') => render(<MemoryRouter initialEntries={[route]}><UsersGroupsPage /></MemoryRouter>)
const dockOf = (container) => container.querySelector('aside#inspector')
const box = (action, resource) => `groups.grant {"action":"groups.actions.${action}","resource":"rbac.categories.${resource}"}`
const limit = (action, resource) => `rbac.scope.limit {"action":"groups.actions.${action}","resource":"rbac.categories.${resource}"}`

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  m.getAll.mockResolvedValue({ data: [ME, NOBODY, DESK] })
  m.roles = [{ id: 12, name: 'Scoped desk 3', is_system: false }]
  m.groups = [{ ...SCOPED_GROUP, member_count: 0 }]
  m.effective.mockResolvedValue({ data: [], meta: {} })
  m.groupById.mockResolvedValue({ data: SCOPED_GROUP })
  m.create.mockResolvedValue({})
  m.update.mockResolvedValue({})
})

describe('the No access role', () => {
  it('names the role in the list and offers it in the role filter', async () => {
    page()
    const row = (await screen.findByRole('button', { name: 'nobody' })).closest('tr')
    expect(row.textContent).toContain('common.noAccess')
    const filter = screen.getByRole('combobox', { name: 'users.filterByRole' })
    expect(within(filter).getByRole('option', { name: 'common.noAccess' })).toHaveValue('none')
  })

  it('the account form offers it, and warns until a custom role is chosen', async () => {
    page()
    await screen.findByRole('button', { name: 'nobody' })
    fireEvent.click(screen.getByRole('button', { name: 'users.createUser' }))
    const dialog = await waitFor(() => { const d = document.querySelector('dialog'); expect(d).toBeTruthy(); return d })
    const role = within(dialog).getByLabelText('common.role')
    expect(within(role).getByRole('option', { name: 'common.noAccess' })).toHaveValue('none')
    expect(within(dialog).queryByText('users.noAccessHint')).toBeNull()
    fireEvent.change(role, { target: { value: 'none' } })
    expect(within(dialog).getByText('users.noAccessHint')).toBeInTheDocument()
    fireEvent.change(await within(dialog).findByLabelText('rbac.customRole'), { target: { value: '12' } })
    expect(within(dialog).queryByText('users.noAccessHint')).toBeNull()
  })

  it('an account no custom role nor group grants anything is flagged in its profile', async () => {
    const { container } = page()
    fireEvent.click(await screen.findByRole('button', { name: 'nobody' }))
    expect(await within(dockOf(container)).findByText('users.noAccessWarning')).toBeInTheDocument()
    expect(m.effective).toHaveBeenCalledWith(2)
  })

  it('no warning once a group grants a permission on some CAs', async () => {
    m.effective.mockResolvedValue(apiContract('rbac_effective_permissions'))
    m.effective.mockResolvedValueOnce({ data: [], meta: { ca_scopes: { 'read:certificates': [3] } } })
    const { container } = page()
    fireEvent.click(await screen.findByRole('button', { name: 'nobody' }))
    await waitFor(() => expect(m.effective).toHaveBeenCalledWith(2))
    await screen.findAllByText('common.noAccess')
    expect(within(dockOf(container)).queryByText('users.noAccessWarning')).toBeNull()
  })
})

describe('an account\'s permissions held on some CAs', () => {
  it('flags them apart and names their CAs', async () => {
    m.effective.mockResolvedValue(apiContract('rbac_effective_permissions'))
    const { container } = page()
    fireEvent.click(await screen.findByRole('button', { name: 'desk' }))
    fireEvent.click(within(dockOf(container)).getByRole('tab', { name: 'users.tabs.permissions' }))
    const table = await within(dockOf(container)).findByRole('table', { name: 'users.tabs.permissions' })
    const certs = within(table).getByRole('rowheader', { name: 'rbac.categories.certificates' }).closest('tr')
    const cells = [...certs.querySelectorAll('td')]
    expect(cells[0].textContent).toContain('rbac.scope.selectedCas')
    expect(cells[1].textContent).toBe('users.notAllowed')
    const scope = await within(dockOf(container)).findByTestId('user-ca-scope')
    // The CA names arrive after the scope line itself
    await waitFor(() => expect(scope.textContent).toContain('Root A'))
    expect(scope.textContent).toContain('Issuing A')
    expect(scope.textContent).not.toContain('Root B')
  })
})

describe('a group\'s CA scope', () => {
  it('reads its permissions in three states and lists its CAs', async () => {
    const { container } = page('/users?tab=groups')
    fireEvent.click(await screen.findByRole('button', { name: SCOPED_GROUP.name }))
    fireEvent.click(within(dockOf(container)).getByRole('tab', { name: 'groups.permissions' }))
    const table = await within(dockOf(container)).findByRole('table', { name: 'groups.permissions' })
    const certs = within(table).getByRole('rowheader', { name: 'rbac.categories.certificates' }).closest('tr')
    expect([...certs.querySelectorAll('td')][0].textContent).toContain('rbac.scope.selectedCas')
    fireEvent.click(within(dockOf(container)).getByRole('tab', { name: 'rbac.scope.title' }))
    const scope = await within(dockOf(container)).findByTestId('group-ca-scope')
    expect(scope.textContent).toContain('Root A')
    expect(scope.textContent).not.toContain('Root B')
  })

  it('the group dialog limits a permission to the CAs it checks, and creates the group with them', async () => {
    m.groups = []
    page('/users?tab=groups')
    fireEvent.click(await screen.findByRole('button', { name: 'groups.createGroup' }))
    const dialog = await waitFor(() => { const d = document.querySelector('dialog'); expect(d).toBeTruthy(); return d })
    await within(dialog).findByRole('table', { name: 'groups.permissions' })
    fireEvent.change(within(dialog).getByLabelText('groups.groupName'), { target: { value: 'desk-a' } })
    fireEvent.click(within(dialog).getByRole('checkbox', { name: box('read', 'templates') }))
    fireEvent.click(within(dialog).getByRole('checkbox', { name: box('read', 'certificates') }))
    fireEvent.click(within(dialog).getByRole('button', { name: limit('read', 'certificates') }))
    const cas = await within(dialog).findByRole('group', { name: 'rbac.scope.casLabel' })
    fireEvent.click(within(cas).getByRole('button', { name: 'rbac.scope.addChildrenOf {"name":"Root A"}' }))
    fireEvent.click(within(cas).getByRole('checkbox', { name: 'Root A' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.create' }))
    await waitFor(() => expect(m.create).toHaveBeenCalledWith({
      name: 'desk-a', description: '', permissions: ['read:templates'], scoped_permissions: ['read:certificates'], ca_ids: [3, 5],
    }))
  })

  it('editing keeps the group\'s scope', async () => {
    const { container } = page('/users?tab=groups')
    fireEvent.click(await screen.findByRole('button', { name: SCOPED_GROUP.name }))
    fireEvent.click(within(dockOf(container)).getByRole('button', { name: 'common.edit' }))
    const dialog = await waitFor(() => { const d = document.querySelector('dialog'); expect(d).toBeTruthy(); return d })
    await within(dialog).findByRole('table', { name: 'groups.permissions' })
    expect(within(dialog).getByRole('button', { name: limit('read', 'certificates') })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(m.update).toHaveBeenCalledWith(SCOPED_GROUP.id, {
      name: SCOPED_GROUP.name, description: '', permissions: ['read:templates'], scoped_permissions: ['read:certificates'], ca_ids: [3],
    }))
  })
})
