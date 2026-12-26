/**
 * The ACME server: its state line, the accounts list (contact, creation, state, orders) with its chips and
 * search, the account dock on its three tabs, its views (kept in ?tab=) and the former addresses of the client's.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { notificationSpies } from './pageRenderingSetup.jsx'
import { acmeService } from '../../services/acme.service'

const perms = vi.hoisted(() => ({ write: true }))
const clip = vi.hoisted(() => ({ copy: vi.fn().mockResolvedValue(true) }))
vi.mock('../../hooks/usePermission', () => ({
  usePermission: () => ({ hasPermission: () => perms.write, canRead: () => true, canWrite: () => perms.write, canDelete: () => perms.write, isAdmin: () => perms.write }),
}))
vi.mock('../../hooks/useClipboard', () => ({ useClipboard: () => clip }))

import ACMEPage from '../ACMEPage'
import './protocolViews'
import { paletteViews } from '../../navigation/registry'

const ok = (data) => vi.fn().mockResolvedValue({ data })
const ACCOUNTS = [
  { id: 5, account_id: 'abcdefghijklmnop', contact: ['mailto:ops@example.com'], status: 'valid', orders_count: 2, key_type: 'EC-P256', created_at: '2026-01-15T00:00:00Z' },
  { id: 6, account_id: 'zyxwvutsrqponmlk', contact: [], status: 'deactivated', orders_count: 0, created_at: '2026-02-01T00:00:00Z' },
]
const ORDERS = [{ id: 40, order_id: 'ord-123456789012345', domain: 'www.example.com', status: 'Invalid', method: 'HTTP-01', created_at: '2026-11-08T05:40:00Z' }]
const CHALLENGES = [
  { id: 1, type: 'DNS-01', domain: 'www.example.com', status: 'Valid' },
  { id: 2, type: 'HTTP-01', domain: 'www.example.com', status: 'Invalid' },
]

let location
const Where = () => { location = useLocation(); return null }
const at = (path) => render(<MemoryRouter initialEntries={[path]}><Where /><ACMEPage /></MemoryRouter>)

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  perms.write = true
  notificationSpies.showConfirm = vi.fn().mockResolvedValue(true)
  Object.assign(acmeService, {
    getSettings: ok({ enabled: true, acme_public_base_url: 'https://pki.example.com/acme', signing_ca: { id: 3, name: 'Web CA' } }),
    getStats: ok({ total_accounts: 2, total_orders: 22, local_domains: 0, eab_credentials: 25, devices: 7, issued_certificates: 130,
      last_operation_at: '2026-11-08T05:40:00Z', last_failure_at: '2026-11-08T05:40:00Z' }), getHistory: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getClientSettings: ok({}), getDnsProviders: ok([]), getDnsProviderTypes: ok([]), getDomains: ok([]), getLocalDomains: ok([]),
    getEabRequired: ok({ eab_required: false }), getCaAccounts: ok([]), getClientOrders: vi.fn().mockResolvedValue({ data: [], meta: { total: 0 } }),
    getAccounts: ok(ACCOUNTS), getAccountById: vi.fn(async (id) => ({ data: ACCOUNTS.find((a) => a.id === id) })),
    getOrders: ok(ORDERS), getChallenges: ok(CHALLENGES), deleteAccount: vi.fn().mockResolvedValue({}),
  })
})

describe('the ACME accounts', () => {
  it('draws the mockup list: the account short name, chips with counters, the columns the product has', async () => {
    at('/acme')
    await screen.findByRole('button', { name: 'acct/abcdefghijkl' })
    expect(screen.getAllByRole('columnheader').map((h) => h.textContent))
      .toEqual(['atelier.name', 'acme.contact', 'acme.createdOn', 'atelier.state', 'acme.columns.orders', 'common.actions'])
    const chips = within(screen.getByRole('group', { name: 'acme.filterByState' })).getAllByRole('button').map((b) => b.textContent)
    expect(chips).toEqual(['common.all2', 'acme.accountStates.valid1', 'acme.accountStates.deactivated1'])
    const row = screen.getByRole('button', { name: 'acct/abcdefghijkl' }).closest('tr')
    expect(row).toHaveTextContent('ops@example.com')
    expect(row).toHaveTextContent('acme.accountState.valid')
    expect(row).toHaveTextContent('2')
  })

  it('filters by chip and by search', async () => {
    at('/acme')
    await screen.findByRole('button', { name: 'acct/abcdefghijkl' })
    fireEvent.click(within(screen.getByRole('group', { name: 'acme.filterByState' })).getByRole('button', { name: /deactivated/ }))
    expect(screen.queryByRole('button', { name: 'acct/abcdefghijkl' })).toBeNull()
    fireEvent.click(within(screen.getByRole('group', { name: 'acme.filterByState' })).getByRole('button', { name: /common.all/ }))
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'ops@' } })
    expect(screen.getByRole('button', { name: 'acct/abcdefghijkl' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'acct/zyxwvutsrqpo' })).toBeNull()
  })

  it('sorts its columns from their headers and pages a long list by 25', async () => {
    const many = Array.from({ length: 30 }, (_, i) => ({
      id: 100 + i, account_id: `bulk${String(i).padStart(12, '0')}`, contact: [`mailto:a${i}@example.com`], status: 'valid', orders_count: i + 3, created_at: `2026-03-${String(i + 1).padStart(2, '0')}T00:00:00Z`,
    }))
    acmeService.getAccounts = ok([...ACCOUNTS, ...many])
    const { container } = at('/acme')
    // The newest account first: the two of January and February are on the second page
    await screen.findAllByRole('button', { name: 'acct/bulk00000000' })
    const footer = container.querySelector('footer.table-footer')
    // Header queries stay in the header: a role query over 25 rows is what made this test slow
    const head = () => within(container.querySelector('thead'))
    const bodyRows = () => container.querySelectorAll('tbody tr')
    expect(bodyRows()).toHaveLength(25)
    expect(footer).toHaveTextContent('1 / 2')
    fireEvent.click(within(footer).getByRole('button', { name: 'table.nextPage' }))
    expect(bodyRows()).toHaveLength(7)
    fireEvent.click(head().getByRole('button', { name: 'acme.orders' }))
    expect(footer).toHaveTextContent('1 / 2')
    fireEvent.click(head().getByRole('button', { name: 'acme.orders' }))
    expect(head().getByRole('button', { name: 'acme.orders' }).closest('th')).toHaveAttribute('aria-sort', 'descending')
    expect(bodyRows()[0]).toHaveTextContent('a29@example.com')
    fireEvent.click(head().getByRole('button', { name: 'table.fullCreated' }))
    expect(bodyRows()[0]).toHaveTextContent('ops@example.com')
    fireEvent.click(head().getByRole('button', { name: 'atelier.state' }))
    fireEvent.click(head().getByRole('button', { name: 'atelier.state' }))
    expect(bodyRows()[0]).toHaveTextContent('acme.accountState.deactivated')
    for (const name of ['atelier.name', 'acme.contact']) expect(head().getByRole('button', { name })).toBeInTheDocument()
    // A search goes back to page one, and a short result has no page controls
    fireEvent.click(within(footer).getByRole('button', { name: 'table.nextPage' }))
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'bulk' } })
    expect(footer).toHaveTextContent('1 / 2')
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'ops@' } })
    expect(within(footer).queryByRole('button', { name: 'table.nextPage' })).toBeNull()
  })

  it('shows a read error in place of the list, with a retry and the journal for who may read it', async () => {
    acmeService.getAccounts = vi.fn().mockRejectedValueOnce(Object.assign(new Error('boom'), { status: 503 })).mockResolvedValue({ data: ACCOUNTS })
    at('/acme')
    const error = await screen.findByRole('alert')
    expect(error).toHaveTextContent('messages.errors.loadFailed.acme')
    expect(within(error).getByRole('link')).toHaveAttribute('href', '/audit')
    fireEvent.click(within(error).getByRole('button', { name: 'table.retry' }))
    expect(await screen.findByRole('button', { name: 'acct/abcdefghijkl' })).toBeInTheDocument()
  })

  it('an empty server shows no table: what to do, the address to copy in the state line above', async () => {
    acmeService.getAccounts = ok([])
    const { container } = at('/acme')
    expect(await screen.findByText('acme.emptyAccountsTitle')).toBeInTheDocument()
    expect(container.querySelector('table, .toolbar, .table-footer')).toBeNull()
  })

  it('an empty server without a CA leads to choosing one before anything else', async () => {
    acmeService.getAccounts = ok([])
    acmeService.getSettings = ok({ enabled: true, signing_ca: null })
    at('/acme')
    const block = await screen.findByText('acme.emptyAccountsNeedsCa')
    expect(within(block.closest('#empty-acme')).getByRole('link', { name: 'protocols.status.chooseCa' })).toHaveAttribute('href', '/acme?tab=config')
  })

  it('its state line names the authority, the address to copy and the last operations', async () => {
    at('/acme')
    const line = await screen.findByRole('region', { name: 'common.acmeServer' })
    expect(line).toHaveTextContent('protocols.status.active')
    expect(within(line).getByRole('link', { name: 'Web CA' })).toHaveAttribute('href', '/cas?item=3')
    fireEvent.click(within(line).getByRole('button', { name: 'protocols.copyValue' }))
    await waitFor(() => expect(clip.copy).toHaveBeenCalledWith('https://pki.example.com/acme/directory'))
    expect(await within(line).findByText('protocols.status.lastFailure')).toBeInTheDocument()
  })

  it('without an authority able to sign, the state line says it and leads to the settings', async () => {
    acmeService.getSettings = ok({ enabled: true, signing_ca: null })
    at('/acme')
    const line = await screen.findByRole('region', { name: 'common.acmeServer' })
    expect(line).toHaveTextContent('protocols.status.needsCa')
    expect(within(line).getByRole('link', { name: 'protocols.status.chooseCa' })).toHaveAttribute('href', '/acme?tab=config')
  })

  it('opens the account dock on Compte, then its orders and challenges', async () => {
    at('/acme')
    fireEvent.click(await screen.findByRole('button', { name: 'acct/abcdefghijkl' }))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    expect(within(dock).getAllByRole('tab').map((t) => t.textContent)).toEqual(['acme.tabs.account', 'acme.orders', 'common.challenges'])
    expect(await within(dock).findByText(/acme.ordersFailing/)).toBeInTheDocument()
    fireEvent.click(within(dock).getByRole('tab', { name: 'acme.orders' }))
    expect(within(dock).getByText(/www.example.com/)).toBeInTheDocument()
    fireEvent.click(within(dock).getByRole('tab', { name: 'common.challenges' }))
    expect(within(dock).getByText('acme.challengeTxt')).toBeInTheDocument()
    expect(within(dock).getByText('http://www.example.com/.well-known/acme-challenge/')).toBeInTheDocument()
  })

  it('keeps the account actions and the new account from an operator without write:acme', async () => {
    perms.write = false
    at('/acme')
    fireEvent.click(await screen.findByRole('button', { name: 'acct/abcdefghijkl' }))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    expect(within(dock).queryByRole('button', { name: 'acme.disableAccount' })).toBeNull()
    expect(within(dock).queryByRole('button', { name: 'common.delete…' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'acme.newAccount' })).toBeNull()
  })

  it('removes an account after its confirmation', async () => {
    at('/acme')
    fireEvent.click(await screen.findByRole('button', { name: 'acct/abcdefghijkl' }))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    const remove = within(dock).getByRole('button', { name: 'common.delete…' })
    // A destructive action that asks first: the danger button and its ellipsis, as the other docks of the zone
    expect(remove).toHaveClass('btn', 'danger')
    fireEvent.click(remove)
    await waitFor(() => expect(acmeService.deleteAccount).toHaveBeenCalledWith(5))
  })
})

const TABS = [['accounts', 'acme.views.accounts2'], ['localorders', 'acme.views.localorders22'], ['localdomains', 'acme.views.localdomains0'], ['eab', 'acme.views.eab25'],
  ['devices', 'acme.views.devices7'], ['history', 'common.certificates130'], ['config', 'common.settings']]

describe('the ACME views', () => {
  it('names the server\'s views alone, the objects first and the settings last, counted by one answer', async () => {
    at('/acme')
    const list = await screen.findByRole('tablist', { name: 'protocols.view' })
    await waitFor(() => expect(within(list).getAllByRole('tab').map((b) => [b.dataset.view, b.textContent])).toEqual(TABS))
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'acme-view-tab-accounts')
    expect(screen.queryByRole('button', { name: 'common.more' })).toBeNull()
  })

  it('reads what the open view shows, not the lists of the others', async () => {
    at('/acme')
    await screen.findByRole('button', { name: 'acct/abcdefghijkl' })
    for (const read of ['getSettings', 'getStats', 'getAccounts']) expect(acmeService[read], read).toHaveBeenCalledTimes(1)
    for (const other of ['getClientSettings', 'getDnsProviders', 'getDnsProviderTypes', 'getDomains', 'getLocalDomains', 'getEabRequired', 'getCaAccounts', 'getClientOrders', 'getHistory']) {
      expect(acmeService[other], other).not.toHaveBeenCalled()
    }
  })

  it('keeps the view in the address', async () => {
    at('/acme')
    fireEvent.click(await screen.findByRole('tab', { name: /^common\.certificates/ }))
    expect(location.search).toBe('?tab=history')
    await waitFor(() => expect(acmeService.getHistory.mock.calls.at(-1)[0]).toMatchObject({ source: 'acme' }))
    fireEvent.click(screen.getByRole('tab', { name: /^acme\.views\.accounts/ }))
    expect(location.search).toBe('')
  })

  it('moves between its views with the arrows', async () => {
    at('/acme?tab=history')
    const tab = await screen.findByRole('tab', { name: /^common\.certificates/ })
    fireEvent.keyDown(tab, { key: 'ArrowRight' })
    expect(location.search).toBe('?tab=config')
    fireEvent.keyDown(screen.getByRole('tab', { name: 'common.settings' }), { key: 'Home' })
    expect(location.search).toBe('')
  })

  it.each([
    ['?tab=letsencrypt', '/acme-client?tab=config'], ['?tab=letsencryptorders&order=7', '/acme-client?order=7'], ['?tab=letsencryptorders', '/acme-client'],
    ['?tab=upstream&item=4&section=dnsupdate', '/acme-client?item=4&section=dnsupdate&tab=accounts'], ['?tab=dns', '/acme-client?tab=dns'], ['?tab=domains&item=2', '/acme-client?item=2&tab=domains'],
  ])('leads the former address /acme%s to the client page', async (query, to) => {
    at(`/acme${query}`)
    await waitFor(() => expect(location.pathname).toBe('/acme-client'))
    const sorted = (q) => [...new URLSearchParams(q)].sort().join('&')
    expect(sorted(location.search)).toBe(sorted(to.split('?')[1] || ''))
  })

  it('the palette offers each view past the first, as the tabs name and order them', () => {
    expect(paletteViews().filter((v) => v.path.startsWith('/acme?')).map((v) => v.path)).toEqual(TABS.slice(1).map(([v]) => `/acme?tab=${v}`))
  })
})

describe('the ACME docks in the URL', () => {
  it('writes the account opened and its section', async () => {
    at('/acme')
    fireEvent.click(await screen.findByRole('button', { name: 'acct/abcdefghijkl' }))
    await waitFor(() => expect(location.search).toBe('?item=5'))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    fireEvent.click(within(dock).getByRole('tab', { name: 'acme.orders' }))
    expect(location.search).toBe('?item=5&section=orders')
  })

  it('reopens an account and its section on reload', async () => {
    at('/acme?item=5&section=challenges')
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    expect(within(dock).getByRole('tab', { name: 'common.challenges' })).toHaveAttribute('aria-selected', 'true')
    await waitFor(() => expect(acmeService.getAccountById).toHaveBeenCalledWith(5))
    expect(await within(dock).findByText('acme.challengeTxt')).toBeInTheDocument()
  })

  it('a view change closes the dock', async () => {
    at('/acme?item=5')
    await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    fireEvent.click(screen.getByRole('tab', { name: /^common\.certificates/ }))
    await waitFor(() => expect(location.search).toBe('?tab=history'))
    expect(screen.queryByRole('complementary', { name: /atelier.detailOf/ })).toBeNull()
  })
})
