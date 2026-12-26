/**
 * Every settings form sends the one key changed and nothing else: a value another session saved since the
 * form was read is never written back.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useState } from 'react'
import { act, fireEvent, render, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import './pageRenderingSetup.jsx'
import { acmeService, apiClient, estService, scepService, settingsService, tsaService, windowsProfilesService } from '../../services'
import SaveForm from '../settings/SaveForm'
import EmailPanel from '../settings/panels/EmailPanel'
import AuditPanel from '../settings/panels/AuditPanel'
import CTPanel from '../settings/panels/CTPanel'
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

function Held({ View, ...props }) {
  const [edits, setEdits] = useState({})
  return <View edits={edits} onEdits={setEdits} {...props} />
}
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
  settingsService.getAutoRenewalSettings = ok({ enabled: true, days_before_expiry: 30, renewal_sources: ['scep'], notify_emails: [] })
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
  ['updates', apiClient, 'patch', inForm(<AutoUpdateSettings />), ['set-update_channel', 'rc'], { channel: 'rc' }],
  ['Windows', windowsProfilesService, 'updateSettings', inForm(<WindowsSettingsPanel hasPermission={may} />), ['set-kerberos_spn', 'HTTP/ca.example.com'], { kerberos_spn: 'HTTP/ca.example.com' }],
  ['the ACME server', acmeService, 'updateSettings', <ServerSettingsView key="a" settings={ACME} onSaved={() => {}} />, ['set-caa_enforce'], { caa_enforce: true }],
  ['SCEP', scepService, 'updateConfig', <Held key="s" View={ScepSettingsView} data={{ config: SCEP, reload: async () => {} }} cas={CAS} />, ['set-getcacert_chain'], { getcacert_chain: true }],
  ['SCEP, its lifetime a number', scepService, 'updateConfig', <Held key="t" View={ScepSettingsView} data={{ config: SCEP, reload: async () => {} }} cas={CAS} />, ['set-challenge_validity', '48'], { challenge_validity: 48 }],
  ['EST', estService, 'updateConfig', <Held key="e" View={EstSettingsView} config={EST} cas={CAS} onSaved={async () => {}} />, ['set-response_include_chain'], { response_include_chain: true }],
  ['time-stamping', tsaService, 'updateConfig', <Held key="z" View={TsaSettingsView} config={TSA} cas={CAS} candidates={[]} onSaved={async () => {}} />, ['set-policy_oid', '1.2.3.5'], { policy_oid: '1.2.3.5' }],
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
    // The mail form has no switch: a save turns its server on
    expect(sent).toEqual(method === 'updateEmailSettings' ? { ...body, enabled: true } : body)
  })

  it('the expiry alerts', async () => {
    settingsService.updateExpiryAlerts = ok()
    draw(inForm(<EmailPanel hasPermission={may} />))
    await change('set-expiry_include_revoked')
    await save()
    await waitFor(() => expect(settingsService.updateExpiryAlerts).toHaveBeenCalledWith({ include_revoked: true }))
  })
})
