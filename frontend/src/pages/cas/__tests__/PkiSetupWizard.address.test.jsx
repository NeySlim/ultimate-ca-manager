/**
 * PKI setup, step 1: the protocol address every pointer starts with. Shown with the three forms it
 * takes in certificates; set here (a global setting, admin:settings) when missing; Suivant passes only
 * once the server reads an effective address back.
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
import { ALL_PERMS, BASE, P, atStep, endpoints, loaded, mount, names, next, nextButton, serve, type, caRecord } from './pkiWizardKit'

let state
beforeEach(() => { perms.list = [...ALL_PERMS] })

describe('step 1: the protocol address', () => {
  it('shows the address and the three forms it takes, and passes without writing', async () => {
    state = serve(api)
    mount(PkiSetupWizard, state)
    await loaded()
    expect(screen.getByTestId('pki-wizard-address')).toHaveTextContent(BASE)
    const forms = screen.getByTestId('pki-wizard-forms').textContent
    expect(forms).toContain(`${BASE}/cdp/<${P}caPlaceholder>.crl`)
    expect(forms).toContain(`${BASE}/ocsp`)
    expect(forms).toContain(`${BASE}/ca/<${P}caPlaceholder>.cer`)
    expect(nextButton()).toHaveTextContent('atelier.wizard.next')
    next()
    await atStep('stepRoot')
    expect(names(state)).not.toContain('updateBulk')
  })

  it('refuses Suivant without an address when the user cannot set it, and names the settings', async () => {
    perms.list = ['write:cas', 'read:settings']
    state = serve(api, { address: endpoints('', '', 0) })
    mount(PkiSetupWizard, state)
    await waitFor(() => expect(screen.getByTestId('pki-wizard-address-missing')).toBeInTheDocument())
    expect(screen.getByTestId('pki-wizard-address-missing')).toHaveTextContent(`${P}addressAskAdmin`)
    expect(screen.queryByLabelText(`${P}addressField`)).toBeNull()
    expect(nextButton()).toBeDisabled()
  })

  it('says what the server would write instead: the browser address on the HTTP port, or the looping HTTPS one', async () => {
    state = serve(api, { address: endpoints('', '', 8080) })
    const view = mount(PkiSetupWizard, state)
    await waitFor(() => expect(screen.getByTestId('pki-wizard-address-missing')).toHaveTextContent(`${P}addressFallbackPort`))
    view.unmount()
    state = serve(api, { address: endpoints('', '', 0) })
    mount(PkiSetupWizard, state)
    await waitFor(() => expect(screen.getByTestId('pki-wizard-address-missing')).toHaveTextContent(`${P}addressFallbackLoop`))
  })

  it('saves a typed address, reads it back, then passes', async () => {
    state = serve(api, { address: endpoints('', '', 0) })
    mount(PkiSetupWizard, state)
    await waitFor(() => expect(screen.getByLabelText(`${P}addressField`)).toBeInTheDocument())
    type(`${P}addressField`, ' http://pki.new.example ')
    expect(nextButton()).toHaveTextContent('atelier.wizard.act.saveAddress')
    next()
    await atStep('stepRoot')
    expect(state.calls.find((c) => c[0] === 'updateBulk')[1]).toEqual({ protocol_base_url: 'http://pki.new.example' })
    const order = names(state).filter((n) => n !== 'preflight')
    expect(order.slice(-2)).toEqual(['updateBulk', 'getPublicEndpoints'])
  })

  it('stays when the server still reads no effective address after the save', async () => {
    state = serve(api, { address: endpoints('', '', 0) })
    state.effectiveAfterPatch = ''
    mount(PkiSetupWizard, state)
    await waitFor(() => expect(screen.getByLabelText(`${P}addressField`)).toBeInTheDocument())
    type(`${P}addressField`, 'http://pki.new.example')
    next()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(`${P}addressStillMissing`))
    expect(document.getElementById('pki-wizard-step-title').textContent).toBe(`${P}stepAddress`)
  })

  it('shows the server refusal of the address in the step', async () => {
    state = serve(api, { address: endpoints('', '', 0) })
    state.refuseAddress = 'protocol_base_url must use http://'
    mount(PkiSetupWizard, state)
    await waitFor(() => expect(screen.getByLabelText(`${P}addressField`)).toBeInTheDocument())
    type(`${P}addressField`, 'https://pki.example')
    next()
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('protocol_base_url must use http://'))
    expect(document.getElementById('pki-wizard-step-title').textContent).toBe(`${P}stepAddress`)
  })

  it('names a check the server did not run instead of an empty badge', async () => {
    state = serve(api)
    api.settings.preflightPublicEndpoints = vi.fn(async () => ({ data: { checks: [
      { label: 'protocol', host: 'pki.example', dns: 'fail', tls: 'skip', detail: 'NXDOMAIN' }] } }))
    mount(PkiSetupWizard, state)
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: `${P}check` }))
    await waitFor(() => expect(screen.getByTestId('pki-wizard-check')).toHaveTextContent(`${P}checkSkipped`))
  })

  it('offers the check only for a stored address, and shows the protocol entry without blocking', async () => {
    state = serve(api, { address: endpoints('', 'http://derived.example:8080', 8080) })
    const view = mount(PkiSetupWizard, state)
    await loaded()
    expect(screen.queryByRole('button', { name: `${P}check` })).toBeNull()
    view.unmount()
    state = serve(api)
    mount(PkiSetupWizard, state)
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: `${P}check` }))
    await waitFor(() => expect(screen.getByTestId('pki-wizard-check')).toHaveTextContent('HTTP :80: refused'))
    next()
    await atStep('stepRoot')
  })

  it('says the setting is global once the field opens over a stored address or existing CAs', async () => {
    state = serve(api, { cas: [caRecord({ id: 1 })] })
    mount(PkiSetupWizard, state)
    await loaded()
    fireEvent.click(screen.getByRole('button', { name: `${P}addressEdit` }))
    expect(screen.getByText(`${P}addressGlobal`)).toBeInTheDocument()
  })
})
