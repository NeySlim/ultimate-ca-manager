/**
 * Changing the DNS provider of ACME client orders: the choice on one order and the action on ticked
 * rows, with the refused orders named in the report (#495).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

const mocks = vi.hoisted(() => ({ bulk: vi.fn(), showSuccess: vi.fn(), showError: vi.fn() }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars ? `${key} ${JSON.stringify(vars)}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({
  useNotification: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError, showWarning: vi.fn(), showInfo: vi.fn() }),
  useMobile: () => ({ isMobile: false }),
}))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
vi.mock('../../../services', async (importOriginal) => {
  const actual = await importOriginal()
  return { ...actual, acmeService: { ...actual.acmeService, bulkChangeDnsProvider: mocks.bulk } }
})

import LetsEncryptOrdersTab from '../LetsEncryptOrdersTab'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'

const providers = [
  { id: 1, name: 'Manual', enabled: true }, { id: 2, name: 'Cloudflare', enabled: true }, { id: 3, name: 'Off', enabled: false },
]
const orders = ['a', 'b', 'c'].map((n, i) => ({ id: i + 1, primary_domain: `${n}.example.com`, status: 'issued', environment: 'production',
  challenge_type: 'dns-01', dns_provider_id: 1, dns_provider_name: 'Manual' }))
const renderTab = (props = {}) => render(
  <WithDockSlot>
    <LetsEncryptOrdersTab clientOrders={orders} selectedClientOrder={null} onSelectOrder={vi.fn()} onRefresh={vi.fn()}
      dnsProviders={providers} canWrite {...props} />
  </WithDockSlot>,
)

describe('DNS provider of an order', () => {
  beforeEach(() => vi.clearAllMocks())

  it('offers the enabled providers on the order and sends the one chosen', () => {
    const onChangeDnsProvider = vi.fn()
    renderTab({ selectedClientOrder: orders[0], onChangeDnsProvider })
    const select = screen.getByLabelText('acme.changeDnsProvider')
    expect([...select.options].map((o) => o.textContent)).toEqual(['acme.manualDns', 'Manual', 'Cloudflare'])
    fireEvent.change(select, { target: { value: '2' } })
    expect(onChangeDnsProvider).toHaveBeenCalledWith(orders[0], 2)
  })

  it('shows an order placed without provider as manual DNS and sends null to go back to it', () => {
    const onChangeDnsProvider = vi.fn()
    const { unmount } = renderTab({ selectedClientOrder: { ...orders[0], dns_provider_id: null, dns_provider_name: null }, onChangeDnsProvider })
    const select = screen.getByLabelText('acme.changeDnsProvider')
    expect(select.selectedOptions[0].textContent).toBe('acme.manualDns')
    unmount()
    renderTab({ selectedClientOrder: { ...orders[0], dns_provider_id: 2 }, onChangeDnsProvider })
    fireEvent.change(screen.getByLabelText('acme.changeDnsProvider'), { target: { value: 'manual' } })
    expect(onChangeDnsProvider).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }), null)
  })

  it('moves the ticked orders back to manual DNS', async () => {
    mocks.bulk.mockResolvedValue({ data: { success: [1], failed: [] } })
    const { container } = renderTab()
    fireEvent.click(container.querySelector('input[data-select="1"]'))
    fireEvent.click(screen.getByRole('button', { name: 'acme.changeDnsProvider' }))
    const dialog = screen.getByTestId('change-dns-provider')
    const confirm = within(dialog).getAllByRole('button', { name: 'acme.changeDnsProvider' }).pop()
    expect(confirm).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('acme.provider'), { target: { value: 'manual' } })
    fireEvent.click(confirm)
    await waitFor(() => expect(mocks.bulk).toHaveBeenCalledWith([1], null))
  })

  it.each([[{ is_proxy_order: true }], [{ opened_by_renewal: true }], [{ challenge_type: 'http-01' }]])('offers no choice on %j', (fields) => {
    renderTab({ selectedClientOrder: { ...orders[0], ...fields }, onChangeDnsProvider: vi.fn() })
    expect(screen.queryByLabelText('acme.changeDnsProvider')).not.toBeInTheDocument()
  })

  it.each([['pending'], ['validating'], ['processing'], ['valid']])('offers no choice on an order in %s without a certificate', (status) => {
    renderTab({ selectedClientOrder: { ...orders[0], status, certificate_id: null }, onChangeDnsProvider: vi.fn() })
    expect(screen.queryByLabelText('acme.changeDnsProvider')).not.toBeInTheDocument()
  })

  it.each([['issued', null], ['invalid', null], ['expired', null], ['valid', 7]])('offers the choice on a settled %s order', (status, certificate_id) => {
    renderTab({ selectedClientOrder: { ...orders[0], status, certificate_id }, onChangeDnsProvider: vi.fn() })
    expect(screen.getByLabelText('acme.changeDnsProvider')).toBeInTheDocument()
  })

  it('moves the ticked orders and names the refused one', async () => {
    mocks.bulk.mockResolvedValue({ data: { success: [1, 3], failed: [{ id: 2, error: 'Only a DNS-01 order has a DNS provider' }] } })
    const onRefresh = vi.fn()
    const { container } = renderTab({ onRefresh })
    for (const id of [1, 2, 3]) fireEvent.click(container.querySelector(`input[data-select="${id}"]`))
    fireEvent.click(screen.getByRole('button', { name: 'acme.changeDnsProvider' }))
    const dialog = screen.getByTestId('change-dns-provider')
    const confirm = within(dialog).getAllByRole('button', { name: 'acme.changeDnsProvider' }).pop()
    expect(confirm).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('acme.provider'), { target: { value: '2' } })
    fireEvent.click(confirm)
    await waitFor(() => expect(mocks.bulk).toHaveBeenCalledWith([1, 2, 3], 2))
    const report = await screen.findByTestId('bulk-report')
    expect(report).toHaveTextContent('b.example.com')
    expect(report).toHaveTextContent('Only a DNS-01 order has a DNS provider')
    expect(onRefresh).toHaveBeenCalled()
  })

  it('offers no selection without write permission', () => {
    const { container } = renderTab({ canWrite: false })
    expect(container.querySelector('input[data-select]')).toBeNull()
  })
})
