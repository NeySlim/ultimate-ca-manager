/**
 * PKI setup, step 2: the root. A new one is created with the reduced fields (name, organization,
 * country, one key Select, years), then its pointers are turned on by PATCH; a retry after a failed
 * PATCH never creates a second root; an existing root keeps what it publishes and is never turned off.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, fireEvent, waitFor, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'en' } }),
}))
const api = vi.hoisted(() => ({}))
const perms = vi.hoisted(() => ({ list: [] }))
const ws = vi.hoisted(() => ({ muteToasts: vi.fn() }))
vi.mock('../../../services', () => ({
  get casService() { return api.cas }, get crlService() { return api.crl }, get settingsService() { return api.settings },
  get policiesService() { return api.policies }, get systemService() { return api.system },
}))
vi.mock('../../../hooks', () => ({
  usePermission: () => ({ hasPermission: (p) => perms.list.includes(p) }),
  useWebSocket: () => ws,
}))

import PkiSetupWizard from '../PkiSetupWizard'
import { ALL_PERMS, BASE, P, atStep, caRecord, endpoints, loaded, mount, names, next, nextButton, serve, type } from './pkiWizardKit'

let state
beforeEach(() => { perms.list = [...ALL_PERMS]; ws.muteToasts.mockClear() })

async function toRoot(opts = {}, props = {}) {
  state = serve(api, opts)
  const view = mount(PkiSetupWizard, state, props)
  await loaded()
  next()
  await atStep('stepRoot')
  return view
}
const box = (p) => document.getElementById(`pki-wizard-root-${p}`)
const fill = (name = 'Acme Root', org = 'Acme', country = 'fr') => {
  type('common.commonName (CN)', name)
  type('common.organization (O)', org)
  type('common.country (C)', country)
}

describe('step 2: a new root', () => {
  it('starts on RSA-3072, ten years and the three pointers checked, the CRL held by the server', async () => {
    await toRoot()
    await waitFor(() => expect(screen.getByLabelText('common.keyAlgorithm')).toHaveValue('RSA-3072'))
    expect(screen.getByLabelText('common.validityPeriod')).toHaveValue('10')
    for (const p of ['cdp', 'ocsp', 'aia']) expect(box(p)).toBeChecked()
    expect(box('cdp')).toBeDisabled()
    expect(box('ocsp')).not.toBeDisabled()
  })

  it('posts exactly the reduced body, then patches the pointers, in that order', async () => {
    await toRoot()
    fill()
    expect(nextButton()).toHaveTextContent('atelier.wizard.act.createRoot')
    expect(screen.getByLabelText('common.country (C)')).toHaveValue('FR')
    next()
    await atStep('stepIssuing')
    const create = state.calls.find((c) => c[0] === 'create')[1]
    expect(create).toEqual({
      type: 'root', commonName: 'Acme Root', organization: 'Acme', country: 'FR', keyAlgo: 'RSA', keySize: 3072,
      validityYears: 10, signatureScheme: 'pkcs1v15',
    })
    expect(create).not.toHaveProperty('complianceProfile')
    expect(create).not.toHaveProperty('keyUsage')
    expect(ws.muteToasts).toHaveBeenCalled()
    const writes = names(state).filter((n) => ['create', 'update'].includes(n))
    expect(writes).toEqual(['create', 'update'])
    expect(state.calls.find((c) => c[0] === 'update').slice(1)).toEqual([100, { ocsp_enabled: true, aia_ca_issuers_enabled: true }])
  })

  it('after a failed PATCH, Suivant patches again and never creates a second root', async () => {
    const view = await toRoot()
    state.patchFailures = 1
    fill()
    next()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Cannot auto-generate OCSP URL'))
    expect(view.onResume).toHaveBeenCalledWith(expect.objectContaining({ rootId: 100 }))
    expect(screen.getByTestId('pki-wizard-summary')).toBeInTheDocument()
    next()
    await atStep('stepIssuing')
    expect(names(state).filter((n) => n === 'create')).toHaveLength(1)
    expect(names(state).filter((n) => n === 'update')).toHaveLength(2)
  })

  it('refuses a name left empty and a country that is not two letters, without a call', async () => {
    await toRoot()
    next()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(`${P}nameRequired`))
    fill('Root', '', 'F')
    next()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(`${P}countryInvalid`))
    expect(names(state)).not.toContain('create')
  })

  it('offers only the keys the policies allow; a key outside them cannot be sent', async () => {
    await toRoot({ policy: { allowed_key_types: ['EC-P384', 'RSA-4096'] } })
    await waitFor(() => expect(within(screen.getByLabelText('common.keyAlgorithm')).getAllByRole('option').map((o) => o.value)).toEqual(['RSA-4096', 'EC-P384']))
    expect(screen.getByLabelText('common.keyAlgorithm')).toHaveValue('RSA-4096')
    type('common.keyAlgorithm', 'RSA-2048')
    fill()
    next()
    await atStep('stepIssuing')
    expect(state.calls.find((c) => c[0] === 'create')[1]).toMatchObject({ keyAlgo: 'RSA', keySize: 4096 })
  })

  it('sends PSS when the profile of the instance imposes it', async () => {
    await toRoot({ defaultProfile: 'bsi', profiles: [{ name: 'bsi', allowed_signature_schemes: ['rsa_pss'] }] })
    fill()
    next()
    await atStep('stepIssuing')
    expect(state.calls.find((c) => c[0] === 'create')[1]).toMatchObject({ signatureScheme: 'pss' })
  })

  it('refuses Suivant and sends to the full form when the profile wants an HSM key', async () => {
    const view = await toRoot({ defaultProfile: 'eu-acm', profiles: [{ name: 'eu-acm', require_hsm_ca_key: true }] })
    await waitFor(() => expect(screen.getByText(`${P}requireHsm`)).toBeInTheDocument())
    expect(nextButton()).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: `${P}openFullForm` }))
    expect(view.onOpenFull).toHaveBeenCalledWith({ type: 'root' })
  })

  it('warns for RSA-2048 past 2030 with the full form key', async () => {
    await toRoot()
    type('common.keyAlgorithm', 'RSA-2048')
    expect(screen.getByText('cas.create.rsa2048Horizon')).toBeInTheDocument()
  })

  it('says what an unchecked pointer costs', async () => {
    await toRoot()
    fireEvent.click(box('ocsp'))
    expect(screen.getByTestId('pki-wizard-root-ocsp-off')).toHaveTextContent(`${P}unchecked`)
  })
})

describe('step 2: an existing root', () => {
  it('keeps an active pointer checked and disabled, and patches only what is missing', async () => {
    await toRoot({ cas: [caRecord({ id: 1, pointers: ['cdp', 'ocsp'] })] })
    expect(screen.getByLabelText(`${P}rootPick`)).toHaveValue('1')
    expect(box('ocsp')).toBeChecked()
    expect(box('ocsp')).toBeDisabled()
    expect(box('aia')).not.toBeDisabled()
    expect(screen.getByText(new RegExp(`${P}willTurnOn`))).toBeInTheDocument()
    next()
    await atStep('stepIssuing')
    expect(names(state)).not.toContain('create')
    expect(state.calls.find((c) => c[0] === 'update').slice(1)).toEqual([1, { aia_ca_issuers_enabled: true }])
  })

  it('sends no PATCH when everything is already published', async () => {
    await toRoot({ cas: [caRecord({ id: 1, pointers: ['cdp', 'ocsp', 'aia'] })] })
    expect(nextButton()).toHaveTextContent('atelier.wizard.next')
    next()
    await atStep('stepIssuing')
    expect(names(state)).not.toContain('update')
  })

  it('lists a root in CA/Browser Forum mode disabled, pre-chooses the newest other', async () => {
    await toRoot({ cas: [
      caRecord({ id: 1, created_at: '2026-01-01T00:00:00Z' }),
      caRecord({ id: 2, created_at: '2026-05-01T00:00:00Z' }),
      caRecord({ id: 3, cabf_mode: true, created_at: '2026-09-01T00:00:00Z' }),
    ] })
    expect(screen.getByLabelText(`${P}rootPick`)).toHaveValue('2')
    const cabf = within(screen.getByLabelText(`${P}rootPick`)).getAllByRole('option').find((o) => o.value === '3')
    expect(cabf.disabled).toBe(true)
  })

  it('says a root publishing under another address keeps it, and where to change it, without a PATCH', async () => {
    await toRoot({ cas: [caRecord({ id: 1, pointers: ['cdp', 'ocsp', 'aia'] })], address: endpoints('http://pki.new.example') })
    const notice = screen.getByTestId('pki-wizard-root-elsewhere')
    expect(notice).toHaveTextContent(`${P}rootElsewhere`)
    expect(notice).toHaveTextContent(BASE)
    expect(within(notice).getByRole('link', { name: `${P}rootElsewhereLink` })).toHaveAttribute('href', '/crl-ocsp?item=1&section=distribution')
    next()
    await atStep('stepIssuing')
    expect(names(state)).not.toContain('update')
  })

  it('says so too for a pointer it turns on whose kept http URL is under another address', async () => {
    const old = 'http://old.example/cdp/ca1.crl'
    await toRoot({ cas: [caRecord({ id: 1, pointers: ['ocsp', 'aia'], cdp_url: old, cdp_urls: [old] })] })
    expect(screen.getByTestId('pki-wizard-root-elsewhere')).toHaveTextContent(old)
  })

  it('says nothing of the address when the root publishes under it', async () => {
    await toRoot({ cas: [caRecord({ id: 1, pointers: ['cdp', 'ocsp', 'aia'] })] })
    expect(screen.queryByTestId('pki-wizard-root-elsewhere')).toBeNull()
  })

  it('with only roots in CA/Browser Forum mode, creates a new one and still lists them with the reason', async () => {
    await toRoot({ cas: [caRecord({ id: 3, name: 'Web Root', cabf_mode: true })] })
    expect(screen.getByLabelText('common.commonName (CN)')).toBeInTheDocument()
    const cabf = screen.getByTestId('pki-wizard-cabf')
    expect(cabf).toHaveTextContent(`${P}cabfListed {"name":"Web Root"}`)
    expect(cabf).toHaveTextContent(`${P}cabfHint`)
  })

  it('offers the import when the page allows it, and hands it over', async () => {
    const view = await toRoot({}, { canImport: true })
    fireEvent.click(screen.getByRole('button', { name: `${P}importCa` }))
    expect(view.onOpenImport).toHaveBeenCalled()
  })
})
