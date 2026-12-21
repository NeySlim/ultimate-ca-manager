/**
 * The approval of a policy says who votes without a group, warns when every approver is needed,
 * refuses a number out of 1 to 10 or above the users who can approve, translates the server's
 * refusals by their reason and marks in the list and dock a policy no request can pass.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render as rtl, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && opts.count !== undefined ? `${key}:${opts.count}` : key),
    i18n: { language: 'fr', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn() }))
const mobile = vi.hoisted(() => ({ isMobile: false }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => mobile }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ canRead: () => true, canWrite: () => true, canDelete: () => true, hasPermission: () => true }),
  }
})
vi.mock('../../lib/policyAlgorithms', () => ({ useKeyPlatform: () => ({ fips: false, fipsKeys: null }) }))
const svc = vi.hoisted(() => ({ list: vi.fn(), create: vi.fn(), update: vi.fn(), toggle: vi.fn(), delete: vi.fn() }))
vi.mock('../../services', () => ({
  policiesService: svc,
  casService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  groupsService: { getAll: vi.fn().mockResolvedValue({ data: [{ id: 7, name: 'pki' }] }) },
}))

import PoliciesPage from '../PoliciesPage'

const render = (ui) => rtl(<MemoryRouter>{ui}</MemoryRouter>)

const BLOCKED = { id: 1, name: 'Blocked', priority: 10, is_active: true, operations: ['issuance'], rules: {},
  requires_approval: true, min_approvers: 3, approval_group_id: 7, approval_group_name: 'pki', eligible_approvers: 2 }
const TIGHT = { id: 2, name: 'Tight', priority: 20, is_active: true, operations: ['issuance'], rules: {},
  requires_approval: true, min_approvers: 2, approval_group_id: 7, approval_group_name: 'pki', eligible_approvers: 2 }
const FREE = { id: 3, name: 'Free', priority: 30, is_active: true, operations: ['issuance'], rules: {}, requires_approval: false }

const refusal = (reason, extra = {}, message = 'server says no') => Object.assign(new Error(message), {
  status: 400, data: { details: { reason, ...extra } },
})
const row = (name) => screen.getByRole('button', { name }).closest('tr')

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  svc.list.mockResolvedValue({ data: [BLOCKED, TIGHT, FREE] })
})

async function edit(name) {
  fireEvent.click(await screen.findByRole('button', { name }))
  fireEvent.click(within(screen.getByRole('complementary', { name: 'atelier.detailOf' })).getByRole('button', { name: 'common.edit' }))
  return screen.findByRole('dialog')
}

describe('PoliciesPage approvers', () => {
  it('names the empty group choice and says who votes without a group', async () => {
    render(<PoliciesPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'policies.createPolicy' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'policies.requireApproval' }))
    const group = within(dialog).getByRole('combobox', { name: 'policies.approvalGroup' })
    expect(group.options[0]).toHaveTextContent('policies.anyApprover')
    expect(group.options[0].value).toBe('')
    expect(group).toHaveAccessibleDescription('policies.approvalGroupHelp')
  })

  it('marks a policy no request can pass, in the list and the dock, and no other', async () => {
    render(<PoliciesPage />)
    await screen.findByRole('button', { name: 'Blocked' })
    expect(within(row('Blocked')).getByText('policies.cannotBeApproved')).toHaveClass('bad')
    expect(within(row('Tight')).queryByText('policies.cannotBeApproved')).toBeNull()
    expect(within(row('Free')).queryByText('policies.cannotBeApproved')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Blocked' }))
    const dock = screen.getByRole('complementary', { name: 'atelier.detailOf' })
    expect(within(dock).getAllByText('policies.cannotBeApproved').length).toBeGreaterThan(0)
    const value = (term) => within(dock).getByText(term, { selector: 'dt' }).nextElementSibling
    expect(value('policies.eligibleApprovers')).toHaveTextContent('2')
  })

  it('warns when every approver is needed and refuses more before sending', async () => {
    render(<PoliciesPage />)
    const dialog = await edit('Tight')
    expect(within(dialog).getByText('policies.approverMayBeRequester:2')).toBeInTheDocument()
    const min = within(dialog).getByRole('spinbutton', { name: 'policies.minApprovers' })
    fireEvent.change(min, { target: { value: '3' } })
    expect(within(dialog).getByText('policies.notEnoughApprovers:2')).toBeInTheDocument()
    expect(min).toHaveAttribute('aria-invalid', 'true')
    fireEvent.submit(dialog.querySelector('form'))
    expect(svc.update).not.toHaveBeenCalled()
  })

  it('lets a stored policy that cannot be approved be saved when its approval is left as is', async () => {
    svc.update.mockResolvedValue({ data: { ...BLOCKED, warnings: [] } })
    render(<PoliciesPage />)
    const dialog = await edit('Blocked')
    expect(within(dialog).queryByText('policies.notEnoughApprovers:2')).toBeNull()
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(svc.update).toHaveBeenCalledWith(1, expect.objectContaining({ min_approvers: 3 })))
  })

  it('refuses a number of approvers out of 1 to 10', async () => {
    render(<PoliciesPage />)
    const dialog = await edit('Tight')
    const min = within(dialog).getByRole('spinbutton', { name: 'policies.minApprovers' })
    for (const value of ['0', '11', '', '1.5']) {
      fireEvent.change(min, { target: { value } })
      expect(within(dialog).getByText('policies.minApproversRange')).toBeInTheDocument()
      fireEvent.submit(dialog.querySelector('form'))
    }
    expect(svc.update).not.toHaveBeenCalled()
    fireEvent.change(min, { target: { value: '1' } })
    expect(within(dialog).queryByText('policies.minApproversRange')).toBeNull()
  })

  it('tells the warning the server answers on a save', async () => {
    svc.update.mockResolvedValue({ data: { ...TIGHT, warnings: ['approver_may_be_requester'] } })
    render(<PoliciesPage />)
    const dialog = await edit('Tight')
    fireEvent.change(within(dialog).getByLabelText('common.description'), { target: { value: 'x' } })
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('policies.approverMayBeRequester:2'))
  })

  it('translates a refusal by its reason, else shows the server message', async () => {
    svc.create.mockRejectedValueOnce(refusal('not_enough_approvers', { eligible: 1, min_approvers: 2 }))
    render(<PoliciesPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'policies.createPolicy' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('policies.policyName'), { target: { value: 'New' } })
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('policies.notEnoughApprovers:1'))
    svc.create.mockRejectedValueOnce(refusal('approval_group_not_found'))
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(notify.showError).toHaveBeenLastCalledWith('policies.approvalGroupNotFound'))
    svc.create.mockRejectedValueOnce(refusal('something_else'))
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(notify.showError).toHaveBeenLastCalledWith('server says no'))
  })

  it('translates a refused enabling', async () => {
    svc.list.mockResolvedValue({ data: [{ ...BLOCKED, is_active: false }] })
    svc.toggle.mockRejectedValueOnce(refusal('not_enough_approvers', { eligible: 2, min_approvers: 3 }))
    render(<PoliciesPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'Blocked' }))
    fireEvent.click(within(screen.getByRole('complementary', { name: 'atelier.detailOf' })).getByRole('button', { name: 'policies.enable' }))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('policies.notEnoughApprovers:2'))
  })
})
