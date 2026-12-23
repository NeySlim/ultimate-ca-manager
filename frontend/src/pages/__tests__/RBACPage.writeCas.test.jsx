/**
 * write:cas reads every CA (#504): in the role editor, read:cas beside a write:cas held on every CA
 * (own or inherited; a stored wildcard is never granted to a role) is drawn on every CA, disabled, named as included, and leaves
 * the Scope: CA section. The draft keeps the role's own read:cas limit: checking write:cas then
 * unchecking it before saving gives the limit back. After Save the editor reads the stored role.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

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
const CAS = [{ id: 3, refid: 'r3', descr: 'Root A', parent_id: null }, { id: 9, refid: 'r9', descr: 'Root B', parent_id: null }]
vi.mock('../../services', () => ({
  rolesService: {
    listRoles: () => Promise.resolve({ data: m.roles }),
    listPermissions: () => Promise.resolve({
      data: ['read:cas', 'write:cas', 'read:certificates', 'read:templates'],
      meta: { scopable: ['read:cas', 'read:certificates'] },
    }),
    updateRole: (...a) => m.updateRole(...a),
  },
  casService: { getAll: () => Promise.resolve({ data: CAS }) },
}))

import RBACPage from '../RBACPage'

const box = (action, resource) => `groups.grant {"action":"groups.actions.${action}","resource":"rbac.categories.${resource}"}`
const limit = (action, resource) => `rbac.scope.limit {"action":"groups.actions.${action}","resource":"rbac.categories.${resource}"}`
const readCas = () => screen.getByRole('checkbox', { name: box('read', 'certificateAuthorities') })
const writeCas = () => screen.getByRole('checkbox', { name: box('write', 'certificateAuthorities') })
const INCLUDED = 'rbac.scope.includedIn'

const role = (over) => ({ id: 50, name: 'CA writer', description: '', is_system: false, inherits_from: null, parent_name: null,
  permissions: ['write:cas'], all_permissions: ['write:cas', 'read:cas'], scoped_permissions: ['read:cas'], ca_ids: [3], user_count: 0,
  inherited_permissions: [], inherited_scopes: {}, ...over })

async function openRole(name, tab) {
  render(<MemoryRouter><RBACPage /></MemoryRouter>)
  fireEvent.click((await screen.findAllByText(name))[0])
  if (tab) fireEvent.click(await screen.findByRole('tab', { name: tab }))
}

beforeEach(() => {
  m.updateRole.mockReset().mockResolvedValue({ data: {} })
  m.roles = [role()]
})

describe('read:cas beside write:cas', () => {
  it('is drawn on every CA, disabled, and says which permission includes it', async () => {
    await openRole('CA writer', 'common.permissions')
    expect(readCas()).toBeChecked()
    expect(readCas()).toBeDisabled()
    expect(readCas()).toHaveAttribute('title', expect.stringContaining(INCLUDED))
    expect(readCas().closest('td').querySelector('.sr-only')).toHaveTextContent(INCLUDED)
    expect(readCas().closest('td').querySelector('.sr-only').textContent).toContain('groups.actions.write')
    expect(screen.getByRole('button', { name: limit('read', 'certificateAuthorities') })).toHaveAttribute('aria-pressed', 'false')
    // read:cas was the only limited permission: no note that the others apply to every CA
    expect(screen.queryByText('rbac.scope.globalNote')).toBeNull()
  })

  it('leaves the Scope: CA section, with no warning that no CA is chosen', async () => {
    m.roles = [role({ ca_ids: [] })]
    await openRole('CA writer', 'rbac.scope.title')
    expect(document.getElementById('rbac-scope-unused')).not.toBeNull()
    expect(document.getElementById('rbac-scope-empty')).toBeNull()
  })

  it('another limited permission stays listed', async () => {
    m.roles = [role({ scoped_permissions: ['read:cas', 'read:certificates'] })]
    await openRole('CA writer', 'rbac.scope.title')
    const list = screen.getByText(/rbac\.scope\.limitedList/).textContent
    expect(list).toContain('rbac.categories.certificates')
    expect(list).not.toContain('rbac.categories.certificateAuthorities')
  })

  it('is included by write:cas the parent holds, whatever the role limits', async () => {
    m.roles = [role({ id: 51, name: 'Parent writer', scoped_permissions: [], ca_ids: [] }),
      role({ name: 'Child reader', inherits_from: 51, parent_name: 'Parent writer', permissions: ['read:templates'],
        all_permissions: ['read:templates', 'write:cas', 'read:cas'], inherited_permissions: ['write:cas', 'read:cas'] })]
    await openRole('Child reader', 'common.permissions')
    expect(readCas()).toBeChecked()
    expect(readCas()).toBeDisabled()
    expect(readCas().closest('td')).toHaveTextContent(INCLUDED)
    expect(readCas().closest('td')).not.toHaveTextContent('rbac.inherited ')
  })

  it('does not name the parent\'s read:cas CAs under an own write:cas', async () => {
    m.roles = [role({ id: 51, name: 'Parent reader', permissions: [], all_permissions: ['read:cas'] }),
      role({ name: 'Child writer', inherits_from: 51, parent_name: 'Parent reader', scoped_permissions: [], ca_ids: [],
        inherited_scopes: { 'read:cas': [3] } })]
    await openRole('Child writer', 'common.permissions')
    expect(readCas()).toBeChecked()
    // the CAs are read for the parent's limits: wait for them before asking what is not drawn
    await waitFor(() => expect(document.querySelector('.rbac-inherited-cas')).toBeNull())
    expect(readCas().closest('td')).not.toHaveTextContent('rbac.inheritedCas')
  })

  it('a stored wildcard, never granted to a role, includes nothing', async () => {
    m.roles = [role({ permissions: ['write:*'] })]
    await openRole('CA writer', 'common.permissions')
    expect(readCas()).not.toBeDisabled()
    expect(screen.getByRole('button', { name: limit('read', 'certificateAuthorities') })).toHaveAttribute('aria-pressed', 'true')
    expect(readCas().closest('td')).not.toHaveTextContent(INCLUDED)
  })

  it('checking then unchecking write:cas before saving keeps the role\'s read:cas limit', async () => {
    m.roles = [role({ permissions: ['read:templates'], all_permissions: ['read:templates'] })]
    await openRole('CA writer', 'common.permissions')
    expect(screen.getByRole('button', { name: limit('read', 'certificateAuthorities') })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(writeCas())
    expect(readCas()).toBeDisabled()
    fireEvent.click(writeCas())
    expect(readCas()).not.toBeDisabled()
    expect(screen.getByRole('button', { name: limit('read', 'certificateAuthorities') })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('common.saveChanges').closest('button')).toBeDisabled()
  })

  it('Save sends the draft, then the editor reads the role as the server stored it', async () => {
    m.roles = [role({ permissions: ['read:templates'], all_permissions: ['read:templates'] })]
    const stored = role({ permissions: ['read:templates', 'write:cas', 'read:cas'], scoped_permissions: [],
      all_permissions: ['read:templates', 'write:cas', 'read:cas'] })
    m.updateRole.mockImplementation(() => { m.roles = [stored]; return Promise.resolve({ data: stored }) })
    await openRole('CA writer', 'common.permissions')
    fireEvent.click(writeCas())
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalledTimes(1))
    const sent = m.updateRole.mock.calls[0][1]
    expect([...sent.permissions].sort()).toEqual(['read:templates', 'write:cas'])
    expect(sent.scoped_permissions).toEqual(['read:cas'])
    // Nothing the page does not edit: a parent read before an upgrade would be set again (#516)
    expect(Object.keys(sent).sort()).toEqual(['ca_ids', 'permissions', 'scoped_permissions'])
    await waitFor(() => expect(screen.getByText('common.saveChanges').closest('button')).toBeDisabled())
  })

  it('the box of the resource is full with write:cas alone and adds no read:cas', async () => {
    m.roles = [role({ permissions: [], all_permissions: [], scoped_permissions: [], ca_ids: [] })]
    await openRole('CA writer', 'common.permissions')
    const all = screen.getByRole('checkbox', { name: 'rbac.allOf {"name":"rbac.categories.certificateAuthorities"}' })
    fireEvent.click(writeCas())
    expect(all).toBeChecked()
    fireEvent.click(all)
    expect(writeCas()).not.toBeChecked()
    fireEvent.click(all)
    fireEvent.click(screen.getByText('common.saveChanges'))
    await waitFor(() => expect(m.updateRole).toHaveBeenCalled())
    expect(m.updateRole.mock.calls[0][1].permissions).toEqual(['write:cas'])
  })

  it('the overview counts read:cas with write:cas', async () => {
    m.roles = [role({ permissions: ['write:cas'], scoped_permissions: [], all_permissions: ['write:cas', 'read:cas'] })]
    await openRole('CA writer')
    expect(await screen.findByText('2/4')).toBeInTheDocument()
  })
})
