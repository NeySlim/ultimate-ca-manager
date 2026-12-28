/**
 * PKI setup, step 4: the check reads the issuing CA's certificate as the server parsed it
 * (`extensions`), says per pointer whether it is there, missing although the root publishes it,
 * not requested, or in https; then the pointers of the certificates it will issue, the CRLs, the
 * ways on, and Terminer.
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
import { ALL_PERMS, BASE, P, atStep, caRecord, mount, serve } from './pkiWizardKit'

beforeEach(() => { perms.list = [...ALL_PERMS] })

const ROOT = caRecord({ id: 1, name: 'Acme Root', pointers: ['cdp', 'ocsp', 'aia'] })
const ISSUING = caRecord({ id: 5, root: false, parent: 1, name: 'Acme Issuing', pointers: ['cdp', 'ocsp'] })

// Opened on the check, as a reopening after the issuing CA exists
async function atCheck(ext, { root = ROOT } = {}) {
  const state = serve(api, { cas: [root, ISSUING] })
  state.ext[5] = ext
  const view = mount(PkiSetupWizard, state, { resume: { step: 3, rootId: 1, issuingId: 5 } })
  await atStep('stepCheck')
  await waitFor(() => expect(screen.getByTestId('pki-wizard-in-cert')).toBeInTheDocument())
  return { state, view }
}
const row = (p) => screen.getByTestId(`pki-wizard-report-${p}`)

describe('step 4: the check', () => {
  it('reads the URLs in the certificate extensions, with their copy buttons', async () => {
    await atCheck({
      crl_distribution_points: { urls: [`${BASE}/cdp/ca1.crl`] },
      authority_info_access: { ocsp: [`${BASE}/ocsp`], ca_issuers: [`${BASE}/ca/ca1.cer`] },
    })
    for (const p of ['cdp', 'ocsp', 'aia']) expect(row(p).dataset.state).toBe('present')
    expect(row('ocsp')).toHaveTextContent(`${BASE}/ocsp`)
    expect(row('aia')).toHaveTextContent(`${BASE}/ca/ca1.cer`)
    expect(row('cdp').querySelector('button')).not.toBeNull()
  })

  it('says a pointer the root publishes but the certificate lacks is missing, and why', async () => {
    await atCheck({ crl_distribution_points: { urls: [`${BASE}/cdp/ca1.crl`] } })
    expect(row('ocsp').dataset.state).toBe('missing')
    expect(row('ocsp')).toHaveTextContent(`${P}state.missing`)
    expect(row('ocsp')).toHaveTextContent(`${P}missingWhy`)
    expect(row('ocsp').querySelector('.badge.bad')).not.toBeNull()
  })

  it('says not requested for a pointer neither asked nor published', async () => {
    const root = caRecord({ id: 1, name: 'Acme Root', pointers: ['cdp', 'ocsp'] })
    const state = serve(api, { cas: [root, ISSUING] })
    state.ext[5] = { crl_distribution_points: { urls: [`${BASE}/cdp/ca1.crl`] }, authority_info_access: { ocsp: [`${BASE}/ocsp`] } }
    mount(PkiSetupWizard, state, { resume: { step: 1, rootId: 1, issuingId: 5 } })
    await atStep('stepRoot')
    fireEvent.click(document.getElementById('pki-wizard-root-aia'))
    fireEvent.click(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ }))
    await atStep('stepIssuing')
    fireEvent.click(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ }))
    await atStep('stepCheck')
    await waitFor(() => expect(row('aia').dataset.state).toBe('notRequested'))
    expect(row('aia').querySelector('.badge.muted')).not.toBeNull()
  })

  it('warns of an https URL in the certificate', async () => {
    await atCheck({ authority_info_access: { ocsp: ['https://pki.example/ocsp'] } })
    expect(row('ocsp').dataset.state).toBe('https')
    expect(row('ocsp')).toHaveTextContent(`${P}httpsWhy`)
  })

  it('lists the pointers of the certificates it will issue', async () => {
    await atCheck({})
    const issued = screen.getByTestId('pki-wizard-for-issued')
    expect(issued).toHaveTextContent(`${P}pointerCdp`)
    expect(issued).toHaveTextContent(`${P}pointerOcsp`)
    expect(issued).not.toHaveTextContent(`${P}pointerAia`)
  })

  it('offers the ways on, the delegated responder of the root among them', async () => {
    await atCheck({})
    const links = [...screen.getByTestId('pki-wizard-next-steps').querySelectorAll('a')].map((a) => a.getAttribute('href'))
    expect(links).toEqual(['/guide/cas#cas-have-the-root-trusted', '/certificates?action=create', '/acme?tab=config', '/cas?authority=1', '/crl-ocsp?item=1&section=ocsp'])
    expect(screen.getByTestId('pki-wizard-crl').querySelector('a').getAttribute('href')).toBe('/crl-ocsp')
  })

  it('Terminer hands the issuing CA to the page', async () => {
    const { view } = await atCheck({})
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.finish' }))
    expect(view.onFinish).toHaveBeenCalledWith(5)
  })
})
