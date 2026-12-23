/**
 * The role editor and the CA scope (#464): a permission the server lets a role limit is granted on
 * every CA or on the CAs of the role's « Scope: CA » section only; the section lists the CAs by
 * root, adds a CA's child CAs on demand, and Save sends scoped_permissions and ca_ids. The seeded
 * « No access » role is named and described as the other system roles.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { apiContract } from '../../test/apiContract'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : opts ? `${key} ${JSON.stringify(opts)}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))
vi.mock('../../hooks', async () => {
  const modals = await vi.importActual('../../hooks/useCommon')
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    useModals: modals.useModals,
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
  }
})

const m = vi.hoisted(() => ({ updateRole: vi.fn(), roles: [] }))
// The CAs: root 3 with the intermediate 5 and its issuing CA 6; root 9 alone
const CAS = [
  { id: 3, refid: 'r3', descr: 'Root A', parent_id: null },
  { id: 5, refid: 'r5', descr: 'Intermediate A', parent_id: 3 },
  { id: 6, refid: 'r6', descr: 'Issuing A', parent_id: 5 },
  { id: 9, refid: 'r9', descr: 'Root B', parent_id: null },
]
vi.mock('../../services', () => ({
  rolesService: {
    listRoles: () => Promise.resolve({ data: m.roles }),
    listPermissions: () => Promise.resolve({
      data: ['read:certificates', 'write:certificates', 'read:templates', 'read:audit'],
      meta: { scopable: ['read:certificates', 'write:certificates'] },
    }),
    updateRole: (...a) => m.updateRole(...a),
  },
  casService: { getAll: () => Promise.resolve({ data: CAS }) },
}))

import RBACPage from '../RBACPage'

const ROLE = apiContract('rbac_roles_detail')
const NONE_ROLE = { id: 6, name: 'No access', description: 'x', is_system: true, permissions: [], all_permissions: [],
  scoped_permissions: [], ca_ids: [], user_count: 0 }
const box = (action, resource) => `groups.grant {"action":"groups.actions.${action}","resource":"rbac.categories.${resource}"}`
const limit = (action, resource) => `rbac.scope.limit {"action":"groups.actions.${action}","resource":"rbac.categories.${resource}"}`

async function openRole(name, tab) {
  render(<MemoryRouter><RBACPage /></MemoryRouter>)
  fireEvent.click((await screen.findAllByText(name))[0])
  if (tab) fireEvent.click(await screen.findByRole('tab', { name: tab }))
}

beforeEach(() => {
  m.updateRole.mockReset().mockResolvedValue({ data: {} })
  m.roles = [ROLE, NONE_ROLE]
})

describe('the CA scope of a custom role', () => {
  it('draws each limitable permission in three states', async () => {
    await openRole(ROLE.name, 'common.permissions')
    // read:certificates and write:certificates on the role's CAs only, read:templates on every CA
    expect(screen.getByRole('checkbox', { name: box('read', 'certificates') })).toBeChecked()
    expect(screen.getByRole('button', { name: limit('read', 'certificates') })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: limit('write', 'certificates') })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('checkbox', { name: box('read', 'templates') })).toBeChecked()
    // a permission the server never limits has no such button
    expect(screen.queryByRole('button', { name: limit('read', 'templates') })).toBeNull()
    expect(screen.getByText('rbac.scope.globalNote')).toBeInTheDocument()
  })

  it('a permission moved to every CA, then dropped: Save sends both lists', async () => {
    await openRole(ROLE.name, 'common.permissions')
    const save = screen.getByText('common.saveChanges').closest('button')
    expect(save).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: limit('write', 'certificates') }))
    expect(screen.getByRole('button', { name: limit('write', 'certificates') })).toHaveAttribute('aria-pressed', 'false')
    expect(save).not.toBeDisabled()
    fireEvent.click(save)
    await waitFor(() => expect(m.updateRole).toHaveBeenCalledTimes(1))
    const sent = m.updateRole.mock.calls[0][1]
    expect([...sent.permissions].sort()).toEqual(['read:templates', 'write:certificates'])
    expect(sent.scoped_permissions).toEqual(['read:certificates'])
    expect(sent.ca_ids).toEqual([3, 5])
  })

  it('a permission granted on every CA is limited to the role\'s CAs by its CAs button', async () => {
    m.roles = [{ ...ROLE, permissions: ['read:templates', 'read:certificates'], scoped_permissions: [] }, NONE_ROLE]
    await openRole(ROLE.name, 'common.permissions')
    // not granted: nothing to limit yet
    expect(screen.getByRole('button', { name: limit('write', 'certificates') })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: limit('read', 'certificates') }))
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    const sent = m.updateRole.mock.calls[0][1]
    expect(sent.permissions).toEqual(['read:templates'])
    expect(sent.scoped_permissions).toEqual(['read:certificates'])
  })

  // The server's all_permissions holds the role's own global permissions: they are no inherited right
  const SAVED_GLOBAL = { ...ROLE, permissions: ['read:templates', 'read:certificates'], all_permissions: ['read:templates', 'read:certificates'], scoped_permissions: [] }

  it('an own global permission already saved is limited by its CAs button', async () => {
    m.roles = [SAVED_GLOBAL, NONE_ROLE]
    await openRole(ROLE.name, 'common.permissions')
    const button = screen.getByRole('button', { name: limit('read', 'certificates') })
    fireEvent.click(button)
    expect(screen.getByRole('button', { name: limit('read', 'certificates') })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('checkbox', { name: box('read', 'certificates') })).not.toBeDisabled()
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    const sent = m.updateRole.mock.calls[0][1]
    expect(sent.permissions).toEqual(['read:templates'])
    expect(sent.scoped_permissions).toEqual(['read:certificates'])
  })

  it('an own global permission already saved is unchecked', async () => {
    m.roles = [SAVED_GLOBAL, NONE_ROLE]
    await openRole(ROLE.name, 'common.permissions')
    fireEvent.click(screen.getByRole('checkbox', { name: box('read', 'certificates') }))
    const read = screen.getByRole('checkbox', { name: box('read', 'certificates') })
    expect(read).not.toBeChecked()
    expect(read).not.toBeDisabled()
    expect(screen.getByRole('checkbox', { name: 'rbac.allOf {"name":"rbac.categories.certificates"}' })).not.toBeChecked()
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    const sent = m.updateRole.mock.calls[0][1]
    expect(sent.permissions).toEqual(['read:templates'])
    expect(sent.scoped_permissions).toEqual([])
  })

  it('unchecking a limited permission removes it from both lists', async () => {
    await openRole(ROLE.name, 'common.permissions')
    fireEvent.click(screen.getByRole('checkbox', { name: box('read', 'certificates') }))
    expect(screen.queryByRole('button', { name: limit('read', 'certificates') })).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    const sent = m.updateRole.mock.calls[0][1]
    expect(sent.scoped_permissions).toEqual(['write:certificates'])
    expect(sent.permissions).toEqual(['read:templates'])
  })

  it('the Scope: CA section lists the CAs by root, adds child CAs, and Save sends ca_ids', async () => {
    await openRole(ROLE.name, 'rbac.scope.title')
    const list = await screen.findByRole('group', { name: 'rbac.scope.casLabel' })
    const boxes = within(list).getAllByRole('checkbox')
    expect(boxes.map((b) => b.getAttribute('aria-label') || b.closest('label').textContent)).toEqual(['Root A', 'Intermediate A', 'Issuing A', 'Root B'])
    expect(boxes.map((b) => b.checked)).toEqual([true, true, false, false])
    const save = screen.getByText('common.saveChanges').closest('button')
    expect(save).toBeDisabled()
    // Intermediate A's child CAs: Issuing A
    fireEvent.click(within(list).getByRole('button', { name: 'rbac.scope.addChildrenOf {"name":"Intermediate A"}' }))
    expect(within(list).getAllByRole('checkbox').map((b) => b.checked)).toEqual([true, true, true, false])
    fireEvent.click(within(list).getByRole('checkbox', { name: 'Root B' }))
    fireEvent.click(within(list).getByRole('checkbox', { name: 'Root A' }))
    expect(save).not.toBeDisabled()
    fireEvent.click(save)
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    expect(m.updateRole.mock.calls[0][1].ca_ids).toEqual([5, 6, 9])
    expect(m.updateRole.mock.calls[0][1].scoped_permissions).toEqual(['read:certificates', 'write:certificates'])
  })

  it('the root\'s button adds every CA below it, not only its direct children', async () => {
    m.roles = [{ ...ROLE, ca_ids: [] }, NONE_ROLE]
    await openRole(ROLE.name, 'rbac.scope.title')
    const list = await screen.findByRole('group', { name: 'rbac.scope.casLabel' })
    expect(screen.getByText('rbac.scope.noCa')).toBeInTheDocument()
    fireEvent.click(within(list).getByRole('button', { name: 'rbac.scope.addChildrenOf {"name":"Root A"}' }))
    expect(within(list).getAllByRole('checkbox').map((b) => b.checked)).toEqual([false, true, true, false])
  })

  it('the hierarchies holding a CA of the scope come first, and a click does not move them', async () => {
    m.roles = [{ ...ROLE, ca_ids: [9] }, NONE_ROLE]
    await openRole(ROLE.name, 'rbac.scope.title')
    const list = await screen.findByRole('group', { name: 'rbac.scope.casLabel' })
    const names = () => within(list).getAllByRole('checkbox').map((b) => b.closest('label').textContent)
    expect(names()).toEqual(['Root B', 'Root A', 'Intermediate A', 'Issuing A'])
    expect(within(list).getByText('rbac.scope.chosen:1')).toBeInTheDocument()
    fireEvent.click(within(list).getByRole('checkbox', { name: 'Root B' }))
    fireEvent.click(within(list).getByRole('checkbox', { name: 'Issuing A' }))
    expect(names()).toEqual(['Root B', 'Root A', 'Intermediate A', 'Issuing A'])
  })

  it('a role with no limited permission says the list applies to none', async () => {
    m.roles = [{ ...ROLE, scoped_permissions: [], ca_ids: [] }, NONE_ROLE]
    await openRole(ROLE.name, 'rbac.scope.title')
    expect(await screen.findByText('rbac.scope.noneLimited')).toBeInTheDocument()
  })
})

describe('the rights a role counts', () => {
  it('the list and the overview count the permissions limited to CAs too', async () => {
    render(<MemoryRouter><RBACPage /></MemoryRouter>)
    const name = (await screen.findAllByText(ROLE.name))[0]
    // read:templates on every CA, read:certificates and write:certificates on the role's CAs
    expect(within(name.closest('tr')).getAllByRole('cell').map((c) => c.textContent)).toContain('3')
    fireEvent.click(name)
    const kv = await waitFor(() => { const d = document.querySelector('dl.kv'); expect(d).not.toBeNull(); return d })
    const row = within(kv).getByText('rbac.columns.permissions', { selector: 'dt' }).closest('div.row')
    expect(row.querySelector('dd.v')).toHaveTextContent(/^3\/4$/)
  })
})

describe('the grid of a child role', () => {
  const PARENT = { id: 20, name: 'Parent desk', description: '', is_system: false, inherits_from: null, parent_name: null,
    permissions: ['write:certificates'], all_permissions: ['write:certificates'], scoped_permissions: ['read:certificates'], ca_ids: [3], user_count: 0 }
  // The server names what the parent chain grants, on every CA and on some CAs only
  const CHILD = { id: 21, name: 'Child desk', description: '', is_system: false, inherits_from: 20, parent_name: 'Parent desk',
    permissions: ['read:templates'], all_permissions: ['read:templates', 'write:certificates'], scoped_permissions: ['write:certificates'], ca_ids: [9], user_count: 0,
    inherited_permissions: ['write:certificates'], inherited_scopes: { 'read:certificates': [3] } }

  it('a permission the parent limits stays the child\'s to set, beside the parent\'s CAs', async () => {
    m.roles = [PARENT, CHILD, NONE_ROLE]
    await openRole(CHILD.name, 'common.permissions')
    const read = screen.getByRole('checkbox', { name: box('read', 'certificates') })
    // the child's own state: not held, editable; the parent's CAs named beside it
    expect(read).not.toBeChecked()
    expect(read).not.toBeDisabled()
    const cell = read.closest('td')
    await waitFor(() => expect(cell).toHaveTextContent('rbac.inheritedCas {"cas":"Root A"}'))
    fireEvent.click(read)
    fireEvent.click(screen.getByRole('button', { name: limit('read', 'certificates') }))
    expect(screen.getByRole('button', { name: limit('read', 'certificates') })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    const sent = m.updateRole.mock.calls[0][1]
    expect(sent.permissions).toEqual(['read:templates'])
    expect([...sent.scoped_permissions].sort()).toEqual(['read:certificates', 'write:certificates'])
  })

  it('does not say selected CAs for a permission the parent grants on every CA', async () => {
    m.roles = [PARENT, CHILD, NONE_ROLE]
    await openRole(CHILD.name, 'common.permissions')
    const write = screen.getByRole('checkbox', { name: box('write', 'certificates') })
    expect(write).toBeChecked()
    expect(write).toBeDisabled()
    expect(write.closest('td')).toHaveTextContent('rbac.inherited {"name":"Parent desk"}')
    expect(screen.getByRole('button', { name: limit('write', 'certificates') })).toHaveAttribute('aria-pressed', 'false')
  })
})

describe('the box of a resource the parent grants in full', () => {
  const PARENT = { id: 40, name: 'Template desk', description: '', is_system: false, inherits_from: null, parent_name: null,
    permissions: ['read:templates', 'write:certificates'], all_permissions: ['read:templates', 'write:certificates'], scoped_permissions: [], ca_ids: [], user_count: 0 }
  const CHILD = { id: 41, name: 'Template child', description: '', is_system: false, inherits_from: 40, parent_name: 'Template desk',
    permissions: [], all_permissions: ['read:templates', 'write:certificates'], scoped_permissions: [], ca_ids: [], user_count: 0,
    inherited_permissions: ['read:templates', 'write:certificates'], inherited_scopes: {} }
  const all = (resource) => `rbac.allOf {"name":"rbac.categories.${resource}"}`

  it('is checked and disabled; a resource it grants in part stays editable', async () => {
    m.roles = [PARENT, CHILD, NONE_ROLE]
    await openRole(CHILD.name, 'common.permissions')
    const templates = screen.getByRole('checkbox', { name: all('templates') })
    expect(templates).toBeChecked()
    expect(templates).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: all('certificates') })).not.toBeDisabled()
  })
})

describe('the grid of a role that inherits a built-in role', () => {
  // The server says what the parent gives: what the built-in role grants, nothing for an administrator parent written outside the API
  const ADMIN = { id: 1, name: 'Administrator', description: '', is_system: true, inherits_from: null, parent_name: null,
    permissions: ['read:certificates', 'write:certificates', 'read:templates', 'read:audit'],
    all_permissions: ['read:certificates', 'write:certificates', 'read:templates', 'read:audit'], scoped_permissions: [], ca_ids: [], user_count: 1 }
  const AUDITOR = { id: 3, name: 'Auditor', description: '', is_system: true, inherits_from: null, parent_name: null,
    permissions: ['read:certificates', 'read:audit'], all_permissions: ['read:certificates', 'read:audit'], scoped_permissions: [], ca_ids: [], user_count: 0 }
  const child = (parent, all, own = ['read:templates']) => ({ id: 30, name: 'Legacy desk', description: '', is_system: false, inherits_from: parent.id,
    parent_name: parent.name, permissions: own, all_permissions: all, scoped_permissions: [], ca_ids: [], user_count: 0,
    inherited_permissions: all.filter((p) => p !== 'read:templates'), inherited_scopes: {} })

  it('under the administrator, a permission the role does not hold is unchecked and editable', async () => {
    m.roles = [ADMIN, child(ADMIN, ['read:templates']), NONE_ROLE]
    await openRole('Legacy desk', 'common.permissions')
    const read = screen.getByRole('checkbox', { name: box('read', 'certificates') })
    expect(read).not.toBeChecked()
    expect(read).not.toBeDisabled()
    fireEvent.click(read)
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    expect([...m.updateRole.mock.calls[0][1].permissions].sort()).toEqual(['read:certificates', 'read:templates'])
  })

  it('draws what the server says is inherited, not the parent as listed', async () => {
    m.roles = [AUDITOR, child(AUDITOR, ['read:templates', 'read:certificates']), NONE_ROLE]
    await openRole('Legacy desk', 'common.permissions')
    const read = screen.getByRole('checkbox', { name: box('read', 'certificates') })
    expect(read).toBeChecked()
    expect(read).toBeDisabled()
    const audit = screen.getByRole('checkbox', { name: box('read', 'auditLogs') })
    expect(audit).not.toBeChecked()
    expect(audit).not.toBeDisabled()
  })

  it('a permission of its own that the built-in role also grants is drawn inherited, under the parent\'s translated name', async () => {
    m.roles = [AUDITOR, child(AUDITOR, ['read:templates', 'read:certificates'], ['read:templates', 'read:certificates']), NONE_ROLE]
    await openRole('Legacy desk', 'common.permissions')
    const read = screen.getByRole('checkbox', { name: box('read', 'certificates') })
    expect(read).toBeChecked()
    expect(read).toBeDisabled()
    expect(read.closest('td')).toHaveTextContent('rbac.inherited {"name":"common.auditor"}')
    expect(read).toHaveAttribute('title', 'rbac.inherited {"name":"common.auditor"}')
  })
})

describe('the No access role', () => {
  it('is named and described as a system role', async () => {
    render(<MemoryRouter><RBACPage /></MemoryRouter>)
    expect((await screen.findAllByText('common.noAccess')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('rbac.systemRoles.none').length).toBeGreaterThan(0)
  })
})
