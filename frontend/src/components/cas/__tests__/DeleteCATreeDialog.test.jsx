/** Deleting a CA with what it issued (#490): the option, the typed name, the refusals with their reason. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ deleteTree: vi.fn() }))

// The English texts, with the plural form i18next picks from `count`
vi.mock('react-i18next', async () => {
  const en = (await import('../../../i18n/locales/en.json')).default
  const at = (key) => key.split('.').reduce((o, k) => (o == null ? o : o[k]), en)
  const t = (key, vars = {}) => {
    const text = 'count' in vars ? at(`${key}_${vars.count === 1 ? 'one' : 'other'}`) : at(key)
    return typeof text === 'string' ? text.replace(/\{\{(\w+)\}\}/g, (_, v) => vars[v]) : key
  }
  return { useTranslation: () => ({ t }) }
})
vi.mock('../../../services', () => ({ casService: { deleteTree: mocks.deleteTree } }))

import { DeleteCATreeDialog } from '../DeleteCATreeDialog'

const CA = { id: 7, common_name: 'Lab Root' }
const TREE = { id: 7, name: 'Lab Root', cas: 3, sub_cas: 2, certificates: 5, blockers: [], can_delete: true }
const SCEP = { ca_id: 9, ca_name: 'Lab Leaf', reason: 'binding', names: ['wifi'],
  message: 'Cannot delete CA: 1 SCEP profile(s) issue from it. Rebind or delete them first.' }

const submit = () => screen.getByTestId('ca-delete-tree-submit')
const tick = () => fireEvent.click(screen.getByTestId('ca-delete-tree-option'))
const type = (value) => fireEvent.change(screen.getByTestId('ca-delete-tree-name'), { target: { value } })

describe('DeleteCATreeDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the counts, and deletes nothing until the option is ticked and the name typed', async () => {
    mocks.deleteTree.mockResolvedValue({ data: { deleted: { cas: 3, sub_cas: 2, certificates: 5 } } })
    const onDeleted = vi.fn()
    render(<DeleteCATreeDialog ca={CA} tree={TREE} onClose={vi.fn()} onDeleted={onDeleted} />)
    expect(screen.getByTestId('ca-delete-tree-counts').textContent).toBe('2 sub-CAs and 5 certificates in all')
    expect(submit()).toBeDisabled()
    expect(screen.queryByTestId('ca-delete-tree-name')).toBeNull()
    tick()
    expect(screen.getByTestId('ca-delete-tree-stops').textContent).toMatch(/^The CRL and the OCSP responder of these CAs stop\./)
    expect(screen.getByTestId('ca-delete-tree-stops').textContent).toContain('revoke the top CA at its parent before deleting')
    type('Lab Roo')
    expect(submit()).toBeDisabled()
    type('Lab Root')
    expect(submit()).not.toBeDisabled()
    fireEvent.click(submit())
    await waitFor(() => expect(mocks.deleteTree).toHaveBeenCalledWith(7, 'Lab Root'))
    expect(onDeleted).toHaveBeenCalledWith({ cas: 3, sub_cas: 2, certificates: 5 })
  })

  it('says how many revocations stay for the return of the CA', () => {
    const { unmount } = render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, kept_revocations: 2 }} onClose={vi.fn()} />)
    tick()
    expect(screen.getByTestId('ca-delete-tree-kept').textContent).toBe(
      '2 final revocations are kept: if this CA is imported again, its next CRL lists them.')
    unmount()
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, kept_revocations: 0 }} onClose={vi.fn()} />)
    tick()
    expect(screen.queryByTestId('ca-delete-tree-kept')).toBeNull()
  })

  it('agrees each count with its number', () => {
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, sub_cas: 1, certificates: 1 }} onClose={vi.fn()} />)
    expect(screen.getByTestId('ca-delete-tree-counts').textContent).toBe('1 sub-CA and 1 certificate in all')
  })

  it('lists the refusals the preview knows and keeps the button off', () => {
    const OUT = { ca_id: 8, ca_name: 'CA #8', reason: 'out_of_scope', message: 'Outside your scope', names: [] }
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, blockers: [SCEP, OUT], can_delete: false }} onClose={vi.fn()} />)
    tick()
    const items = [...screen.getByTestId('ca-delete-tree-refusals').querySelectorAll('li')].map((li) => li.textContent)
    expect(items).toEqual([`Lab Leaf: ${SCEP.message} (wifi)`, 'CA #8: outside your scope, your right to delete certificates does not cover this CA.'])
    expect(screen.getByTestId('ca-delete-tree-name')).toBeDisabled()
    expect(submit()).toBeDisabled()
  })

  it('shows a refusal the server answers, with its reason, and stays open', async () => {
    mocks.deleteTree.mockRejectedValue(Object.assign(new Error('refused'), { status: 409, data: { details: { blockers: [SCEP] } } }))
    const onDeleted = vi.fn()
    render(<DeleteCATreeDialog ca={CA} tree={TREE} onClose={vi.fn()} onDeleted={onDeleted} />)
    tick()
    type('Lab Root')
    fireEvent.click(submit())
    expect(await screen.findByTestId('ca-delete-tree-refusals')).toHaveTextContent(`Lab Leaf: ${SCEP.message} (wifi)`)
    expect(onDeleted).not.toHaveBeenCalled()
    expect(submit()).toBeDisabled()
  })
  it('says the certificates revoked before a refusal stay revoked, next to the refusals', async () => {
    mocks.deleteTree.mockRejectedValue(Object.assign(new Error('refused'),
      { status: 409, data: { details: { blockers: [SCEP], revoked: 2 } } }))
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, cabf_to_revoke: 2 }} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    type('Lab Root')
    fireEvent.click(submit())
    const refusals = await screen.findByTestId('ca-delete-tree-refusals')
    expect(refusals).toHaveTextContent(`Lab Leaf: ${SCEP.message} (wifi)`)
    expect(screen.getByTestId('ca-delete-tree-revoked'))
      .toHaveTextContent('2 certificates of CAs in CA/Browser Forum mode were revoked first and stay revoked.')
  })

  it('words a CA whose certificates the caller may not revoke, and a policy holding them, with the counts', () => {
    const tree = { ...TREE, cabf_to_revoke: 3, can_delete: false, blockers: [
      { ca_id: 8, ca_name: 'CA #8', reason: 'revoke_out_of_scope', names: [], count: 2, message: 'server words' },
      { ca_id: 9, ca_name: 'Lab Leaf', reason: 'approval', names: ['Two eyes'], count: 1,
        message: 'Revoking 1 certificate(s) of this CA requires approval per policy "Two eyes": request their revocation through the approval workflow, then delete once they are revoked.' }] }
    render(<DeleteCATreeDialog ca={CA} tree={tree} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    const items = [...screen.getByTestId('ca-delete-tree-refusals').querySelectorAll('li')].map((li) => li.textContent)
    expect(items).toEqual([
      'CA #8: outside your scope, your right to revoke certificates does not cover this CA, whose 2 valid certificates are revoked before the deletion.',
      'Lab Leaf: revoking 1 certificate of this CA requires approval (revocation policy: "Two eyes"): '
        + 'request its revocation through the approval workflow, then delete once it is revoked.'])
    expect(submit()).toBeDisabled()
  })

  it('words an unnamed policy and a policy that could not be weighed in the page language', () => {
    const tree = { ...TREE, cabf_to_revoke: 3, can_delete: false, blockers: [
      { ca_id: 9, ca_name: 'Lab Leaf', reason: 'approval', names: [], count: 2, message: 'server words' },
      { ca_id: 7, ca_name: 'Lab Root', reason: 'policy_error', names: [], count: 0, message: 'server words' }] }
    render(<DeleteCATreeDialog ca={CA} tree={tree} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    const items = [...screen.getByTestId('ca-delete-tree-refusals').querySelectorAll('li')].map((li) => li.textContent)
    expect(items).toEqual([
      'Lab Leaf: revoking 2 certificates of this CA requires approval under a revocation policy: '
        + 'request their revocation through the approval workflow, then delete once they are revoked.',
      'Lab Root: the revocation policies could not be evaluated: nothing was revoked or deleted.'])
  })

  it('says which mTLS sign-in certificates the deletion withdraws, and when the caller loses theirs', () => {
    const tree = { ...TREE, mtls_enrolments: 2, mtls_accounts: ['alice', 'bob'], includes_own_enrolment: true }
    render(<DeleteCATreeDialog ca={CA} tree={tree} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    const line = screen.getByTestId('ca-delete-tree-enrolments').textContent
    expect(line).toContain('2 mTLS sign-in certificates are withdrawn')
    expect(line).toContain('alice, bob')
    expect(line).toContain('Yours is one of them')
  })

  it('names no account when the server names none, and says nothing without enrolments', () => {
    const { unmount } = render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, mtls_enrolments: 1, includes_own_enrolment: false }}
      onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    const line = screen.getByTestId('ca-delete-tree-enrolments').textContent
    expect(line).toContain('1 mTLS sign-in certificate is withdrawn')
    expect(line).not.toContain('Yours')
    unmount()
    render(<DeleteCATreeDialog ca={CA} tree={TREE} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    expect(screen.queryByTestId('ca-delete-tree-enrolments')).toBeNull()
  })
  it('words a tree past the bound in the page language, with the way out', () => {
    const big = { ca_id: 7, ca_name: 'Lab Root', reason: 'too_large', names: [], max_certificates: 2000,
      message: 'The tree holds 2500 certificates, more than the 2000 one deletion takes: delete its sub-CAs one by one first, each with what it issued, then this CA.' }
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, blockers: [big], can_delete: false }} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    expect(screen.getByTestId('ca-delete-tree-refusals').textContent)
      .toContain('Lab Root: more than 2000 certificates to delete at once: delete its sub-CAs one by one first, each with what it issued, then this CA.')
  })

  it('says the valid certificates of CAs in CA/Browser Forum mode are revoked first, for the reason chosen', async () => {
    mocks.deleteTree.mockResolvedValue({ data: { deleted: { cas: 3, sub_cas: 2, certificates: 5, revoked: 3 } } })
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, cabf_to_revoke: 3 }} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    expect(screen.getByTestId('ca-delete-tree-cabf').textContent)
      .toContain('The 3 certificates still valid of CAs in CA/Browser Forum mode will be revoked before the deletion.')
    const reason = screen.getByTestId('ca-delete-tree-cabf-reason')
    expect(reason.value).toBe('cessationOfOperation')
    expect([...reason.querySelectorAll('option')].map((o) => o.value))
      .toEqual(['keyCompromise', 'affiliationChanged', 'superseded', 'cessationOfOperation', 'privilegeWithdrawn'])
    fireEvent.change(reason, { target: { value: 'superseded' } })
    type('Lab Root')
    fireEvent.click(submit())
    await waitFor(() => expect(mocks.deleteTree).toHaveBeenCalledWith(7, 'Lab Root', 'superseded'))
  })

  it('offers no revocation outside the mode', () => {
    render(<DeleteCATreeDialog ca={CA} tree={{ ...TREE, cabf_to_revoke: 0 }} onClose={vi.fn()} onDeleted={vi.fn()} />)
    tick()
    expect(screen.queryByTestId('ca-delete-tree-cabf')).toBeNull()
  })
})
