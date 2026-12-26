/**
 * Settings that could not be read are not editable: Retry stands in their place, never a default shown as
 * what is stored.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import { notificationSpies } from './pageRenderingSetup.jsx'
import { acmeService, apiClient, casService, estService, mtlsService, scepService, settingsService, tsaService, windowsProfilesService } from '../../services'
import SaveForm from '../settings/SaveForm'
import EmailPanel from '../settings/panels/EmailPanel'
import SecurityPanel from '../settings/panels/SecurityPanel'
import AutoUpdateSettings from '../settings/AutoUpdateSettings'
import WindowsSettingsPanel from '../settings/WindowsSettingsPanel'
import ACMEClientPage from '../ACMEClientPage'
import ESTPage from '../ESTPage'
import TSAPage from '../TSAPage'
import SCEPPage from '../SCEPPage'

const may = () => true
const ok = (data) => vi.fn().mockResolvedValue({ data })
const down = () => Object.assign(new Error('Database unavailable'), { status: 503 })
/** Refused until `heal()`. */
const refusedFirst = (data) => {
  const call = vi.fn(async () => { if (!call.healed) throw down(); return { data } })
  return call
}
const at = (path, node) => render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>)
const byId = (id) => document.getElementById(id)
const real = { get: apiClient.get }

beforeEach(() => {
  notificationSpies.showError.mockClear()
  casService.getAll = ok([])
  Object.assign(settingsService, {
    getAll: ok({ system_name: 'PKI' }), getEmailSettings: ok({ smtp_host: 'mail.example.com', smtp_port: 587, smtp_security: 'none', smtp_auth_method: 'none' }),
    getExpiryAlerts: ok({ enabled: true, alert_days: [30], recipients: ['ops@example.com'], include_revoked: false }),
    getSmtpOAuthProviders: ok({ providers: {} }), getSecurityAnomalies: ok({ anomalies: [] }),
  })
  Object.assign(acmeService, {
    getClientSettings: ok({ environment: 'production', email: 'ops@example.com' }), getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getDnsProviders: ok([]), getDnsProviderTypes: ok([]), getDomains: ok([]), getCaAccounts: ok([]),
  })
  Object.assign(scepService, { getConfig: ok({ enabled: true, ca_id: 1 }), getStats: ok({}), getProfiles: ok([]), getChallengeStates: ok([]) })
  Object.assign(estService, { getConfig: ok({ enabled: true, ca_id: 1, labels: {} }), getStats: ok({}) })
  Object.assign(tsaService, { getConfig: ok({ enabled: true, ca_refid: 'r', ca_id: 1 }), getStats: ok({}), getSignerCandidates: ok([]) })
})
afterEach(() => { apiClient.get = real.get })

const CLIENT = { orders: 'getClientOrders', accounts: 'getCaAccounts', dns: 'getDnsProviders', domains: 'getDomains', proxy: 'getClientSettings', config: 'getClientSettings' }
const SURFACES = [
  ['the expiry alerts', settingsService, 'getExpiryAlerts', { enabled: true, alert_days: [30], recipients: [] }, () => at('/settings', <SaveForm><EmailPanel hasPermission={may} /></SaveForm>), 'expiry', 'set-expiry_enabled'],
  ['the updates', apiClient, 'get', { channel: 'rc', hour: 3 }, () => at('/settings', <SaveForm><AutoUpdateSettings /></SaveForm>), 'updates', 'set-update_channel'],
  ['mTLS', mtlsService, 'getSettings', { enabled: true, trusted_ca_id: '' }, () => at('/settings', <SaveForm><SecurityPanel hasPermission={may} /></SaveForm>), 'mtls', 'set-mtls_enabled'],
  ['Windows', windowsProfilesService, 'getSettings', { xcep_enabled: true, wstep_enabled: true }, () => at('/windows', <SaveForm><WindowsSettingsPanel hasPermission={may} /></SaveForm>), 'windows', 'set-xcep_enabled'],
  ['the ACME client', acmeService, 'getClientSettings', { environment: 'production' }, () => at('/acme-client?tab=config', <ACMEClientPage />), 'acme-client', 'set-environment'],
  ['the EST service, its authorities', casService, 'getAll', [], () => at('/est-config?tab=config', <ESTPage />), 'est-lists', 'set-enabled'],
  ['the time-stamping, its signers', tsaService, 'getSignerCandidates', [], () => at('/tsa-config?tab=config', <TSAPage />), 'tsa-lists', 'set-enabled'],
  ['SCEP, its authorities', casService, 'getAll', [], () => at('/scep-config?tab=config', <SCEPPage />), 'scep-lists', 'set-enabled'],
]

describe('settings that could not be read', () => {
  it.each(SURFACES)('%s: nothing to edit, then what is stored once read again', async (_name, service, method, data, draw, id, field) => {
    service[method] = refusedFirst(data)
    draw()
    const retry = await waitFor(() => { const b = byId(`retry-${id}`); expect(b).toBeTruthy(); return b })
    expect(byId(field)).toBeNull()
    expect(document.getElementById('settings-savebar')).toBeNull()
    service[method].healed = true
    fireEvent.click(retry)
    await waitFor(() => expect(byId(field)).toBeTruthy())
    expect(byId(`retry-${id}`)).toBeNull()
  })

  it('mTLS unread is not said off', async () => {
    mtlsService.getSettings = refusedFirst({})
    at('/settings', <SaveForm><SecurityPanel hasPermission={may} /></SaveForm>)
    await waitFor(() => expect(byId('retry-mtls')).toBeTruthy())
    expect(screen.getByRole('button', { name: /settings\.mtls\.title/ })).toHaveTextContent('common.unknown')
  })
})

describe('a list of the ACME client that could not be read', () => {
  it.each(Object.entries(CLIENT).filter(([v]) => v !== 'config'))('%s: not said empty, the other views usable', async (view, method) => {
    acmeService[method] = refusedFirst([])
    at(view === 'orders' ? '/acme-client' : `/acme-client?tab=${view}`, <ACMEClientPage />)
    const retry = await waitFor(() => { const b = byId('retry-acme-client'); expect(b).toBeTruthy(); return b })
    expect(document.querySelector('.empty')).toBeNull()
    // Its tab counts nothing rather than none
    expect(document.querySelector(`[role="tab"][data-view="${view}"] .counter`)).toBeNull()
    fireEvent.click(document.querySelector(`[role="tab"][data-view="${view === 'accounts' ? 'dns' : 'accounts'}"]`))
    await waitFor(() => expect(byId('retry-acme-client')).toBeNull())
    expect(retry).toBeTruthy()
  })
})
