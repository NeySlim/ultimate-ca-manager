/**
 * PKI setup, step 3: the issuing CA. The root is read again before anything is created, and a pointer
 * asked at step 2 that it no longer publishes stops the creation; then POST, PATCH, and the first CRLs
 * (root, then issuing CA) whose failure is carried to the check instead of stopping.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'en' } }),
}))
const api = vi.hoisted(() => ({}))
const perms = vi.hoisted(() => ({ list: [] }))
vi.mock('../../../services', () => ({
  get casService() { return api.cas }, get crlService() { return api.crl }, get settingsService() { return api.settings },
  get policiesService() { return api.policies }, get systemService() { return api.system },
}))
vi.mock('../../../hooks', () => ({
  usePermission: () => ({ hasPermission: (p) => perms.list.includes(p), canAny: () => perms.reads === true }),
  useWebSocket: () => ({ muteToasts: vi.fn() }),
}))

import PkiSetupWizard from '../PkiSetupWizard'
import { ALL_PERMS, P, atStep, caRecord, loaded, mount, names, next, nextButton, serve, type } from './pkiWizardKit'

let state
beforeEach(() => { perms.list = [...ALL_PERMS] })

const ROOT = caRecord({ id: 1, name: 'Acme Root', pointers: ['cdp', 'ocsp', 'aia'], compliance_profile: 'anssi' })

async function toIssuing(opts = {}) {
  state = serve(api, { cas: [ROOT], ...opts })
  const view = mount(PkiSetupWizard, state)
  await loaded()
  next()
  await atStep('stepRoot')
  next()
  await atStep('stepIssuing')
  state.calls.length = 0
  return view
}
const writes = () => state.calls.filter((c) => ['getById', 'create', 'update', 'regenerate'].includes(c[0])).map((c) => `${c[0]}:${c[1]?.type || c[1]}`)

describe('step 3: the issuing CA', () => {
  it('prefills the root organization and country, five years, and refuses a DN equal to the root', async () => {
    await toIssuing()
    expect(screen.getByLabelText('common.organization (O)')).toHaveValue('Acme')
    expect(screen.getByLabelText('common.country (C)')).toHaveValue('FR')
    expect(screen.getByLabelText('common.validityPeriod')).toHaveValue('5')
    type('common.commonName (CN)', ' acme  ROOT ')
    next()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(`${P}sameAsRoot`))
    expect(names(state)).not.toContain('create')
  })

  it('stops on an issuing CA held for approval, with its request, and sends no second one', async () => {
    const { onResume } = await toIssuing({ cas: [ROOT, caRecord({ id: 2, name: 'Other Root', pointers: ['cdp', 'ocsp', 'aia'] })] })
    perms.reads = true
    const create = vi.fn(async () => ({ data: { approval_required: true, approval_id: 41, policy_name: 'Eyes' } }))
    api.cas.create = create
    type('common.commonName (CN)', 'Acme Issuing')
    next()
    const held = await screen.findByTestId('pki-wizard-held')
    expect(held).toHaveTextContent('approvals.sent.issuing {"name":"Acme Issuing","policy":"Eyes"}')
    expect(held.querySelector('a')).toHaveAttribute('href', '/approvals?id=41')
    expect(nextButton()).toBeDisabled()
    expect(create).toHaveBeenCalledTimes(1)
    expect(onResume).not.toHaveBeenCalledWith(expect.objectContaining({ createdIssuingId: expect.anything() }))
    expect(names(state)).not.toContain('update')
    // Another root is another decision: its form is offered
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('stepRoot')
    const picked = screen.getByRole('combobox')
    fireEvent.change(picked, { target: { value: picked.value === '1' ? '2' : '1' } })
    next()
    await atStep('stepIssuing')
    expect(screen.queryByTestId('pki-wizard-held')).toBeNull()
  })

  it('reads the root again, then creates, patches and produces the first CRLs, root first', async () => {
    await toIssuing()
    type('common.commonName (CN)', 'Acme Issuing')
    expect(nextButton()).toHaveTextContent('atelier.wizard.act.createIssuing')
    next()
    await atStep('stepCheck')
    expect(writes().slice(0, 5)).toEqual(['getById:1', 'create:intermediate', 'update:100', 'regenerate:1', 'regenerate:100'])
    const body = state.calls.find((c) => c[0] === 'create')[1]
    expect(body).toEqual({
      type: 'intermediate', parentCAId: 1, commonName: 'Acme Issuing', organization: 'Acme', country: 'FR',
      keyAlgo: 'RSA', keySize: 3072, validityYears: 5, complianceProfile: 'anssi', signatureScheme: 'pkcs1v15',
    })
  })

  it('creates nothing when the root read again no longer publishes a pointer asked, and leads back', async () => {
    await toIssuing()
    state.cas.set(1, caRecord({ id: 1, name: 'Acme Root', pointers: ['cdp', 'aia'], compliance_profile: 'anssi' }))
    type('common.commonName (CN)', 'Acme Issuing')
    next()
    await waitFor(() => expect(screen.getByTestId('pki-wizard-problem')).toHaveTextContent(`${P}rootLost`))
    expect(screen.getByTestId('pki-wizard-problem')).toHaveTextContent(`${P}pointerOcsp`)
    expect(names(state)).toEqual(['getById'])
    fireEvent.click(screen.getByRole('button', { name: `${P}backToRoot` }))
    await atStep('stepRoot')
  })

  it('produces no CRL without write:crl, and says when it will be', async () => {
    perms.list = ALL_PERMS.filter((p) => p !== 'write:crl')
    await toIssuing()
    type('common.commonName (CN)', 'Acme Issuing')
    next()
    await atStep('stepCheck')
    expect(names(state)).not.toContain('regenerate')
    await waitFor(() => expect(screen.getByText(`${P}crlNoPermission`)).toBeInTheDocument())
  })

  it('goes on to the check when a CRL fails, the failure carried there', async () => {
    await toIssuing()
    state.failCrl = [1]
    type('common.commonName (CN)', 'Acme Issuing')
    next()
    await atStep('stepCheck')
    expect(screen.getByRole('status')).toHaveTextContent(`${P}crlFailed`)
    expect(screen.getByRole('status')).toHaveTextContent('CRL busy')
    expect(names(state)).toContain('regenerate')
  })

  it('says the duration is bounded by the end of the root', async () => {
    state = serve(api, { cas: [{ ...ROOT, valid_to: '2028-01-01T00:00:00Z' }] })
    mount(PkiSetupWizard, state)
    await loaded()
    next()
    await atStep('stepRoot')
    next()
    await atStep('stepIssuing')
    expect(screen.getByTestId('pki-wizard-bound')).toHaveTextContent(`${P}boundByRoot`)
  })

  it('reuses an existing issuing CA without a POST, its CRL kept when already published', async () => {
    const kid = caRecord({ id: 5, root: false, parent: 1, name: 'Old Issuing', pointers: ['cdp', 'ocsp', 'aia'] })
    await toIssuing({ cas: [ROOT, kid] })
    state.crl[5] = 'Active'
    expect(screen.getByLabelText(`${P}issuingPick`)).toHaveValue('5')
    next()
    await atStep('stepCheck')
    expect(names(state)).not.toContain('create')
    expect(state.calls.filter((c) => c[0] === 'regenerate').map((c) => c[1])).toEqual([1])
  })

  it('sends to the full form as an intermediate under the root, read again first', async () => {
    const view = await toIssuing()
    fireEvent.click(screen.getByRole('button', { name: `${P}openFullForm` }))
    await waitFor(() => expect(view.onOpenFull).toHaveBeenCalledWith({ type: 'intermediate', parentId: 1 }))
    expect(names(state)).toEqual(['getById'])
  })

  it('opens no full form when the root read again no longer publishes a pointer asked', async () => {
    const view = await toIssuing()
    state.cas.set(1, caRecord({ id: 1, name: 'Acme Root', pointers: ['cdp', 'aia'], compliance_profile: 'anssi' }))
    fireEvent.click(screen.getByRole('button', { name: `${P}openFullForm` }))
    await waitFor(() => expect(screen.getByTestId('pki-wizard-problem')).toHaveTextContent(`${P}rootLost`))
    expect(view.onOpenFull).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: `${P}backToRoot` }))
    await atStep('stepRoot')
  })
})
