/**
 * One Active Directory forest in five steps: each saves through the routes the other screens use, in
 * the order the server needs (settings patched by what changes, a connector tested then created then
 * tested saved, the realm's profile created or resumed, its keytab dry run then uploaded), and a
 * reopening resumes from where it stopped or, after a reload, from what exists.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const i18n = vi.hoisted(() => ({ t: (k, p) => (p ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'en' } }))
vi.mock('react-i18next', () => ({ useTranslation: () => i18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: vi.fn() } }))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../hooks/useClipboard', () => ({ useClipboard: () => ({ copy: vi.fn(async () => true), isCopied: () => false }) }))
const platform = vi.hoisted(() => ({ fips: false }))
vi.mock('../../../lib/policyAlgorithms', () => ({ useFipsMode: () => platform.fips }))
const api = vi.hoisted(() => ({ windows: {}, ad: {}, templates: {} }))
vi.mock('../../../services', () => ({ windowsProfilesService: api.windows, adConnectorsService: api.ad, templatesService: api.templates }))

import WindowsForestWizard from '../WindowsForestWizard'
import { CONNECTION_TEST_FAILED } from '../../../services/connectionTest'
import en from '../../../i18n/locales/en.json'

const P = 'xcepWstep.forestWizard.'
const ALL = ['write:xcep', 'read:xcep', 'read:kerberos', 'write:kerberos', 'write:wstep', 'read:ad_connector', 'write:ad_connector', 'read:audit']
const CAS = [{ id: 1, refid: 'ca1', descr: 'Issuing CA', common_name: 'Issuing CA', has_private_key: true }]
const OFF = {
  xcep_enabled: false, wstep_enabled: false, kerberos_enabled: false, kerberos_spn: '', library_available: true,
  keytab_set: false, keytab_entries: [], default_profile: null,
}
const ON = { ...OFF, xcep_enabled: true, wstep_enabled: true, kerberos_enabled: true, kerberos_spn: 'HTTP/ucm.example.com' }
const CORP = { id: 4, name: 'corp', realm: 'CORP.EXAMPLE', base_dn: 'DC=corp,DC=example', servers: ['dc1.corp.example'], enabled: true, bind_password: '***', health_fresh: true, health: { state: 'up' }, last_test_result: 'ok' }
const LAB2 = { id: 5, name: 'lab2', realm: 'LAB2.EXAMPLE', base_dn: 'DC=lab2,DC=example', servers: ['dc.lab2.example'], enabled: true, bind_password: '***', health_fresh: true, health: { state: 'up' } }
const PROFILE = { id: 9, name: 'Corp', realm: 'CORP.EXAMPLE', connector_id: 4, issuing_ca_refid: 'ca1', template_ids: [], allowed_ad_group: null, enabled: true, keytab_set: false, keytab_entries: [], kerberos_refusal: 'no key for realm CORP.EXAMPLE: upload the keytab of this profile' }
const TEMPLATES = [{ id: 30, name: 'Machine', autoenroll_enabled: true, is_active: true }, { id: 31, name: 'Web', autoenroll_enabled: false, is_active: true }]

const verdict = (message) => Object.assign(new Error(message), { status: 400, data: { type: CONNECTION_TEST_FAILED, details: { reason: 'failed', servers: [{ server: 'dc1.corp.example', success: false, message: 'refused' }] } } })
const refusal = (status, message) => Object.assign(new Error(message), { status, data: {} })

let calls
let server
const record = (name, impl) => vi.fn(async (...args) => { calls.push([name, ...args]); return impl(...args) })
const names = () => calls.map((c) => c[0])
const callsOf = (name) => calls.filter((c) => c[0] === name)

beforeEach(() => {
  calls = []
  platform.fips = false
  server = { settings: { ...OFF }, connectors: [], profiles: [], profile: null, templates: TEMPLATES }
  for (const group of Object.values(api)) Object.keys(group).forEach((k) => delete group[k])
  Object.assign(api.windows, {
    getSettings: record('getSettings', () => ({ data: { ...server.settings } })),
    updateSettings: record('updateSettings', (body) => { Object.assign(server.settings, body); return { data: {}, message: 'Settings updated' } }),
    list: record('listProfiles', (params) => ({ data: server.profiles.filter((p) => !params?.q || (p.realm || '').includes(params.q) || p.name.includes(params.q)) })),
    get: record('getProfile', (id) => ({ data: server.profile && server.profile.id === id ? { ...server.profile } : { id, name: 'default', realm: null, connector_id: null } })),
    create: record('createProfile', (body) => { server.profile = { ...PROFILE, ...body, id: 9 }; return { data: server.profile } }),
    update: record('updateProfile', (id, body) => { server.profile = { ...server.profile, ...body }; return { data: server.profile } }),
    uploadKeytab: record('uploadKeytab', (id, file, opts) => ({ data: opts?.dryRun
      ? { keytab_entries: [{ principal: 'HTTP/ucm.example.com@CORP.EXAMPLE', realm: 'CORP.EXAMPLE', kvno: 3, enctype: 18 }], profile_realm: 'CORP.EXAMPLE', foreign_entries: [] }
      : { ...server.profile, keytab_set: true } })),
  })
  Object.assign(api.ad, {
    list: record('listConnectors', () => ({ data: server.connectors.map((c) => ({ ...c })) })),
    test: record('testValues', () => ({ data: { success: true, servers: [{ server: 'dc1.corp.example', success: true, message: 'bound' }] } })),
    create: record('createConnector', (body) => { const c = { ...body, id: 12, realm: 'CORP.EXAMPLE', bind_password: '***' }; server.connectors.push(c); return { data: c } }),
    update: record('updateConnector', (id, body) => ({ data: { ...body, id, realm: 'CORP.EXAMPLE', bind_password: '***' } })),
    testSaved: record('testSaved', () => ({ data: { success: true } })),
  })
  Object.assign(api.templates, { getAll: record('getTemplates', () => ({ data: server.templates })) })
})

function open({ granted = ALL, resume = {} } = {}) {
  const handlers = { onResume: vi.fn(), onClose: vi.fn() }
  const view = render(
    <MemoryRouter>
      <div className="atl">
        <WindowsForestWizard cas={CAS} hasPermission={(p) => granted.includes(p)} resume={resume} {...handlers} />
      </div>
    </MemoryRouter>,
  )
  return { ...view, ...handlers }
}

const title = () => document.getElementById('forest-wizard-step-title').textContent
const atStep = (key) => waitFor(() => expect(title()).toBe(`${P}${key}`))
const nextButton = () => document.getElementById('forest-wizard-next')
const next = () => fireEvent.click(nextButton())
// Suivant, or Terminer on the last step, no longer busy
const idle = () => waitFor(() => expect(nextButton() || document.getElementById('forest-wizard-finish')).not.toHaveAttribute('aria-busy'))
const type = (id, value) => fireEvent.change(document.getElementById(id), { target: { value } })

// Step 1 passed with the shared settings already on, landing on the connector step
async function toConnectors(opts) {
  server.settings = { ...ON }
  const view = open(opts)
  await idle()
  next()
  await atStep('stepConnector')
  await idle()
  return view
}

async function toProfile(opts) {
  server.connectors = [CORP]
  const view = await toConnectors(opts)
  next()
  await atStep('stepProfile')
  await idle()
  return view
}

const fillConnector = () => {
  type('forest-ad-name', 'corp')
  const server0 = document.querySelector('[id^="forest-ad-server-"]')
  fireEvent.change(server0, { target: { value: 'dc1.corp.example' } })
  type('forest-ad-base-dn', 'DC=corp,DC=example')
  type('forest-ad-bind-dn', 'CN=svc,DC=corp,DC=example')
  type('forest-ad-bind-password', 'secret')
}

describe('step 1: shared settings', () => {
  it('a missing Kerberos library blocks the step and Vérifier à nouveau reads again', async () => {
    server.settings = { ...OFF, library_available: false }
    open()
    await screen.findByText('xcepWstep.kerberosLibraryWarningTitle')
    expect(nextButton()).toBeDisabled()
    const reads = callsOf('getSettings').length
    server.settings.library_available = true
    fireEvent.click(document.getElementById('forest-wizard-recheck'))
    await waitFor(() => expect(callsOf('getSettings').length).toBe(reads + 1))
    await waitFor(() => expect(nextButton()).toBeEnabled())
    expect(screen.queryByText('xcepWstep.kerberosLibraryWarningTitle')).toBeNull()
  })

  it('only changed keys are patched, nothing when nothing changes', async () => {
    const { unmount } = open()
    await idle()
    // XCEP and Kerberos are ticked when off, WSTEP is left to the operator
    expect(document.getElementById('forest-wizard-xcep')).toBeChecked()
    expect(document.getElementById('forest-wizard-kerberos')).toBeChecked()
    expect(document.getElementById('forest-wizard-wstep')).not.toBeChecked()
    expect(screen.getByText(`${P}wstepTls`)).toBeInTheDocument()
    type('forest-wizard-host', ' UCM.Example.com ')
    next()
    await atStep('stepConnector')
    expect(callsOf('updateSettings')).toEqual([['updateSettings', { xcep_enabled: true, kerberos_enabled: true, kerberos_spn: 'HTTP/ucm.example.com' }]])
    unmount()

    calls = []
    server.settings = { ...ON, wstep_enabled: false, kerberos_spn: 'HTTP/UCM.example.com@CORP.EXAMPLE' }
    const second = open()
    await idle()
    expect(document.getElementById('forest-wizard-host')).toHaveValue('ucm.example.com')
    fireEvent.click(document.getElementById('forest-wizard-wstep'))
    next()
    await atStep('stepConnector')
    // The same service and host, the realm aside: the SPN is not sent
    expect(callsOf('updateSettings')).toEqual([['updateSettings', { wstep_enabled: true }]])
    second.unmount()

    calls = []
    server.settings = { ...ON }
    open()
    await idle()
    next()
    await atStep('stepConnector')
    expect(callsOf('updateSettings')).toEqual([])
  })

  it('refuses a host with a scheme, in the step', async () => {
    open()
    await idle()
    type('forest-wizard-host', 'https://ucm.example.com')
    next()
    expect(await screen.findByText(`${P}hostProblem.scheme`, { selector: '#forest-wizard-error *, #forest-wizard-error' })).toBeInTheDocument()
    expect(callsOf('updateSettings')).toEqual([])
  })

  it('the SPN is read only once a keytab is served', async () => {
    server.settings = { ...ON, kerberos_spn: 'HTTP/old.example.com', keytab_set: true }
    open()
    await idle()
    const field = document.getElementById('forest-wizard-host')
    expect(field).toHaveValue('old.example.com')
    expect(field).toHaveAttribute('readonly')
    expect(screen.getByText(`${P}hostShared`)).toBeInTheDocument()
    type('forest-wizard-host', 'new.example.com')
    next()
    await atStep('stepConnector')
    expect(callsOf('updateSettings')).toEqual([])
  })

  it('a locked SPN shows its own host, not the one a reopening carried', async () => {
    server.settings = { ...ON, kerberos_spn: 'HTTP/old.example.com', keytab_set: true }
    open({ resume: { host: 'stale.example.com' } })
    await idle()
    expect(document.getElementById('forest-wizard-host')).toHaveValue('old.example.com')
  })

  it('warns of an SPN whose service is not HTTP and keeps its service', async () => {
    server.settings = { ...ON, kerberos_spn: 'host/ucm.example.com' }
    open()
    await idle()
    expect(screen.getByText(`${P}spnNotHttp {"spn":"host/ucm.example.com"}`)).toBeInTheDocument()
    type('forest-wizard-host', 'pki.example.com')
    next()
    await atStep('stepConnector')
    expect(callsOf('updateSettings')).toEqual([['updateSettings', { kerberos_spn: 'host/pki.example.com' }]])
  })

  it('WSTEP off without write:wstep: the box disabled, the permission named, the step passes without it', async () => {
    server.settings = { ...ON, wstep_enabled: false, xcep_enabled: false }
    open({ granted: ALL.filter((p) => p !== 'write:wstep') })
    await idle()
    expect(screen.getByText(`${P}wstepPermission`)).toBeInTheDocument()
    expect(document.getElementById('forest-wizard-wstep')).toBeDisabled()
    expect(nextButton()).toBeEnabled()
    next()
    await atStep('stepConnector')
    expect(callsOf('updateSettings')).toEqual([['updateSettings', { xcep_enabled: true }]])
  })

  it('passes with WSTEP unreadable, sending nothing for it', async () => {
    const { wstep_enabled: _w, ...noWstep } = { ...ON, xcep_enabled: false }
    server.settings = noWstep
    open({ granted: ALL.filter((p) => p !== 'write:wstep') })
    await idle()
    expect(screen.getByTestId('forest-wizard-wstep-unreadable')).toBeInTheDocument()
    next()
    await atStep('stepConnector')
    expect(callsOf('updateSettings')).toEqual([['updateSettings', { xcep_enabled: true }]])
  })

  it('listener reload failed shows a warning and passes', async () => {
    server.settings = { ...ON, wstep_enabled: false }
    api.windows.updateSettings = record('updateSettings', () => ({ data: { listener_reload: 'failed', error: 'x' }, message: 'Saved; the TLS listener did not reload' }))
    open()
    await idle()
    fireEvent.click(document.getElementById('forest-wizard-wstep'))
    next()
    await atStep('stepConnector')
    const note = screen.getByText('Saved; the TLS listener did not reload').closest('.notice')
    expect(note).toHaveClass('warn')
  })
})

describe('step 2: AD connector', () => {
  it('a new connector is tested before it is created', async () => {
    await toConnectors()
    // No connector yet: the form, LDAPS on 636, enabled, named after the realm of its base DN
    expect(document.getElementById('forest-ad-port').value).toBe('636')
    expect(screen.getByText(`${P}ldapsCertificate`)).toBeInTheDocument()
    fillConnector()
    type('forest-ad-name', '')
    type('forest-ad-base-dn', 'DC=corp,DC=example')
    expect(document.getElementById('forest-ad-name')).toHaveValue('')
    type('forest-ad-name', 'corp')
    expect(screen.getByTestId('forest-wizard-realm')).toHaveTextContent('CORP.EXAMPLE')
    calls = []
    next()
    await atStep('stepProfile')
    expect(names().filter((n) => ['testValues', 'createConnector', 'testSaved'].includes(n))).toEqual(['testValues', 'createConnector', 'testSaved'])
    const [, body] = callsOf('createConnector')[0]
    expect(body).toMatchObject({ name: 'corp', port: 636, use_ssl: true, verify_ssl: true, enabled: true, servers: ['dc1.corp.example'], base_dn: 'DC=corp,DC=example' })
  })

  it('names a new connector after the realm of its base DN until a name is typed', async () => {
    await toConnectors()
    type('forest-ad-base-dn', 'DC=lab2,DC=example')
    expect(document.getElementById('forest-ad-name')).toHaveValue('LAB2.EXAMPLE')
  })

  it('a failed test offers Corriger and Continuer quand même', async () => {
    await toConnectors()
    fillConnector()
    api.ad.test = record('testValues', () => { throw verdict('Bind refused') })
    next()
    const problem = await screen.findByTestId('forest-wizard-problem')
    expect(within(problem).getByText('atelier.wizard.testFailed {"message":"Bind refused"}')).toBeInTheDocument()
    // The result of each controller shows under its row
    expect(screen.getByText('refused')).toBeInTheDocument()
    expect(callsOf('createConnector')).toEqual([])
    fireEvent.click(within(problem).getByRole('button', { name: 'atelier.wizard.fix' }))
    expect(screen.queryByTestId('forest-wizard-problem')).toBeNull()
    expect(title()).toBe(`${P}stepConnector`)
    next()
    const again = await screen.findByTestId('forest-wizard-problem')
    // Going on creates the connector: a write for the write guard
    expect(within(again).getByRole('button', { name: 'atelier.wizard.continueAnyway' })).toHaveAttribute('data-write', '')
    fireEvent.click(within(again).getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    await atStep('stepProfile')
    expect(callsOf('createConnector')).toHaveLength(1)
    expect(callsOf('testSaved')).toHaveLength(1)
  })

  it('Corriger after the creation puts, never posts again', async () => {
    await toConnectors()
    fillConnector()
    next()
    await atStep('stepProfile')
    await idle()
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('stepConnector')
    await idle()
    type('forest-ad-bind-dn', 'CN=other,DC=corp,DC=example')
    next()
    await waitFor(() => expect(screen.getByText('common.secretRequiredForTarget', { selector: '#forest-wizard-error *, #forest-wizard-error' })).toBeInTheDocument())
    type('forest-ad-bind-password', 'secret2')
    next()
    await atStep('stepProfile')
    expect(callsOf('createConnector')).toHaveLength(1)
    expect(callsOf('updateConnector')).toHaveLength(1)
    expect(callsOf('updateConnector')[0]).toEqual(['updateConnector', 12, expect.objectContaining({ bind_dn: 'CN=other,DC=corp,DC=example', bind_password: 'secret2' })])
  })

  it('the saved test runs after the creation', async () => {
    await toConnectors()
    fillConnector()
    api.ad.testSaved = record('testSaved', () => { throw verdict('No SID read') })
    next()
    await atStep('stepProfile')
    expect(names().indexOf('testSaved')).toBeGreaterThan(names().indexOf('createConnector'))
    expect(callsOf('testSaved')[0]).toEqual(['testSaved', 12])
    expect(screen.getByText(`${P}savedTestFailed {"message":"No SID read"}`).closest('.notice')).toHaveClass('warn')
  })

  it('the default profile without a connector is announced before a creation', async () => {
    server.settings = { ...ON, default_profile: { id: 1, name: 'default', realm: null, enabled: true } }
    open()
    await idle()
    next()
    await atStep('stepConnector')
    await idle()
    type('forest-ad-base-dn', 'DC=corp,DC=example')
    const notice = screen.getByTestId('forest-wizard-default-notice')
    expect(notice).toHaveTextContent(`${P}defaultGetsConnector {"name":"default"}`)
    expect(notice).toHaveTextContent(`${P}defaultTakesRealm {"realm":"CORP.EXAMPLE"}`)
  })

  it('says the default profile of another realm will differ from the connector', async () => {
    server.settings = { ...ON, default_profile: { id: 1, name: 'default', realm: 'OLD.EXAMPLE', enabled: true } }
    server.profile = { id: 1, name: 'default', realm: 'OLD.EXAMPLE', connector_id: null }
    open()
    await idle()
    next()
    await atStep('stepConnector')
    await idle()
    type('forest-ad-base-dn', 'DC=corp,DC=example')
    expect(screen.getByTestId('forest-wizard-default-notice')).toHaveTextContent(`${P}defaultRealmDiffers {"realm":"OLD.EXAMPLE"}`)
  })

  it('without write:ad_connector only existing connectors are offered, untested', async () => {
    server.connectors = [CORP]
    await toConnectors({ granted: ALL.filter((p) => p !== 'write:ad_connector') })
    expect(screen.queryByRole('radio')).toBeNull()
    expect(document.getElementById('forest-ad-name')).toBeNull()
    expect(screen.getByText(`${P}connectorAdminOnly`)).toBeInTheDocument()
    expect(screen.getByTestId('forest-wizard-connector-health')).toHaveTextContent('adConnector.healthStateUp')
    next()
    await atStep('stepProfile')
    expect(callsOf('testSaved')).toEqual([])
    expect(callsOf('testValues')).toEqual([])
  })

  it('refuses Suivant when no connector can be chosen', async () => {
    await toConnectors({ granted: ALL.filter((p) => p !== 'write:ad_connector' && p !== 'read:ad_connector') })
    expect(screen.getByText(`${P}connectorNoRead`)).toBeInTheDocument()
    expect(nextButton()).toBeDisabled()
  })

  it('tests an existing connector and offers to continue past a failure', async () => {
    server.connectors = [CORP]
    await toConnectors()
    api.ad.testSaved = record('testSaved', () => { throw verdict('down') })
    next()
    const problem = await screen.findByTestId('forest-wizard-problem')
    expect(within(problem).getByRole('link', { name: `${P}connectorFixLink` })).toHaveAttribute('href', '/settings?tab=adConnector')
    expect(within(problem).getByRole('button', { name: 'atelier.wizard.continueAnyway' })).not.toHaveAttribute('data-write')
    fireEvent.click(within(problem).getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    await atStep('stepProfile')
  })
})

describe('step 3: profile', () => {
  it('a new profile posts realm and connector from step 2', async () => {
    await toProfile()
    expect(document.getElementById('forest-wizard-profile-name')).toHaveValue('CORP.EXAMPLE')
    expect(document.getElementById('forest-wizard-profile-realm')).toHaveValue('CORP.EXAMPLE')
    fireEvent.change(document.getElementById('forest-wizard-profile-ca'), { target: { value: 'ca1' } })
    next()
    await atStep('stepKeytab')
    expect(callsOf('createProfile')).toEqual([['createProfile', {
      name: 'CORP.EXAMPLE', realm: 'CORP.EXAMPLE', connector_id: 4, issuing_ca_refid: 'ca1', template_ids: [], allowed_ad_group: null,
    }]])
  })

  it('names a new profile apart from the names taken', async () => {
    server.profiles = [{ id: 2, name: 'CORP.EXAMPLE', realm: 'OTHER.EXAMPLE' }]
    await toProfile()
    expect(document.getElementById('forest-wizard-profile-name')).toHaveValue('CORP.EXAMPLE (2)')
  })

  it('an existing profile of the realm is resumed and only changed fields are put', async () => {
    server.profiles = [{ ...PROFILE }]
    server.profile = { ...PROFILE }
    await toProfile()
    expect(screen.getByText(`${P}profileResumed {"name":"Corp"}`)).toBeInTheDocument()
    expect(document.getElementById('forest-wizard-profile-name')).toHaveValue('Corp')
    type('forest-wizard-profile-group', 'PKI Users')
    next()
    await atStep('stepKeytab')
    expect(callsOf('createProfile')).toEqual([])
    expect(callsOf('updateProfile')).toEqual([['updateProfile', 9, { allowed_ad_group: 'PKI Users' }]])
  })

  it('no autoenrollment template shows the notice with its link', async () => {
    server.templates = [{ id: 31, name: 'Web', autoenroll_enabled: false, is_active: true }, { id: 32, name: 'Old', autoenroll_enabled: true, is_active: false }]
    await toProfile()
    const notice = screen.getByTestId('forest-wizard-no-autoenroll')
    expect(within(notice).getByRole('link', { name: `${P}templatesLink` })).toHaveAttribute('href', '/templates')
  })

  it('marks the autoenrollment templates and ticks none', async () => {
    await toProfile()
    expect(screen.queryByTestId('forest-wizard-no-autoenroll')).toBeNull()
    const machine = screen.getByText('Machine').closest('label')
    expect(within(machine).getByText(`${P}autoenroll`)).toBeInTheDocument()
    expect(within(machine).getByRole('checkbox')).not.toBeChecked()
  })

  it('make default is offered only without a default and unchecked', async () => {
    const { unmount } = await toProfile()
    expect(document.getElementById('forest-wizard-default')).not.toBeChecked()
    expect(screen.getByText('xcepWstep.makeDefaultHelp')).toBeInTheDocument()
    unmount()
    server.settings = { ...ON, default_profile: { id: 1, name: 'default', realm: 'OLD.EXAMPLE', enabled: true } }
    server.profile = { id: 1, name: 'default', realm: 'OLD.EXAMPLE', connector_id: 7 }
    open()
    await idle()
    next()
    await atStep('stepConnector')
    await idle()
    next()
    await atStep('stepProfile')
    await idle()
    expect(document.getElementById('forest-wizard-default')).toBeNull()
  })

  it('passes to the profile step when the templates are not readable, and says so', async () => {
    api.templates.getAll = record('getTemplates', () => { throw refusal(403, 'Permission denied') })
    await toProfile()
    expect(screen.getByText(`${P}templatesUnreadable`)).toBeInTheDocument()
    expect(screen.queryByText('Permission denied')).toBeNull()
    expect(screen.queryByTestId('forest-wizard-no-autoenroll')).toBeNull()
    expect(document.getElementById('forest-wizard-profile-name')).toHaveValue('CORP.EXAMPLE')
  })

  it('shows another failure to read the templates as it is, not as a matter of rights', async () => {
    api.templates.getAll = record('getTemplates', () => { throw refusal(500, 'Internal error') })
    server.connectors = [CORP]
    await toConnectors()
    next()
    expect(await screen.findByText('Internal error')).toBeInTheDocument()
    expect(screen.queryByText(`${P}templatesUnreadable`)).toBeNull()
  })

  it('a reopening at the profile step without a profile names it after the realm', async () => {
    server.settings = { ...ON }
    server.connectors = [CORP]
    open({ resume: { step: 2, connectorId: 4, profileId: null } })
    await atStep('stepProfile')
    await idle()
    expect(document.getElementById('forest-wizard-profile-name')).toHaveValue('CORP.EXAMPLE')
    expect(document.getElementById('forest-wizard-profile-realm')).toHaveValue('CORP.EXAMPLE')
  })

  it('a read failing after the creation leaves one profile, put on the next Suivant', async () => {
    await toProfile()
    const get = api.windows.get
    let fail = true
    api.windows.get = record('getProfile', (id) => {
      if (fail && callsOf('createProfile').length) { fail = false; throw refusal(503, 'Service unavailable') }
      return get(id)
    })
    fireEvent.change(document.getElementById('forest-wizard-profile-ca'), { target: { value: 'ca1' } })
    next()
    expect(await screen.findByText('Service unavailable')).toBeInTheDocument()
    await idle()
    expect(title()).toBe(`${P}stepProfile`)
    next()
    await atStep('stepKeytab')
    expect(callsOf('createProfile')).toHaveLength(1)
  })

  it('shows the server refusal in the step', async () => {
    await toProfile()
    api.windows.create = record('createProfile', () => { throw refusal(409, 'realm CORP.EXAMPLE is already served') })
    fireEvent.change(document.getElementById('forest-wizard-profile-ca'), { target: { value: 'ca1' } })
    next()
    expect(await screen.findByText('realm CORP.EXAMPLE is already served')).toBeInTheDocument()
    expect(title()).toBe(`${P}stepProfile`)
  })
})

describe('step 4: keytab', () => {
  const atKeytab = async (profile = PROFILE, granted) => {
    server.settings = { ...ON }
    server.profile = { ...profile }
    const view = open({ granted, resume: { step: 3, connectorId: 4, profileId: 9 } })
    await atStep('stepKeytab')
    await idle()
    return view
  }

  it('commands carry the host, the realm and the account typed', async () => {
    await atKeytab()
    type('forest-wizard-account', 'svc-pki')
    expect(screen.getByTestId('forest-wizard-cmd-ktpass')).toHaveTextContent(
      'ktpass /out ucm-CORP.EXAMPLE.keytab /princ HTTP/ucm.example.com@CORP.EXAMPLE /mapuser svc-pki@CORP.EXAMPLE +rndPass /crypto AES256-SHA1 /ptype KRB5_NT_PRINCIPAL')
    expect(screen.getByTestId('forest-wizard-cmd-setspn')).toHaveTextContent('setspn -S HTTP/ucm.example.com svc-pki')
    fireEvent.click(screen.getByRole('button', { name: `${P}tool_ktutil` }))
    expect(screen.queryByTestId('forest-wizard-cmd-addent')).toBeNull()
    type('forest-wizard-kvno', '3')
    type('forest-wizard-salt', 'CORP.EXAMPLEsvc-pki')
    expect(screen.getByText(`${P}ktutil.ktutilNote`, { exact: false })).toBeInTheDocument()
    expect(screen.getByTestId('forest-wizard-cmd-addent').textContent).toBe(
      'addent -password -p HTTP/ucm.example.com@CORP.EXAMPLE -k 3 -e aes256-cts-hmac-sha1-96 -s CORP.EXAMPLEsvc-pki')
    expect(screen.getByTestId('forest-wizard-cmd-wkt').textContent).toBe('wkt ucm-CORP.EXAMPLE.keytab')
    expect(screen.getByTestId('forest-wizard-cmd-quit').textContent).toBe('quit')
  })

  it('names each copy button after its block, translated', async () => {
    await atKeytab()
    const copyOf = (id) => `protocols.copyValue {"name":"${P}blockLabel.${id}"}`
    for (const id of ['account', 'setspn', 'ktpass', 'check']) expect(screen.getByRole('button', { name: copyOf(id) }), id).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: `${P}tool_ktutil` }))
    type('forest-wizard-kvno', '3')
    type('forest-wizard-salt', 'CORP.EXAMPLEsvc-ucm')
    for (const id of ['setspn', 'salt', 'addent', 'wkt', 'quit']) expect(screen.getByRole('button', { name: copyOf(id) }), id).toBeInTheDocument()
  })

  it('composes no command for an account it would not quote, or a realm it does not expect', async () => {
    const { unmount } = await atKeytab()
    type('forest-wizard-account', 'svc pki')
    expect(screen.queryByTestId('forest-wizard-commands')).toBeNull()
    expect(screen.getByText(`${P}accountProblem.chars`)).toBeInTheDocument()
    unmount()
    await atKeytab({ ...PROFILE, realm: 'CORP;EXAMPLE' })
    expect(screen.queryByTestId('forest-wizard-commands')).toBeNull()
    expect(screen.getByText(`${P}realmUnexpected {"realm":"CORP;EXAMPLE"}`)).toBeInTheDocument()
    expect(document.getElementById('forest-wizard-keytab')).toBeInTheDocument()
  })

  it('says a saved SPN outside the rules leaves the commands uncomposed', async () => {
    for (const spn of ['HTTP/ucm', 'HTTP/ucm.example.com:8443']) {
      server.settings = { ...ON, kerberos_spn: spn }
      server.profile = { ...PROFILE }
      const { unmount } = open({ resume: { step: 3, connectorId: 4, profileId: 9 } })
      await atStep('stepKeytab')
      await idle()
      expect(screen.queryByTestId('forest-wizard-commands'), spn).toBeNull()
      expect(screen.getByText(`${P}spnUnexpected ${JSON.stringify({ spn })}`).closest('.notice')).toHaveClass('warn')
      unmount()
    }
  })

  it('a picked keytab is dry run and its entries listed', async () => {
    await atKeytab()
    const file = new File(['x'], 'ucm-CORP.EXAMPLE.keytab')
    fireEvent.change(document.getElementById('forest-wizard-keytab'), { target: { files: [file] } })
    await waitFor(() => expect(callsOf('uploadKeytab')).toEqual([['uploadKeytab', 9, file, { dryRun: true }]]))
    expect(await screen.findByText('HTTP/ucm.example.com@CORP.EXAMPLE (kvno 3, etype 18)')).toBeInTheDocument()
    expect(screen.queryByText(`${P}keytabNoAes`)).toBeNull()
  })

  it('warns of a keytab entry without AES256', async () => {
    await atKeytab()
    api.windows.uploadKeytab = record('uploadKeytab', () => ({ data: { keytab_entries: [{ principal: 'HTTP/ucm.example.com@CORP.EXAMPLE', realm: 'CORP.EXAMPLE', kvno: 3, enctype: 23 }], profile_realm: 'CORP.EXAMPLE', foreign_entries: [] } }))
    fireEvent.change(document.getElementById('forest-wizard-keytab'), { target: { files: [new File(['x'], 'k.keytab')] } })
    expect(await screen.findByText(`${P}keytabNoAes`)).toBeInTheDocument()
  })

  it('foreign entries block Suivant', async () => {
    await atKeytab()
    api.windows.uploadKeytab = record('uploadKeytab', () => ({ data: { keytab_entries: [{ principal: 'HTTP/x@LAB2.EXAMPLE', realm: 'LAB2.EXAMPLE', kvno: 3, enctype: 18 }], profile_realm: 'CORP.EXAMPLE', foreign_entries: ['HTTP/x@LAB2.EXAMPLE'] } }))
    fireEvent.change(document.getElementById('forest-wizard-keytab'), { target: { files: [new File(['x'], 'k.keytab')] } })
    expect(await screen.findByText('xcepWstep.keytabForeign {"entries":"HTTP/x@LAB2.EXAMPLE"}')).toBeInTheDocument()
    await idle()
    expect(nextButton()).toBeDisabled()
  })

  it('refuses a keytab too large before any request', async () => {
    await atKeytab()
    const big = new File([new Uint8Array(256 * 1024 + 1)], 'big.keytab')
    fireEvent.change(document.getElementById('forest-wizard-keytab'), { target: { files: [big] } })
    expect(screen.getByText('xcepWstep.keytabTooLarge')).toBeInTheDocument()
    expect(callsOf('uploadKeytab')).toEqual([])
  })

  it('Suivant uploads for real once', async () => {
    await atKeytab()
    const file = new File(['x'], 'k.keytab')
    fireEvent.change(document.getElementById('forest-wizard-keytab'), { target: { files: [file] } })
    await idle()
    next()
    await atStep('stepStations')
    expect(callsOf('uploadKeytab')).toEqual([['uploadKeytab', 9, file, { dryRun: true }], ['uploadKeytab', 9, file]])
    expect(screen.getByText(`${P}keytabDelete`)).toBeInTheDocument()
  })

  it('a profile with a keytab passes without a file', async () => {
    await atKeytab({ ...PROFILE, keytab_set: true, keytab_entries: [{ principal: 'HTTP/ucm.example.com@CORP.EXAMPLE', realm: 'CORP.EXAMPLE', kvno: 2, enctype: 18 }] })
    expect(screen.getByText(`${P}keytabReplace`)).toBeInTheDocument()
    next()
    await atStep('stepStations')
    expect(callsOf('uploadKeytab')).toEqual([])
  })

  it('refuses Suivant without a file for a profile without a keytab', async () => {
    await atKeytab()
    next()
    expect(await screen.findByText(`${P}keytabRequired`)).toBeInTheDocument()
    expect(callsOf('uploadKeytab')).toEqual([])
  })

  it('reads the profile again on entry and says its refusal before the commands in FIPS mode', async () => {
    platform.fips = true
    await atKeytab({ ...PROFILE, kerberos_refusal: 'Kerberos is not available in FIPS mode' })
    expect(callsOf('getProfile').length).toBeGreaterThan(0)
    const notice = screen.getByText('Kerberos is not available in FIPS mode')
    expect(notice.compareDocumentPosition(screen.getByTestId('forest-wizard-commands')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})

describe('step 5: stations', () => {
  const atStations = async (profile = PROFILE, granted) => {
    server.settings = { ...ON, kerberos_spn: 'HTTP/ucm.example.com' }
    server.profile = { ...profile }
    server.connectors = [CORP]
    const view = open({ granted, resume: { step: 4, connectorId: 4, profileId: 9 } })
    await atStep('stepStations')
    await idle()
    return view
  }

  it('kerberos_refusal null shows served, a reason shows as the server wrote it', async () => {
    const { unmount } = await atStations()
    expect(screen.getByTestId('forest-wizard-refusal')).toHaveTextContent(PROFILE.kerberos_refusal)
    unmount()
    await atStations({ ...PROFILE, kerberos_refusal: null })
    expect(screen.getByText(`${P}kerberosServed {"realm":"CORP.EXAMPLE"}`).closest('.notice')).toHaveClass('success')
  })

  it('the policy url uses the SPN host, not the page origin', async () => {
    await atStations()
    const url = document.getElementById('forest-wizard-policy-url')
    const port = window.location.port && window.location.port !== '443' ? `:${window.location.port}` : ''
    expect(url).toHaveValue(`https://ucm.example.com${port}/ADPolicyProvider_CEP_Kerberos/service.svc`)
    expect(url.value).not.toContain(window.location.hostname === 'ucm.example.com' ? '\u0000' : window.location.hostname)
    // An address behind a proxy goes into the Get-Certificate command, never saved
    type('forest-wizard-policy-url', 'https://pki.example.com/ADPolicyProvider_CEP_Kerberos/service.svc')
    expect(screen.getByTestId('forest-wizard-station-getCertificate')).toHaveTextContent(
      "Get-Certificate -Url https://pki.example.com/ADPolicyProvider_CEP_Kerberos/service.svc -Template 'Machine' -CertStoreLocation Cert:\\LocalMachine\\My")
    expect(screen.getByTestId('forest-wizard-station-klist')).toHaveTextContent('klist get HTTP/ucm.example.com')
    expect(callsOf('updateSettings')).toEqual([])
  })

  it('says a saved SPN outside the rules leaves the station commands uncomposed', async () => {
    server.settings = { ...ON, kerberos_spn: 'HTTP/ucm' }
    server.profile = { ...PROFILE }
    server.connectors = [CORP]
    open({ resume: { step: 4, connectorId: 4, profileId: 9 } })
    await atStep('stepStations')
    await idle()
    expect(screen.queryByTestId('forest-wizard-station')).toBeNull()
    expect(screen.getByText(`${P}spnUnexpected {"spn":"HTTP/ucm"}`).closest('.notice')).toHaveClass('warn')
  })

  it('names each station copy button after its block, translated', async () => {
    await atStations()
    for (const id of ['klist', 'gpupdate', 'pulse', 'getCertificate']) {
      expect(screen.getByRole('button', { name: `protocols.copyValue {"name":"${P}blockLabel.${id}"}` }), id).toBeInTheDocument()
    }
  })

  it('lists what the forest lacks', async () => {
    await atStations()
    const list = screen.getByTestId('forest-wizard-readiness')
    const row = within(list).getByText(`${P}ready.realmKey`).closest('li')
    expect(within(row).getByText(`${P}todo`)).toBeInTheDocument()
    expect(within(within(list).getByText(`${P}ready.xcep`).closest('li')).getByText('common.ok')).toBeInTheDocument()
  })

  it('says the templates are unknown, not to do, when they cannot be read', async () => {
    api.templates.getAll = record('getTemplates', () => { throw refusal(403, 'Permission denied') })
    await atStations()
    const row = within(screen.getByTestId('forest-wizard-readiness')).getByText(`${P}ready.templates`).closest('li')
    expect(within(row).getByText('common.unknown')).toBeInTheDocument()
    expect(within(row).queryByText(`${P}todo`)).toBeNull()
    expect(screen.getByText(`${P}templatesUnreadable`)).toBeInTheDocument()
  })

  it('keeps WSTEP off in À faire', async () => {
    server.settings = { ...ON, wstep_enabled: false }
    server.profile = { ...PROFILE }
    server.connectors = [CORP]
    open({ granted: ALL.filter((p) => p !== 'write:wstep'), resume: { step: 4, connectorId: 4, profileId: 9 } })
    await atStep('stepStations')
    await idle()
    const row = within(screen.getByTestId('forest-wizard-readiness')).getByText(`${P}ready.wstep`).closest('li')
    expect(within(row).getByText(`${P}todo`)).toBeInTheDocument()
  })

  it('Vérifier à nouveau reads the profile and the settings again', async () => {
    await atStations()
    const before = [callsOf('getProfile').length, callsOf('getSettings').length]
    server.profile.kerberos_refusal = null
    fireEvent.click(document.getElementById('forest-wizard-recheck-stations'))
    await screen.findByText(`${P}kerberosServed {"realm":"CORP.EXAMPLE"}`)
    expect(callsOf('getProfile').length).toBe(before[0] + 1)
    expect(callsOf('getSettings').length).toBe(before[1] + 1)
  })

  it('the audit link needs read:audit', async () => {
    const { unmount } = await atStations()
    expect(document.getElementById('forest-wizard-audit')).toHaveAttribute('href', '/audit?search=windows_enrollment.refused')
    unmount()
    await atStations(PROFILE, ALL.filter((p) => p !== 'read:audit'))
    expect(document.getElementById('forest-wizard-audit')).toBeNull()
  })

  // The real English GPO and station sentences, so a name a sentence asks for and the wizard lacks shows up
  const withEnglishGpo = async (fn) => {
    const mocked = i18n.t
    const english = (k) => k.split('.').reduce((o, part) => o?.[part], en)
    i18n.t = (k, p) => (k.startsWith(`${P}gpo`) || k === `${P}stationErrors` ? english(k).replace(/{{(\w+)}}/g, (_, n) => p?.[n] ?? `{{${n}}}`) : mocked(k, p))
    try { await fn() } finally { i18n.t = mocked }
  }

  it('asks to tick the autoenrollment box of the UCM entry, named as Windows shows it', async () => {
    await withEnglishGpo(async () => {
      await atStations()
      const policy = within(screen.getByTestId('forest-wizard-gpo')).getAllByRole('listitem')[0]
      expect(policy.textContent).not.toContain('{{')
      expect(policy.textContent).toContain('and tick Enable for automatic enrollment and renewal.')
      expect(within(policy).getByText('Enable for automatic enrollment and renewal').tagName).toBe('CODE')
    })
  })

  it('says no request reaches UCM without the autoenrollment policy', async () => {
    await withEnglishGpo(async () => {
      await atStations()
      const auto = within(screen.getByTestId('forest-wizard-gpo')).getAllByRole('listitem')[1]
      expect(auto.textContent).toContain('Without it Windows asks for nothing: no request reaches UCM, and no error on either side.')
      expect(auto.textContent).not.toContain('reads the policy')
    })
  })

  it('says where autoenrollment logs a refusal by UCM, in every language', async () => {
    await withEnglishGpo(async () => {
      await atStations()
      expect(screen.getByText(/0x803d0005/)).toHaveTextContent(
        'Under autoenrollment, open Event Viewer > Windows Logs > Application, sources CertificateServicesClient-AutoEnrollment (event 6) and CertificateServicesClient-CertEnroll (events 13 and 82): a refusal by UCM shows there as 0x80090022 (NTE_SILENT_CONTEXT).')
    })
    const locales = import.meta.glob('../../../i18n/locales/*.json', { eager: true, import: 'default' })
    for (const [file, locale] of Object.entries(locales)) {
      const text = locale.xcepWstep.forestWizard.stationErrors
      for (const part of ['CertificateServicesClient-AutoEnrollment', 'CertificateServicesClient-CertEnroll', '0x80090022 (NTE_SILENT_CONTEXT)']) expect(text, file).toContain(part)
      expect(text, file).not.toContain('\u2014')
    }
  })

  it('every language names the same Windows labels in its GPO sentences', () => {
    const locales = import.meta.glob('../../../i18n/locales/*.json', { eager: true, import: 'default' })
    const names = (text) => [...text.matchAll(/{{(\w+)}}/g)].map((m) => m[1]).sort()
    const gpoKeys = Object.keys(en.xcepWstep.forestWizard).filter((k) => k.startsWith('gpo'))
    expect(Object.keys(locales)).toHaveLength(10)
    for (const [file, locale] of Object.entries(locales)) {
      for (const k of gpoKeys) expect(names(locale.xcepWstep.forestWizard[k]), `${file} ${k}`).toEqual(names(en.xcepWstep.forestWizard[k]))
    }
  })

  it('Terminer closes and starts the next forest afresh', async () => {
    const { onClose, onResume } = await atStations()
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.finish' }))
    expect(onClose).toHaveBeenCalled()
    expect(onResume).toHaveBeenLastCalledWith({ step: 0, connectorId: null, profileId: null })
  })
})

describe('across the steps', () => {
  it('an error shows at the head of the step, focused', async () => {
    api.windows.updateSettings = record('updateSettings', () => { throw refusal(400, 'kerberos_spn must be a string') })
    open()
    await idle()
    type('forest-wizard-host', 'ucm.example.com')
    next()
    const alert = await screen.findByText('kerberos_spn must be a string')
    const box = screen.getByTestId('forest-wizard-problem')
    expect(box).toContainElement(alert)
    expect(alert.closest('[role="alert"]')).not.toBeNull()
    await waitFor(() => expect(document.activeElement).toBe(box))
    // The problem heads the step, before its first field
    expect(box.compareDocumentPosition(document.getElementById('forest-wizard-host')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('Suivant is inert while a call runs', async () => {
    let answer
    api.windows.updateSettings = record('updateSettings', () => new Promise((resolve) => { answer = resolve }))
    const { onClose } = open()
    await idle()
    type('forest-wizard-host', 'ucm.example.com')
    next()
    await waitFor(() => expect(nextButton()).toHaveAttribute('aria-busy', 'true'))
    expect(nextButton()).toBeDisabled()
    next()
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.close' }))
    expect(onClose).not.toHaveBeenCalled()
    answer({ data: {} })
    await atStep('stepConnector')
    expect(callsOf('updateSettings')).toHaveLength(1)
  })

  it('reopening resumes step, connector and profile', async () => {
    server.settings = { ...ON }
    server.connectors = [CORP]
    const { onResume, unmount } = open()
    await idle()
    next()
    await atStep('stepConnector')
    await idle()
    next()
    await atStep('stepProfile')
    await idle()
    fireEvent.change(document.getElementById('forest-wizard-profile-ca'), { target: { value: 'ca1' } })
    next()
    await atStep('stepKeytab')
    const resume = onResume.mock.calls.reduce((r, [patch]) => ({ ...r, ...patch }), {})
    expect(resume).toMatchObject({ step: 3, connectorId: 4, profileId: 9 })
    unmount()
    calls = []
    open({ resume })
    await atStep('stepKeytab')
    await idle()
    expect(callsOf('getProfile')).toEqual([['getProfile', 9]])
    expect(screen.getByTestId('forest-wizard-cmd-ktpass')).toHaveTextContent('@CORP.EXAMPLE')
  })

  it('after a reload the connector without profile and the profile of its realm are picked', async () => {
    server.connectors = [CORP, LAB2]
    server.profiles = [{ ...PROFILE }]
    server.profile = { ...PROFILE }
    await toConnectors()
    // CORP.EXAMPLE has its profile: LAB2.EXAMPLE, without one, is the forest to add
    expect(document.getElementById('forest-wizard-connector')).toHaveValue('5')
    fireEvent.change(document.getElementById('forest-wizard-connector'), { target: { value: '4' } })
    next()
    await atStep('stepProfile')
    await idle()
    // The realm's profile is looked up exactly, afresh, and resumed
    expect(callsOf('listProfiles').some(([, params]) => params?.q === 'CORP.EXAMPLE')).toBe(true)
    expect(document.getElementById('forest-wizard-profile-name')).toHaveValue('Corp')
    expect(screen.getByText(`${P}profileResumed {"name":"Corp"}`)).toBeInTheDocument()
  })
})
