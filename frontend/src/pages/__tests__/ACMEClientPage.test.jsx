/**
 * Public certificates (the ACME client): what the page reads at its opening, its views, the state line, the page with
 * nothing set up (the proxy assistant first, no table), and what a removal or a test says.
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, configure } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { notificationSpies } from './pageRenderingSetup.jsx'
import { acmeService } from '../../services/acme.service'
import { apiClient } from '../../services/apiClient'

const perms = vi.hoisted(() => ({ write: true }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ hasPermission: () => perms.write, canRead: () => true, canWrite: () => perms.write, canDelete: () => perms.write, isAdmin: () => perms.write }),
}))
vi.mock('../../hooks/useClipboard', () => ({ useClipboard: () => ({ copy: vi.fn().mockResolvedValue(true) }) }))

import ACMEClientPage from '../ACMEClientPage'
import { paletteViews } from '../../navigation/registry'

// The views and dialogs load on demand: their first import is not what a test waits for
configure({ asyncUtilTimeout: 3000 })
beforeAll(() => Promise.all([import('../acme/client/ProxyAssistant'), import('../acme/client/RequestCertificateDialog'), import('../acme/client/ProxyView')]), 30000)

const ok = (data) => vi.fn().mockResolvedValue({ data })
let location
const Where = () => { location = useLocation(); return null }
const at = (path) => render(<MemoryRouter initialEntries={[path]}><Where /><ACMEClientPage /></MemoryRouter>)
const PROVIDER = { id: 3, name: 'Main', provider_type: 'cloudflare', is_default: true }
const ACCOUNT = { id: 9, label: 'ZeroSSL', email: 'ops@example.com', directory_url: 'https://ca.example/directory', is_registered: true, is_default: true }
const ORDER = { id: 7, primary_domain: 'www.example.com', domains: ['www.example.com'], status: 'issued', environment: 'production', challenge_type: 'dns-01',
  created_at: '2026-10-01T00:00:00Z', last_renewal_at: '2026-11-01T00:00:00Z', last_error_at: null, renewal_failures: 0 }

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  perms.write = true
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(true)
  Object.assign(acmeService, {
    getHistory: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getClientSettings: ok({ acme_proxy_public_base_url: 'https://ucm.example.com/acme/proxy', environment: 'staging', email: 'ops@example.com', renewal_enabled: true }),
    getDnsProviders: ok([PROVIDER]), getDnsProviderTypes: ok([]), getDomains: ok([]), getEabRequired: ok({ eab_required: false }), getCaAccounts: ok([ACCOUNT]),
    getClientOrders: vi.fn().mockResolvedValue({ data: [ORDER], meta: { total: 1 } }), testDnsProvider: vi.fn().mockResolvedValue({ data: {} }),
    deleteCaAccount: vi.fn().mockResolvedValue({}),
  })
})
const unset = () => {
  acmeService.getClientOrders = vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } })
  acmeService.getDnsProviders = ok([])
  acmeService.getCaAccounts = ok([])
}
const setup = () => document.getElementById('acme-proxy-setup')
const TABS = ['orders', 'accounts', 'dns', 'domains', 'proxy', 'history', 'config']

describe('the ACME client page', () => {
  it('opens on the orders, the settings last, each list counted', async () => {
    at('/acme-client')
    expect(await screen.findByRole('button', { name: 'www.example.com' })).toBeInTheDocument()
    expect(screen.getAllByRole('tab').map((b) => [b.dataset.view, b.querySelector('.counter')?.textContent]))
      .toEqual([['orders', '1'], ['accounts', '1'], ['dns', '1'], ['domains', '0'], ['proxy', undefined], ['history', undefined], ['config', undefined]])
    expect(paletteViews().filter((v) => v.path.startsWith('/acme-client?')).map((v) => v.path)).toEqual(TABS.slice(1).map((v) => `/acme-client?tab=${v}`))
  })

  it('reads each of its lists once, none of the server\'s', async () => {
    at('/acme-client')
    await screen.findByRole('button', { name: 'www.example.com' })
    for (const read of ['getClientOrders', 'getCaAccounts', 'getDnsProviders', 'getDomains', 'getClientSettings']) expect(acmeService[read], read).toHaveBeenCalledTimes(1)
    for (const other of ['getAccounts', 'getStats', 'getHistory', 'getDnsProviderTypes', 'getEabRequired']) expect(acmeService[other], other).not.toHaveBeenCalled()
  })

  it('its certificates are those of outside authorities only', async () => {
    at('/acme-client?tab=history')
    await waitFor(() => expect(acmeService.getHistory).toHaveBeenCalled())
    expect(acmeService.getHistory.mock.calls[0][0]).toMatchObject({ source: 'external' })
  })

  it('its state line tells the renewal, the account used, and the last failure as the latest news', async () => {
    acmeService.getClientOrders = ok([{ ...ORDER, last_error_at: '2026-12-01T00:00:00Z' }])
    at('/acme-client')
    const line = await screen.findByRole('region', { name: 'common.acmeClient' })
    expect(line).toHaveTextContent('acme.autoRenewal')
    expect(within(line).getByRole('link', { name: 'ZeroSSL' })).toHaveAttribute('href', '/acme-client?tab=accounts&item=9')
    expect(line.querySelector('.is-late time')).toHaveAttribute('dateTime', '2026-12-01T00:00:00Z')
    // No proxy, no address to give
    expect(within(line).queryByText('acme.proxyAddress')).toBeNull()
  })

  it('gives the address of the proxy once an account serves it', async () => {
    acmeService.getCaAccounts = ok([{ ...ACCOUNT, proxy_enabled: true, proxy_slug: 'zero' }])
    at('/acme-client')
    const line = await screen.findByRole('region', { name: 'common.acmeClient' })
    expect(line).toHaveTextContent('https://ucm.example.com/acme/proxy/zero/directory')
    expect(setup()).toBeNull()
  })
})

describe('with nothing set up', () => {
  it('offers the assistant first, then a request, and draws no table nor state line', async () => {
    unset()
    const { container } = at('/acme-client')
    const block = (await screen.findByText('acme.clientEmptyTitle')).closest('.empty')
    const [first, second] = within(block).getAllByRole('button')
    expect(first).toHaveTextContent('acme.proxyWizard.open')
    expect(first).toHaveClass('primary')
    expect(second).toHaveTextContent('acme.requestCertificate')
    expect(container.querySelector('table, .toolbar, .table-footer, .protocol-status')).toBeNull()
    // Said once: the head repeats neither
    expect(screen.getAllByRole('button', { name: 'acme.proxyWizard.open' })).toHaveLength(1)
    fireEvent.click(first)
    expect(await screen.findByTestId('acme-proxy-wizard')).toBeInTheDocument()
  })

  it('offers nothing without write:acme', async () => {
    unset()
    perms.write = false
    at('/acme-client')
    const block = (await screen.findByText('acme.clientEmptyTitle')).closest('.empty')
    expect(within(block).queryByRole('button')).toBeNull()
  })

  it('the proxy view starts with the assistant, its form one click away', async () => {
    acmeService.getCaAccounts = ok([ACCOUNT])
    at('/acme-client?tab=proxy')
    fireEvent.click(await screen.findByRole('button', { name: 'acme.proxyByHand' }))
    expect(screen.getByRole('combobox', { name: 'acme.proxyUpstreamCAAccount' })).toBeInTheDocument()
  })
})

describe('the proxy assistant', () => {
  it('reads the page again at its close and picks up what it saved when it opens again', async () => {
    at('/acme-client')
    await waitFor(() => expect(setup()).not.toBeNull())
    fireEvent.click(setup())
    const dialog = await screen.findByTestId('acme-proxy-wizard')
    const loads = acmeService.getCaAccounts.mock.calls.length
    fireEvent.click(within(dialog).getByRole('button', { name: 'atelier.wizard.next' }))
    await waitFor(() => expect(document.getElementById('proxy-wizard-step-title')).toHaveTextContent('acme.proxyWizard.stepDomains'))
    fireEvent.click(within(dialog).getByRole('button', { name: 'atelier.wizard.close' }))
    await waitFor(() => expect(screen.queryByTestId('acme-proxy-wizard')).toBeNull())
    await waitFor(() => expect(acmeService.getCaAccounts.mock.calls.length).toBeGreaterThan(loads))
    fireEvent.click(await waitFor(() => { if (!setup()) throw new Error('none'); return setup() }))
    await screen.findByTestId('acme-proxy-wizard')
    expect(document.getElementById('proxy-wizard-step-title')).toHaveTextContent('acme.proxyWizard.stepDomains')
    expect(location.pathname + location.search).toBe('/acme-client')
  })

  it('stays closed while the client settings could not be read', async () => {
    acmeService.getClientSettings = vi.fn().mockRejectedValue(new Error('Database unavailable'))
    at('/acme-client?tab=proxy')
    const button = await screen.findByRole('button', { name: 'acme.proxyWizard.open' })
    expect(button).toBeDisabled()
    expect(notificationSpies.showError).toHaveBeenCalledWith('Database unavailable')
  })
})

describe('a request', () => {
  it('opens the order it placed', async () => {
    acmeService.requestCertificate = vi.fn().mockResolvedValue({ data: { order: ORDER, auto_polling: true } })
    at('/acme-client')
    fireEvent.click(await waitFor(() => { const b = document.getElementById('acme-request'); if (!b) throw new Error('none'); return b }))
    const dialog = await screen.findByTestId('acme-request-dialog')
    fireEvent.change(within(dialog).getByLabelText(/^acme.domains/), { target: { value: 'www.example.com' } })
    fireEvent.submit(dialog.querySelector('form'))
    await waitFor(() => expect(location.search).toBe('?item=7'))
    expect(await screen.findByRole('complementary', { name: /atelier.detailOf/ })).toBeInTheDocument()
  })
})

describe('the removal of a CA account', () => {
  const remove = async () => {
    at('/acme-client?tab=accounts&item=9')
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    fireEvent.click(within(dock).getByRole('button', { name: 'common.delete' }))
    await waitFor(() => expect(notificationSpies.showConfirm).toHaveBeenCalledWith('acme.confirmDeleteCaAccount', expect.objectContaining({ variant: 'danger' })))
  }

  it('is asked first: refused, nothing is sent', async () => {
    notificationSpies.showConfirm = vi.fn().mockResolvedValue(false)
    await remove()
    await new Promise((r) => setTimeout(r, 20))
    expect(acmeService.deleteCaAccount).not.toHaveBeenCalled()
  })

  it('goes once confirmed', async () => {
    await remove()
    await waitFor(() => expect(acmeService.deleteCaAccount).toHaveBeenCalledWith(9))
  })
})

describe('a DNS provider test', () => {
  // The service's own method over the mocked client: the verdict goes through its wrapper
  beforeEach(async () => {
    const actual = await vi.importActual('../../services/acme.service')
    acmeService.testDnsProvider = actual.acmeService.testDnsProvider
  })

  const testProvider = async () => {
    acmeService.getDnsProviders = ok([{ id: 3, name: 'Hetzner prod', provider_type: 'hetzner', enabled: true, credential_keys: ['api_token'] }])
    at('/acme-client?tab=dns')
    fireEvent.click(await screen.findByRole('button', { name: 'Hetzner prod' }))
    const buttons = await screen.findAllByRole('button', { name: 'common.test' })
    fireEvent.click(buttons[buttons.length - 1])
  }

  // This file's `t` returns the key alone: the server's message goes in the `answer` parameter
  it('shows a failed test answered 400 as an error, its reason in words', async () => {
    apiClient.post.mockRejectedValueOnce(Object.assign(new Error('Invalid API token'), {
      status: 400, data: { type: 'urn:ucm:problem:connection-test-failed', details: { reason: 'auth' } },
    }))
    await testProvider()
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalledWith('connectionTest.reasons.auth connectionTest.answer'))
    expect(apiClient.post).toHaveBeenCalledWith('/dns-providers/3/test')
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
  })

  it('shows a 200 that says success: false (an older node) as an error, never a pass', async () => {
    apiClient.post.mockResolvedValueOnce({ data: { success: false, message: 'Invalid API token' } })
    await testProvider()
    await waitFor(() => expect(notificationSpies.showError).toHaveBeenCalledWith('connectionTest.reasons.failed connectionTest.answer'))
    expect(notificationSpies.showSuccess).not.toHaveBeenCalled()
    expect(notificationSpies.showWarning).not.toHaveBeenCalled()
  })

  it('reports a pass on data.success', async () => {
    apiClient.post.mockResolvedValueOnce({ data: { success: true, message: 'Provider reachable' } })
    await testProvider()
    await waitFor(() => expect(notificationSpies.showSuccess).toHaveBeenCalledWith('acme.dnsProviderTestSuccess'))
    expect(notificationSpies.showError).not.toHaveBeenCalled()
  })
})
