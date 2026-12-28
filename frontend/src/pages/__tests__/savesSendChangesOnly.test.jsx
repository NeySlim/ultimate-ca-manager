/**
 * Every settings form sends the one key changed and nothing else: a value another session saved since the
 * form was read is never written back.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import './pageRenderingSetup.jsx'
import { acmeService, apiClient, casService, estService, mtlsService, scepService, settingsService, tsaService, windowsProfilesService } from '../../services'
import SaveForm from '../settings/SaveForm'
import EmailPanel from '../settings/panels/EmailPanel'
import AuditPanel from '../settings/panels/AuditPanel'
import CTPanel from '../settings/panels/CTPanel'
import SecurityPanel from '../settings/panels/SecurityPanel'
import AutoRenewalPanel from '../settings/panels/AutoRenewalPanel'
import AutoUpdateSettings from '../settings/AutoUpdateSettings'
import WindowsSettingsPanel from '../settings/WindowsSettingsPanel'
import ServerSettingsView from '../acme/server/ServerSettingsView'
import ScepSettingsView from '../scep/ScepSettingsView'
import EstSettingsView from '../est/EstSettingsView'
import TsaSettingsView from '../tsa/TsaSettingsView'

const may = () => true
const CAS = [{ id: 1, refid: 'ca-1', descr: 'Root', has_private_key: true }]
const EMAIL = {
  smtp_host: 'mail.example.com', smtp_port: 587, smtp_username: 'ucm', smtp_password: '********', smtp_security: 'starttls', smtp_auth: true,
  smtp_auth_method: 'password', smtp_content_type: 'html', from_name: 'UCM', from_email: 'ucm@example.com', smtp_oauth_provider: '',
}
const ALERTS = { enabled: true, alert_days: [30, 7], recipients: ['ops@example.com'], include_revoked: false, exclude_acme: false }
const SYSLOG = { enabled: true, host: 'logs.example.com', port: 514, protocol: 'tcp', tls: false, tls_verify: true, framing: 'line', categories: ['certificate'] }
const ACME = { enabled: true, issuing_ca_id: 1, default_profile: '', default_digest: 'sha256', revoke_on_renewal: false, allow_private_ips: true,
  caa_identifiers: '', caa_enforce: false, dns_persist_enabled: false, profiles: {}, terms_of_service: { title: '', body: '' }, superseded_count: 2 }
const SCEP = { enabled: true, ca_id: 1, auto_approve: false, challenge_validity: 24, getcacert_chain: false, plain_http: true, enforce_signing_time: false, time_skew_minutes: 10 }
const EST = { enabled: true, ca_id: 1, ca_refid: 'ca-1', validity_days: 365, validity_seconds: null, response_include_chain: false, username: '', password_set: false,
  allow_empty_username: false, labels: { web: { ca_refid: 'ca-1', ca_name: 'Root' } } }
const TSA = { enabled: true, ca_refid: 'ca-1', ca_id: 1, policy_oid: '1.2.3.4', signer_cert_refid: 'sig', require_dedicated_cert: true }

const draw = (node) => render(<MemoryRouter>{node}</MemoryRouter>)
const field = (id) => waitFor(() => { const el = document.getElementById(id); expect(el).toBeEnabled(); return el })
const change = async (id, value) => {
  const el = await field(id)
  if (value === undefined) fireEvent.click(el)
  else fireEvent.change(el, { target: { value } })
}
const save = async () => {
  const form = document.querySelector('form#settings-form')
  await act(async () => { if (form) fireEvent.submit(form); else fireEvent.click(document.getElementById('settings-save')) })
}
const ok = (data = {}) => vi.fn().mockResolvedValue({ data })
const real = {}

beforeEach(() => {
  Object.assign(real, { get: apiClient.get, patch: apiClient.patch })
  settingsService.getAll = ok({ system_name: 'PKI', audit_retention_days: 90 })
  settingsService.getEmailSettings = ok(EMAIL)
  settingsService.getExpiryAlerts = ok(ALERTS)
  settingsService.getSmtpOAuthProviders = ok({ providers: {} })
  settingsService.getSyslogConfig = ok(SYSLOG)
  settingsService.getCTSettings = ok({ enabled: true, auto_submit: false, log_urls: null, embed_sct: false, required: false })
  settingsService.getAutoRenewalSettings = ok({ enabled: true, days_before_expiry: 30, renewal_sources: ['scep'], notify_emails: [], old_certificate: 'after_deployment', old_certificate_days: 7 })
  apiClient.get = ok({ channel: 'stable', auto_install: false, hour: 3, popup_enabled: false, can_auto_update: true })
  windowsProfilesService.getSettings = ok({ xcep_enabled: true, wstep_enabled: true, kerberos_enabled: true, kerberos_spn: 'HTTP/pki.example.com', library_available: true })
})
afterEach(() => { Object.assign(apiClient, real) })

const inForm = (node) => <SaveForm>{node}</SaveForm>
const FORMS = [
  ['the mail server', settingsService, 'updateEmailSettings', inForm(<EmailPanel hasPermission={may} />), ['set-smtp_host', 'relay.example.com'], { smtp_host: 'relay.example.com', smtp_password: 'typed' }],
  ['the format of the mails', settingsService, 'updateEmailSettings', inForm(<EmailPanel hasPermission={may} />), ['set-smtp_content_type', 'text'], { smtp_content_type: 'text' }],
  ['the forwarding', settingsService, 'updateSyslogConfig', inForm(<AuditPanel hasPermission={may} />), ['set-syslog_port', '1514'], { port: 1514 }],
  ['its transport, with the framing shown', settingsService, 'updateSyslogConfig', inForm(<AuditPanel hasPermission={may} />), ['set-syslog_protocol', 'tls'], { tls: true, framing: 'line' }],
  ['Certificate Transparency', settingsService, 'updateCTSettings', inForm(<CTPanel />), ['set-ct_auto_submit'], { auto_submit: true }],
  ['auto-renewal', settingsService, 'updateAutoRenewalSettings', inForm(<AutoRenewalPanel />), ['set-ar_days_before_expiry', '20'], { days_before_expiry: 20 }],
  ['the old certificates of a renewal', settingsService, 'updateAutoRenewalSettings', inForm(<AutoRenewalPanel />), ['set-ar_old_certificate', 'keep'], { old_certificate: 'keep' }],
  ['the delay before the old certificates are revoked', settingsService, 'updateAutoRenewalSettings', inForm(<AutoRenewalPanel />),
    ['set-ar_old_certificate', 'after_days'], { old_certificate: 'after_days', old_certificate_days: 7 }],
  ['updates', apiClient, 'patch', inForm(<AutoUpdateSettings />), ['set-update_channel', 'rc'], { channel: 'rc' }],
  ['Windows', windowsProfilesService, 'updateSettings', inForm(<WindowsSettingsPanel hasPermission={may} />), ['set-kerberos_spn', 'HTTP/ca.example.com'], { kerberos_spn: 'HTTP/ca.example.com' }],
  ['the ACME server', acmeService, 'updateSettings', <ServerSettingsView settings={ACME} onSaved={() => {}} />, ['set-caa_enforce'], { caa_enforce: true }],
  ['SCEP', scepService, 'updateConfig', <ScepSettingsView data={{ config: SCEP, reload: async () => {} }} cas={CAS} />, ['set-getcacert_chain'], { getcacert_chain: true }],
  ['SCEP, its lifetime a number', scepService, 'updateConfig', <ScepSettingsView data={{ config: SCEP, reload: async () => {} }} cas={CAS} />, ['set-challenge_validity', '48'], { challenge_validity: 48 }],
  ['EST', estService, 'updateConfig', <EstSettingsView config={EST} cas={CAS} onSaved={async () => {}} />, ['set-response_include_chain'], { response_include_chain: true }],
  ['time-stamping', tsaService, 'updateConfig', <TsaSettingsView config={TSA} cas={CAS} candidates={[]} onSaved={async () => {}} />, ['set-policy_oid', '1.2.3.5'], { policy_oid: '1.2.3.5' }],
]

describe('a save sends what was changed, and that alone', () => {
  it.each(FORMS)('%s', async (_name, service, method, node, [id, value], body) => {
    service[method] = ok()
    draw(node)
    await change(id, value)
    // The mail server moves: its password is asked again, and goes with it
    if (body.smtp_password) await change('set-smtp_password', 'typed')
    await save()
    await waitFor(() => expect(service[method]).toHaveBeenCalledTimes(1))
    const sent = service[method].mock.calls[0].at(-1)
    expect(sent).toEqual(body)
  })

  it.each([
    [[['set-ar_old_certificate_days', '14']], { old_certificate: 'after_days', old_certificate_days: 14 }],
    [[['set-ar_old_certificate_days', '14'], ['set-ar_old_certificate', 'keep']], { old_certificate: 'keep' }],
  ])('the old certificates of a renewal as one choice (%j)', async (steps, body) => {
    settingsService.getAutoRenewalSettings = ok({ enabled: true, days_before_expiry: 30, renewal_sources: ['scep'], notify_emails: [], old_certificate: 'after_days', old_certificate_days: 3 })
    settingsService.updateAutoRenewalSettings = ok()
    draw(inForm(<AutoRenewalPanel />))
    for (const [id, value] of steps) await change(id, value)
    await save()
    await waitFor(() => expect(settingsService.updateAutoRenewalSettings.mock.calls).toEqual([[body]]))
  })

  it('the expiry alerts', async () => {
    settingsService.updateExpiryAlerts = ok()
    draw(inForm(<EmailPanel hasPermission={may} />))
    await change('set-expiry_include_revoked')
    await save()
    await waitFor(() => expect(settingsService.updateExpiryAlerts).toHaveBeenCalledWith({ include_revoked: true }))
  })
})

/** A slow save answered after another field changed: that change stays on screen, still to save. */
describe('a change made while a save runs outlives its answer', () => {
  const LATER = [
    ['the forwarding', settingsService, 'updateSyslogConfig', <AuditPanel hasPermission={may} />, 'set-syslog_port', '1514', ['set-syslog_host', 'later.example.com'], { ...SYSLOG, port: 1514 }],
    ['auto-renewal', settingsService, 'updateAutoRenewalSettings', <AutoRenewalPanel />, 'set-ar_days_before_expiry', '20', ['set-ar_notify_on_failure', undefined],
      { enabled: true, days_before_expiry: 20, renewal_sources: ['scep'], notify_emails: [], notify_on_failure: false }],
    ['Windows', windowsProfilesService, 'updateSettings', <WindowsSettingsPanel hasPermission={may} />, 'set-kerberos_spn', 'HTTP/ca.example.com', ['set-xcep_enabled', undefined], {}],
    ['mTLS', mtlsService, 'updateSettings', <SecurityPanel hasPermission={may} />, 'set-mtls_trusted_ca_id', 'ca-1', ['set-mtls_enabled', undefined], { enabled: false, required: false, trusted_ca_id: 'ca-1' }],
  ]
  it.each(LATER)('%s', async (_name, service, method, node, first, value, [later, laterValue], stored) => {
    settingsService.getSecurityAnomalies = ok({ anomalies: [] })
    mtlsService.getSettings = ok({ enabled: false, required: false, trusted_ca_id: 'ca-0' })
    casService.getAll = ok(CAS)
    let answer
    service[method] = vi.fn(() => new Promise((resolve) => { answer = () => resolve({ data: stored }) }))
    draw(inForm(node))
    await change(first, value)
    await save()
    await change(later, laterValue)
    const shown = () => { const el = document.getElementById(later); return el.type === 'checkbox' ? el.checked : el.value }
    const typed = shown()
    await act(async () => { answer() })
    await waitFor(() => expect(document.getElementById('settings-save')).toBeEnabled())
    expect(shown()).toBe(typed)
  })
})
