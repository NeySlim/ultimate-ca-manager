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

const ok = (data = {}) => vi.fn().mockResolvedValue({ data })
const PAGES = [
  ['the ACME server', ACMEPage, '/acme', acmeService, 'updateSettings', 'set-caa_enforce', 'accounts'],
  ['the ACME client', ACMEClientPage, '/acme-client', acmeService, 'updateClientSettings', 'set-debug_logging', 'accounts'],
  ['SCEP', SCEPPage, '/scep-config', scepService, 'updateConfig', 'set-getcacert_chain', 'requests'],
  ['EST', ESTPage, '/est-config', estService, 'updateConfig', 'set-response_include_chain', 'sheet'],
  ['time-stamping', TSAPage, '/tsa-config', tsaService, 'updateConfig', 'set-require_dedicated_cert', 'sheet'],
]
beforeEach(() => {
  casService.getAll = ok([])
  templatesService.getAll = ok([])
  Object.assign(acmeService, {
    getSettings: ok({ enabled: true, issuing_ca_id: 1, profiles: {}, terms_of_service: {} }), getStats: ok({}), getAccounts: ok([]),
    getClientSettings: ok({ environment: 'production', email: 'ops@example.com' }), getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getDnsProviders: ok([]), getDnsProviderTypes: ok([]), getDomains: ok([]), getCaAccounts: ok([]),
  })
  Object.assign(scepService, { getConfig: ok({ enabled: true, ca_id: 1 }), getStats: ok({}), getProfiles: ok([]), getChallengeStates: ok([]),
    getRequests: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }) })
  Object.assign(estService, { getConfig: ok({ enabled: true, ca_id: 1, labels: {} }), getStats: ok({}) })
  Object.assign(tsaService, { getConfig: ok({ enabled: true, ca_refid: 'r', ca_id: 1, require_dedicated_cert: true }), getStats: ok({}), getSignerCandidates: ok([]) })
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

describe.each(PAGES)('%s', (_name, Page, path, service, method, field, other) => {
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
