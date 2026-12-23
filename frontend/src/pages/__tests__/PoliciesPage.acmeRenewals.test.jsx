/**
 * The option for ACME renewals without approval (#514): offered under « Require approval » while
 * issuance is governed, disabled with the reason when renewals are governed too, the stored value kept
 * when it cannot be changed, and its effect told in the dock.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render as rtl, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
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
  groupsService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))

import PoliciesPage from '../PoliciesPage'

const render = (ui) => rtl(<MemoryRouter>{ui}</MemoryRouter>)
const OPTION = /^policies\.acmeRenewalWithoutApproval/
const policy = (id, name, fields) => ({ id, name, priority: id, is_active: true, operations: ['issuance'], rules: {},
  requires_approval: true, min_approvers: 1, ...fields })
const POLICIES = [
  policy(1, 'Passes', { acme_renewal_without_approval: true }),
  policy(2, 'Holds', { acme_renewal_without_approval: false }),
  policy(3, 'Both', { acme_renewal_without_approval: true, operations: ['issuance', 'renewal'] }),
  policy(4, 'Renewals', { acme_renewal_without_approval: true, operations: ['renewal'] }),
  policy(5, 'Free', { acme_renewal_without_approval: true, requires_approval: false }),
]

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  svc.list.mockResolvedValue({ data: POLICIES })
  svc.create.mockResolvedValue({ data: {} })
  svc.update.mockResolvedValue({ data: {} })
})

const dock = () => screen.getByRole('complementary', { name: 'atelier.detailOf' })
async function edit(name) {
  fireEvent.click(await screen.findByRole('button', { name }))
  fireEvent.click(within(dock()).getByRole('button', { name: 'common.edit' }))
  return screen.findByRole('dialog')
}
const option = (dialog) => within(dialog).queryByRole('checkbox', { name: OPTION })
const box = (dialog, name) => within(dialog).getByRole('checkbox', { name })
const saved = async (dialog, call) => {
  fireEvent.submit(dialog.querySelector('form'))
  await waitFor(() => expect(call).toHaveBeenCalledTimes(1))
  return call.mock.calls[0].at(-1).acme_renewal_without_approval
}

describe('PoliciesPage ACME renewals', () => {
  it('offers the option, off, once approval is required and issuance governed', async () => {
    render(<PoliciesPage />)
    fireEvent.click(await screen.findByRole('button', { name: 'policies.createPolicy' }))
    const dialog = await screen.findByRole('dialog')
    expect(option(dialog)).toBeNull()
    fireEvent.click(box(dialog, 'policies.requireApproval'))
    expect(option(dialog)).not.toBeChecked()
    expect(option(dialog)).toBeEnabled()
    fireEvent.click(box(dialog, /^policies\.policyType\.issuance/))
    expect(option(dialog)).toBeNull()
    fireEvent.click(box(dialog, /^policies\.policyType\.issuance/))
    fireEvent.click(option(dialog))
    expect(option(dialog)).toBeChecked()
    expect(within(dialog).getByText('policies.acmeRenewalWithoutApprovalHelp')).toBeInTheDocument()
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'policies.policyName' }), { target: { value: 'New' } })
    expect(await saved(dialog, svc.create)).toBe(true)
  })

  it('saves it off unless ticked', async () => {
    render(<PoliciesPage />)
    expect(await saved(await edit('Holds'), svc.update)).toBe(false)
  })

  it('keeps a stored option through an edit', async () => {
    render(<PoliciesPage />)
    const dialog = await edit('Passes')
    expect(option(dialog)).toBeChecked()
    expect(await saved(dialog, svc.update)).toBe(true)
  })

  it('is disabled with the reason when renewals are governed too', async () => {
    render(<PoliciesPage />)
    const dialog = await edit('Passes')
    fireEvent.click(box(dialog, /^policies\.policyType\.renewal/))
    expect(option(dialog)).toBeDisabled()
    expect(option(dialog)).not.toBeChecked()
    expect(within(dialog).getByText('policies.acmeRenewalAlwaysHeld')).toBeInTheDocument()
    expect(await saved(dialog, svc.update)).toBe(true)
  })

  it.each(['Both', 'Renewals', 'Free'])('saves %s with the stored value it cannot change', async (name) => {
    render(<PoliciesPage />)
    expect(await saved(await edit(name), svc.update)).toBe(true)
  })

  it('sends the stored value, not the ticked one, once the option is out of reach', async () => {
    render(<PoliciesPage />)
    const dialog = await edit('Holds')
    fireEvent.click(option(dialog))
    fireEvent.click(box(dialog, 'policies.requireApproval'))
    expect(option(dialog)).toBeNull()
    expect(await saved(dialog, svc.update)).toBe(false)
  })

  it.each([
    ['Passes', 'policies.acmeRenewalsPass'], ['Holds', 'policies.acmeRenewalsHeld'], ['Both', 'policies.acmeRenewalsHeld'],
  ])('tells in the dock what %s does with ACME renewals', async (name, text) => {
    render(<PoliciesPage />)
    fireEvent.click(await screen.findByRole('button', { name }))
    expect(within(dock()).getByText('policies.acmeRenewals', { selector: 'dt' }).nextElementSibling).toHaveTextContent(text)
  })

  it.each(['Renewals', 'Free'])('says nothing of ACME renewals for %s, which holds no ACME order', async (name) => {
    render(<PoliciesPage />)
    fireEvent.click(await screen.findByRole('button', { name }))
    expect(within(dock()).queryByText('policies.acmeRenewals')).toBeNull()
  })
})
