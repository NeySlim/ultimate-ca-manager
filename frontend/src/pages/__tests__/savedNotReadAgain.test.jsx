/**
 * A save the server took, then a page that cannot be read again: what was written is what is stored. It is sent
 * once, the page is left, and the page kept says what could not be read.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import { notificationSpies } from './pageRenderingSetup.jsx'
import * as i18n from 'react-i18next'
import { acmeService, casService, estService, rolesService, scepService, settingsService, templatesService, tsaService, windowsProfilesService } from '../../services'
import ACMEPage from '../ACMEPage'
import ACMEClientPage from '../ACMEClientPage'
import SCEPPage from '../SCEPPage'
import ESTPage from '../ESTPage'
import TSAPage from '../TSAPage'
import RBACPage from '../RBACPage'
import { LeaveQuestion } from '../../components/atelier/LeaveQuestion'
import SaveForm from '../settings/SaveForm'
import EmailPanel from '../settings/panels/EmailPanel'
import WindowsSettingsPanel from '../settings/WindowsSettingsPanel'
import { useClientData } from '../acme/client/useClientData'
import { useClientSettingsForm } from '../acme/client/useClientSettingsForm'
import { storedEmail } from '../settings/emailFields'
import { apiContract } from '../../test/apiContract'

const DEFAULTS = apiContract('settings_defaults')
const ok = (data = {}) => vi.fn().mockResolvedValue({ data })
const down = () => vi.fn().mockRejectedValue(Object.assign(new Error('Database unavailable'), { status: 503 }))
const may = () => true
const Email = () => <SaveForm><EmailPanel hasPermission={may} /></SaveForm>
const Windows = () => <SaveForm><WindowsSettingsPanel hasPermission={may} /></SaveForm>
const role = { id: 11, name: 'Helpdesk', description: '', is_system: false, permissions: ['read:certificates'], all_permissions: ['read:certificates'],
  inherited_permissions: [], inherited_scopes: {}, scoped_permissions: [], ca_ids: [], user_count: 0 }

beforeEach(() => {
  for (const spy of ['showSuccess', 'showError', 'showWarning']) notificationSpies[spy].mockClear()
  casService.getAll = ok([])
  templatesService.getAll = ok([])
  Object.assign(acmeService, {
    getSettings: ok({ ...DEFAULTS.acme, issuing_ca_id: 1 }), getStats: ok({}), getAccounts: ok([]),
    getClientSettings: ok({ ...DEFAULTS.acme_client, email: 'ops@example.com', proxy_acme_account_id: 3 }),
    getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getDnsProviders: ok([]), getDnsProviderTypes: ok([]), getDomains: ok([]), getCaAccounts: ok([{ id: 3, label: 'LE', email: 'ops@example.com' }]),
  })
  Object.assign(scepService, { getConfig: ok({ ...DEFAULTS.scep, ca_id: 1 }), getStats: ok({}), getProfiles: ok([]), getChallengeStates: ok([]),
    getRequests: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }) })
  Object.assign(estService, { getConfig: ok({ ...DEFAULTS.est, enabled: true, ca_id: 1 }), getStats: ok({}) })
  Object.assign(tsaService, { getConfig: ok({ ...DEFAULTS.tsa, ca_refid: 'r', ca_id: 1 }), getStats: ok({}), getSignerCandidates: ok([]) })
  Object.assign(settingsService, {
    getEmailSettings: ok({ smtp_host: 'mail.example.com', smtp_port: 587, smtp_security: 'starttls', smtp_auth_method: 'none', smtp_content_type: 'html',
      from_name: 'UCM', from_email: 'ucm@example.com', enabled: true }),
    getExpiryAlerts: ok({ enabled: true, alert_days: [30], recipients: ['ops@example.com'], include_revoked: false }), getSmtpOAuthProviders: ok({ providers: {} }),
  })
  windowsProfilesService.getSettings = ok({ xcep_enabled: true, wstep_enabled: true, kerberos_enabled: false, kerberos_spn: '', library_available: true })
  Object.assign(rolesService, { listRoles: ok([role]), listPermissions: vi.fn().mockResolvedValue({ data: ['read:certificates', 'read:audit'], meta: { scopable: [] } }) })
})

const byId = (id) => document.getElementById(id)
const box = (id) => ({ el: () => byId(id), set: () => fireEvent.click(byId(id)), value: () => byId(id).checked })
const text = (id, value) => {
  let first
  const put = (v) => fireEvent.change(byId(id), { target: { value: v } })
  return { el: () => byId(id), set: () => { first = byId(id).value; put(value) }, back: () => put(first), value: () => byId(id).value }
}
const grant = (i) => {
  const el = () => screen.queryAllByRole('checkbox', { name: /groups\.grant/ })[i]
  return { el, set: () => fireEvent.click(el()), value: () => el().checked }
}
const config = (path) => `${path}?tab=config`
// [name, page, address, service, its write, its reading, a field, another, what saving that other sends]
const PAGES = [
  ['the ACME server', ACMEPage, config('/acme'), acmeService, 'updateSettings', 'getSettings', box('set-caa_enforce'), box('set-dns_persist_enabled'), { dns_persist_enabled: true }],
  ['the ACME client', ACMEClientPage, config('/acme-client'), acmeService, 'updateClientSettings', 'getClientSettings', box('set-debug_logging'), box('set-allow_loopback_upstream'), { allow_loopback_upstream: true }],
  ['the ACME proxy', ACMEClientPage, '/acme-client?tab=proxy', acmeService, 'updateClientSettings', 'getClientSettings', box('set-proxy_verify_ssl'), box('set-proxy_prune_replaced_certificates'), { proxy_prune_replaced_certificates: true }],
  ['SCEP', SCEPPage, config('/scep-config'), scepService, 'updateConfig', 'getConfig', box('set-getcacert_chain'), box('set-plain_http'), { plain_http: true }],
  ['EST', ESTPage, config('/est-config'), estService, 'updateConfig', 'getConfig', box('set-response_include_chain'), box('set-enabled'), { enabled: false }],
  ['time-stamping', TSAPage, config('/tsa-config'), tsaService, 'updateConfig', 'getConfig', text('set-policy_oid', '1.2.3.5'), box('set-enabled'), { enabled: false }],
  ['the e-mail', Email, '/settings', settingsService, 'updateEmailSettings', 'getEmailSettings', text('set-smtp_content_type', 'text'), text('set-smtp_host', 'relay.example.com'), { smtp_host: 'relay.example.com' }],
  ['Windows', Windows, '/windows', windowsProfilesService, 'updateSettings', 'getSettings', box('set-xcep_enabled'), box('set-wstep_enabled'), { wstep_enabled: false }],
  ['a role', RBACPage, '/rbac?item=11&section=permissions', rolesService, 'updateRole', 'listRoles', grant(1), grant(0), { permissions: ['read:audit'], scoped_permissions: [], ca_ids: [] }],
]
const question = () => screen.queryByTestId('leave-form')
const saveButton = () => byId('settings-save') || byId('rbac-save')
const save = () => act(async () => { const form = document.querySelector('form#settings-form'); if (form) fireEvent.submit(form); else fireEvent.click(saveButton()) })
const pending = () => Boolean(saveButton() && !saveButton().disabled)
const leaveSaving = async () => {
  fireEvent.click(screen.getByText('elsewhere'))
  await act(async () => { fireEvent.click(within(question()).getByRole('button', { name: 'settings.leave.save' })) })
}

describe.each(PAGES)('%s, saved then not read again', (_name, Page, address, service, write, read, field, other, otherBody) => {
  const edited = async () => {
    render(
      <MemoryRouter initialEntries={[address]}>
        <Link to="/certificates">elsewhere</Link>
        <Routes><Route path={address.split('?')[0]} element={<Page />} /><Route path="*" element={<p>another page</p>} /></Routes>
      </MemoryRouter>)
    await waitFor(() => { expect(field.el()).toBeEnabled(); expect(other.el()).toBeEnabled() })
    await act(async () => { field.set() })
    const typed = field.value()
    service[read] = down()
    return typed
  }

  it('is written once, and the page is left', async () => {
    service[write] = ok()
    await edited()
    await leaveSaving()
    await waitFor(() => expect(screen.getByText('another page')).toBeInTheDocument())
    expect(service[read]).toHaveBeenCalled()
    expect(service[write]).toHaveBeenCalledTimes(1)
  })

  it('stays as written, nothing left to save, and says what failed; the next save sends the next change alone', async () => {
    service[write] = ok()
    const typed = await edited()
    await save()
    await waitFor(() => expect(service[read]).toHaveBeenCalled())
    await waitFor(() => expect(pending()).toBe(false))
    expect(field.value()).toBe(typed)
    // Said last: one message shows at a time
    expect(notificationSpies.showError).toHaveBeenCalled()
    expect(notificationSpies.showError.mock.invocationCallOrder.at(-1)).toBeGreaterThan(notificationSpies.showSuccess.mock.invocationCallOrder.at(-1))
    // What is shown stays: no Retry in its place
    expect(document.querySelector('[id^="retry-"]')).toBeNull()
    await act(async () => { other.set() })
    await save()
    await waitFor(() => expect(service[write]).toHaveBeenCalledTimes(2))
    expect(service[write].mock.calls[1].at(-1)).toEqual(otherBody)
  })

  it('what was typed meanwhile is still to save, and goes before the page is left', async () => {
    const answers = []
    service[write] = vi.fn(() => new Promise((resolve) => { answers.push(() => resolve({ data: {} })) }))
    await edited()
    await save()
    await act(async () => { other.set() })
    const typed = other.value()
    await act(async () => { answers[0]() })
    await waitFor(() => expect(pending()).toBe(true))
    expect(other.value()).toBe(typed)
    await leaveSaving()
    await waitFor(() => expect(answers).toHaveLength(2))
    expect(service[write].mock.calls[1].at(-1)).toEqual(otherBody)
    await act(async () => { answers[1]() })
    await waitFor(() => expect(screen.getByText('another page')).toBeInTheDocument())
    expect(service[write]).toHaveBeenCalledTimes(2)
  })

  it('a field put back while the save runs still asks: the server is about to hold the other value', async () => {
    const answers = []
    service[write] = vi.fn(() => new Promise((resolve) => { answers.push(() => resolve({ data: {} })) }))
    await edited()
    await save()
    await act(async () => { (field.back || field.set)() })
    fireEvent.click(screen.getByText('elsewhere'))
    expect(question()).toBeInTheDocument()
    await act(async () => { fireEvent.click(within(question()).getByRole('button', { name: 'settings.leave.save' })) })
    await act(async () => { answers[0]() })
    await waitFor(() => expect(answers).toHaveLength(2))
    await act(async () => { answers[1]() })
    await waitFor(() => expect(screen.getByText('another page')).toBeInTheDocument())
  })
})

describe('the mail server saved then not read again', () => {
  const saved = { smtp_host: 'mail.example.com', smtp_port: 587, smtp_username: 'ucm', smtp_password: '********', smtp_security: 'starttls', enabled: false,
    smtp_auth_method: 'oauth2', smtp_oauth_client_id: 'app', smtp_oauth_client_secret: '********', has_oauth_client_secret: true, has_oauth_refresh_token: true }

  it('holds the secrets typed as the server gives them, masked', () => {
    const now = storedEmail({ ...saved, smtp_password: 'typed', smtp_oauth_client_secret: 'typed too' }, { ...saved, smtp_password: '' })
    expect([now.smtp_password, now.smtp_oauth_client_secret, now.has_oauth_client_secret, now.has_oauth_refresh_token]).toEqual(['********', '********', true, true])
  })
  it('has lost its consent when its account or its server moved, and its OAuth2 secrets with the authentication off', () => {
    expect(storedEmail({ ...saved, smtp_host: 'relay.example.com' }, saved).has_oauth_refresh_token).toBe(false)
    const off = storedEmail({ ...saved, smtp_auth_method: 'none' }, saved)
    expect([off.smtp_username, off.smtp_oauth_client_id, off.smtp_oauth_client_secret, off.has_oauth_refresh_token]).toEqual(['', '', '', false])
  })
  it('is on once the first server was saved, and stays off when it was turned off', () => {
    expect(storedEmail({ ...saved }, { ...saved, smtp_host: '' }).enabled).toBe(true)
    expect(storedEmail({ ...saved, smtp_host: 'relay.example.com' }, saved).enabled).toBe(false)
  })
})

describe('EST, its HTTP Basic password saved then not read again', () => {
  it('shows none, asks for none and sends it no more', async () => {
    estService.updateConfig = ok()
    render(<MemoryRouter initialEntries={[config('/est-config')]}><Routes><Route path="/est-config" element={<ESTPage />} /></Routes></MemoryRouter>)
    await waitFor(() => expect(byId('set-password')).toBeEnabled())
    await act(async () => { text('set-username', 'devices').set(); })
    await act(async () => { text('set-password', 'secret').set() })
    estService.getConfig = down()
    await save()
    await waitFor(() => expect(pending()).toBe(false))
    expect(byId('set-password').value).toBe('')
    await act(async () => { text('set-username', 'printers').set() })
    await save()
    await waitFor(() => expect(estService.updateConfig).toHaveBeenCalledTimes(2))
    expect(estService.updateConfig.mock.calls[1][0]).toEqual({ username: 'printers' })
  })
})

describe('the ACME client saved while another reading takes over from its own', () => {
  it('shows what was written when that other reading fails', async () => {
    const reads = []
    acmeService.updateClientSettings = ok()
    const { result } = renderHook(() => {
      const data = useClientData()
      return { data, form: useClientSettingsForm({ settings: data.settings, canWrite: true, onSaved: data.reload }) }
    })
    await waitFor(() => expect(result.current.data.ready).toBe(true))
    act(() => result.current.form.change('email', 'pki@example.com'))
    acmeService.getClientSettings = vi.fn(() => new Promise((resolve, reject) => { reads.push({ resolve, reject }) }))
    let saved
    act(() => { saved = result.current.form.props.onSave() })
    await waitFor(() => expect(reads).toHaveLength(1))
    act(() => { result.current.data.reload() })
    await waitFor(() => expect(reads).toHaveLength(2))
    await act(async () => { reads[1].reject(new Error('Database unavailable')); reads[0].resolve({ data: { email: 'pki@example.com' } }); await saved })
    expect(result.current.form.draft.email).toBe('pki@example.com')
    expect(result.current.form.props.changed).toEqual([])
  })
})

it('the question asked while a save runs names what is being saved', () => {
  const spy = vi.spyOn(i18n['useTranslation'](), 't').mockImplementation((key, opts) => (opts?.fields !== undefined ? `${key} ${opts.fields}` : key))
  const leave = { active: true, blocked: true, stay: () => {}, proceed: () => {} }
  const { rerender } = render(<LeaveQuestion leave={leave} labels={['Host']} />)
  rerender(<LeaveQuestion leave={leave} labels={[]} />)
  expect(question().querySelector('p').textContent).toBe('settings.leave.text Host')
  spy.mockRestore()
})
