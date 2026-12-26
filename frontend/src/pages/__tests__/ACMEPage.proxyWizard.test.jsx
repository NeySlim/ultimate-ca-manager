/**
 * The proxy setup opens from the head of the client's views (and its phone twin) for an operator
 * who may write ACME, never on the local server's views; every close reads the page again, and
 * what the setup created is picked up when it opens again.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { notificationSpies } from './pageRenderingSetup.jsx'
import { acmeService } from '../../services/acme.service'

const perms = vi.hoisted(() => ({ write: true }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ hasPermission: () => perms.write, canRead: () => true, canWrite: () => perms.write, canDelete: () => perms.write, isAdmin: () => perms.write }),
}))
vi.mock('../../hooks/useClipboard', () => ({ useClipboard: () => ({ copy: vi.fn().mockResolvedValue(true) }) }))

import ACMEPage from '../ACMEPage'

const ok = (data) => vi.fn().mockResolvedValue({ data })
let location
const Where = () => { location = useLocation(); return null }
const at = (path) => render(<MemoryRouter initialEntries={[path]}><Where /><ACMEPage /></MemoryRouter>)
const CLIENT = ['letsencrypt', 'letsencryptorders', 'upstream', 'dns', 'domains']
const SERVER = ['accounts', 'localorders', 'localdomains', 'eab', 'config']

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  perms.write = true
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(true)
  Object.assign(acmeService, {
    getSettings: ok({}), getHistory: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getClientSettings: ok({ acme_proxy_public_base_url: 'https://ucm.example.com/acme/proxy', environment: 'staging' }),
    getDnsProviders: ok([{ id: 3, name: 'Main', provider_type: 'cloudflare', is_default: true }]), getDnsProviderTypes: ok([]),
    getDomains: ok([]), getLocalDomains: ok([]), getEabRequired: ok({ eab_required: false }), getCaAccounts: ok([]),
    getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }), getAccounts: ok([]),
    getLocalOrders: vi.fn().mockResolvedValue({ data: { meta: { total: 0 } } }), listEabCredentials: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    testDnsProvider: vi.fn().mockResolvedValue({ data: {} }),
  })
})

const head = () => document.getElementById('acme-proxy-setup')
const phone = () => document.getElementById('acme-proxy-setup-phone')

describe('Set up the proxy', () => {
  it.each(CLIENT)('is in the head and its phone twin of the client view %s', async (tab) => {
    at(`/acme?tab=${tab}`)
    await waitFor(() => expect(acmeService.getCaAccounts).toHaveBeenCalled())
    await waitFor(() => expect(head()).not.toBeNull())
    expect(head()).toHaveTextContent('acme.proxyWizard.open')
    expect(phone().closest('.phone-only')).not.toBeNull()
  })

  it.each(SERVER)('is not on the local server view %s', async (tab) => {
    at(tab === 'accounts' ? '/acme' : `/acme?tab=${tab}`)
    await waitFor(() => expect(acmeService.getCaAccounts).toHaveBeenCalled())
    expect(head()).toBeNull()
    expect(phone()).toBeNull()
  })

  it('is not offered without write:acme', async () => {
    perms.write = false
    at('/acme?tab=upstream')
    await waitFor(() => expect(acmeService.getCaAccounts).toHaveBeenCalled())
    expect(head()).toBeNull()
    expect(phone()).toBeNull()
  })

  it('reads the page again at every close and picks up what it saved when it opens again', async () => {
    at('/acme?tab=dns')
    await waitFor(() => expect(head()).not.toBeDisabled())
    fireEvent.click(head())
    const dialog = await screen.findByTestId('acme-proxy-wizard')
    const loads = acmeService.getCaAccounts.mock.calls.length
    fireEvent.click(within(dialog).getByRole('button', { name: /^atelier\.wizard\.(next|act\.\w+)$/ }))
    await waitFor(() => expect(document.getElementById('proxy-wizard-step-title')).toHaveTextContent('acme.proxyWizard.stepDomains'))
    fireEvent.click(within(dialog).getByRole('button', { name: 'atelier.wizard.close' }))
    await waitFor(() => expect(screen.queryByTestId('acme-proxy-wizard')).toBeNull())
    await waitFor(() => expect(acmeService.getCaAccounts.mock.calls.length).toBeGreaterThan(loads))
    fireEvent.click(head())
    await screen.findByTestId('acme-proxy-wizard')
    expect(document.getElementById('proxy-wizard-step-title')).toHaveTextContent('acme.proxyWizard.stepDomains')
    expect(location.search).toBe('?tab=dns')
  })

  it('is disabled until the page has read its lists and client settings', async () => {
    let release
    acmeService.getClientSettings = vi.fn(() => new Promise((r) => { release = r }))
    at('/acme?tab=letsencryptorders')
    await waitFor(() => expect(head()).not.toBeNull())
    expect(head()).toBeDisabled()
    expect(phone()).toBeDisabled()
    release({ data: { acme_proxy_public_base_url: 'https://ucm.example.com/acme/proxy', environment: 'staging' } })
    await waitFor(() => expect(head()).not.toBeDisabled())
    expect(phone()).not.toBeDisabled()
  })

  it('stays disabled, in the head and the client settings, when the client settings could not be read', async () => {
    acmeService.getClientSettings = vi.fn().mockRejectedValue(new Error('Database unavailable'))
    at('/acme?tab=letsencrypt')
    const tab = await waitFor(() => { const b = document.getElementById('acme-proxy-setup-tab'); if (!b) throw new Error('none'); return b })
    expect(tab).toBeDisabled()
    expect(head()).toBeDisabled()
    expect(phone()).toBeDisabled()
    fireEvent.click(head())
    expect(screen.queryByTestId('acme-proxy-wizard')).toBeNull()
  })

  it('opens from the client settings when no account serves the proxy', async () => {
    at('/acme?tab=letsencrypt')
    const button = await waitFor(() => { const b = document.getElementById('acme-proxy-setup-tab'); if (!b) throw new Error('none'); return b })
    expect(button).toHaveClass('primary')
    await waitFor(() => expect(button).not.toBeDisabled())
    fireEvent.click(button)
    expect(await screen.findByTestId('acme-proxy-wizard')).toBeInTheDocument()
  })
})
