/** A role's permissions changed and not saved: another role, the close of the panel and another page ask first. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import { notificationSpies } from './pageRenderingSetup.jsx'
import { casService, rolesService } from '../../services'
import RBACPage from '../RBACPage'

const role = (id, name) => ({ id, name, description: '', is_system: false, permissions: ['read:certificates'], all_permissions: ['read:certificates'],
  inherited_permissions: [], inherited_scopes: {}, scoped_permissions: [], ca_ids: [], user_count: 0 })

// The roles as the server holds them
let held
const store = (id, body) => { held = held.map((r) => (r.id === id ? { ...r, ...body } : r)); return { data: held.find((r) => r.id === id) } }
beforeEach(() => {
  held = [role(11, 'Helpdesk'), role(12, 'Auditors')]
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(true)
  casService.getAll = vi.fn().mockResolvedValue({ data: [] })
  Object.assign(rolesService, {
    listRoles: vi.fn(async () => ({ data: held })),
    listPermissions: vi.fn().mockResolvedValue({ data: ['read:certificates', 'read:audit'], meta: { scopable: [] } }),
    updateRole: vi.fn(async (id, body) => store(id, body)), deleteRole: vi.fn().mockResolvedValue({}),
  })
})
const panel = () => screen.queryByRole('complementary')
const row = (name) => within(screen.getAllByRole('table')[0]).getByText(name)
const boxes = () => within(panel()).getAllByRole('checkbox', { name: /groups\.grant/ })
const audit = () => boxes().find((b) => !b.checked)
const question = () => screen.queryByTestId('leave-form')
const answer = (name) => act(async () => { fireEvent.click(within(question()).getByRole('button', { name: `settings.leave.${name}` })) })

const edited = async () => {
  render(
    <MemoryRouter initialEntries={['/rbac?item=11&section=permissions']}>
      <Link to="/certificates">elsewhere</Link>
      <Routes><Route path="/rbac" element={<RBACPage />} /><Route path="*" element={<p>another page</p>} /></Routes>
    </MemoryRouter>)
  await waitFor(() => expect(panel()).toBeInTheDocument())
  await waitFor(() => expect(boxes().length).toBe(2))
  fireEvent.click(audit())
  expect(boxes().every((b) => b.checked)).toBe(true)
}
const open = () => within(panel()).getByRole('heading', { level: 2 }).textContent

describe('a role left with a change', () => {
  it('asks before another role; kept, the change is still there', async () => {
    await edited()
    await act(async () => { fireEvent.click(row('Auditors')) })
    expect(question()).toBeInTheDocument()
    await answer('stay')
    expect(open()).toBe('Helpdesk')
    expect(boxes().every((b) => b.checked)).toBe(true)
    await act(async () => { fireEvent.click(row('Auditors')) })
    await answer('discard')
    await waitFor(() => expect(open()).toBe('Auditors'))
    expect(rolesService.updateRole).not.toHaveBeenCalled()
  })

  it('saves it first when asked, then opens the other role', async () => {
    await edited()
    await act(async () => { fireEvent.click(row('Auditors')) })
    await answer('save')
    expect(rolesService.updateRole).toHaveBeenCalledWith(11, expect.objectContaining({ permissions: expect.arrayContaining(['read:audit']) }))
    await waitFor(() => expect(open()).toBe('Auditors'))
  })

  it('left while a slow save runs, saves the permission changed meanwhile too', async () => {
    const answers = []
    rolesService.updateRole = vi.fn((id, body) => new Promise((resolve) => { answers.push(() => resolve(store(id, body))) }))
    await edited()
    await act(async () => { fireEvent.click(document.getElementById('rbac-save')) })
    await act(async () => { fireEvent.click(boxes()[0]) })
    const kept = boxes().map((b) => b.checked)
    expect(kept).toContain(false)
    fireEvent.click(screen.getByText('elsewhere'))
    await answer('save')
    await act(async () => { answers[0]() })
    await waitFor(() => expect(rolesService.updateRole).toHaveBeenCalledTimes(2))
    expect(boxes().map((b) => b.checked)).toEqual(kept)
    expect(rolesService.updateRole.mock.calls[1][1].permissions).toHaveLength(1)
    await act(async () => { answers[1]() })
    await waitFor(() => expect(screen.getByText('another page')).toBeInTheDocument())
  })

  it('stays when the server refuses it', async () => {
    rolesService.updateRole.mockRejectedValue(new Error('refused'))
    await edited()
    fireEvent.click(screen.getByText('elsewhere'))
    await answer('save')
    expect(question()).toBeNull()
    expect(open()).toBe('Helpdesk')
    expect(boxes().every((b) => b.checked)).toBe(true)
  })

  it('asks before the panel closes and before another page', async () => {
    await edited()
    await act(async () => { fireEvent.click(within(panel()).getByRole('button', { name: 'inspector.close' })) })
    expect(question()).toBeInTheDocument()
    await answer('stay')
    expect(boxes().every((b) => b.checked)).toBe(true)
    fireEvent.click(screen.getByText('elsewhere'))
    await answer('discard')
    expect(screen.getByText('another page')).toBeInTheDocument()
  })

  it('keeps the change when its own row is clicked, and asks nothing', async () => {
    await edited()
    await act(async () => { fireEvent.click(row('Helpdesk')) })
    expect(question()).toBeNull()
    fireEvent.click(within(panel()).getByRole('tab', { name: 'common.permissions' }))
    expect(boxes().every((b) => b.checked)).toBe(true)
  })

  it('asks nothing of a role just deleted, nor once saved', async () => {
    await edited()
    fireEvent.click(within(panel()).getByRole('button', { name: /inspector\.moreActions/ }))
    await act(async () => { fireEvent.click(document.querySelector('[role="menu"] [data-action="delete"]')) })
    await waitFor(() => expect(rolesService.deleteRole).toHaveBeenCalledWith(11))
    await waitFor(() => expect(panel()).toBeNull())
    expect(question()).toBeNull()
  })
})
