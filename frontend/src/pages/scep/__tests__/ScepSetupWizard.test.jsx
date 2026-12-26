/**
 * The SCEP setup: the client, the Entra app registration (Intune), the profile, the values to report.
 * Each step saves with the routes the other views use, in the order the server needs (an app created
 * then tested by id, a profile created then its challenge generated, a global setting changed on a
 * fresh read); a second pass corrects what it created; a reopening, or a profile's dock, picks it up.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, p) => (p && Object.keys(p).length ? `${k} ${JSON.stringify(p)}` : k), i18n: { language: 'en' } }),
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showConfirm: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
const perms = vi.hoisted(() => ({ denied: [] }))
vi.mock('../../../hooks', () => ({
  usePermission: () => ({ hasPermission: (p) => !perms.denied.includes(p) }),
  useClipboard: () => ({ copy: vi.fn() }),
}))
const api = vi.hoisted(() => ({}))
const cas = vi.hoisted(() => ({}))
const settings = vi.hoisted(() => ({}))
const policies = vi.hoisted(() => ({ getEffective: vi.fn() }))
vi.mock('../../../services', () => ({ scepService: api, casService: cas, settingsService: settings, policiesService: policies }))
const download = vi.hoisted(() => ({ downloadExport: vi.fn() }))
vi.mock('../../../lib/exportDownload', () => download)

import ScepSetupWizard from '../ScepSetupWizard'
import { CONNECTION_TEST_FAILED } from '../../../services/connectionTest'
import { dateTimeOf } from '../../admin/adminDates'

const P = 'scep.wizard.'
const ORIGIN = window.location.origin
const CAS = [
  { id: 1, refid: 'r1', descr: 'Root CA', is_root: true, parent_id: null, has_private_key: true, key_type: 'RSA 4096' },
  { id: 3, refid: 'r3', descr: 'Issuing CA', is_root: false, parent_id: 1, has_private_key: true, key_type: 'RSA 2048' },
  { id: 5, refid: 'r5', descr: 'Forum CA', is_root: false, parent_id: 1, has_private_key: true, key_type: 'RSA 2048', cabf_mode: true },
]
const CLIENT_AUTH = {
  id: 11, name: 'Client Authentication', template_type: 'client_auth', is_system: true, is_active: true, validity_days: 397,
  extensions_template: { key_usage: ['digitalSignature', 'keyEncipherment'], extended_key_usage: ['clientAuth'] },
}
const TEMPLATES = [{ id: 10, name: 'Web', template_type: 'web_server', is_active: true, validity_days: 90 }, CLIENT_AUTH]
const CORP = { id: 7, name: 'Corp', tenant_id: 'corp.onmicrosoft.com', client_id: 'c-7', profile_count: 2, client_secret_set: true }
const LAB = { id: 8, name: 'Lab', tenant_id: 'lab.onmicrosoft.com', client_id: 'c-8', profile_count: 0, client_secret_set: true }
const CONFIG = { enabled: true, ca_id: null, challenge_validity: 24, challenge_validity_range: [1, 720], plain_http: false }

const verdict = (message, reason = 'auth') => Object.assign(new Error(message), { status: 400, data: { type: CONNECTION_TEST_FAILED, details: { reason } } })
const refusal = (status, message) => Object.assign(new Error(message), { status, data: {} })

let calls
let server
const record = (name, impl) => vi.fn(async (...args) => { calls.push([name, ...args]); return impl(...args) })
const names = () => calls.map((c) => c[0])
const writes = () => calls.filter((c) => !/^get/.test(c[0]))

beforeEach(() => {
  vi.clearAllMocks()
  calls = []
  perms.denied = []
  server = { config: { ...CONFIG }, profiles: [], apps: [CORP, LAB], nextProfile: 40 }
  for (const o of [api, cas, settings]) Object.keys(o).forEach((k) => delete o[k])
  Object.assign(api, {
    getConfig: record('getConfig', () => ({ data: server.config })),
    getProfiles: record('getProfiles', () => ({ data: server.profiles })),
    getIntuneApps: record('getIntuneApps', () => ({ data: server.apps })),
    updateConfig: record('updateConfig', (body) => { Object.assign(server.config, body); return { data: {} } }),
    createIntuneApp: record('createIntuneApp', (body) => ({ data: { id: 9, client_secret_set: true, profile_count: 0, ...body } })),
    updateIntuneApp: record('updateIntuneApp', (id, body) => ({ data: { id, client_secret_set: true, ...body } })),
    deleteIntuneApp: record('deleteIntuneApp', () => ({})),
    testIntuneApp: record('testIntuneApp', () => ({ data: { success: true } })),
    createProfile: record('createProfile', (body) => {
      const { challenge_password: secret, ca_id: caId, ...rest } = body
      return { data: { id: server.nextProfile, ...rest, ca_refid: CAS.find((c) => c.id === caId)?.refid, challenge_set: !!secret, ra_enabled: !!body.ra_enabled } }
    }),
    updateProfile: record('updateProfile', (id, body) => {
      const { challenge_password: secret, ca_id: caId, ...rest } = body
      return { data: { id, ...rest, ca_refid: CAS.find((c) => c.id === caId)?.refid, ...(secret ? { challenge_set: true } : {}) } }
    }),
    regenerateProfileChallenge: record('regenerateProfileChallenge', () => ({ data: { challenge: 'GEN-SECRET-1' } })),
  })
  Object.assign(cas, {
    getById: record('getById', (id) => ({ data: { id, thumbprint_sha1: `SHA1:${id}`, thumbprint_sha256: `SHA256:${id}` } })),
    export: vi.fn((id, format) => Promise.resolve({ id, format })),
  })
  Object.assign(settings, { getPublicEndpoints: record('getPublicEndpoints', () => ({ data: { protocol: { effective_url: 'http://pki.example.com:8080' } } })) })
  policies.getEffective.mockResolvedValue({ data: { fips: false } })
  notify.showConfirm.mockResolvedValue(true)
})

async function open(props = {}) {
  const handlers = { onResume: vi.fn(), onClose: vi.fn(), onFinish: vi.fn(), onEditProfile: vi.fn(), onOpenConfig: vi.fn() }
  const view = render(
    <MemoryRouter>
      <div className="atl"><ScepSetupWizard cas={CAS} templates={TEMPLATES} resume={{}} {...handlers} {...props} /></div>
    </MemoryRouter>,
  )
  await waitFor(() => expect(names()).toContain('getIntuneApps'))
  await waitFor(() => expect(screen.queryByText('common.loading')).toBeNull())
  return { ...view, ...handlers }
}

// The page keeps what the setup tells it: a reopening gets it back
const resumeOf = (onResume) => onResume.mock.calls.reduce((r, [patch]) => ({ ...r, ...patch }), {})
const next = () => fireEvent.click(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ }))
const title = () => document.getElementById('scep-wizard-step-title').textContent
const atStep = (key) => waitFor(() => expect(title()).toBe(`${P}step_${key}`))
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const pick = (name) => fireEvent.click(screen.getByRole('radio', { name }))
const stepCount = () => within(screen.getByRole('list', { name: `${P}progress` })).getAllByRole('listitem').length

async function toProfile(kind = 'intune', { ios = false } = {}) {
  pick(`${P}type_${kind}`)
  if (ios) fireEvent.click(screen.getByLabelText(`${P}platform_ios`))
  next()
  if (kind === 'intune') {
    await atStep('app')
    next()
  }
  await atStep('profile')
}

describe('step count follows the client type', () => {
  it('Intune 4, another MDM 3, a device 3, the bar redrawn on a change', async () => {
    await open()
    expect(title()).toBe(`${P}step_client`)
    expect(stepCount()).toBe(4)
    pick(`${P}type_mdm`)
    expect(stepCount()).toBe(3)
    pick(`${P}type_device`)
    expect(stepCount()).toBe(3)
    pick(`${P}type_intune`)
    expect(stepCount()).toBe(4)
  })

  it('asks for a platform, says the 30 days of a challenge for the others, and saves nothing', async () => {
    await open()
    fireEvent.click(screen.getByLabelText(`${P}platform_windows`))
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}platformsRequired`)
    pick(`${P}type_mdm`)
    expect(screen.getByText(`${P}challengeLifetime`)).toBeInTheDocument()
    next()
    await atStep('profile')
    expect(writes()).toEqual([])
  })

  it('warns in FIPS mode', async () => {
    policies.getEffective.mockResolvedValue({ data: { fips: true } })
    await open()
    expect(await screen.findByText(`${P}fips`)).toBeInTheDocument()
  })

  it('a failed read says so in step 1, Next held, until Retry reads again', async () => {
    api.getIntuneApps = record('getIntuneApps', () => { throw refusal(500, 'boom') })
    await open()
    expect(screen.getByTestId('scep-wizard-problem')).toHaveTextContent(`${P}loadFailed {"message":"boom"}`)
    expect(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ })).toBeDisabled()
    api.getIntuneApps = record('getIntuneApps', () => ({ data: [] }))
    fireEvent.click(screen.getByRole('button', { name: `${P}retry` }))
    await waitFor(() => expect(screen.getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ })).not.toBeDisabled())
  })
})

describe('SCEP off: enabling is a global PATCH on a fresh read', () => {
  it('reads the settings again, then turns SCEP on', async () => {
    server.config.enabled = false
    await open()
    expect(screen.getByTestId('scep-wizard-scep-off')).toHaveTextContent(`${P}scepOff`)
    calls = []
    fireEvent.click(screen.getByRole('button', { name: `${P}enableScep` }))
    await screen.findByText(`${P}scepEnabled`)
    expect(names()).toEqual(['getConfig', 'updateConfig'])
    expect(calls[1]).toEqual(['updateConfig', { enabled: true }])
  })

  it('changes nothing when the fresh read fails, or finds SCEP already on', async () => {
    server.config.enabled = false
    await open()
    api.getConfig = record('getConfig', () => { throw refusal(500, 'gone') })
    fireEvent.click(screen.getByRole('button', { name: `${P}enableScep` }))
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}configReadFailed {"message":"gone"}`)
    expect(names()).not.toContain('updateConfig')
    api.getConfig = record('getConfig', () => ({ data: { ...CONFIG, enabled: true } }))
    fireEvent.click(screen.getByRole('button', { name: `${P}enableScep` }))
    await screen.findByText(`${P}scepEnabled`)
    expect(names()).not.toContain('updateConfig')
  })

  it('leaves Next open: the profile may come before the server is on', async () => {
    server.config.enabled = false
    await open()
    pick(`${P}type_device`)
    next()
    await atStep('profile')
  })
})

describe('Intune app: create then test by app_id', () => {
  const fillApp = ({ tenant = 'new.onmicrosoft.com', client = 'c-new', secret = 's3cret' } = {}) => {
    type('scep.intuneTenantId', tenant)
    type('scep.intuneClientId', client)
    type('scep.intuneClientSecret', secret)
  }

  it('creates the registration, then tests it by its id', async () => {
    server.apps = []
    await open()
    next()
    await atStep('app')
    expect(screen.getByLabelText('common.name')).toHaveValue('Intune')
    fillApp()
    next()
    await atStep('profile')
    expect(writes().map((c) => c.slice(0, 2))).toEqual([
      ['createIntuneApp', { name: 'Intune', tenant_id: 'new.onmicrosoft.com', client_id: 'c-new', client_secret: 's3cret' }],
      ['testIntuneApp', { app_id: 9 }],
    ])
  })

  it('Fix corrects the same registration with every field and the secret, never a second POST', async () => {
    server.apps = []
    api.testIntuneApp = record('testIntuneApp', () => { throw verdict('AADSTS7000215: invalid secret') })
    await open()
    next()
    await atStep('app')
    fillApp()
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.fix' })
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.fix' }))
    type('common.name', 'Intune prod')
    type('scep.intuneClientSecret', 'better')
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.fix' })
    expect(names().filter((n) => n === 'createIntuneApp')).toHaveLength(1)
    expect(calls.find((c) => c[0] === 'updateIntuneApp')).toEqual(['updateIntuneApp', 9,
      { name: 'Intune prod', tenant_id: 'new.onmicrosoft.com', client_id: 'c-new', client_secret: 'better' }])
    expect(calls.filter((c) => c[0] === 'testIntuneApp').map((c) => c[1])).toEqual([{ app_id: 9 }, { app_id: 9 }])
  })

  it('refuses a new tenant without the secret typed again', async () => {
    server.apps = []
    api.testIntuneApp = record('testIntuneApp', () => { throw verdict('consent missing') })
    await open()
    next()
    await atStep('app')
    fillApp()
    next()
    fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.fix' }))
    type('scep.intuneClientSecret', '')
    type('scep.intuneTenantId', 'other.onmicrosoft.com')
    const before = calls.length
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('common.secretRequiredForTarget')
    expect(calls.length).toBe(before)
  })

  it('an existing registration is tested by its id, the most used one picked first', async () => {
    await open()
    next()
    await atStep('app')
    expect(screen.getByLabelText('scep.intuneApp')).toHaveValue('7')
    next()
    await atStep('profile')
    expect(writes()).toEqual([['testIntuneApp', { app_id: 7 }]])
  })
})

describe('twin tenant and client picks the existing app without POST', () => {
  it('uses the registration on file and says so', async () => {
    await open()
    next()
    await atStep('app')
    pick(`${P}appNew`)
    type('scep.intuneTenantId', '  corp.onmicrosoft.com ')
    type('scep.intuneClientId', ' c-7')
    type('scep.intuneClientSecret', 'whatever')
    next()
    await atStep('profile')
    expect(names()).not.toContain('createIntuneApp')
    expect(writes()).toEqual([['testIntuneApp', { app_id: 7 }]])
    expect(screen.getByText(`${P}appTwin {"name":"Corp"}`)).toBeInTheDocument()
  })
})

describe('the app the setup stands on is the one it resumes on', () => {
  it('a twin found by its tenant and client, even with a failed test', async () => {
    const first = await open()
    next()
    await atStep('app')
    pick(`${P}appNew`)
    type('scep.intuneTenantId', 'lab.onmicrosoft.com')
    type('scep.intuneClientId', 'c-8')
    type('scep.intuneClientSecret', 'whatever')
    api.testIntuneApp = record('testIntuneApp', () => { throw verdict('no consent') })
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.fix' })
    const resume = resumeOf(first.onResume)
    first.unmount()
    await open({ resume })
    await atStep('app')
    expect(screen.getByLabelText('scep.intuneApp')).toHaveValue('8')
  })

  it('a registration picked in the list, even with a failed test', async () => {
    const first = await open()
    next()
    await atStep('app')
    fireEvent.change(screen.getByLabelText('scep.intuneApp'), { target: { value: '8' } })
    const resume = resumeOf(first.onResume)
    first.unmount()
    await open({ resume })
    await atStep('app')
    expect(screen.getByLabelText('scep.intuneApp')).toHaveValue('8')
  })
})

describe('Fix / Continue anyway only on a test verdict', () => {
  it('a verdict offers both, Continue anyway goes on', async () => {
    api.testIntuneApp = record('testIntuneApp', () => { throw verdict('Unauthorized') })
    await open()
    next()
    await atStep('app')
    next()
    const problem = await screen.findByTestId('scep-wizard-problem')
    expect(problem).toHaveTextContent('atelier.wizard.testFailed {"message":"Unauthorized"}')
    expect(within(problem).getByRole('button', { name: 'atelier.wizard.fix' })).toBeInTheDocument()
    fireEvent.click(within(problem).getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    await atStep('profile')
  })

  it('an unreadable secret is a message alone', async () => {
    api.testIntuneApp = record('testIntuneApp', () => { throw verdict('Intune app 7 client secret cannot be read', 'secret_unreadable') })
    await open()
    next()
    await atStep('app')
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('Intune app 7 client secret cannot be read')
    expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
    expect(title()).toBe(`${P}step_app`)
  })

  it('a 409 is the server\'s message, and Next does not pass', async () => {
    server.apps = []
    api.createIntuneApp = record('createIntuneApp', () => { throw refusal(409, 'An app registration with this name already exists') })
    await open()
    next()
    await atStep('app')
    type('scep.intuneTenantId', 't')
    type('scep.intuneClientId', 'c')
    type('scep.intuneClientSecret', 's')
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('An app registration with this name already exists')
    expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
    expect(title()).toBe(`${P}step_app`)
  })
})

describe('abandoned app told once and deletable', () => {
  it('a registration created, then left for an existing one, is told once and deleted on confirmation', async () => {
    let first = true
    api.testIntuneApp = record('testIntuneApp', () => { if (first) { first = false; throw verdict('no consent') } return { data: { success: true } } })
    await open()
    next()
    await atStep('app')
    pick(`${P}appNew`)
    type('scep.intuneTenantId', 'new.onmicrosoft.com')
    type('scep.intuneClientId', 'c-new')
    type('scep.intuneClientSecret', 's')
    next()
    fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.fix' }))
    pick(`${P}appExisting`)
    fireEvent.change(screen.getByLabelText('scep.intuneApp'), { target: { value: '8' } })
    next()
    await atStep('profile')
    const told = () => screen.getAllByText(new RegExp(`${P.replace(/\./g, '\\.')}abandoned`))
    expect(told()).toHaveLength(1)
    expect(told()[0]).toHaveTextContent(`${P}abandoned {"name":"Intune"}`)
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('app')
    expect(told()).toHaveLength(1)
    fireEvent.click(within(screen.getByTestId('scep-wizard-abandoned')).getByRole('button', { name: 'common.delete' }))
    await waitFor(() => expect(names()).toContain('deleteIntuneApp'))
    expect(notify.showConfirm).toHaveBeenCalled()
    expect(calls.find((c) => c[0] === 'deleteIntuneApp')).toEqual(['deleteIntuneApp', 9])
    await waitFor(() => expect(screen.queryByTestId('scep-wizard-abandoned')).toBeNull())
  })

  it('a refused deletion shows the server\'s reason', async () => {
    let first = true
    api.testIntuneApp = record('testIntuneApp', () => { if (first) { first = false; throw verdict('no consent') } return { data: { success: true } } })
    api.deleteIntuneApp = record('deleteIntuneApp', () => { throw refusal(409, 'Used by profile X') })
    await open()
    next()
    await atStep('app')
    pick(`${P}appNew`)
    type('scep.intuneTenantId', 'n')
    type('scep.intuneClientId', 'c')
    type('scep.intuneClientSecret', 's')
    next()
    fireEvent.click(await screen.findByRole('button', { name: 'atelier.wizard.fix' }))
    pick(`${P}appExisting`)
    next()
    await atStep('profile')
    fireEvent.click(within(screen.getByTestId('scep-wizard-abandoned')).getByRole('button', { name: 'common.delete' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Used by profile X')
  })
})

describe('profile POST payload per type', () => {
  it('Intune: forced auto-approval, the app, the default template, no challenge', async () => {
    await open()
    await toProfile('intune')
    expect(screen.queryByLabelText(`${P}autoApprove`)).toBeNull()
    expect(screen.queryByRole('radio', { name: `${P}challengeGenerate` })).toBeNull()
    next()
    await atStep('values')
    const [, body] = calls.find((c) => c[0] === 'createProfile')
    expect(body).toEqual({
      name: `${P}nameIntuneWindows`, url_slug: 'scep-wizard-nameintunewindows', ca_id: 3, template_id: 11,
      auto_approve: true, intune_enabled: true, intune_app_id: 7, enabled: true, ra_enabled: false,
    })
    expect(names()).not.toContain('regenerateProfileChallenge')
  })

  it('another MDM: the approval chosen, no Intune, no template by default', async () => {
    await open()
    await toProfile('mdm')
    fireEvent.click(screen.getByLabelText(`${P}autoApprove`))
    expect(screen.getByText(`${P}manualQueue`)).toBeInTheDocument()
    next()
    await atStep('values')
    const [, body] = calls.find((c) => c[0] === 'createProfile')
    expect(body).toEqual({
      name: `${P}nameMdm`, url_slug: 'scep-wizard-namemdm', ca_id: 3, template_id: null,
      auto_approve: false, intune_enabled: false, intune_app_id: null, enabled: true, ra_enabled: false,
    })
  })

  it('a device: issued without approval by default, said so, turned on once its challenge exists', async () => {
    await open()
    await toProfile('device')
    expect(screen.getByLabelText(`${P}autoApprove`)).toBeChecked()
    expect(screen.getByText(`${P}autoApproveAny`)).toBeInTheDocument()
    next()
    await atStep('values')
    // The server refuses auto-approval without a challenge: the generated one comes first
    expect(calls.find((c) => c[0] === 'createProfile')[1]).toMatchObject({ auto_approve: false, intune_enabled: false, intune_app_id: null, ra_enabled: false })
    expect(names().filter((n) => /Profile|Challenge/.test(n))).toEqual(['getProfiles', 'createProfile', 'regenerateProfileChallenge', 'updateProfile', 'getProfiles'])
    expect(calls.find((c) => c[0] === 'updateProfile')).toEqual(['updateProfile', 40, { auto_approve: true }])
  })

  it('a device with its own challenge: auto-approval sent with it', async () => {
    await open()
    await toProfile('device')
    pick(`${P}challengeOwn`)
    type(`${P}challengeOwnLabel`, 'my-own-secret')
    next()
    await atStep('values')
    expect(calls.find((c) => c[0] === 'createProfile')[1]).toMatchObject({ auto_approve: true, challenge_password: 'my-own-secret' })
    expect(names()).not.toContain('updateProfile')
  })

  it('the RA only for Intune on Windows alone, from a CA that is not a root', async () => {
    await open()
    await toProfile('intune')
    pick(new RegExp(`${P.replace(/\./g, '\\.')}rootCertRoot`))
    next()
    await atStep('values')
    expect(calls.find((c) => c[0] === 'createProfile')[1]).toMatchObject({ ra_enabled: true, ca_id: 3 })
  })
})

describe('the challenge', () => {
  it('generated challenge: POST then regenerate, value shown once kept', async () => {
    const first = await open()
    await toProfile('mdm')
    next()
    await atStep('values')
    expect(names().filter((n) => /Profile|Challenge/.test(n))).toEqual(['getProfiles', 'createProfile', 'regenerateProfileChallenge', 'updateProfile', 'getProfiles'])
    expect(calls.find((c) => c[0] === 'createProfile')[1]).not.toHaveProperty('challenge_password')
    expect(calls.find((c) => c[0] === 'regenerateProfileChallenge')[1]).toBe(40)
    expect(screen.getByTestId('scep-wizard-challenge-value')).toHaveTextContent('GEN-SECRET-1')
    // Closed by mistake: the page gives the value back at the reopening
    const resume = resumeOf(first.onResume)
    first.unmount()
    server.profiles = [{ id: 40, name: `${P}nameMdm`, url_slug: 'scep-wizard-namemdm', ca_refid: 'r3', challenge_set: true, intune_enabled: false, auto_approve: true }]
    calls = []
    await open({ resume })
    await atStep('values')
    expect(screen.getByTestId('scep-wizard-challenge-value')).toHaveTextContent('GEN-SECRET-1')
    expect(names()).not.toContain('regenerateProfileChallenge')
  })

  it('own challenge sent in the POST, no regenerate', async () => {
    await open()
    await toProfile('device')
    pick(`${P}challengeOwn`)
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}challengeRequired`)
    expect(names()).not.toContain('createProfile')
    type(`${P}challengeOwnLabel`, 'my-own-secret')
    next()
    await atStep('values')
    expect(calls.find((c) => c[0] === 'createProfile')[1]).toMatchObject({ challenge_password: 'my-own-secret' })
    expect(names()).not.toContain('regenerateProfileChallenge')
  })

  it('a failed generation leaves the profile: the next pass corrects it, then generates', async () => {
    api.regenerateProfileChallenge = record('regenerateProfileChallenge', () => { throw refusal(500, 'no entropy') })
    await open()
    await toProfile('mdm')
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('no entropy')
    api.regenerateProfileChallenge = record('regenerateProfileChallenge', () => ({ data: { challenge: 'SECOND' } }))
    next()
    await atStep('values')
    expect(names().filter((n) => /Profile|Challenge/.test(n))).toEqual(['getProfiles', 'createProfile', 'regenerateProfileChallenge', 'updateProfile', 'regenerateProfileChallenge', 'updateProfile', 'getProfiles'])
    expect(screen.getByTestId('scep-wizard-challenge-value')).toHaveTextContent('SECOND')
  })
})

describe('deferred auto-approval', () => {
  it('a failed activation after the generation is replayed by the next pass', async () => {
    // The server's profile: generation sets the challenge, the first activation is refused
    const stored = {}
    let refuseActivation = true
    api.createProfile = record('createProfile', (body) => {
      const { challenge_password: _secret, ca_id: caId, ...rest } = body
      Object.assign(stored, { id: 40, ...rest, ca_refid: CAS.find((c) => c.id === caId)?.refid, challenge_set: false })
      return { data: { ...stored } }
    })
    api.regenerateProfileChallenge = record('regenerateProfileChallenge', () => {
      stored.challenge_set = true
      return { data: { challenge: 'GEN-SECRET-1' } }
    })
    api.updateProfile = record('updateProfile', (id, body) => {
      if (body.auto_approve === true && refuseActivation) { refuseActivation = false; throw refusal(500, 'database locked') }
      const { challenge_password: _secret, ca_id: caId, ...rest } = body
      Object.assign(stored, rest, caId ? { ca_refid: CAS.find((c) => c.id === caId)?.refid } : {})
      return { data: { ...stored } }
    })
    await open()
    await toProfile('device')
    expect(screen.getByLabelText(`${P}autoApprove`)).toBeChecked()
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent('database locked')
    next()
    await atStep('values')
    expect(names().filter((n) => n === 'regenerateProfileChallenge')).toHaveLength(1)
    expect(calls.filter((c) => c[0] === 'updateProfile').at(-1)).toEqual(['updateProfile', 40, { auto_approve: true }])
    expect(stored.auto_approve).toBe(true)
  })
})

describe('challenge expiry is the server\'s', () => {
  const AT = '2026-01-02T03:00:00Z'
  const ENDS = `${P}challengeEnds ${JSON.stringify({ date: dateTimeOf(new Date(Date.parse(AT) + 24 * 3600 * 1000).toISOString(), 'en') })}`
  const generatedAt = (profile) => record('regenerateProfileChallenge', () => {
    server.profiles = [{ ...profile, challenge_set: true, challenge_generated_at: AT }]
    return { data: { challenge: 'GEN-SECRET-1' } }
  })

  it('the setup reads the profile again after the generation', async () => {
    api.regenerateProfileChallenge = generatedAt({ id: 40, name: 'R', url_slug: 'r', ca_refid: 'r3', intune_enabled: false, auto_approve: true })
    await open()
    await toProfile('mdm')
    next()
    await atStep('values')
    expect(screen.getByTestId('scep-wizard-challenge')).toHaveTextContent(ENDS)
  })

  it('the dock reads the profile again after a regeneration', async () => {
    const DEVICE = { id: 51, name: 'Routers', url_slug: 'routers', ca_refid: 'r3', intune_enabled: false, auto_approve: true,
      challenge_set: true, challenge_generated_at: '2025-06-01T10:00:00Z' }
    server.profiles = [DEVICE]
    api.regenerateProfileChallenge = generatedAt(DEVICE)
    await open({ sheetId: 51 })
    fireEvent.click(screen.getByRole('button', { name: 'scep.regenerate' }))
    await screen.findByTestId('scep-wizard-challenge-value')
    await waitFor(() => expect(screen.getByTestId('scep-wizard-challenge')).toHaveTextContent(ENDS))
  })
})

describe('second pass on the profile step PATCHes the same profile', () => {
  it('with every value but enabled, its name unique without counting itself', async () => {
    server.profiles = [{ id: 2, name: `${P}nameMdm`, url_slug: 'scep-wizard-namemdm', ca_refid: 'r3' }]
    await open()
    await toProfile('mdm')
    expect(screen.getByLabelText('common.name')).toHaveValue(`${P}nameMdm (2)`)
    expect(screen.getByLabelText('scep.profileSlug')).toHaveValue('scep-wizard-namemdm-2')
    next()
    await atStep('values')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('profile')
    expect(screen.getByLabelText('common.name')).toHaveValue(`${P}nameMdm (2)`)
    expect(screen.getByLabelText('scep.profileSlug')).toHaveValue('scep-wizard-namemdm-2')
    fireEvent.click(screen.getByLabelText(`${P}autoApprove`))
    next()
    await atStep('values')
    expect(names().filter((n) => n === 'createProfile')).toHaveLength(1)
    // The first update turned auto-approval on after the generated challenge; this pass sends every value
    expect(calls.filter((c) => c[0] === 'updateProfile').at(-1)).toEqual(['updateProfile', 40, {
      name: `${P}nameMdm (2)`, url_slug: 'scep-wizard-namemdm-2', ca_id: 3, template_id: null,
      auto_approve: false, intune_enabled: false, intune_app_id: null,
    }])
  })

  it('sends the RA on a second pass only where it is offered', async () => {
    await open()
    await toProfile('intune')
    next()
    await atStep('values')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('profile')
    next()
    await atStep('values')
    expect(calls.find((c) => c[0] === 'updateProfile')[2]).toMatchObject({ ra_enabled: false })
    expect(calls.find((c) => c[0] === 'updateProfile')[2]).not.toHaveProperty('enabled')
  })
})

describe('RA rule', () => {
  const raRadio = () => screen.queryByRole('radio', { name: new RegExp(`${P.replace(/\./g, '\\.')}rootCertRoot`) })

  it('absent with iOS, with a root CA, for another MDM and a device', async () => {
    await open()
    await toProfile('intune', { ios: true })
    expect(raRadio()).toBeNull()
    expect(screen.getByText('scep.raWarning')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /step_client/ }))
    await atStep('client')
    fireEvent.click(screen.getByLabelText(`${P}platform_ios`))
    next()
    await atStep('app')
    next()
    await atStep('profile')
    expect(raRadio()).not.toBeNull()
    fireEvent.change(screen.getByLabelText('common.certificateAuthority'), { target: { value: '1' } })
    expect(raRadio()).toBeNull()
    for (const kind of ['mdm', 'device']) {
      fireEvent.click(screen.getByRole('button', { name: /step_client/ }))
      await atStep('client')
      pick(`${P}type_${kind}`)
      next()
      await atStep('profile')
      fireEvent.change(screen.getByLabelText('common.certificateAuthority'), { target: { value: '3' } })
      expect(raRadio()).toBeNull()
    }
  })

  it('disabled for a CA in CA/Browser Forum mode, with the reason', async () => {
    await open()
    await toProfile('intune')
    fireEvent.change(screen.getByLabelText('common.certificateAuthority'), { target: { value: '5' } })
    expect(raRadio()).toBeDisabled()
    expect(raRadio().closest('label')).toHaveTextContent(`${P}raCabf {"name":"Forum CA"}`)
  })

  it('503: the profile is not created, the message says so and offers to go on without the RA', async () => {
    api.createProfile = record('createProfile', () => { throw refusal(503, 'The RA certificate could not be issued: CA offline') })
    await open()
    await toProfile('intune')
    pick(new RegExp(`${P.replace(/\./g, '\\.')}rootCertRoot`))
    next()
    const problem = await screen.findByTestId('scep-wizard-problem')
    expect(problem).toHaveTextContent('The RA certificate could not be issued: CA offline')
    expect(problem).toHaveTextContent(`${P}raRefused`)
    expect(title()).toBe(`${P}step_profile`)
    fireEvent.click(within(problem).getByRole('button', { name: `${P}raWithout` }))
    expect(screen.getByRole('radio', { name: new RegExp(`${P.replace(/\./g, '\\.')}rootCertIssuing`) })).toBeChecked()
    expect(names().filter((n) => n === 'createProfile')).toHaveLength(1)
  })
})

describe('Intune requires a template, defaulting to the system client_auth one', () => {
  it('picks Client Authentication, offers no « no template »', async () => {
    await open()
    await toProfile('intune')
    const select = screen.getByLabelText('scep.profileTemplate')
    expect(select).toHaveValue('11')
    expect(within(select).queryByRole('option', { name: 'scep.noTemplate' })).toBeNull()
  })

  it('refuses to go on without one when the list has no default', async () => {
    await open({ templates: [TEMPLATES[0]] })
    await toProfile('intune')
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}templateRequired`)
    expect(names()).not.toContain('createProfile')
  })

  it('another MDM may go without, and an empty list blocks nothing', async () => {
    await open({ templates: [] })
    await toProfile('intune')
    expect(screen.getByText(`${P}noTemplates`)).toBeInTheDocument()
    next()
    await atStep('values')
    expect(calls.find((c) => c[0] === 'createProfile')[1]).toMatchObject({ template_id: null })
  })
})

describe('URL preview under the URL segment', () => {
  const preview = () => document.querySelector('.wizard-url code')
  it('in a code element, without /pkiclient.exe for Intune Windows as the value to report', async () => {
    await open()
    await toProfile('intune')
    type('scep.profileSlug', 'corp')
    expect(preview()).toHaveTextContent(/^.*\/scep\/corp$/)
  })

  it('Intune on Windows and iOS: both forms, each named by its platform', async () => {
    await open()
    await toProfile('intune', { ios: true })
    type('scep.profileSlug', 'corp')
    const forms = [...document.querySelectorAll('.wizard-url')]
    expect(forms.map((f) => f.textContent)).toEqual([
      `${P}platform_windows ${ORIGIN}/scep/corp`,
      `${P}platform_ios ${ORIGIN}/scep/corp/pkiclient.exe`,
    ])
  })

  it('with /pkiclient.exe for a device', async () => {
    await open()
    await toProfile('device')
    type('scep.profileSlug', 'routers')
    expect(preview()).toHaveTextContent(/\/scep\/routers\/pkiclient\.exe$/)
  })
})

describe('global challenge validity change: PATCH on fresh read, said as global', () => {
  it('warns before a shorter duration, then reads the settings again and changes them', async () => {
    await open()
    await toProfile('device')
    expect(screen.getByText(`${P}validityNow {"hours":24}`)).toBeInTheDocument()
    type(`${P}validityChange`, '12')
    expect(screen.getByText(`${P}validityLower {"hours":12}`)).toBeInTheDocument()
    next()
    await atStep('values')
    const steps = names().filter((n) => n !== 'getById')
    expect(steps.slice(-6)).toEqual(['createProfile', 'regenerateProfileChallenge', 'updateProfile', 'getProfiles', 'getConfig', 'updateConfig'])
    expect(calls.find((c) => c[0] === 'updateConfig')).toEqual(['updateConfig', { challenge_validity: 12 }])
  })

  it('a failed fresh read changes nothing', async () => {
    await open()
    await toProfile('device')
    type(`${P}validityChange`, '48')
    api.getConfig = record('getConfig', () => { throw refusal(500, 'down') })
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}configReadFailed {"message":"down"}`)
    expect(names()).not.toContain('updateConfig')
  })

  it('decides on the fresh value: shorter than it, the warning shows first and nothing changes', async () => {
    await open()
    await toProfile('device')
    type(`${P}validityChange`, '48')
    expect(screen.queryByText(`${P}validityLower {"hours":48}`)).toBeNull()
    server.config = { ...server.config, challenge_validity: 720 }
    next()
    expect(await screen.findByText(`${P}validityLower {"hours":48}`)).toBeInTheDocument()
    expect(screen.getByText(`${P}validityNow {"hours":720}`)).toBeInTheDocument()
    expect(screen.getByText(`${P}validityMoved {"hours":720}`)).toBeInTheDocument()
    expect(title()).toBe(`${P}step_profile`)
    expect(names()).not.toContain('updateConfig')
    next()
    await atStep('values')
    expect(calls.find((c) => c[0] === 'updateConfig')).toEqual(['updateConfig', { challenge_validity: 48 }])
  })

  it('a warning shown against the old value does not stand for the new one', async () => {
    await open()
    await toProfile('device')
    type(`${P}validityChange`, '12')
    expect(screen.getByText(`${P}validityLower {"hours":12}`)).toBeInTheDocument()
    server.config = { ...server.config, challenge_validity: 720 }
    next()
    expect(await screen.findByText(`${P}validityMoved {"hours":720}`)).toBeInTheDocument()
    expect(title()).toBe(`${P}step_profile`)
    // A new duration typed drops the line that spoke of the old one
    type(`${P}validityChange`, '1000')
    expect(screen.queryByText(`${P}validityMoved {"hours":720}`)).toBeNull()
    type(`${P}validityChange`, '12')
    expect(names()).not.toContain('updateConfig')
    next()
    await atStep('values')
    expect(calls.find((c) => c[0] === 'updateConfig')).toEqual(['updateConfig', { challenge_validity: 12 }])
  })

  it('changes nothing when the fresh value already is the one typed', async () => {
    await open()
    await toProfile('device')
    type(`${P}validityChange`, '48')
    server.config = { ...server.config, challenge_validity: 48 }
    next()
    await atStep('values')
    expect(names()).not.toContain('updateConfig')
  })

  it('refuses a duration out of its range', async () => {
    await open()
    await toProfile('device')
    type(`${P}validityChange`, '1000')
    next()
    expect(await screen.findByRole('alert')).toHaveTextContent(`${P}validityRange {"min":1,"max":720}`)
    expect(names()).not.toContain('createProfile')
  })
})

describe('reopening resumes', () => {
  it('pre-selects the app and the profile created before the close', async () => {
    server.apps = []
    const first = await open()
    next()
    await atStep('app')
    type('scep.intuneTenantId', 'new.onmicrosoft.com')
    type('scep.intuneClientId', 'c-new')
    type('scep.intuneClientSecret', 's')
    next()
    await atStep('profile')
    next()
    await atStep('values')
    const resume = resumeOf(first.onResume)
    first.unmount()
    server.apps = [{ id: 9, name: 'Intune', tenant_id: 'new.onmicrosoft.com', client_id: 'c-new', profile_count: 1, client_secret_set: true }]
    server.profiles = [{ id: 40, name: `${P}nameIntuneWindows`, url_slug: 'scep-wizard-nameintunewindows', ca_refid: 'r3', template_id: 11,
      intune_enabled: true, intune_app_id: 9, auto_approve: true, ra_enabled: false }]
    calls = []
    await open({ resume })
    await atStep('values')
    fireEvent.click(screen.getByRole('button', { name: /step_app/ }))
    await atStep('app')
    expect(screen.getByLabelText('scep.intuneApp')).toHaveValue('9')
    next()
    await atStep('profile')
    expect(screen.getByLabelText('common.name')).toHaveValue(`${P}nameIntuneWindows`)
    expect(screen.getByLabelText('common.certificateAuthority')).toHaveValue('3')
    next()
    await atStep('values')
    expect(names()).not.toContain('createProfile')
    expect(calls.find((c) => c[0] === 'updateProfile')[1]).toBe(40)
  })
})

describe('reopening resumes the app step', () => {
  it('pre-selects the app created before the close, over the most used one', async () => {
    server.apps = [CORP]
    const first = await open()
    next()
    await atStep('app')
    pick(`${P}appNew`)
    type('scep.intuneTenantId', 'new.onmicrosoft.com')
    type('scep.intuneClientId', 'c-new')
    type('scep.intuneClientSecret', 's')
    next()
    await atStep('profile')
    const resume = resumeOf(first.onResume)
    first.unmount()
    server.apps = [CORP, { id: 9, name: 'Intune', tenant_id: 'new.onmicrosoft.com', client_id: 'c-new', profile_count: 0, client_secret_set: true }]
    await open({ resume })
    await atStep('profile')
    fireEvent.click(screen.getByRole('button', { name: /step_app/ }))
    await atStep('app')
    expect(screen.getByLabelText('scep.intuneApp')).toHaveValue('9')
  })
})

describe('reopening after a failed test of the app it created', () => {
  it('pre-selects that app over the most used one, and tests it', async () => {
    const MADE = { id: 9, name: 'Intune', tenant_id: 'new.onmicrosoft.com', client_id: 'c-new', profile_count: 0, client_secret_set: true }
    server.apps = [CORP, LAB, MADE]
    await open({ resume: { type: 'intune', platforms: { windows: true }, step: 1, createdAppId: 9 } })
    await atStep('app')
    expect(screen.getByLabelText('scep.intuneApp')).toHaveValue('9')
    next()
    await atStep('profile')
    expect(calls.find((c) => c[0] === 'testIntuneApp')).toEqual(['testIntuneApp', { app_id: 9 }])
  })
})

describe('reopening after a new app whose test failed, past one that passed', () => {
  it('pre-selects the app created last, not the one tested before', async () => {
    const first = await open()
    next()
    await atStep('app')
    next()
    await atStep('profile')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.previous' }))
    await atStep('app')
    pick(`${P}appNew`)
    type('scep.intuneTenantId', 'new.onmicrosoft.com')
    type('scep.intuneClientId', 'c-new')
    type('scep.intuneClientSecret', 's')
    api.testIntuneApp = record('testIntuneApp', () => { throw verdict('no consent') })
    next()
    await screen.findByRole('button', { name: 'atelier.wizard.fix' })
    const resume = resumeOf(first.onResume)
    first.unmount()
    server.apps = [CORP, LAB, { id: 9, name: 'Intune', tenant_id: 'new.onmicrosoft.com', client_id: 'c-new', profile_count: 0, client_secret_set: true }]
    await open({ resume })
    await atStep('app')
    expect(screen.getByLabelText('scep.intuneApp')).toHaveValue('9')
  })
})

describe('opened from the dock', () => {
  const RA_PROFILE = { id: 50, name: 'Windows RA', url_slug: 'win-ra', ca_refid: 'r3', template_id: 11, intune_enabled: true,
    intune_app_id: 7, auto_approve: true, ra_enabled: true, enabled: true }
  const DEVICE_PROFILE = { id: 51, name: 'Routers', url_slug: 'routers', ca_refid: 'r3', template_id: null, intune_enabled: false,
    auto_approve: true, challenge_set: true, challenge_generated_at: '2026-12-01T10:00:00Z', enabled: true }

  it('shows the last step only, with the profile\'s fields', async () => {
    server.profiles = [RA_PROFILE]
    await open({ sheetId: 50 })
    expect(title()).toBe(`${P}step_values`)
    expect(stepCount()).toBe(1)
    expect(screen.queryByRole('button', { name: 'atelier.wizard.previous' })).toBeNull()
    expect(screen.getByTestId('scep-wizard-url-windows')).toHaveTextContent(`${ORIGIN}/scep/win-ra`)
  })

  it('an RA profile: Windows names the root, iOS says the RA was not tried', async () => {
    server.profiles = [RA_PROFILE]
    await open({ sheetId: 50 })
    const facts = await screen.findByTestId('scep-wizard-facts-windows')
    expect(within(facts).getByText('Root CA')).toBeInTheDocument()
    await waitFor(() => expect(facts).toHaveTextContent('SHA1:1'))
    const tabs = screen.getByRole('tablist')
    const windows = within(tabs).getByRole('tab', { name: `${P}platform_windows` })
    expect(windows).toHaveAttribute('aria-selected', 'true')
    fireEvent.keyDown(windows, { key: 'ArrowRight' })
    expect(within(tabs).getByRole('tab', { name: `${P}platform_ios` })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel')).toHaveTextContent('scep.raWarning')
    expect(screen.getByTestId('scep-wizard-url-ios')).toHaveTextContent(`${ORIGIN}/scep/win-ra/pkiclient.exe`)
    expect(within(screen.getByTestId('scep-wizard-facts-ios')).getByText('Issuing CA')).toBeInTheDocument()
  })

  it('opened from the dock, the wizard never writes the profile', async () => {
    server.profiles = [DEVICE_PROFILE]
    const { onFinish, onEditProfile } = await open({ sheetId: 51 })
    expect(screen.getByTestId('scep-wizard-challenge')).toHaveTextContent('scep.challengeHidden')
    fireEvent.click(screen.getByRole('button', { name: `${P}editProfile` }))
    expect(onEditProfile).toHaveBeenCalledWith(expect.objectContaining({ id: 51 }))
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.finish' }))
    expect(onFinish).toHaveBeenCalledWith(51)
    expect(names().filter((n) => /Profile$/.test(n) && n !== 'getProfiles')).toEqual([])
  })

  it('regenerates a hidden challenge after a confirmation, and shows the new value', async () => {
    server.profiles = [DEVICE_PROFILE]
    await open({ sheetId: 51 })
    fireEvent.click(screen.getByRole('button', { name: 'scep.regenerate' }))
    await screen.findByTestId('scep-wizard-challenge-value')
    expect(notify.showConfirm).toHaveBeenCalled()
    expect(screen.getByTestId('scep-wizard-challenge-value')).toHaveTextContent('GEN-SECRET-1')
  })

  it('a regeneration from the dock leaves the challenge the setup keeps for its own profile', async () => {
    server.profiles = [DEVICE_PROFILE]
    const { onResume } = await open({ sheetId: 51, resume: { profileId: 40, challenge: { profileId: 40, value: 'X' } } })
    fireEvent.click(screen.getByRole('button', { name: 'scep.regenerate' }))
    await screen.findByTestId('scep-wizard-challenge-value')
    expect(onResume.mock.calls.filter(([patch]) => 'challenge' in patch)).toEqual([])
  })

  it('a device: the Cisco snippet on the HTTP address when SCEP serves over HTTP', async () => {
    server.config.plain_http = true
    server.profiles = [DEVICE_PROFILE]
    await open({ sheetId: 51 })
    await waitFor(() => expect(screen.getByTestId('scep-wizard-url-http')).toHaveTextContent('http://pki.example.com:8080/scep/routers/pkiclient.exe'))
    expect(screen.getByTestId('scep-wizard-cisco')).toHaveTextContent('enrollment url http://pki.example.com:8080/scep/routers/pkiclient.exe')
  })

  it('without read:settings, the HTTP address is pointed to; HTTP off, the setting is named', async () => {
    perms.denied = ['read:settings']
    server.config.plain_http = true
    server.profiles = [DEVICE_PROFILE]
    const first = await open({ sheetId: 51 })
    expect(screen.getByTestId('scep-wizard-http')).toHaveTextContent(`${P}httpSeeSettings`)
    expect(screen.getByTestId('scep-wizard-cisco')).toHaveTextContent(`enrollment url ${ORIGIN}/scep/routers/pkiclient.exe`)
    expect(names()).not.toContain('getPublicEndpoints')
    first.unmount()
    server.config.plain_http = false
    const second = await open({ sheetId: 51 })
    expect(screen.getByText(`${P}plainHttpOff`)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: `${P}plainHttpLink` }))
    expect(second.onOpenConfig).toHaveBeenCalled()
  })

  it('says where to read a thumbprint the operator may not read', async () => {
    cas.getById = record('getById', () => { throw refusal(403, 'Forbidden') })
    server.profiles = [DEVICE_PROFILE]
    await open({ sheetId: 51 })
    await waitFor(() => expect(screen.getByTestId('scep-wizard-facts-device')).toHaveTextContent(`${P}seeCasPage`))
  })

  it('every address follows the public address typed', async () => {
    server.profiles = [RA_PROFILE]
    await open({ sheetId: 50 })
    type(`${P}publicBase`, 'https://UCMProxy-contoso.msappproxy.net/')
    expect(screen.getByTestId('scep-wizard-url-windows')).toHaveTextContent(/^https:\/\/UCMProxy-contoso\.msappproxy\.net\/scep\/win-ra$/)
  })
})

describe('a CA this operator does not see is not called outside UCM', () => {
  it('the issuing CA missing from the list: not visible here', async () => {
    server.profiles = [{ id: 60, name: 'Win', url_slug: 'win', ca_refid: 'r9', template_id: 11, intune_enabled: true, intune_app_id: 7, auto_approve: true, enabled: true }]
    await open({ sheetId: 60 })
    const facts = await screen.findByTestId('scep-wizard-facts-windows')
    expect(facts).toHaveTextContent(`${P}caHidden`)
    expect(facts).not.toHaveTextContent(`${P}rootOutside`)
  })

  it('the device CA missing from the list: not visible here', async () => {
    server.profiles = [{ id: 61, name: 'Routers', url_slug: 'routers', ca_refid: 'r9', intune_enabled: false, challenge_set: true }]
    await open({ sheetId: 61 })
    expect(screen.getByTestId('scep-wizard-facts-device')).toHaveTextContent(`${P}caHidden`)
  })

  it('a parent missing from the list: not visible here; a chain without parent: outside UCM', async () => {
    server.profiles = [{ id: 51, name: 'Routers', url_slug: 'routers', ca_refid: 'r3', intune_enabled: false, challenge_set: true }]
    const first = await open({ sheetId: 51, cas: [CAS[1]] })
    expect(screen.getByTestId('scep-wizard-trusted-device')).toHaveTextContent(`${P}caHidden`)
    expect(screen.getByTestId('scep-wizard-trusted-device')).not.toHaveTextContent(`${P}rootOutside`)
    first.unmount()
    await open({ sheetId: 51, cas: [{ ...CAS[1], parent_id: null }] })
    expect(screen.getByTestId('scep-wizard-trusted-device')).toHaveTextContent(`${P}rootOutside`)
  })
})

describe('the RA choice names a root this operator does not see in a sentence of its own', () => {
  const rootLabel = () => screen.getByRole('radio', { name: new RegExp(`${P.replace(/\./g, '\\.')}rootCertRoot`) }).closest('label').textContent
  it('a hidden root: its own text, the hidden-CA words not spliced in as a name', async () => {
    await open({ cas: [CAS[1]] })
    await toProfile('intune')
    expect(rootLabel()).toBe(`${P}rootCertRootHidden`)
  })

  it('a root outside UCM: its own text', async () => {
    await open({ cas: [{ ...CAS[1], parent_id: null }] })
    await toProfile('intune')
    expect(rootLabel()).toBe(`${P}rootCertRootOutside`)
  })

  it('a root in the list is named', async () => {
    await open()
    await toProfile('intune')
    expect(rootLabel()).toBe(`${P}rootCertRoot {"name":"Root CA"}`)
  })
})

describe('.cer download asks the DER export', () => {
  it('per CA of the chain, saved as <name>.cer', async () => {
    server.profiles = [{ id: 51, name: 'Routers', url_slug: 'routers', ca_refid: 'r3', intune_enabled: false, challenge_set: true }]
    await open({ sheetId: 51 })
    const trusted = screen.getByTestId('scep-wizard-trusted-device')
    expect(within(trusted).getAllByRole('listitem').map((li) => li.querySelector('strong').textContent)).toEqual(['Root CA', 'Issuing CA'])
    fireEvent.click(within(trusted).getByRole('button', { name: `${P}downloadCa {"name":"Issuing CA"}` }))
    await waitFor(() => expect(download.downloadExport).toHaveBeenCalled())
    expect(cas.export).toHaveBeenCalledWith(3, 'der')
    expect(download.downloadExport.mock.calls[0][1]).toEqual({ format: 'cer', name: 'Issuing CA' })
  })
})

describe('its texts', () => {
  const LOCALES = join(__dirname, '..', '..', '..', 'i18n', 'locales')
  const tree = (code) => JSON.parse(readFileSync(join(LOCALES, `${code}.json`), 'utf8')).scep.wizard
  // Names of products and of Intune's own values: the same in every language
  const SAME = ['type_intune', 'platform_windows', 'platform_ios', 'nameIntune', 'nameIntuneWindows', 'nameMdm', 'nameIntuneIos', 'step_client', 'typeLegend']

  it('French texts follow the house rules', () => {
    const fr = tree('fr')
    for (const [key, text] of Object.entries(fr)) {
      expect(text, key).not.toMatch(/—/)
      expect(text, key).not.toMatch(/\bCA\b(?!\/Browser)/)
      expect(text, key).not.toMatch(/[Cc]ourriel/)
      expect(text, key).not.toMatch(/'/)
    }
    expect(fr.title).toBe('Configurer SCEP')
  })

  it('name the challenge password and the URL segment as the SCEP page does', () => {
    const fr = tree('fr')
    const en = tree('en')
    const zh = tree('zh')
    for (const [key, text] of Object.entries(fr)) {
      expect(text, key).not.toMatch(/\bchallenge\b/i)
      expect(text, key).not.toMatch(/\b[Ll]’adresse prend|son adresse/)
    }
    for (const [key, text] of Object.entries(en)) {
      expect(text, key).not.toMatch(/\bchallenges?\b(?! passwords?)/i)
      expect(text, key).not.toMatch(/The address takes|its address/)
    }
    for (const [key, text] of Object.entries(zh)) expect(text, key).not.toMatch(/质询/)
  })

  it('exist in the ten languages, translated', () => {
    const src = readFileSync(join(__dirname, '..', 'ScepSetupWizard.jsx'), 'utf8')
    const en = tree('en')
    const used = [...new Set([...src.matchAll(/\$\{P\}([A-Za-z0-9_]+)`/g)].map((m) => m[1]))]
    expect(used.length).toBeGreaterThan(40)
    expect(used.filter((k) => !en[k])).toEqual([])
    for (const code of ['de', 'es', 'fr', 'it', 'ja', 'pt', 'ru', 'uk', 'zh']) {
      const other = tree(code)
      expect(Object.keys(en).filter((k) => typeof other[k] !== 'string' || !other[k].trim()), code).toEqual([])
      expect(Object.keys(en).filter((k) => !SAME.includes(k) && other[k] === en[k]), code).toEqual([])
    }
  })
})
