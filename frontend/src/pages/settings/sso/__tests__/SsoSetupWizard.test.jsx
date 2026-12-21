/**
 * The SSO setup wizard: type and preset, the exchange saved disabled then tested, the trial on the
 * saved provider, the roles from the groups received, the activation by PUT after a fresh read.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, act, within, cleanup } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, vars) => (vars ? `${key} ${JSON.stringify(vars)}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../../contexts', () => ({
  useNotification: () => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }),
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
}))

const sso = vi.hoisted(() => ({
  getProviders: vi.fn(), getProvider: vi.fn(), createProvider: vi.fn(), updateProvider: vi.fn(),
  toggleProvider: vi.fn(), testProvider: vi.fn(), testMapping: vi.fn(), fetchIdpMetadata: vi.fn(),
  getSamlSpInfo: vi.fn(), startSignInTest: vi.fn(), getSignInTest: vi.fn(),
}))
vi.mock('../../../../services', () => ({
  ssoService: sso,
  rolesService: { listRoles: vi.fn(() => Promise.resolve({ data: [] })) },
}))
// The sign-in panel opens a window and polls: here a button hands the test's report over, as the panel does
const trial = vi.hoisted(() => ({ report: null }))
vi.mock('../SignInTestPanel', async () => {
  const { default: SignInTestReport } = await vi.importActual('../SignInTestReport')
  const { useState } = await vi.importActual('react')
  return {
    default: function FakePanel({ onReport, formData, handleChange, mapWrites }) {
      const [shown, setShown] = useState(null)
      return (
        <>
          <button type="button" onClick={() => { setShown(trial.report); onReport?.(trial.report) }}>deliver-report</button>
          {shown && <SignInTestReport report={shown} formData={formData} handleChange={handleChange} mapWrites={mapWrites} />}
        </>
      )
    },
  }
})

import SsoSetupWizard from '../SsoSetupWizard'
import { CONNECTION_TEST_FAILED } from '../../../../services/connectionTest'

const failed = (message, reason) => Object.assign(new Error(message), {
  data: { type: CONNECTION_TEST_FAILED, error: true, message, details: { reason } },
})
const ok = (data) => Promise.resolve({ data })
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })

const next = async () => { await act(async () => { fireEvent.click(document.getElementById('sso-wizard-next')) }); await flush() }
const type = (id, value) => fireEvent.change(document.getElementById(id), { target: { value } })
const pick = (label) => fireEvent.click(screen.getByLabelText(label))
const problem = () => document.getElementById('sso-wizard-error')
const stepTitle = () => document.getElementById('sso-wizard-step-title').textContent

const CREATED = { id: 7, name: 'OpenID Connect', provider_type: 'oauth2', enabled: false, oauth2_client_secret: '***',
  role_mapping: {}, default_role: 'viewer', auto_create_users: true, sync_role_on_login: false, attribute_mapping: {} }

let resume
const open = (props = {}) => {
  resume = { ...(props.resume || {}) }
  const onClose = vi.fn()
  const onFullForm = vi.fn()
  const utils = render(<SsoSetupWizard type="oauth2" providers={[]} onResume={(p) => Object.assign(resume, p)}
    onClose={onClose} onFullForm={onFullForm} {...props} />)
  return { onClose, onFullForm, ...utils }
}

// Step 1 to step 2 with the OIDC « Other » preset, then the values the exchange needs
const toOidcExchange = async (props) => {
  const handles = open(props)
  await flush()
  await next()
  type('sso-oauth2-client-id', 'ucm')
  type('sso-oauth2-client-secret', 's3cret')
  type('sso-oauth2-auth-url', 'https://idp.example/authorize')
  type('sso-oauth2-token-url', 'https://idp.example/token')
  return handles
}

beforeEach(() => {
  for (const fn of Object.values(sso)) fn.mockReset()
  sso.getProviders.mockImplementation(() => ok([]))
  sso.createProvider.mockImplementation((body) => ok({ ...CREATED, ...body, oauth2_client_secret: body.oauth2_client_secret ? '***' : null, id: 7 }))
  sso.updateProvider.mockImplementation((id, body) => ok({ ...CREATED, ...body, id }))
  sso.testProvider.mockImplementation(() => ok({ success: true }))
  sso.getSamlSpInfo.mockImplementation(() => ok({ entity_id: 'https://ucm.example/api/v2/sso', acs_url: 'https://ucm.example/acs',
    slo_url: 'https://ucm.example/slo', metadata_url: 'https://ucm.example/meta', origin_configured: true }))
  trial.report = null
})

describe('SSO setup wizard, step 1', () => {
  it('step 1 lists a type that already has a provider as unavailable', async () => {
    open({ providers: [{ id: 3, provider_type: 'saml', name: 'corp', enabled: true }] })
    const saml = screen.getByRole('radio', { name: /^sso\.wizard\.type_saml/ })
    expect(saml).toBeDisabled()
    expect(saml.closest('label')).toHaveTextContent('sso.wizard.typeTaken')
    expect(screen.getByLabelText('sso.wizard.type_oauth2')).not.toBeDisabled()
    expect(screen.getByLabelText('sso.wizard.type_ldap')).not.toBeDisabled()
    // A named radio group: the arrows move within it
    expect(screen.getByLabelText('sso.wizard.type_ldap')).toHaveAttribute('name', 'sso-wizard-type')
    await next()
    expect(sso.createProvider).not.toHaveBeenCalled()
    expect(sso.getProviders).not.toHaveBeenCalled()
  })

  it('opens the full form for the type and the provider it saved', async () => {
    const { onFullForm } = open()
    pick('sso.wizard.type_ldap')
    fireEvent.click(screen.getByTestId('sso-wizard-full-form'))
    expect(onFullForm).toHaveBeenCalledWith('ldap', null)
  })

  it('starts Google and GitHub without account creation, the others with it', async () => {
    open()
    pick('Google')
    await next()
    type('sso-oauth2-client-id', 'g')
    type('sso-oauth2-client-secret', 's')
    await next()
    expect(sso.createProvider.mock.calls[0][0]).toMatchObject({ auto_create_users: false, oauth2_issuer: 'https://accounts.google.com', name: 'Google' })
  })
})

describe('SSO setup wizard, step 2', () => {
  it('step 2 creates once: POST with enabled false, then test', async () => {
    await toOidcExchange()
    await next()
    expect(sso.getProviders).toHaveBeenCalledTimes(1)
    expect(sso.createProvider).toHaveBeenCalledTimes(1)
    const body = sso.createProvider.mock.calls[0][0]
    expect(body).toMatchObject({ provider_type: 'oauth2', enabled: false, name: 'OpenID Connect', oauth2_client_id: 'ucm',
      oauth2_client_secret: 's3cret', oauth2_scopes: ['openid', 'profile', 'email'] })
    expect(body).not.toHaveProperty('display_name')
    expect(body).not.toHaveProperty('is_default')
    expect(body).not.toHaveProperty('enforce_2fa')
    expect(sso.testProvider).toHaveBeenCalledWith(7)
    expect(sso.getProviders.mock.invocationCallOrder[0]).toBeLessThan(sso.createProvider.mock.invocationCallOrder[0])
    expect(sso.createProvider.mock.invocationCallOrder[0]).toBeLessThan(sso.testProvider.mock.invocationCallOrder[0])
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
    expect(screen.getByText('sso.wizard.passed_oauth2')).toBeInTheDocument()
    expect(resume).toMatchObject({ providerId: 7, step: 2, type: 'oauth2' })
  })

  it('Fix after creation sends PUT with every value, never a second POST', async () => {
    sso.testProvider.mockImplementationOnce(() => Promise.reject(failed('HEAD refused', 'unreachable')))
    await toOidcExchange()
    await next()
    fireEvent.click(screen.getByRole('button', { name: 'atelier.wizard.fix' }))
    sso.getProviders.mockImplementation(() => ok([{ ...CREATED }]))
    type('sso-oauth2-auth-url', 'https://idp.example/authorize2')
    await next()
    expect(sso.createProvider).toHaveBeenCalledTimes(1)
    expect(sso.updateProvider).toHaveBeenCalledTimes(1)
    const [id, body] = sso.updateProvider.mock.calls[0]
    expect(id).toBe(7)
    expect(body).toMatchObject({ name: 'OpenID Connect', oauth2_client_id: 'ucm', oauth2_client_secret: 's3cret',
      oauth2_auth_url: 'https://idp.example/authorize2', oauth2_token_url: 'https://idp.example/token',
      oauth2_scopes: ['openid', 'profile', 'email'], id_token_verify: true, oauth2_verify_ssl: true })
    expect(body).not.toHaveProperty('enabled')
    expect(body).not.toHaveProperty('provider_type')
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
  })

  it('Fix / Continue anyway only on a test verdict; secret_unreadable and a plain 400 block', async () => {
    sso.testProvider.mockImplementationOnce(() => Promise.reject(failed('HEAD refused', 'unreachable')))
    await toOidcExchange()
    await next()
    const box = screen.getByTestId('sso-wizard-problem')
    expect(box).toHaveTextContent('connectionTest.reasons.unreachable')
    expect(box).toHaveTextContent('HEAD refused')
    expect(box).not.toHaveTextContent('(unreachable)')
    fireEvent.click(within(box).getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    expect(stepTitle()).toBe('sso.wizard.stepTrial')

    for (const refusal of [failed('cannot read the secret', 'secret_unreadable'), new Error('Authorization URL targets loopback')]) {
      cleanup()
      sso.createProvider.mockClear()
      sso.testProvider.mockImplementationOnce(() => Promise.reject(refusal))
      await toOidcExchange()
      await next()
      expect(problem()).toHaveTextContent(refusal.message)
      expect(screen.queryByRole('button', { name: 'atelier.wizard.continueAnyway' })).toBeNull()
      expect(stepTitle()).toBe('sso.wizard.stepExchange')
    }
  })

  it('shows a refusal of the creation in the step, which does not pass', async () => {
    sso.createProvider.mockImplementationOnce(() => Promise.reject(new Error('oauth2_auth_url: Cannot resolve host idp.example')))
    await toOidcExchange()
    await next()
    expect(problem()).toHaveTextContent('Cannot resolve host')
    expect(sso.testProvider).not.toHaveBeenCalled()
    expect(stepTitle()).toBe('sso.wizard.stepExchange')
  })

  it('step 2 reads the providers again before POST and loads an unknown disabled provider of the type, saved at the next click by PUT', async () => {
    const found = { ...CREATED, id: 12, name: 'Corp IdP', oauth2_client_id: 'theirs', oauth2_auth_url: 'https://corp.example/a', enabled: false }
    sso.getProviders.mockImplementation(() => ok([found]))
    await toOidcExchange()
    await next()
    expect(sso.createProvider).not.toHaveBeenCalled()
    expect(sso.updateProvider).not.toHaveBeenCalled()
    expect(screen.getByText('sso.wizard.foundDisabled {"name":"Corp IdP"}')).toBeInTheDocument()
    expect(document.getElementById('sso-oauth2-client-id')).toHaveValue('theirs')
    expect(resume.providerId).toBe(12)
    await next()
    expect(sso.createProvider).not.toHaveBeenCalled()
    expect(sso.updateProvider).toHaveBeenCalledTimes(1)
    expect(sso.updateProvider.mock.calls[0][0]).toBe(12)
    expect(sso.updateProvider.mock.calls[0][1]).toMatchObject({ name: 'Corp IdP', oauth2_client_id: 'theirs' })
  })

  it('an enabled provider found at step 2 is never written', async () => {
    sso.getProviders.mockImplementation(() => ok([{ ...CREATED, id: 12, name: 'Corp IdP', enabled: true }]))
    await toOidcExchange()
    await next()
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.foundEnabled {"name":"Corp IdP"}')
    expect(sso.createProvider).not.toHaveBeenCalled()
    expect(sso.updateProvider).not.toHaveBeenCalled()
    expect(sso.testProvider).not.toHaveBeenCalled()
    expect(stepTitle()).toBe('sso.wizard.stepExchange')
  })

  it('a changed target without the secret is refused before any call', async () => {
    const saved = { ...CREATED, id: 7, oauth2_client_id: 'ucm', oauth2_auth_url: 'https://idp.example/authorize',
      oauth2_token_url: 'https://idp.example/token', oauth2_scopes: ['openid'] }
    open({ providers: [saved], resume: { type: 'oauth2', providerId: 7, step: 1 } })
    await flush()
    expect(stepTitle()).toBe('sso.wizard.stepExchange')
    type('sso-oauth2-auth-url', 'https://elsewhere.example/authorize')
    await next()
    expect(problem()).toHaveTextContent('common.secretRequiredForTarget')
    expect(sso.getProviders).not.toHaveBeenCalled()
    expect(sso.updateProvider).not.toHaveBeenCalled()
    // With the secret typed again the same change is sent
    sso.getProviders.mockImplementation(() => ok([saved]))
    type('sso-oauth2-client-secret', 'again')
    await next()
    expect(sso.updateProvider.mock.calls[0][1]).toMatchObject({ oauth2_auth_url: 'https://elsewhere.example/authorize', oauth2_client_secret: 'again' })
  })

  it('shows the server\'s secret_required_for_target when it comes all the same', async () => {
    const saved = { ...CREATED, id: 7, oauth2_client_id: 'ucm' }
    sso.getProviders.mockImplementation(() => ok([saved]))
    sso.updateProvider.mockImplementationOnce(() => Promise.reject(Object.assign(new Error('Enter the secret again: the target changed'),
      { data: { details: { code: 'secret_required_for_target' } } })))
    open({ providers: [saved], resume: { type: 'oauth2', providerId: 7, step: 1 } })
    await flush()
    await next()
    expect(problem()).toHaveTextContent('Enter the secret again')
    expect(stepTitle()).toBe('sso.wizard.stepExchange')
  })

  it('the name is made unique against every provider but the one the wizard created', async () => {
    const others = [{ id: 3, provider_type: 'saml', name: 'GitHub', enabled: true }, { id: 4, provider_type: 'ldap', name: 'GitHub (2)', enabled: true }]
    open({ providers: others })
    pick('GitHub')
    await next()
    expect(document.getElementById('sso-wizard-name')).toHaveValue('GitHub (3)')
    // Once it holds that name, going back and on keeps it: its own name is not taken
    const own = { ...CREATED, id: 7, name: 'GitHub (3)' }
    cleanup()
    open({ providers: [...others, own], resume: { type: 'oauth2', providerId: 7, step: 1 } })
    await flush()
    fireEvent.click(screen.getByText('sso.wizard.stepType'))
    pick('Google')
    pick('GitHub')
    await next()
    expect(document.getElementById('sso-wizard-name')).toHaveValue('GitHub (3)')
  })

  it('Entra composes its URLs from a GUID and refuses Next while {tenant} remains', async () => {
    open()
    pick('Microsoft Entra ID')
    await next()
    type('sso-oauth2-client-id', 'app')
    type('sso-oauth2-client-secret', 's')
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.tenantRequired')
    type('sso-wizard-tenant', 'contoso.onmicrosoft.com')
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.tenantNotGuid')
    expect(sso.getProviders).not.toHaveBeenCalled()
    type('sso-wizard-tenant', '72f988bf-86f1-41af-91ab-2d7cd011db47')
    expect(document.getElementById('sso-oauth2-issuer')).toHaveValue('https://login.microsoftonline.com/72f988bf-86f1-41af-91ab-2d7cd011db47/v2.0')
    await next()
    expect(sso.createProvider.mock.calls[0][0].oauth2_auth_url).toBe('https://login.microsoftonline.com/72f988bf-86f1-41af-91ab-2d7cd011db47/oauth2/v2.0/authorize')
  })

  it('SAML metadata fetch fills entity, SSO, SLO and certificate', async () => {
    sso.fetchIdpMetadata.mockImplementation(() => ok({ entity_id: 'https://idp.example/e', sso_url: 'https://idp.example/sso',
      slo_url: 'https://idp.example/slo', certificate: 'MIIC-PEM' }))
    open({ type: 'saml' })
    await next()
    await flush()
    type('sso-saml-metadata', 'https://idp.example/metadata')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'sso.fetchMetadata' })) })
    await flush()
    expect(sso.fetchIdpMetadata).toHaveBeenCalledWith('https://idp.example/metadata', expect.objectContaining({ verify_ssl: true }))
    expect(document.getElementById('sso-saml-entity')).toHaveValue('https://idp.example/e')
    expect(document.getElementById('sso-saml-sso-url')).toHaveValue('https://idp.example/sso')
    expect(document.getElementById('sso-saml-slo-url')).toHaveValue('https://idp.example/slo')
    expect(document.getElementById('sso-saml-certificate')).toHaveValue('MIIC-PEM')
    await next()
    expect(sso.createProvider.mock.calls[0][0]).toMatchObject({ provider_type: 'saml', saml_entity_id: 'https://idp.example/e',
      saml_certificate: 'MIIC-PEM', saml_sign_requests: false, enabled: false })
  })

  it('SP values come from sp-info, with the origin warning when origin_configured is false', async () => {
    sso.getSamlSpInfo.mockImplementation(() => ok({ entity_id: 'https://pki.example/api/v2/sso', acs_url: 'https://pki.example/acs',
      slo_url: 'https://pki.example/slo', metadata_url: 'https://pki.example/meta', origin_configured: false }))
    open({ type: 'saml' })
    await next()
    await flush()
    const sp = screen.getByTestId('sso-wizard-sp')
    for (const v of ['https://pki.example/api/v2/sso', 'https://pki.example/acs', 'https://pki.example/slo', 'https://pki.example/meta']) {
      expect(sp).toHaveTextContent(v)
    }
    expect(screen.getByText('sso.spOriginNotConfigured')).toBeInTheDocument()
  })

  it('SAML resumed: the signing, NameID and IdP-initiated options are not sent', async () => {
    const saved = { id: 9, name: 'SAML', provider_type: 'saml', enabled: false, saml_entity_id: 'e', saml_sso_url: 'https://idp.example/sso',
      saml_certificate: 'PEM', saml_sign_requests: true, role_mapping: {}, attribute_mapping: {} }
    sso.getProviders.mockImplementation(() => ok([saved]))
    open({ type: 'saml', providers: [saved], resume: { type: 'saml', providerId: 9, step: 1 } })
    await flush()
    await next()
    const body = sso.updateProvider.mock.calls[0][1]
    expect(body).toMatchObject({ saml_entity_id: 'e', saml_certificate: 'PEM' })
    for (const k of ['saml_sign_requests', 'saml_name_id_format', 'saml_allow_idp_initiated', 'saml_sp_cert_source', 'enabled']) {
      expect(body).not.toHaveProperty(k)
    }
  })
})

const SAVED_OIDC = { ...CREATED, oauth2_client_id: 'ucm', oauth2_auth_url: 'https://idp.example/authorize', attribute_mapping: { email: 'mail' } }
const atStep = async (step, { provider = SAVED_OIDC, extra = {} } = {}) => {
  sso.getProviders.mockImplementation(() => ok([provider]))
  sso.getProvider.mockImplementation(() => ok(provider))
  const handles = open({ type: provider.provider_type, providers: [provider], resume: { type: provider.provider_type, providerId: provider.id, step, ...extra } })
  await flush()
  return handles
}
const deliver = async (report) => {
  trial.report = report
  await act(async () => { fireEvent.click(screen.getByText('deliver-report')) })
}
const REPORT = {
  verdict: 'accepted', stage: null, identity: { username: 'alice' }, groups: ['pki-admins', 'Staff Team '], groups_more: 0,
  account: { outcome: 'create', username: 'alice' }, role: 'viewer', candidates: [], not_verified: [],
}

describe('SSO setup wizard, step 3', () => {
  it('step 3 OIDC/SAML: Next passes on a report past the protocol stage, refuses on a protocol refusal', async () => {
    await atStep(2)
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.trialNeeded_sso')
    await deliver({ verdict: 'refused', stage: 'protocol', code: 'token_exchange_failed' })
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.trialProtocol')
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
    await deliver({ ...REPORT, verdict: 'refused', stage: 'account', code: 'sso_unmapped' })
    expect(resume.report.stage).toBe('account')
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepRoles')
    expect(resume.untested).toBe(false)
  })

  it('a trial made before the exchange is saved again no longer counts', async () => {
    await toOidcExchange()
    await next()
    await deliver(REPORT)
    fireEvent.click(screen.getByText('sso.wizard.stepExchange'))
    sso.getProviders.mockImplementation(() => ok([{ ...CREATED }]))
    type('sso-oauth2-client-id', 'other')
    type('sso-oauth2-client-secret', 'other-secret')
    await next()
    expect(sso.updateProvider).toHaveBeenCalledTimes(1)
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
    expect(resume.report).toBeNull()
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.trialNeeded_sso')
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
    fireEvent.click(document.getElementById('sso-wizard-skip'))
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepActivate')
    expect(screen.queryByText(/sso\.wizard\.proofAccepted/)).toBeNull()
    expect(document.getElementById('sso-wizard-confirm')).not.toBeNull()
    expect(activateButton()).toBeDisabled()

    // Same after Continue anyway on a failed test of the exchange saved again
    cleanup()
    sso.updateProvider.mockClear()
    sso.getProviders.mockImplementation(() => ok([]))
    await toOidcExchange()
    await next()
    await deliver(REPORT)
    fireEvent.click(screen.getByText('sso.wizard.stepExchange'))
    sso.getProviders.mockImplementation(() => ok([{ ...CREATED }]))
    sso.testProvider.mockImplementationOnce(() => Promise.reject(failed('HEAD refused', 'unreachable')))
    type('sso-oauth2-client-id', 'other')
    await next()
    fireEvent.click(within(screen.getByTestId('sso-wizard-problem')).getByRole('button', { name: 'atelier.wizard.continueAnyway' }))
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.trialNeeded_sso')

    // LDAP: the user found before is no proof for the connection saved again
    cleanup()
    const ldap = { id: 5, name: 'LDAP', provider_type: 'ldap', enabled: false, ldap_server: 'ldap.example', role_mapping: {}, attribute_mapping: {} }
    await atStep(1, { provider: ldap, extra: { ldapUser: 'alice', ldapResult: { found: true, groups: ['ops'] } } })
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
    expect(resume.ldapResult).toBeNull()
    expect(screen.getByText('sso.testMappingNotChecked')).toBeInTheDocument()
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.trialNeeded_ldap')
  })

  it('back at step 3 without a new exchange, the trial report is still shown and counts', async () => {
    await atStep(2)
    await deliver(REPORT)
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepRoles')
    fireEvent.click(screen.getByText('sso.wizard.stepTrial'))
    expect(stepTitle()).toBe('sso.wizard.stepTrial')
    expect(screen.getAllByText('pki-admins').length).toBeGreaterThan(0)
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepRoles')
  })

  it('a candidate mapped to groups is saved at once by PUT attribute_mapping', async () => {
    await atStep(2)
    await deliver({ ...REPORT, verdict: 'refused', stage: 'account', groups: [], candidates: ['memberOf'] })
    const map = screen.getByText('sso.signInTestMapToGroups {"name":"memberOf"}')
    expect(map).toHaveAttribute('data-write', '')
    await act(async () => { fireEvent.click(map) })
    await flush()
    expect(sso.updateProvider).toHaveBeenCalledWith(7, { attribute_mapping: { email: 'mail', memberOf: 'groups' } })
    expect(screen.getByText('sso.wizard.mappedRetry {"name":"memberOf"}')).toBeInTheDocument()
  })

  it('continues without a successful trial and marks it untested', async () => {
    await atStep(2)
    fireEvent.click(document.getElementById('sso-wizard-skip'))
    expect(stepTitle()).toBe('sso.wizard.stepRoles')
    expect(resume.untested).toBe(true)
  })

  it('step 3 LDAP: test then test-mapping in that order, the password is said not tried ; Next refuses found false', async () => {
    const ldap = { id: 5, name: 'LDAP', provider_type: 'ldap', enabled: false, ldap_bind_password: '***', role_mapping: {}, attribute_mapping: {} }
    sso.testMapping.mockImplementationOnce(() => ok({ found: false }))
    await atStep(2, { provider: ldap })
    expect(screen.getByText('sso.testMappingNotChecked')).toBeInTheDocument()
    type('sso-wizard-ldap-user', 'alice')
    await act(async () => { fireEvent.click(document.getElementById('sso-wizard-ldap-try')) })
    await flush()
    expect(sso.testProvider).toHaveBeenCalledWith(5)
    expect(sso.testMapping).toHaveBeenCalledWith(5, 'alice')
    expect(sso.testProvider.mock.invocationCallOrder[0]).toBeLessThan(sso.testMapping.mock.invocationCallOrder[0])
    await next()
    expect(problem()).toHaveTextContent('sso.wizard.trialNotFound')
    sso.testMapping.mockImplementationOnce(() => ok({ found: true, user_dn: 'uid=alice', groups: ['ops'], access_allowed: true, resolved_role: 'viewer' }))
    await act(async () => { fireEvent.click(document.getElementById('sso-wizard-ldap-try')) })
    await flush()
    expect(screen.getByText('sso.testMappingNotChecked')).toBeInTheDocument()
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepRoles')
  })

  it('LDAP: a failed bind stops the trial before test-mapping', async () => {
    const ldap = { id: 5, name: 'LDAP', provider_type: 'ldap', enabled: false, role_mapping: {}, attribute_mapping: {} }
    sso.testProvider.mockImplementationOnce(() => Promise.reject(failed('Invalid credentials', 'auth')))
    await atStep(2, { provider: ldap })
    type('sso-wizard-ldap-user', 'alice')
    await act(async () => { fireEvent.click(document.getElementById('sso-wizard-ldap-try')) })
    await flush()
    expect(problem()).toHaveTextContent('connectionTest.reasons.auth')
    expect(problem()).toHaveTextContent('Invalid credentials')
    expect(problem()).not.toHaveTextContent('(auth)')
    expect(sso.testMapping).not.toHaveBeenCalled()
  })
})

describe('SSO setup wizard, step 4', () => {
  it('step 4 adds a rule with the group as received ; a cut group (64 chars ending with …) is not offered', async () => {
    const cut = `${'x'.repeat(63)}…`
    await atStep(3, { extra: { report: { ...REPORT, groups: ['pki-admins', 'Staff Team ', cut], groups_more: 2 } } })
    const groups = screen.getByTestId('sso-wizard-groups')
    expect(within(groups).queryByRole('button', { name: `sso.wizard.addRuleFor {"group":"${cut}"}` })).toBeNull()
    expect(groups).toHaveTextContent('sso.wizard.groupCut')
    expect(groups).toHaveTextContent('sso.wizard.groupsMore {"number":2}')
    fireEvent.click(within(groups).getByRole('button', { name: 'sso.wizard.addRuleFor {"group":"Staff Team "}' }))
    expect(within(groups).getByRole('button', { name: 'sso.wizard.addRuleFor {"group":"Staff Team "}' })).toBeDisabled()
    await next()
    expect(sso.updateProvider.mock.calls[0][1].role_mapping).toEqual({ 'Staff Team ': 'viewer' })
  })

  it('step 4 saves role_mapping, default_role, auto_create_users, sync_role_on_login by PUT ; LDAP re-runs test-mapping', async () => {
    await atStep(3, { extra: { report: REPORT } })
    fireEvent.click(screen.getByRole('button', { name: 'sso.wizard.addRuleFor {"group":"pki-admins"}' }))
    fireEvent.change(document.getElementById('sso-wizard-default-role'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('checkbox', { name: 'sso.wizard.syncRole' }))
    expect(screen.getByText('sso.wizard.syncWarning')).toBeInTheDocument()
    await next()
    expect(sso.updateProvider).toHaveBeenCalledWith(7, { role_mapping: { 'pki-admins': 'viewer' }, default_role: '',
      auto_create_users: true, sync_role_on_login: true })
    expect(stepTitle()).toBe('sso.wizard.stepActivate')

    cleanup()
    sso.updateProvider.mockClear()
    const ldap = { id: 5, name: 'LDAP', provider_type: 'ldap', enabled: false, role_mapping: {}, attribute_mapping: {}, default_role: 'viewer', auto_create_users: true }
    const found = { found: true, user_dn: 'uid=alice', groups: ['ops'], access_allowed: true, resolved_role: 'viewer' }
    sso.testMapping.mockImplementation(() => ok({ ...found, resolved_role: 'operator' }))
    await atStep(3, { provider: ldap, extra: { ldapUser: 'alice', ldapResult: found } })
    fireEvent.click(screen.getByRole('button', { name: 'sso.wizard.addRuleFor {"group":"ops"}' }))
    await next()
    expect(sso.updateProvider.mock.calls[0][1].role_mapping).toEqual({ ops: 'viewer' })
    expect(sso.testMapping).toHaveBeenCalledWith(5, 'alice')
    expect(sso.updateProvider.mock.invocationCallOrder[0]).toBeLessThan(sso.testMapping.mock.invocationCallOrder[0])
    expect(resume.ldapResult.resolved_role).toBe('operator')
  })

  it('shows a refusal of the rules in the step', async () => {
    sso.updateProvider.mockImplementationOnce(() => Promise.reject(new Error('Invalid role in role_mapping')))
    await atStep(3, { extra: { report: REPORT } })
    await next()
    expect(problem()).toHaveTextContent('Invalid role in role_mapping')
    expect(stepTitle()).toBe('sso.wizard.stepRoles')
  })
})

const RULED = { ...SAVED_OIDC, role_mapping: { 'pki-admins': 'admin' } }
const activateButton = () => document.getElementById('sso-wizard-activate')
const activateClick = async () => { await act(async () => { fireEvent.click(activateButton()) }); await flush() }

describe('SSO setup wizard, step 5', () => {
  it('step 5 activates by PUT enabled true after reading the provider again, never by toggle ; nothing written when already enabled', async () => {
    await atStep(4, { provider: RULED, extra: { report: REPORT } })
    expect(document.getElementById('sso-wizard-finish')).toBeDisabled()
    expect(screen.getByText('sso.wizard.keptDisabled')).toBeInTheDocument()
    await activateClick()
    expect(sso.getProvider).toHaveBeenCalledWith(7)
    expect(sso.updateProvider).toHaveBeenCalledWith(7, { enabled: true })
    expect(sso.getProvider.mock.invocationCallOrder[0]).toBeLessThan(sso.updateProvider.mock.invocationCallOrder[0])
    expect(sso.toggleProvider).not.toHaveBeenCalled()
    expect(screen.getByText('sso.wizard.activated {"name":"OpenID Connect"}')).toBeInTheDocument()
    expect(document.getElementById('sso-wizard-finish')).not.toBeDisabled()
    expect(activateButton()).toBeDisabled()

    cleanup()
    sso.updateProvider.mockClear()
    sso.getProvider.mockImplementation(() => ok({ ...RULED, enabled: true }))
    sso.getProviders.mockImplementation(() => ok([RULED]))
    open({ providers: [RULED], resume: { type: 'oauth2', providerId: 7, step: 4, report: REPORT } })
    await flush()
    await activateClick()
    expect(sso.updateProvider).not.toHaveBeenCalled()
    expect(sso.toggleProvider).not.toHaveBeenCalled()
    expect(screen.getByText('sso.wizard.alreadyEnabled {"name":"OpenID Connect"}')).toBeInTheDocument()
  })

  it('shows a refused activation in the step, which stays', async () => {
    sso.updateProvider.mockImplementationOnce(() => Promise.reject(new Error('Maintenance in progress')))
    await atStep(4, { provider: RULED, extra: { report: REPORT } })
    await activateClick()
    expect(problem()).toHaveTextContent('Maintenance in progress')
    expect(document.getElementById('sso-wizard-finish')).toBeDisabled()
  })

  it('step 5 requires the confirmation box when role_change demotes an admin or the test was skipped ; the box resets when the report changes', async () => {
    const demoting = { ...REPORT, account: { outcome: 'open', username: 'root' }, role: 'viewer', role_change: ['admin', 'viewer'] }
    await atStep(4, { provider: RULED, extra: { report: demoting } })
    expect(screen.getByText('sso.wizard.demote {"username":"root","from":"common.admin","role":"common.viewer"}')).toBeInTheDocument()
    expect(activateButton()).toBeDisabled()
    const box = document.getElementById('sso-wizard-confirm')
    fireEvent.click(box)
    expect(activateButton()).not.toBeDisabled()
    // A new report: the confirmation given for the old one is gone
    await deliver({ ...demoting })
    expect(document.getElementById('sso-wizard-confirm')).not.toBeChecked()
    expect(activateButton()).toBeDisabled()
    // A promotion asks nothing
    await deliver({ ...REPORT, role_change: ['viewer', 'admin'] })
    expect(document.getElementById('sso-wizard-confirm')).toBeNull()
    expect(activateButton()).not.toBeDisabled()

    cleanup()
    // Skipped: a report kept from before does not count as a trial
    await atStep(4, { provider: RULED, extra: { untested: true, report: REPORT } })
    expect(screen.getByText('sso.wizard.confirmUntested')).toBeInTheDocument()
    expect(screen.getByText('sso.wizard.proofNone')).toBeInTheDocument()
    expect(activateButton()).toBeDisabled()
    fireEvent.click(document.getElementById('sso-wizard-confirm'))
    await activateClick()
    expect(sso.updateProvider).toHaveBeenCalledWith(7, { enabled: true })
  })

  it('step 5 says the last active administrator keeps the role when the report skips the demotion, without asking the box', async () => {
    const kept = { ...REPORT, account: { outcome: 'open', username: 'root' }, role: 'admin', role_change: null,
      role_change_skipped: 'last_active_admin', mapped_role: 'viewer' }
    await atStep(4, { provider: RULED, extra: { report: kept } })
    const notice = screen.getByText('sso.wizard.keptLastAdmin {"username":"root","role":"common.viewer"}')
    // Information, not a warning: nothing to confirm
    expect(notice.closest('.notice')).not.toHaveClass('warn')
    expect(notice.closest('.notice')).not.toHaveClass('bad')
    expect(screen.queryByText(/sso\.wizard\.demote/)).toBeNull()
    expect(document.getElementById('sso-wizard-confirm')).toBeNull()
    await deliver({ ...REPORT })
    expect(screen.queryByText(/sso\.wizard\.keptLastAdmin/)).toBeNull()
  })

  it('OIDC: role sync turned on at step 4 after the trial asks the box until a new trial', async () => {
    await atStep(3, { extra: { report: REPORT } })
    fireEvent.click(screen.getByRole('button', { name: 'sso.wizard.addRuleFor {"group":"pki-admins"}' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'sso.wizard.syncRole' }))
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepActivate')
    expect(screen.getByText('sso.wizard.confirmLdapSync')).toBeInTheDocument()
    expect(activateButton()).toBeDisabled()
    expect(resume.reportBeforeRoles).toBe(true)
    await deliver({ ...REPORT })
    expect(screen.queryByText('sso.wizard.confirmLdapSync')).toBeNull()
    expect(document.getElementById('sso-wizard-confirm')).toBeNull()
    expect(activateButton()).not.toBeDisabled()
    expect(resume.reportBeforeRoles).toBe(false)

    // Kept across a close: the wizard resumed at step 5 still asks
    cleanup()
    const synced = { ...RULED, sync_role_on_login: true }
    await atStep(4, { provider: synced, extra: { report: REPORT, reportBeforeRoles: true } })
    expect(screen.getByText('sso.wizard.confirmLdapSync')).toBeInTheDocument()
    expect(activateButton()).toBeDisabled()
  })

  it('OIDC: a trial made after the rules and their sync were saved asks no box at activation', async () => {
    const synced = { ...RULED, sync_role_on_login: true }
    await atStep(3, { provider: synced, extra: { report: REPORT } })
    await next()
    expect(stepTitle()).toBe('sso.wizard.stepActivate')
    expect(screen.queryByText('sso.wizard.confirmLdapSync')).toBeNull()
    expect(resume.reportBeforeRoles).not.toBe(true)
  })

  it('asks the box for LDAP with role sync, and with no rule when anyone would get in', async () => {
    const ldap = { id: 5, name: 'Corp LDAP', provider_type: 'ldap', enabled: false, role_mapping: { ops: 'operator' }, attribute_mapping: {},
      default_role: '', auto_create_users: true, sync_role_on_login: true }
    const found = { found: true, user_dn: 'uid=alice', groups: ['ops'], access_allowed: true, resolved_role: 'operator' }
    await atStep(4, { provider: ldap, extra: { ldapUser: 'alice', ldapResult: found } })
    expect(screen.getByText('sso.wizard.confirmLdapSync')).toBeInTheDocument()
    expect(activateButton()).toBeDisabled()

    cleanup()
    const open = { ...SAVED_OIDC, role_mapping: {}, default_role: 'operator', auto_create_users: true }
    await atStep(4, { provider: open, extra: { report: REPORT } })
    expect(screen.getByText('sso.wizard.confirmAnyone {"name":"OpenID Connect","role":"common.operator"}')).toBeInTheDocument()
    expect(activateButton()).toBeDisabled()

    cleanup()
    await atStep(4, { provider: RULED, extra: { report: REPORT } })
    expect(document.getElementById('sso-wizard-confirm')).toBeNull()
    expect(activateButton()).not.toBeDisabled()
  })
})
