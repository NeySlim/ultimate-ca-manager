/**
 * The row actions of the ACME domain tables.
 *
 * These two tabs declared their buttons as an ordinary "actions" column. On the
 * desktop table that column was sized from a guess made on the name of its key and
 * wrapped in the truncation meant for long text, so on a laptop-width window two of
 * the three buttons were clipped off the row. In the card view, below 900px, a plain
 * column is not rendered at all, so the buttons simply vanished (#355).
 *
 * ResponsiveDataTable has `rowActions` for exactly this: a column of its own on the
 * table, and rendered inside the card on a narrow screen.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, fireEvent, within } from '@testing-library/react'
import { pickAction, pickPanelAction } from '../../../test/moreActions'
import { MemoryRouter } from 'react-router'

// The shared page setup keeps i18n working while stubbing the services away.
import '../../__tests__/pageRenderingSetup.jsx'

import { renderAtUrl } from '../../../test/dockUrl'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'
import DnsProvidersTab from '../DnsProvidersTab'
import DomainsTab from '../DomainsTab'
import LocalDomainsTab from '../LocalDomainsTab'

const DOMAINS = [{
  id: 1, domain: 'example.test', dns_provider_name: 'cf', dns_provider_type: 'cloudflare',
  issuing_ca_name: null, is_wildcard_allowed: true, auto_approve: false,
}]

const LOCAL_DOMAINS = [{
  id: 1, domain: 'internal.test', issuing_ca_name: null, is_wildcard_allowed: true,
  auto_approve: false, enabled: true,
}]

describe.each([
  // LocalDomainsTab has no "test DNS access" action, hence one less.
  ['DomainsTab', DomainsTab, DOMAINS, ['common.edit', 'common.delete', 'acme.testDnsAccess']],
  ['LocalDomainsTab', LocalDomainsTab, LOCAL_DOMAINS, ['common.edit', 'common.delete']],
])('%s row actions', (_name, Tab, data, expected) => {
  const handlers = {}
  const rowMenu = () => document.querySelector('tbody .table-actions [aria-haspopup="menu"]')

  const renderTab = () => {
    handlers.onEdit = vi.fn()
    handlers.onDelete = vi.fn()
    handlers.onTest = vi.fn()
    return render(<MemoryRouter>
      <Tab
        acmeDomains={data}
        localDomains={data}
        dnsProviders={[{ id: 1, name: 'cf', provider_type: 'cloudflare' }]}
        cas={[]}
        onAdd={vi.fn()}
        onEdit={handlers.onEdit}
        onDelete={handlers.onDelete}
        onTest={handlers.onTest}
        canWrite
        canDelete
      />
    </MemoryRouter>)
  }

  beforeEach(() => vi.clearAllMocks())

  it.each(expected)('offers the %s action on the row', (label) => {
    renderTab()
    fireEvent.click(rowMenu())
    expect(screen.getByRole('menuitem', { name: label })).toBeInTheDocument()
  })

  it('runs the action it was given rather than opening the row', () => {
    renderTab()
    pickAction(rowMenu(), 'common.delete')
    expect(handlers.onDelete).toHaveBeenCalledWith(data[0])
    expect(handlers.onEdit).not.toHaveBeenCalled()
  })

  it('keeps the actions in the actions column, before the chevron', () => {
    renderTab()
    const buttons = [...document.querySelectorAll('tbody .table-actions > button')]
    expect(buttons).toHaveLength(2)
    expect(buttons[0]).toHaveAttribute('aria-haspopup', 'menu')
  })
})

describe.each([
  ['DomainsTab', DomainsTab, DOMAINS[0].domain],
  ['LocalDomainsTab', LocalDomainsTab, LOCAL_DOMAINS[0].domain],
])('%s dock in the URL', (_name, Tab, name) => {
  it('writes the domain opened and reopens it on reload', async () => {
    const props = { acmeDomains: DOMAINS, localDomains: LOCAL_DOMAINS, dnsProviders: [], cas: [], onAdd: vi.fn(), onEdit: vi.fn(), onDelete: vi.fn(), onTest: vi.fn(), canWrite: true, canDelete: true }
    const r = renderAtUrl(<WithDockSlot><Tab {...props} /></WithDockSlot>, '/acme?tab=domains')
    fireEvent.click(screen.getByRole('button', { name }))
    expect(r.where()).toBe('/acme?tab=domains&item=1')
    r.unmount()
    const again = renderAtUrl(<WithDockSlot><Tab {...props} /></WithDockSlot>, '/acme?tab=domains&item=1')
    expect(within(await again.dock()).getByRole('heading', { level: 2 })).toHaveTextContent(name)
  })
})

describe.each([['DomainsTab', DomainsTab, 'onDelete'], ['LocalDomainsTab', LocalDomainsTab, 'onDelete'], ['DnsProvidersTab', DnsProvidersTab, 'onDeleteProvider']])('%s panel', (_name, Tab, asks) => {
  it.each([['stays while the question is open and once refused', false, '/acme?item=1'], ['closes once the deletion is done', {}, '/acme']])('%s', async (_what, answer, where) => {
    let reply
    const ask = vi.fn(() => new Promise((resolve) => { reply = resolve }))
    const props = { acmeDomains: DOMAINS, localDomains: LOCAL_DOMAINS, dnsProviders: [{ id: 1, name: 'cf', provider_type: 'cloudflare' }], providerTypes: [], cas: [], canWrite: true, canDelete: true, [asks]: ask }
    const r = renderAtUrl(<WithDockSlot><Tab {...props} /></WithDockSlot>, '/acme?item=1')
    pickPanelAction(await r.dock(), 'common.delete')
    expect(ask).toHaveBeenCalledTimes(1)
    expect(r.where()).toBe('/acme?item=1')
    await act(async () => reply(answer))
    expect(r.where()).toBe(where)
  })
})

describe.each([
  ['DomainsTab', DomainsTab, ['acme.provider', 'acme.issuingCA', 'acme.wildcard', 'atelier.state']],
  ['LocalDomainsTab', LocalDomainsTab, ['acme.issuingCA', 'atelier.state']],
])('%s list', (_name, Tab, sortable) => {
  const many = Array.from({ length: 30 }, (_, i) => ({
    id: i + 1, domain: `d${String(30 - i).padStart(2, '0')}.example.test`, dns_provider_name: 'cf', issuing_ca_name: null, is_wildcard_allowed: i % 2 === 0, auto_approve: i === 4,
  }))
  const props = { acmeDomains: many, localDomains: many, dnsProviders: [], cas: [], onAdd: vi.fn(), onEdit: vi.fn(), onDelete: vi.fn(), onTest: vi.fn(), canWrite: true, canDelete: true }
  const renderTab = () => render(<MemoryRouter><Tab {...props} /></MemoryRouter>)

  it('sorts by domain first, then from each header, and pages by 25', () => {
    const { container } = renderTab()
    const names = () => [...container.querySelectorAll('tbody .entity-name')].map((b) => b.textContent)
    const footer = container.querySelector('footer.table-footer')
    // Header queries stay in the header: a role query over 25 rows is what made this test slow
    const head = () => within(container.querySelector('thead'))
    expect(names()).toHaveLength(25)
    expect(names()[0]).toBe('d01.example.test')
    expect(footer).toHaveTextContent('table.range')
    fireEvent.click(within(footer).getByRole('button', { name: 'table.nextPage' }))
    expect(names()).toEqual(['d26.example.test', 'd27.example.test', 'd28.example.test', 'd29.example.test', 'd30.example.test'])
    fireEvent.click(head().getByRole('button', { name: 'atelier.state' }))
    expect(names()[0]).toBe('d26.example.test')
    for (const name of sortable) {
      fireEvent.click(head().getByRole('button', { name }))
      expect(head().getByRole('button', { name }).closest('th')).toHaveAttribute('aria-sort', 'ascending')
    }
  })

  it('opens from the URL a domain the shown page does not hold', async () => {
    // id 1 is d30, on the second page of the domain order
    const r = renderAtUrl(<WithDockSlot><Tab {...props} /></WithDockSlot>, '/acme?tab=domains&item=1')
    expect([...r.container.querySelectorAll('tbody .entity-name')].map((b) => b.textContent)).not.toContain('d30.example.test')
    expect(within(await r.dock()).getByRole('heading', { level: 2 })).toHaveTextContent('d30.example.test')
  })
})
