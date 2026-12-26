/**
 * The ACME proxy setup in four steps: each step saves with the routes the other views use, in the
 * order the server needs (a DNS provider created then tested, a zone tested then created, an
 * account tested, created, registered, then put on a proxy path), and a reopening picks it up.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k, p) => {
      // A DNS credential key falls back to the server text, as i18next does for a missing key
      if (k.startsWith('dnsProviderFields.') && p?.defaultValue !== undefined) return p.defaultValue
      return p ? `${k} ${JSON.stringify(p)}` : k
    },
    i18n: { language: 'en' },
  }),
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
const clip = vi.hoisted(() => ({ copy: vi.fn() }))
vi.mock('../../../hooks', () => ({ useClipboard: () => clip }))
const api = vi.hoisted(() => ({}))
vi.mock('../../../services', () => ({ acmeService: api }))

import ProxySetupWizard from '../ProxySetupWizard'
import { CONNECTION_TEST_FAILED } from '../../../services/connectionTest'
import { LE_PRODUCTION_URL } from '../caPresets'

const P = 'acme.proxyWizard.'
const TYPES = [
  { type: 'manual', name: 'Manual', description: 'manual', credentials_schema: [] },
  { type: 'cloudflare', name: 'Cloudflare', description: 'cf', credentials_schema: [{ name: 'api_token', label: 'API Token', type: 'password', required: true }] },
  { type: 'duckdns', name: 'DuckDNS', description: 'duck', credentials_schema: [{ name: 'token', label: 'Token', type: 'password', required: true }] },
]
const PROVIDERS = [
  { id: 1, name: 'By hand', provider_type: 'manual' },
  { id: 2, name: 'CF', provider_type: 'cloudflare' },
  { id: 3, name: 'Main', provider_type: 'cloudflare', is_default: true },
]
const BASE = 'https://ucm.example.com:8443/acme/proxy'
const SETTINGS = { acme_proxy_public_base_url: BASE, proxy_acme_account_id: null, email: '' }

const verdict = (message, reason = 'failed') => Object.assign(new Error(message), { status: 400, data: { type: CONNECTION_TEST_FAILED, details: { reason } } })
const refusal = (status, message) => Object.assign(new Error(message), { status, data: {} })

let calls
// What GET /acme/client/settings answers when the step reads it again (the page's copy unless a test says otherwise)
let serverSettings
const record = (name, impl) => vi.fn(async (...args) => { calls.push([name, ...args]); return impl(...args) })

beforeEach(() => {
  vi.clearAllMocks()
  calls = []
  serverSettings = undefined
  Object.keys(api).forEach((k) => delete api[k])
  Object.assign(api, {
    createDnsProvider: record('createDnsProvider', (body) => ({ data: { id: 9, ...body } })),
    updateDnsProvider: record('updateDnsProvider', (id, body) => ({ data: { id, ...body } })),
    testDnsProvider: record('testDnsProvider', () => ({ data: { success: true } })),
    testDomainAccess: record('testDomainAccess', () => ({ data: {} })),
    createDomain: record('createDomain', (body) => ({ data: { id: 50 + calls.length, ...body } })),
    testProxyConnection: record('testProxyConnection', ({ url } = {}) => ({ data: { connected: true, directory_url: url, terms_of_service: 'https://ca.example/tos.pdf', eab_required: false, ca_name: 'Let\'s Encrypt' } })),
    createCaAccount: record('createCaAccount', (body) => ({ data: { id: 20, is_registered: false, proxy_enabled: false, proxy_slug: null, ...body } })),
    updateCaAccount: record('updateCaAccount', (id, body) => ({ data: { id, ...body, ...(body.proxy_enabled ? { proxy_slug: body.proxy_slug || 'zerossl' } : {}) } })),
    registerCaAccount: record('registerCaAccount', (id) => ({ data: { account: { id, is_registered: true } } })),
    updateClientSettings: record('updateClientSettings', () => ({ data: {} })),
    deleteCaAccount: record('deleteCaAccount', () => ({})),
    registerProxy: record('registerProxy', () => ({})),
    getClientSettings: record('getClientSettings', () => ({ data: serverSettings })),
  })
})

function open(props = {}) {
  const handlers = { onResume: vi.fn(), onClose: vi.fn(), onFinish: vi.fn(), onOpenEab: vi.fn() }
  if (serverSettings === undefined) serverSettings = props.clientSettings || SETTINGS
  const view = render(
    <div className="atl">
      <ProxySetupWizard dnsProviders={PROVIDERS} dnsProviderTypes={TYPES} acmeDomains={[]} caAccounts={[]} clientSettings={SETTINGS}
        {...handlers} {...props} />
    </div>,
  )
  return { ...view, ...handlers }
}

const next = () => fireEvent.click(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ }))
const title = () => document.getElementById('proxy-wizard-step-title').textContent
const atStep = (key) => waitFor(() => expect(title()).toBe(`${P}${key}`))
const names = () => calls.map((c) => c[0])
// The upstream step probes its preset as soon as it shows: the domain steps' calls are read without it
const domainCalls = () => calls.filter((c) => c[0] !== 'testProxyConnection')
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } })

describe('the proxy setup dialog', () => {
  it('opens on the DNS step with its four steps, the current one marked', () => {
    open()
    expect(screen.getByRole('heading', { name: `${P}title` })).toBeInTheDocument()
    const items = within(screen.getByRole('list', { name: `${P}progress` })).getAllByRole('listitem')
    expect(items.map((li) => li.getAttribute('aria-current'))).toEqual(['step', null, null, null])
    expect(title()).toBe(`${P}stepDns`)
    expect(screen.getByRole('button', { name: 'atelier.wizard.close' })).toBeInTheDocument()
    expect(screen.getByText('atelier.wizard.keptNote')).toBeInTheDocument()
  })
})

describe('step 1: DNS provider', () => {
  it('pre-chooses the default provider and lists a manual one disabled', () => {
    open()
    const select = screen.getByLabelText(`${P}dnsProvider`)
    expect(select).toHaveValue('3')
    const manual = [...select.options].find((o) => o.value === '1')
    expect(manual.disabled).toBe(true)
    expect(manual.textContent).toContain(`${P}dnsManualUnusable`)
  })

  it('names the existing-or-new choice for assistive technology only, under a title that says the same', () => {
    open()
    const group = screen.getByRole('group', { name: `${P}dnsMode` })
    expect(group.querySelector('legend').textContent).toBe(`${P}dnsMode`)
    expect(group.querySelector('legend > .sr-only')).not.toBeNull()
  })

  it('pre-chooses the first usable provider when none is the default', () => {
    open({ dnsProviders: PROVIDERS.map((p) => ({ ...p, is_default: false })) })
    expect(screen.getByLabelText(`${P}dnsProvider`)).toHaveValue('2')
  })

  it('offers only Add when no provider can write TXT records, and never the manual type', () => {
    open({ dnsProviders: [PROVIDERS[0]] })
    expect(screen.queryByRole('radio', { name: `${P}dnsExisting` })).toBeNull()
    expect(screen.queryByRole('radio', { name: /Manual/ })).toBeNull()
    expect(screen.getByRole('radio', { name: /Cloudflare/ })).not.toBeChecked()
  })

  it('creates the new provider, then tests it, then moves on', async () => {
    const { onResume } = open({ dnsProviders: [] })
    fireEvent.click(screen.getByRole('radio', { name: /Cloudflare/ }))
    expect(screen.getByLabelText('common.providerName')).toHaveValue('Cloudflare')
    type('API Token', 't'.repeat(40))
    next()
    await atStep('stepDomains')
    expect(names()).toEqual(['createDnsProvider', 'testDnsProvider'])
    expect(calls[0][1]).toEqual({ name: 'Cloudflare', provider_type: 'cloudflare', credentials: { api_token: 't'.repeat(40) }, is_default: false })
    expect(calls[1][1]).toBe(9)
    expect(onResume).toHaveBeenCalledWith({ providerId: 9 })
  })

  it('tests an existing provider and moves on', async () => {
    open()
    next()
    await atStep('stepDomains')
    expect(calls).toEqual([['testDnsProvider', 3]])
  })

  it('on a failed test: Continue anyway moves on, Fix stays', async () => {
    api.testDnsProvider = record('testDnsProvider', () => { throw verdict('Bad token', 'auth') })
    open()
    next()
    const alert = await screen.findByText('connectionTest.reasons.auth connectionTest.answer {"message":"Bad token"}', { exact: false })
    expect(alert.closest('[role="alert"]').textContent).not.toContain('(auth)')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.fix' }))
    expect(title()).toBe(`${P}stepDns`)
    expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
    next()
    fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    await atStep('stepDomains')
  })

  it('Fix after a creation corrects the same provider with every value, never a second POST', async () => {
    api.testDnsProvider = record('testDnsProvider', () => { throw verdict('Bad token') })
    open({ dnsProviders: [] })
    fireEvent.click(screen.getByRole('radio', { name: /Cloudflare/ }))
    type('API Token', 'a'.repeat(40))
    next()
    fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.fix' }))
    type('API Token', 'b'.repeat(40))
    next()
    await waitFor(() => expect(names()).toEqual(['createDnsProvider', 'testDnsProvider', 'updateDnsProvider', 'testDnsProvider']))
    expect(calls[2]).toEqual(['updateDnsProvider', 9, { name: 'Cloudflare', credentials: { api_token: 'b'.repeat(40) }, is_default: false }])
  })

  it('keeps any other refusal in the step, with no way past it', async () => {
    api.createDnsProvider = record('createDnsProvider', () => { throw refusal(400, 'Algorithm refused in FIPS mode') })
    open({ dnsProviders: [] })
    fireEvent.click(screen.getByRole('radio', { name: /Cloudflare/ }))
    type('API Token', 't'.repeat(40))
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Algorithm refused in FIPS mode')
    expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
    expect(title()).toBe(`${P}stepDns`)
  })

  it('a refusal of the test that is no verdict stays in the step, with no way past it', async () => {
    api.testDnsProvider = record('testDnsProvider', () => { throw refusal(404, 'Provider not found') })
    open()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Provider not found')
    expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
    expect(title()).toBe(`${P}stepDns`)
  })

  it('a secret this node cannot read is told, with no way past it', async () => {
    api.testDnsProvider = record('testDnsProvider', () => { throw verdict('cannot decrypt', 'secret_unreadable') })
    open()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('cannot decrypt')
    expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
  })

  it('sends one request for a double click while the first runs', async () => {
    let release
    api.testDnsProvider = record('testDnsProvider', () => new Promise((r) => { release = r }))
    const { onClose } = open()
    next()
    next()
    expect(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ })).toBeDisabled()
    // The dialog stays open while a call is in flight
    fireEvent.click(screen.getByRole('button', { name: 'common.closeWindow' }))
    expect(onClose).not.toHaveBeenCalled()
    release({ data: {} })
    await atStep('stepDomains')
    expect(names()).toEqual(['testDnsProvider'])
  })
})

describe('step 2: domains', () => {
  const at2 = (props = {}) => open({ resume: { step: 1, providerId: 3 }, ...props })

  it('lists the zones of the provider, ticked and fixed', () => {
    at2({ acmeDomains: [{ id: 7, domain: 'corp.example.com', dns_provider_id: 3 }, { id: 8, domain: 'other.org', dns_provider_id: 2 }] })
    const box = screen.getByRole('checkbox', { name: 'corp.example.com' })
    expect(box).toBeChecked()
    expect(box).toBeDisabled()
    expect(screen.queryByRole('checkbox', { name: 'other.org' })).toBeNull()
  })

  it('tests each new zone, then creates it with the provider of step 1, no issuing CA nor auto-approval', async () => {
    at2()
    type(`${P}zonesAdd`, 'Example.com, *.foo.org\nexample.com')
    next()
    await atStep('stepAccount')
    const made = domainCalls()
    expect(made.map((c) => c[0])).toEqual(['testDomainAccess', 'testDomainAccess', 'createDomain', 'createDomain'])
    expect(made[0]).toEqual(['testDomainAccess', 'example.com', 3])
    expect(made[1]).toEqual(['testDomainAccess', 'foo.org', 3])
    expect(made[2][1]).toEqual({ domain: 'example.com', dns_provider_id: 3, is_wildcard_allowed: true })
    for (const [, body] of made.slice(2)) {
      expect(body).not.toHaveProperty('issuing_ca_id')
      expect(body).not.toHaveProperty('auto_approve')
    }
  })

  it('does not create a zone whose test failed, unless Continue anyway', async () => {
    api.testDomainAccess = record('testDomainAccess', (zone) => { if (zone === 'bad.org') throw verdict('Could not create the test record'); return { data: {} } })
    at2()
    type(`${P}zonesAdd`, 'good.org\nbad.org')
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' })
    expect(calls.filter((c) => c[0] === 'createDomain').map((c) => c[1].domain)).toEqual(['good.org'])
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    await atStep('stepAccount')
    expect(calls.filter((c) => c[0] === 'createDomain').map((c) => c[1].domain)).toEqual(['good.org', 'bad.org'])
  })

  it('a 409 on one zone is told, the other zones pass', async () => {
    api.createDomain = record('createDomain', (body) => { if (body.domain === 'taken.org') throw refusal(409, 'Domain taken.org is already registered'); return { data: { id: 60, ...body } } })
    at2()
    type(`${P}zonesAdd`, 'taken.org, free.org')
    next()
    await atStep('stepAccount')
    expect(screen.getByText(`${P}zoneMessage {"zone":"taken.org","message":"Domain taken.org is already registered"}`)).toBeInTheDocument()
    expect(calls.filter((c) => c[0] === 'createDomain').map((c) => c[1].domain)).toEqual(['taken.org', 'free.org'])
    fireEvent.click(screen.getByRole('button', { name: /acme\.proxyWizard\.stepDomains/ }))
    expect(screen.getByRole('checkbox', { name: 'free.org' })).toBeChecked()
    expect(screen.queryByRole('checkbox', { name: 'taken.org' })).toBeNull()
  })

  it('refuses Next with no zone at all', async () => {
    at2()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}zonesRequired`)
    expect(calls).toEqual([])
    expect(title()).toBe(`${P}stepDomains`)
  })

  it('keeps a zone served by another provider, tells it, and creates nothing for it', async () => {
    at2({ acmeDomains: [{ id: 8, domain: '*.other.org', dns_provider_id: 2, dns_provider_name: 'CF' }] })
    type(`${P}zonesAdd`, 'other.org')
    expect(screen.getByTestId('proxy-wizard-zones-elsewhere')).toHaveTextContent(`${P}zoneElsewhere {"zone":"other.org","name":"CF"}`)
    next()
    await atStep('stepAccount')
    expect(domainCalls()).toEqual([])
  })

  it('unticks the wildcard by default for a provider holding one TXT value, and says why', () => {
    open({ resume: { step: 1, providerId: 4 }, dnsProviders: [...PROVIDERS, { id: 4, name: 'Duck', provider_type: 'duckdns' }] })
    expect(screen.getByLabelText(`${P}wildcard`)).not.toBeChecked()
    expect(screen.getByText(`${P}singleTxt {"name":"Duck"}`)).toBeInTheDocument()
  })
})

describe('step 3: upstream account', () => {
  const at3 = (props = {}) => open({ resume: { step: 2, providerId: 3 }, acmeDomains: [{ id: 7, domain: 'example.com', dns_provider_id: 3 }], ...props })
  const tosBox = () => screen.getByLabelText(/acme\.proxyWizard\.tosAccept/)
  // The terms can be agreed once the CA's answer showed them
  const fillNew = async () => {
    type(`${P}email`, 'ops@example.com')
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    fireEvent.click(tosBox())
  }

  it('offers Let\'s Encrypt production by default and probes it for its terms', async () => {
    at3()
    expect(screen.getByRole('radio', { name: "Let's Encrypt (production)" })).toBeChecked()
    expect(screen.getByTestId('proxy-wizard-directory')).toHaveTextContent(LE_PRODUCTION_URL)
    expect(await screen.findByTestId('proxy-wizard-tos')).toHaveAttribute('href', 'https://ca.example/tos.pdf')
    expect(calls[0]).toEqual(['testProxyConnection', { url: LE_PRODUCTION_URL }])
    expect(screen.queryByLabelText(`${P}eabKid`)).toBeNull()
  })

  it.each([['ZeroSSL'], ['Google Trust Services'], ['HARICA']])('shows the EAB fields for %s', (name) => {
    at3()
    fireEvent.click(screen.getByRole('radio', { name }))
    expect(screen.getByLabelText(`${P}eabKid`)).toBeInTheDocument()
    expect(screen.getByLabelText(`${P}eabHmac`)).toBeInTheDocument()
  })

  it('shows the EAB fields when the CA says it requires them', async () => {
    api.testProxyConnection = record('testProxyConnection', ({ url }) => ({ data: { connected: true, directory_url: url, eab_required: true } }))
    at3()
    expect(await screen.findByLabelText(`${P}eabKid`)).toBeInTheDocument()
  })

  it('makes the label unique', () => {
    at3({ caAccounts: [{ id: 1, label: "Let's Encrypt (production)", proxy_enabled: true, proxy_slug: 'le' }] })
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountNew` }))
    expect(screen.getByLabelText(`${P}label`)).toHaveValue("Let's Encrypt (production) (2)")
  })

  it('tests, creates, registers then takes the free default path, in that order, never through registerProxy', async () => {
    const { onResume } = at3()
    await fillNew()
    calls = []
    next()
    await atStep('stepClients')
    expect(names()).toEqual(['testProxyConnection', 'createCaAccount', 'registerCaAccount', 'getClientSettings', 'updateClientSettings'])
    expect(calls[1][1]).toEqual({ directory_url: LE_PRODUCTION_URL, label: "Let's Encrypt (production)", email: 'ops@example.com' })
    expect(calls[2]).toEqual(['registerCaAccount', 20, 'ops@example.com'])
    expect(calls[4]).toEqual(['updateClientSettings', { proxy_acme_account_id: 20 }])
    expect(api.registerProxy).not.toHaveBeenCalled()
    expect(onResume).toHaveBeenCalledWith({ accountId: 20 })
    expect(screen.getByTestId('proxy-wizard-url')).toHaveTextContent(`${BASE}/directory`)
    // A long URL wraps on a phone; a snippet keeps its lines
    expect(screen.getByTestId('proxy-wizard-url')).toHaveStyle({ whiteSpace: 'pre-wrap' })
  })

  it('needs the terms accepted to create an account', async () => {
    at3()
    type(`${P}email`, 'ops@example.com')
    await screen.findByTestId('proxy-wizard-tos')
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}tosRequired`)
    expect(calls).toEqual([])
  })

  it('keeps the terms box disabled until the CA has answered with its terms', async () => {
    let release
    api.testProxyConnection = record('testProxyConnection', ({ url }) => new Promise((r) => { release = () => r({ data: { connected: true, directory_url: url, terms_of_service: 'https://ca.example/tos.pdf' } }) }))
    at3()
    expect(tosBox()).toBeDisabled()
    release()
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
  })

  it('asks for the terms again when the CA, unreachable at first, shows them at Next', async () => {
    let first = true
    api.testProxyConnection = record('testProxyConnection', ({ url }) => {
      if (first) { first = false; throw verdict('timed out') }
      return { data: { connected: true, directory_url: url, terms_of_service: 'https://ca.example/tos.pdf' } }
    })
    at3()
    type(`${P}email`, 'ops@example.com')
    await screen.findByText(/acme\.proxyWizard\.caUnreachable/)
    // An unreachable CA has shown no terms: no box to tick yet
    expect(screen.queryByLabelText(/acme\.proxyWizard\.tosAccept/)).toBeNull()
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}tosRequired`)
    expect(names()).toEqual(['testProxyConnection'])
    fireEvent.click(tosBox())
    next()
    await atStep('stepClients')
    expect(names()).toContain('createCaAccount')
  })

  it('says a loopback refusal of the new account in words, the server\'s text as the answer', async () => {
    api.createCaAccount = record('createCaAccount', () => {
      throw Object.assign(new Error('directory_url is on this machine'), { status: 400, data: { details: { reason: 'loopback_blocked', field: 'directory_url' } } })
    })
    at3()
    await fillNew()
    next()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('connectionTest.reasons.loopback_blocked connectionTest.answer {"message":"directory_url is on this machine"}')
    expect(title()).toBe(`${P}stepAccount`)
  })

  it('says a refused directory URL as itself while probing, not as a CA that did not answer', async () => {
    api.testProxyConnection = record('testProxyConnection', () => {
      throw Object.assign(new Error('URL is on this machine'), { status: 400, data: { details: { reason: 'loopback_blocked', field: 'url' } } })
    })
    at3()
    const notice = await screen.findByText(/connectionTest\.reasons\.loopback_blocked/)
    expect(notice).not.toHaveTextContent(`${P}caUnreachable`)
  })

  it('drops the refusal of a new account when an existing one is chosen instead', async () => {
    api.createCaAccount = record('createCaAccount', () => { throw refusal(400, 'URL cannot target cloud metadata or loopback') })
    at3({ caAccounts: [{ id: 5, label: 'LE', is_registered: true, email: 'ops@example.com', directory_url: LE_PRODUCTION_URL }] })
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountNew` }))
    type(`${P}email`, 'ops@example.com')
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    fireEvent.click(tosBox())
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('loopback')
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountExisting` }))
    expect(screen.queryByText(/loopback/)).toBeNull()
  })

  it('drops the refusal of one existing account when another is chosen', async () => {
    api.registerCaAccount = record('registerCaAccount', () => { throw refusal(400, 'account A refused') })
    at3({ caAccounts: [
      { id: 5, label: 'A', is_registered: false, email: 'ops@example.com', directory_url: LE_PRODUCTION_URL },
      { id: 6, label: 'B', is_registered: true, email: 'ops@example.com', directory_url: LE_PRODUCTION_URL },
    ] })
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    fireEvent.click(tosBox())
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('account A refused')
    fireEvent.change(screen.getByLabelText(`${P}account`), { target: { value: '6' } })
    expect(screen.queryByText(/account A refused/)).toBeNull()
  })

  it('drops the refusal of one CA when another CA is picked', async () => {
    api.createCaAccount = record('createCaAccount', () => { throw refusal(400, 'URL cannot target cloud metadata or loopback') })
    at3()
    await fillNew()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('loopback')
    fireEvent.click(screen.getByRole('radio', { name: 'ZeroSSL' }))
    expect(screen.queryByText(/loopback/)).toBeNull()
  })

  it('drops a refusal when the typed directory URL changes, not when it is left as it was', async () => {
    api.createCaAccount = record('createCaAccount', () => { throw refusal(400, 'URL cannot target cloud metadata or loopback') })
    at3()
    fireEvent.click(screen.getByRole('radio', { name: `${P}presetOther` }))
    const url = screen.getByLabelText(`${P}directoryUrl`)
    fireEvent.change(url, { target: { value: 'https://acme.one.example/directory' } })
    fireEvent.blur(url)
    await fillNew()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('loopback')
    fireEvent.blur(url)
    expect(screen.getByRole('alert')).toHaveTextContent('loopback')
    fireEvent.change(url, { target: { value: 'https://acme.two.example/directory' } })
    fireEvent.blur(url)
    expect(screen.queryByText(/loopback/)).toBeNull()
  })

  it('keeps the refusal of the account it created when that account is then picked among the existing ones', async () => {
    api.registerCaAccount = record('registerCaAccount', () => { throw refusal(400, 'Contact refused') })
    at3({ caAccounts: [{ id: 5, label: 'LE', is_registered: true, email: 'ops@example.com', directory_url: LE_PRODUCTION_URL }] })
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountNew` }))
    await fillNew()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Contact refused')
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountExisting` }))
    expect(screen.getByLabelText(`${P}account`)).toHaveValue('20')
    expect(screen.getByRole('alert')).toHaveTextContent('Contact refused')
  })

  it('clears the agreement when the directory URL changes', async () => {
    at3()
    fireEvent.click(screen.getByRole('radio', { name: `${P}presetOther` }))
    const url = screen.getByLabelText(`${P}directoryUrl`)
    fireEvent.change(url, { target: { value: 'https://acme.one.example/directory' } })
    fireEvent.blur(url)
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    fireEvent.click(tosBox())
    expect(tosBox()).toBeChecked()
    fireEvent.change(url, { target: { value: 'https://acme.two.example/directory' } })
    fireEvent.blur(url)
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    expect(tosBox()).not.toBeChecked()
  })

  it('asks for no agreement from a CA that publishes no terms, and says so', async () => {
    api.testProxyConnection = record('testProxyConnection', ({ url }) => ({ data: { connected: true, directory_url: url, eab_required: false, ca_name: 'Inner CA' } }))
    at3()
    expect(await screen.findByTestId('proxy-wizard-tos-none')).toHaveTextContent(`${P}tosNone {"ca":"Inner CA"}`)
    expect(screen.queryByLabelText(/acme\.proxyWizard\.tosAccept/)).toBeNull()
    type(`${P}email`, 'ops@example.com')
    next()
    await atStep('stepClients')
    expect(names()).toContain('createCaAccount')
  })

  it('registers an existing account only once its CA\'s terms are agreed', async () => {
    at3({ caAccounts: [{ id: 5, label: 'Z', is_registered: false, email: 'ops@example.com', directory_url: 'https://acme.z.example/directory' }] })
    expect(await screen.findByTestId('proxy-wizard-tos')).toHaveAttribute('href', 'https://ca.example/tos.pdf')
    expect(calls[0]).toEqual(['testProxyConnection', { acmeAccountId: 5 }])
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}tosRequired`)
    expect(calls).toEqual([])
    fireEvent.click(tosBox())
    next()
    await atStep('stepClients')
    expect(names()).toEqual(['testProxyConnection', 'registerCaAccount', 'getClientSettings', 'updateClientSettings'])
    expect(calls[1]).toEqual(['registerCaAccount', 5, 'ops@example.com'])
  })

  it('puts the EAB its CA requires on an existing account before registering it', async () => {
    api.testProxyConnection = record('testProxyConnection', () => ({ data: { connected: true, terms_of_service: 'https://ca.example/tos.pdf', eab_required: true } }))
    at3({ caAccounts: [{ id: 5, label: 'Z', is_registered: false, email: 'ops@example.com', directory_url: 'https://acme.z.example/directory' }] })
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    fireEvent.click(tosBox())
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}eabFieldsRequired`)
    expect(calls).toEqual([])
    type(`${P}eabKid`, 'kid-1')
    type(`${P}eabHmac`, 'hmac-1')
    next()
    await atStep('stepClients')
    expect(names()).toEqual(['testProxyConnection', 'updateCaAccount', 'registerCaAccount', 'getClientSettings', 'updateClientSettings'])
    expect(calls[1]).toEqual(['updateCaAccount', 5, { eab_kid: 'kid-1', eab_hmac_key: 'hmac-1' }])
  })

  it('keeps the label of the account it created when the same CA is chosen again', async () => {
    let first = true
    api.registerCaAccount = record('registerCaAccount', (id) => { if (first) { first = false; throw refusal(400, 'Contact refused') } return { data: { account: { id, is_registered: true } } } })
    at3()
    await fillNew()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Contact refused')
    fireEvent.click(screen.getByRole('radio', { name: "Let's Encrypt (staging)" }))
    fireEvent.click(screen.getByRole('radio', { name: "Let's Encrypt (production)" }))
    expect(screen.getByLabelText(`${P}label`)).toHaveValue("Let's Encrypt (production)")
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    fireEvent.click(tosBox())
    calls = []
    next()
    await atStep('stepClients')
    expect(calls[1]).toEqual(['updateCaAccount', 20, { email: 'ops@example.com' }])
  })

  it('gives a new label when the account it created is left for another directory', async () => {
    api.registerCaAccount = record('registerCaAccount', () => { throw refusal(400, 'Contact refused') })
    at3()
    fireEvent.click(screen.getByRole('radio', { name: `${P}presetOther` }))
    type(`${P}directoryUrl`, 'https://acme.corp.example/one/directory')
    fireEvent.blur(screen.getByLabelText(`${P}directoryUrl`))
    await fillNew()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Contact refused')
    type(`${P}directoryUrl`, 'https://acme.corp.example/two/directory')
    fireEvent.blur(screen.getByLabelText(`${P}directoryUrl`))
    // The account left behind keeps 'acme.corp.example' on the server: the new one cannot take it
    expect(screen.getByLabelText(`${P}label`)).toHaveValue('acme.corp.example (2)')
  })

  it('never sends the EAB typed for one CA to another', async () => {
    at3({ caAccounts: [{ id: 5, label: 'LE', is_registered: false, email: 'ops@example.com', directory_url: LE_PRODUCTION_URL }] })
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountNew` }))
    fireEvent.click(screen.getByRole('radio', { name: 'ZeroSSL' }))
    type(`${P}eabKid`, 'zerossl-kid')
    type(`${P}eabHmac`, 'zerossl-hmac')
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountExisting` }))
    await waitFor(() => expect(tosBox()).not.toBeDisabled())
    fireEvent.click(tosBox())
    calls = []
    next()
    await atStep('stepClients')
    expect(names()).not.toContain('updateCaAccount')
    expect(JSON.stringify(calls)).not.toContain('zerossl-')
  })

  it('does not carry the EAB of a preset to a preset without EAB', async () => {
    at3()
    fireEvent.click(screen.getByRole('radio', { name: 'ZeroSSL' }))
    type(`${P}eabKid`, 'zerossl-kid')
    type(`${P}eabHmac`, 'zerossl-hmac')
    fireEvent.click(screen.getByRole('radio', { name: "Let's Encrypt (production)" }))
    await fillNew()
    calls = []
    next()
    await atStep('stepClients')
    expect(calls.find((c) => c[0] === 'createCaAccount')[1]).not.toHaveProperty('eab_kid')
  })

  it('refuses a private contact domain before anything is sent', async () => {
    at3()
    await fillNew()
    type(`${P}email`, 'ops@corp.lan')
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}emailPrivate`)
    expect(calls).toEqual([])
  })

  it('refuses HARICA without its token', async () => {
    at3()
    fireEvent.click(screen.getByRole('radio', { name: 'HARICA' }))
    // No directory without the token: nothing probed, no terms to agree yet
    type(`${P}email`, 'ops@example.com')
    expect(tosBox()).toBeDisabled()
    type(`${P}eabKid`, 'kid')
    type(`${P}eabHmac`, 'hmac')
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}haricaTokenRequired`)
    expect(names()).not.toContain('createCaAccount')
  })

  it('gives an account its own path when another holds the default, with a new slug when the first is taken', async () => {
    api.updateCaAccount = record('updateCaAccount', (id, body) => {
      if (!body.proxy_slug) throw refusal(400, "proxy_slug 'let-s-encrypt-production' is already in use")
      return { data: { id, proxy_enabled: true, proxy_slug: body.proxy_slug } }
    })
    at3({ clientSettings: { ...SETTINGS, proxy_acme_account_id: 1 }, caAccounts: [{ id: 1, label: 'Old', is_registered: true }] })
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountNew` }))
    expect(screen.getByText(`${P}ownPath {"name":"Old"}`)).toBeInTheDocument()
    await fillNew()
    calls = []
    next()
    await atStep('stepClients')
    expect(names()).toEqual(['testProxyConnection', 'createCaAccount', 'registerCaAccount', 'getClientSettings', 'updateCaAccount', 'updateCaAccount'])
    expect(calls[4]).toEqual(['updateCaAccount', 20, { proxy_enabled: true }])
    expect(calls[5]).toEqual(['updateCaAccount', 20, { proxy_enabled: true, proxy_slug: 'let-s-encrypt-production-2' }])
    expect(names()).not.toContain('updateClientSettings')
    expect(screen.getByTestId('proxy-wizard-url')).toHaveTextContent(`${BASE}/let-s-encrypt-production-2/directory`)
  })

  it('decides on the settings read again: a holder the page did not know keeps the default path', async () => {
    // The page's read failed: its copy says the default path is free, the server says account 1 holds it
    serverSettings = { ...SETTINGS, proxy_acme_account_id: 1 }
    at3({ clientSettings: {}, caAccounts: [{ id: 1, label: 'Old', is_registered: true }] })
    fireEvent.click(screen.getByRole('radio', { name: `${P}accountNew` }))
    await fillNew()
    calls = []
    next()
    await atStep('stepClients')
    expect(names()).toEqual(['testProxyConnection', 'createCaAccount', 'registerCaAccount', 'getClientSettings', 'updateCaAccount'])
    expect(calls[4]).toEqual(['updateCaAccount', 20, { proxy_enabled: true }])
    expect(names()).not.toContain('updateClientSettings')
  })

  it('activates nothing when the settings cannot be read again', async () => {
    api.getClientSettings = record('getClientSettings', () => { throw refusal(500, 'Database unavailable') })
    at3()
    await fillNew()
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}settingsReadFailed {"message":"Database unavailable"}`)
    expect(names()).toEqual(['testProxyConnection', 'createCaAccount', 'registerCaAccount', 'getClientSettings'])
    expect(title()).toBe(`${P}stepAccount`)
  })

  it('changes nothing for the account that holds the default path already', async () => {
    at3({ clientSettings: { ...SETTINGS, proxy_acme_account_id: 1 }, caAccounts: [{ id: 1, label: 'LE', is_registered: true }] })
    next()
    await atStep('stepClients')
    expect(calls).toEqual([['testProxyConnection', { acmeAccountId: 1 }], ['getClientSettings']])
    expect(screen.getByTestId('proxy-wizard-url')).toHaveTextContent(`${BASE}/directory`)
  })

  it('changes nothing for an account on its own path already, and gives that path', async () => {
    at3({ caAccounts: [{ id: 5, label: 'Z', is_registered: true, proxy_enabled: true, proxy_slug: 'zerossl' }] })
    next()
    await atStep('stepClients')
    expect(names()).toEqual(['testProxyConnection'])
    expect(screen.getByTestId('proxy-wizard-url')).toHaveTextContent(`${BASE}/zerossl/directory`)
  })

  it('warns that clients of the default path by fallback go through the new holder', () => {
    at3({ caAccounts: [{ id: 5, label: 'Z', is_registered: true }, { id: 6, label: 'Y', is_registered: true, is_default: true }] })
    expect(screen.getByLabelText(`${P}account`)).toHaveValue('6')
    expect(screen.getByText(`${P}defaultPathFallback`)).toBeInTheDocument()
  })

  it('says nothing of a fallback when the account is the only one', () => {
    at3({ caAccounts: [{ id: 5, label: 'Z', is_registered: true }] })
    expect(screen.queryByText(`${P}defaultPathFallback`)).toBeNull()
  })

  it('after a failed registration, corrects and registers the same account', async () => {
    let first = true
    api.registerCaAccount = record('registerCaAccount', (id) => { if (first) { first = false; throw refusal(400, 'Contact refused') } return { data: { account: { id, is_registered: true } } } })
    at3()
    await fillNew()
    calls = []
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Contact refused')
    type(`${P}email`, 'pki@example.com')
    calls = []
    next()
    await atStep('stepClients')
    expect(names()).toEqual(['testProxyConnection', 'updateCaAccount', 'registerCaAccount', 'getClientSettings', 'updateClientSettings'])
    expect(calls[1]).toEqual(['updateCaAccount', 20, { email: 'pki@example.com' }])
  })
})

describe('step 3: an account left behind', () => {
  it('is told once, after its replacement is created, however many tries failed before', async () => {
    let creations = 0
    api.createCaAccount = record('createCaAccount', (body) => {
      creations += 1
      if (creations === 2 || creations === 3) throw refusal(400, 'CA refused')
      return { data: { id: 19 + creations, is_registered: false, proxy_enabled: false, proxy_slug: null, ...body } }
    })
    let registrations = 0
    api.registerCaAccount = record('registerCaAccount', (id) => { registrations += 1; if (registrations === 1) throw refusal(400, 'Contact refused'); return { data: { account: { id, is_registered: true } } } })
    open({ resume: { step: 2, providerId: 3 }, acmeDomains: [{ id: 7, domain: 'example.com', dns_provider_id: 3 }] })
    type(`${P}email`, 'ops@example.com')
    fireEvent.click(await screen.findByLabelText(/acme\.proxyWizard\.tosAccept/))
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Contact refused')
    fireEvent.click(screen.getByRole('radio', { name: "Let's Encrypt (staging)" }))
    const notices = () => screen.queryAllByText(new RegExp(`^${P.replace(/\./g, '\\.')}abandoned `))
    for (let i = 0; i < 2; i++) {
      await waitFor(() => expect(screen.getByLabelText(/acme\.proxyWizard\.tosAccept/)).not.toBeDisabled())
      if (!screen.getByLabelText(/acme\.proxyWizard\.tosAccept/).checked) fireEvent.click(screen.getByLabelText(/acme\.proxyWizard\.tosAccept/))
      next()
      await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('CA refused'))
      await waitFor(() => expect(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ })).not.toBeDisabled())
    }
    expect(notices()).toHaveLength(0)
    next()
    await atStep('stepClients')
    fireEvent.click(screen.getByRole('button', { name: /acme\.proxyWizard\.stepAccount/ }))
    expect(notices()).toHaveLength(1)
    expect(notices()[0]).toHaveTextContent('"label":"Let\'s Encrypt (production)"')
  })
})

describe('step 4: clients', () => {
  const at4 = (props = {}) => open({
    resume: { step: 3, providerId: 3, accountId: 5 }, acmeDomains: [{ id: 7, domain: 'example.com', dns_provider_id: 3 }],
    caAccounts: [{ id: 5, label: 'Z', is_registered: true }], clientSettings: { ...SETTINGS, proxy_acme_account_id: 5 }, ...props,
  })

  it('gives the URL and the snippets with the URL and the first domain', () => {
    at4()
    expect(screen.getByTestId('proxy-wizard-url')).toHaveTextContent(`${BASE}/directory`)
    const certbot = screen.getByTestId('proxy-wizard-snippet-certbot-command').textContent
    expect(certbot).toContain(`--server ${BASE}/directory`)
    expect(certbot).toContain('-d example.com')
    fireEvent.click(screen.getByRole('button', { name: 'acme.sh' }))
    expect(screen.getByTestId('proxy-wizard-snippet-acmesh-command')).toHaveTextContent('--dnssleep 30')
    expect(screen.getByTestId('proxy-wizard-snippet-acmesh-file')).toHaveTextContent('dns_ucmproxy_add()')
    fireEvent.click(screen.getByRole('button', { name: 'Traefik' }))
    expect(screen.getByTestId('proxy-wizard-snippet-traefik-config')).toHaveTextContent('disableChecks: true')
    expect(screen.getByText(`${P}trustUcm`)).toBeInTheDocument()
  })

  it('names each Copy button after what it copies, the acme.sh file by its path', () => {
    at4()
    const copyOf = (name) => screen.getByRole('button', { name: `protocols.copyValue ${JSON.stringify({ name })}` })
    expect(copyOf(`${P}proxyUrl`)).toBeInTheDocument()
    expect(copyOf('certbot')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'acme.sh' }))
    expect(copyOf('~/.acme.sh/dnsapi/dns_ucmproxy.sh')).toBeInTheDocument()
    expect(copyOf('acme.sh')).toBeInTheDocument()
    expect(screen.getByText('~/.acme.sh/dnsapi/dns_ucmproxy.sh')).toBeInTheDocument()
  })

  it('says UCM requires EAB only when it does, with placeholders in the snippets', () => {
    const { unmount } = at4()
    expect(screen.queryAllByText(`${P}eabUcm`, { exact: false })).toHaveLength(0)
    expect(screen.getByTestId('proxy-wizard-snippet-certbot-command').textContent).not.toContain('<EAB_KID>')
    unmount()
    const { onOpenEab } = at4({ eabRequired: true })
    expect(screen.getAllByText(`${P}eabUcm`, { exact: false }).length).toBeGreaterThan(0)
    expect(screen.getByTestId('proxy-wizard-snippet-certbot-command').textContent).toContain('--eab-kid <EAB_KID> --eab-hmac-key <EAB_HMAC>')
    fireEvent.click(screen.getByRole('button', { name: `${P}eabUcmLink` }))
    expect(onOpenEab).toHaveBeenCalled()
  })

  it('writes the account\'s contact e-mail in the snippets', () => {
    at4({ caAccounts: [{ id: 5, label: 'Z', is_registered: true, email: 'pki@corp.example.org' }] })
    expect(screen.getByTestId('proxy-wizard-snippet-certbot-command')).toHaveTextContent('-m pki@corp.example.org')
    fireEvent.click(screen.getByRole('button', { name: 'Traefik' }))
    expect(screen.getByTestId('proxy-wizard-snippet-traefik-config')).toHaveTextContent('email: pki@corp.example.org')
  })

  it('writes the e-mail typed at step 3 in the snippets', async () => {
    open({ resume: { step: 2, providerId: 3 }, acmeDomains: [{ id: 7, domain: 'example.com', dns_provider_id: 3 }] })
    type(`${P}email`, 'ops@example.net')
    await waitFor(() => expect(screen.getByLabelText(/acme\.proxyWizard\.tosAccept/)).not.toBeDisabled())
    fireEvent.click(screen.getByLabelText(/acme\.proxyWizard\.tosAccept/))
    next()
    await atStep('stepClients')
    expect(screen.getByTestId('proxy-wizard-snippet-certbot-command')).toHaveTextContent('-m ops@example.net')
  })

  it('finishes', () => {
    const { onFinish } = at4()
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.finish' }))
    expect(onFinish).toHaveBeenCalled()
  })
})

describe('a refusal or a failed test', () => {
  const before = (a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)
  const problem = () => screen.getByTestId('proxy-wizard-problem')

  it('shows at the head of step 1, focused, with Fix and Continue anyway', async () => {
    api.testDnsProvider = record('testDnsProvider', () => { throw verdict('Bad token', 'auth') })
    open()
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' })
    expect(problem()).toContainElement(screen.getByRole('button', { name: 'atelier.wizard.fix' }))
    expect(before(problem(), screen.getByLabelText(`${P}dnsProvider`))).toBe(true)
    await waitFor(() => expect(problem()).toHaveFocus())
  })

  it('says it as step 1 does, then one line per zone with the server\'s reason as it came', async () => {
    api.testDomainAccess = record('testDomainAccess', (zone) => { throw verdict(`No zone ${zone} at the provider`) })
    open({ resume: { step: 1, providerId: 3 } })
    type(`${P}zonesAdd`, 'a.org, b.org')
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' })
    const lines = [...screen.getByRole('alert').querySelectorAll('span > span')].map((l) => l.textContent)
    const said = (zone) => `connectionTest.reasons.failed connectionTest.answer ${JSON.stringify({ message: `No zone ${zone} at the provider` })}`
    expect(lines).toEqual([
      `${P}testFailedZones`,
      `${P}zoneMessage ${JSON.stringify({ zone: 'a.org', message: said('a.org') })}`,
      `${P}zoneMessage ${JSON.stringify({ zone: 'b.org', message: said('b.org') })}`,
    ])
  })

  it('shows at the head of step 2, focused', async () => {
    api.testDomainAccess = record('testDomainAccess', () => { throw verdict('Could not create the test record') })
    open({ resume: { step: 1, providerId: 3 } })
    type(`${P}zonesAdd`, 'bad.org')
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.continueAnyway' })
    expect(problem()).toContainElement(screen.getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    expect(before(problem(), screen.getByLabelText(`${P}zonesAdd`))).toBe(true)
    await waitFor(() => expect(problem()).toHaveFocus())
  })

  it('shows at the head of step 3, focused', async () => {
    open({ resume: { step: 2, providerId: 3 }, acmeDomains: [{ id: 7, domain: 'example.com', dns_provider_id: 3 }] })
    await screen.findByTestId('proxy-wizard-tos')
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}emailInvalid`)
    expect(problem()).toContainElement(screen.getByRole('alert'))
    expect(before(problem(), screen.getByRole('radio', { name: "Let's Encrypt (production)" }))).toBe(true)
    await waitFor(() => expect(problem()).toHaveFocus())
  })
})

describe('reopening', () => {
  it('pre-selects what the setup created before its close', () => {
    open({ resume: { step: 2, providerId: 2, accountId: 6 }, caAccounts: [{ id: 5, label: 'A', is_default: true }, { id: 6, label: 'B' }] })
    expect(title()).toBe(`${P}stepAccount`)
    expect(screen.getByLabelText(`${P}account`)).toHaveValue('6')
    fireEvent.click(screen.getByRole('button', { name: /acme\.proxyWizard\.stepDns/ }))
    expect(screen.getByLabelText(`${P}dnsProvider`)).toHaveValue('2')
  })

  it('after a reload, pre-selects the default provider and the account of the default path', async () => {
    open({
      resume: {}, acmeDomains: [{ id: 7, domain: 'example.com', dns_provider_id: 3 }],
      caAccounts: [{ id: 5, label: 'A', is_default: true, is_registered: true }, { id: 6, label: 'B', is_registered: true }],
      clientSettings: { ...SETTINGS, proxy_acme_account_id: 6 },
    })
    expect(screen.getByLabelText(`${P}dnsProvider`)).toHaveValue('3')
    next()
    await atStep('stepDomains')
    next()
    await atStep('stepAccount')
    expect(screen.getByLabelText(`${P}account`)).toHaveValue('6')
  })

  it('after a reload with no default-path account, pre-selects the default account', () => {
    open({ resume: { step: 2, providerId: 3 }, caAccounts: [{ id: 5, label: 'A' }, { id: 6, label: 'B', is_default: true }] })
    expect(screen.getByLabelText(`${P}account`)).toHaveValue('6')
  })

  it('pre-selects the account of the default path over the default account', () => {
    open({ resume: { step: 2, providerId: 3 }, caAccounts: [{ id: 5, label: 'A', is_default: true }, { id: 6, label: 'B' }], clientSettings: { ...SETTINGS, proxy_acme_account_id: 6 } })
    expect(screen.getByLabelText(`${P}account`)).toHaveValue('6')
  })
})

describe('its texts', () => {
  it('keep the French non-breaking space before a colon in the failure lines', () => {
    const fr = JSON.parse(readFileSync(join(__dirname, '..', '..', '..', 'i18n', 'locales', 'fr.json'), 'utf8')).acme.proxyWizard
    expect(fr.testFailedZones).toBe('Le test a échoué\u00a0:')
    expect(fr.zoneMessage).toBe('{{zone}}\u00a0: {{message}}')
  })

  it('exist in the ten languages', () => {
    const src = readFileSync(join(__dirname, '..', 'ProxySetupWizard.jsx'), 'utf8')
    const keys = [...new Set([...src.matchAll(/\$\{P\}([A-Za-z0-9]+)/g)].map((m) => m[1]))]
      .flatMap((k) => (k === 'intro' ? [0, 1, 2, 3].map((n) => `intro${n}`) : [k]))
    expect(keys.length).toBeGreaterThan(40)
    for (const code of ['de', 'en', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']) {
      const tree = JSON.parse(readFileSync(join(__dirname, '..', '..', '..', 'i18n', 'locales', `${code}.json`), 'utf8'))
      const missing = keys.filter((k) => typeof tree.acme.proxyWizard?.[k] !== 'string' || !tree.acme.proxyWizard[k].trim())
      expect(missing, code).toEqual([])
    }
  })
})
