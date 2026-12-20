/**
 * PKI setup, reopening: what the dialog created stays, frozen, and is never created again; after a
 * reload the newest eligible root and its newest child are pre-chosen; the opening step never goes
 * past one whose prerequisites are missing; a double click on Suivant sends one request.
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
  usePermission: () => ({ hasPermission: (p) => perms.list.includes(p) }),
  useWebSocket: () => ({ muteToasts: vi.fn() }),
}))

import PkiSetupWizard from '../PkiSetupWizard'
import { ALL_PERMS, P, atStep, caRecord, endpoints, loaded, mount, names, next, nextButton, serve, title, type } from './pkiWizardKit'

beforeEach(() => { perms.list = [...ALL_PERMS] })

// The page's resume state, as CAsPage keeps it across closings
const pageResume = () => {
  let resume = {}
  return { get: () => resume, onResume: (patch) => { resume = { ...resume, ...patch } } }
}

describe('reopening the PKI setup', () => {
  it('after a root was created and the dialog closed, reopens on it frozen and posts nothing', async () => {
    const page = pageResume()
    let state = serve(api)
    const first = mount(PkiSetupWizard, state, { onResume: page.onResume })
    await loaded()
    next()
    await atStep('stepRoot')
    type('common.commonName (CN)', 'Acme Root')
    next()
    await atStep('stepIssuing')
    first.unmount()

    const cas = [...state.cas.values()]
    state = serve(api, { cas })
    mount(PkiSetupWizard, state, { resume: page.get(), onResume: page.onResume })
    await atStep('stepIssuing')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('stepRoot')
    expect(screen.getByTestId('pki-wizard-summary')).toHaveTextContent('Acme Root')
    expect(screen.queryByLabelText('common.commonName (CN)')).toBeNull()
    // What it now publishes is shown on and cannot be unticked
    for (const p of ['cdp', 'ocsp', 'aia']) expect(document.getElementById(`pki-wizard-root-${p}`)).toBeDisabled()
    next()
    await atStep('stepIssuing')
    expect(names(state)).not.toContain('create')
  })

  it('after a reload, opens on the address with the newest root and its newest child pre-chosen', async () => {
    const state = serve(api, { cas: [
      caRecord({ id: 1, created_at: '2026-01-01T00:00:00Z', pointers: ['cdp', 'ocsp', 'aia'] }),
      caRecord({ id: 2, created_at: '2026-06-01T00:00:00Z', pointers: ['cdp', 'ocsp', 'aia'] }),
      caRecord({ id: 7, root: false, parent: 2, created_at: '2026-07-01T00:00:00Z' }),
      caRecord({ id: 8, root: false, parent: 2, created_at: '2026-08-01T00:00:00Z' }),
      caRecord({ id: 9, root: false, parent: 1, created_at: '2026-09-01T00:00:00Z' }),
    ] })
    mount(PkiSetupWizard, state, { resume: {} })
    await loaded()
    expect(title()).toBe(`${P}stepAddress`)
    next()
    await atStep('stepRoot')
    expect(screen.getByLabelText(`${P}rootPick`)).toHaveValue('2')
    next()
    await atStep('stepIssuing')
    expect(screen.getByLabelText(`${P}issuingPick`)).toHaveValue('8')
  })

  it('never opens past a step whose prerequisites are missing', async () => {
    let state = serve(api)
    let view = mount(PkiSetupWizard, state, { resume: { step: 3, rootId: 42, issuingId: 43 } })
    expect(title()).toBe(`${P}stepRoot`)
    view.unmount()
    state = serve(api, { cas: [caRecord({ id: 1, pointers: ['cdp', 'ocsp', 'aia'] })] })
    view = mount(PkiSetupWizard, state, { resume: { step: 3, rootId: 1, issuingId: 43 } })
    expect(title()).toBe(`${P}stepIssuing`)
    view.unmount()
    // Without an address, back to the first step once it is read
    state = serve(api, { cas: [caRecord({ id: 1 })], address: endpoints('', '', 0) })
    mount(PkiSetupWizard, state, { resume: { step: 2, rootId: 1 } })
    await atStep('stepAddress')
  })

  it('sends one request for a double click on each Suivant', async () => {
    const state = serve(api, { address: endpoints('', '', 0) })
    mount(PkiSetupWizard, state)
    await waitFor(() => expect(screen.getByLabelText(`${P}addressField`)).toBeInTheDocument())
    type(`${P}addressField`, 'http://pki.example')
    fireEvent.click(nextButton()); fireEvent.click(nextButton())
    await atStep('stepRoot')
    expect(names(state).filter((n) => n === 'updateBulk')).toHaveLength(1)

    type('common.commonName (CN)', 'Acme Root')
    fireEvent.click(nextButton()); fireEvent.click(nextButton())
    await atStep('stepIssuing')
    expect(names(state).filter((n) => n === 'create')).toHaveLength(1)

    type('common.commonName (CN)', 'Acme Issuing')
    fireEvent.click(nextButton()); fireEvent.click(nextButton())
    await atStep('stepCheck')
    expect(names(state).filter((n) => n === 'create')).toHaveLength(2)
  })
})

describe('a root chosen anew after an issuing CA was created', () => {
  const twoRoots = () => [
    caRecord({ id: 1, created_at: '2026-01-01T00:00:00Z', pointers: ['cdp', 'ocsp', 'aia'] }),
    caRecord({ id: 2, created_at: '2026-06-01T00:00:00Z', pointers: ['cdp', 'ocsp', 'aia'] }),
  ]
  const toCheckUnder = async (state) => {
    next()
    await atStep('stepIssuing')
    type('common.commonName (CN)', 'Acme Issuing')
    next()
    await atStep('stepCheck')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('stepIssuing')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('stepRoot')
    return state
  }

  it('offers the creation under the other root and creates there', async () => {
    const page = pageResume()
    const state = serve(api, { cas: twoRoots() })
    mount(PkiSetupWizard, state, { onResume: page.onResume })
    await loaded()
    next()
    await atStep('stepRoot')
    await toCheckUnder(state)
    fireEvent.change(screen.getByLabelText(`${P}rootPick`), { target: { value: '1' } })
    expect(page.get()).toMatchObject({ issuingId: null, createdIssuingId: null })
    next()
    await atStep('stepIssuing')
    type('common.commonName (CN)', 'Acme Issuing 2')
    next()
    await atStep('stepCheck')
    const creates = state.calls.filter((c) => c[0] === 'create').map((c) => c[1].parentCAId)
    expect(creates).toEqual([2, 1])
  })

  it('offers the creation under a root created after it', async () => {
    const state = serve(api, { cas: twoRoots() })
    mount(PkiSetupWizard, state)
    await loaded()
    next()
    await atStep('stepRoot')
    await toCheckUnder(state)
    fireEvent.click(screen.getByLabelText(`${P}rootNew`))
    type('common.commonName (CN)', 'Acme Root 3')
    next()
    await atStep('stepIssuing')
    type('common.commonName (CN)', 'Acme Issuing 3')
    next()
    await atStep('stepCheck')
    expect(state.calls.filter((c) => c[0] === 'create').map((c) => c[1].type)).toEqual(['intermediate', 'root', 'intermediate'])
  })

  it('on a reopening, forgets an issuing CA created under another root', async () => {
    const state = serve(api, { cas: [...twoRoots(), caRecord({ id: 100, root: false, parent: 2, created_at: '2026-12-01T00:00:00Z' })] })
    mount(PkiSetupWizard, state, { resume: { step: 2, rootId: 1, issuingId: 100, createdIssuingId: 100 } })
    await atStep('stepIssuing')
    expect(screen.queryByTestId('pki-wizard-summary')).toBeNull()
    type('common.commonName (CN)', 'Acme Issuing 1')
    next()
    await atStep('stepCheck')
    expect(state.calls.find((c) => c[0] === 'create')[1]).toMatchObject({ parentCAId: 1 })
  })

  it('on a reopening, shows the creation form when the created root is no longer eligible', async () => {
    const state = serve(api, { cas: [caRecord({ id: 5, status: 'Revoked', has_private_key: false })] })
    mount(PkiSetupWizard, state, { resume: { step: 1, rootId: 5, createdRootId: 5 } })
    await atStep('stepRoot')
    expect(screen.getByLabelText('common.commonName (CN)')).toBeInTheDocument()
    expect(screen.queryByLabelText(`${P}rootPick`)).toBeNull()
  })
})
