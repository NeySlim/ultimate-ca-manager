/**
 * The settings of ACME, of its client, of SCEP, EST and time-stamping ask what the Settings ask: left with a
 * change, by another tab, a link or a menu entry, they keep it, throw it away or save it first.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes, useLocation } from 'react-router'

vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({
    hasPermission: () => true, canRead: () => true, canWrite: () => true, canDelete: () => true, isAdmin: () => true, permissions: ['*'],
  }),
}))

import './pageRenderingSetup.jsx'
import { acmeService, casService, estService, scepService, templatesService, tsaService } from '../../services'
import ACMEPage from '../ACMEPage'
import ACMEClientPage from '../ACMEClientPage'
import SCEPPage from '../SCEPPage'
import ESTPage from '../ESTPage'
import TSAPage from '../TSAPage'
import { apiContract } from '../../test/apiContract'

const DEFAULTS = apiContract('settings_defaults')
const ok = (data = {}) => vi.fn().mockResolvedValue({ data })
const PAGES = [
  ['the ACME server', ACMEPage, '/acme', acmeService, 'updateSettings', 'set-caa_enforce', 'accounts', ['set-dns_persist_enabled', { dns_persist_enabled: true }]],
  ['the ACME client', ACMEClientPage, '/acme-client', acmeService, 'updateClientSettings', 'set-debug_logging', 'accounts', ['set-allow_loopback_upstream', { allow_loopback_upstream: true }]],
  ['SCEP', SCEPPage, '/scep-config', scepService, 'updateConfig', 'set-getcacert_chain', 'requests', ['set-plain_http', { plain_http: true }]],
  ['EST', ESTPage, '/est-config', estService, 'updateConfig', 'set-response_include_chain', 'sheet', ['set-enabled', { enabled: false }]],
  ['time-stamping', TSAPage, '/tsa-config', tsaService, 'updateConfig', 'set-require_dedicated_cert', 'sheet', ['set-enabled', { enabled: false }]],
]
beforeEach(() => {
  casService.getAll = ok([])
  templatesService.getAll = ok([])
  Object.assign(acmeService, {
    getSettings: ok({ ...DEFAULTS.acme, issuing_ca_id: 1 }), getStats: ok({}), getAccounts: ok([]),
    getClientSettings: ok({ ...DEFAULTS.acme_client, email: 'ops@example.com' }), getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getDnsProviders: ok([]), getDnsProviderTypes: ok([]), getDomains: ok([]), getCaAccounts: ok([]),
  })
  Object.assign(scepService, { getConfig: ok({ ...DEFAULTS.scep, ca_id: 1 }), getStats: ok({}), getProfiles: ok([]), getChallengeStates: ok([]),
    getRequests: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }) })
  Object.assign(estService, { getConfig: ok({ ...DEFAULTS.est, enabled: true, ca_id: 1 }), getStats: ok({}) })
  Object.assign(tsaService, { getConfig: ok({ ...DEFAULTS.tsa, ca_refid: 'r', ca_id: 1 }), getStats: ok({}), getSignerCandidates: ok([]) })
})

const Where = () => { const l = useLocation(); return <output data-testid="where">{l.pathname + l.search}</output> }
const where = () => screen.getByTestId('where').textContent
const byId = (id) => document.getElementById(id)
const question = () => screen.queryByTestId('leave-form')
const answer = (name) => act(async () => { fireEvent.click(within(question()).getByRole('button', { name: `settings.leave.${name}` })) })
const tab = (view) => act(async () => { fireEvent.click(document.querySelector(`[role="tab"][data-view="${view}"]`)) })
const edited = async (Page, path, field) => {
  render(
    <MemoryRouter initialEntries={[`${path}?tab=config`]}>
      <Link to="/certificates">elsewhere</Link><Where />
      <Routes><Route path={path} element={<Page />} /><Route path="*" element={<p>another page</p>} /></Routes>
    </MemoryRouter>)
  await waitFor(() => expect(byId(field)).toBeEnabled())
  await act(async () => { fireEvent.click(byId(field)) })
}

describe.each(PAGES)('%s', (_name, Page, path, service, method, field, other, [later, laterBody]) => {
  beforeEach(() => { service[method] = ok() })

  it('asks before another tab, which waits; then throws the change away', async () => {
    await edited(Page, path, field)
    const drawn = byId(field).checked
    await tab(other)
    expect(question()).toBeInTheDocument()
    expect(where()).toBe(`${path}?tab=config`)
    await answer('stay')
    expect(question()).toBeNull()
    expect(byId(field).checked).toBe(drawn)
    await tab(other)
    await answer('discard')
    await waitFor(() => expect(where()).not.toContain('tab=config'))
    expect(service[method]).not.toHaveBeenCalled()
    await tab('config')
    await waitFor(() => expect(byId(field)).toBeEnabled())
    expect(byId(field).checked).toBe(!drawn)
  })

  it('saves before a link is followed', async () => {
    await edited(Page, path, field)
    fireEvent.click(screen.getByText('elsewhere'))
    await answer('save')
    await waitFor(() => expect(screen.getByText('another page')).toBeInTheDocument())
    expect(service[method]).toHaveBeenCalledTimes(1)
  })

  describe('left while a slow save runs, another field changed meanwhile', () => {
    const typedMeanwhile = async () => {
      const answers = []
      service[method] = vi.fn(() => new Promise((resolve, reject) => { answers.push({ resolve, reject }) }))
      await edited(Page, path, field)
      const drawn = byId(later).checked
      await act(async () => { fireEvent.submit(byId('settings-form')) })
      await waitFor(() => expect(service[method]).toHaveBeenCalledTimes(1))
      await act(async () => { fireEvent.click(byId(later)) })
      fireEvent.click(screen.getByText('elsewhere'))
      await answer('save')
      await act(async () => { answers[0].resolve({ data: {} }) })
      await waitFor(() => expect(service[method]).toHaveBeenCalledTimes(2))
      expect(service[method]).toHaveBeenLastCalledWith(laterBody)
      expect(where()).toBe(`${path}?tab=config`)
      expect(byId(later).checked).toBe(!drawn)
      return { second: answers[1], drawn }
    }
    it('leaves once both are written', async () => {
      const { second } = await typedMeanwhile()
      await act(async () => { second.resolve({ data: {} }) })
      await waitFor(() => expect(screen.getByText('another page')).toBeInTheDocument())
      expect(service[method]).toHaveBeenCalledTimes(2)
    })
    it('stays with the later change when the server refuses it', async () => {
      const { second, drawn } = await typedMeanwhile()
      await act(async () => { second.reject(new Error('refused')) })
      await waitFor(() => expect(question()).toBeNull())
      expect(where()).toBe(`${path}?tab=config`)
      expect(byId(later).checked).toBe(!drawn)
      expect(byId('settings-savebar')).toBeInTheDocument()
    })
  })

  it('keeps the form and what was changed when it cannot be read again after a save', async () => {
    let end
    service[method] = vi.fn(() => new Promise((resolve) => { end = () => resolve({ data: {} }) }))
    await edited(Page, path, field)
    const drawn = byId(later).checked
    await act(async () => { fireEvent.submit(byId('settings-form')) })
    await act(async () => { fireEvent.click(byId(later)) })
    const read = { updateSettings: 'getSettings', updateClientSettings: 'getClientSettings' }[method] || 'getConfig'
    service[read] = vi.fn().mockRejectedValue(new Error('unreachable'))
    await act(async () => { end() })
    await waitFor(() => expect(service[read]).toHaveBeenCalled())
    await waitFor(() => expect(byId('settings-save')).toBeEnabled())
    expect(byId(later).checked).toBe(!drawn)
  })

  it('stays, the change kept, when the server refuses it', async () => {
    service[method] = vi.fn().mockRejectedValue(new Error('refused'))
    await edited(Page, path, field)
    fireEvent.click(screen.getByText('elsewhere'))
    await answer('save')
    expect(question()).toBeNull()
    expect(where()).toBe(`${path}?tab=config`)
    expect(byId('settings-savebar')).toBeInTheDocument()
  })
})
