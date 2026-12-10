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
    expect([...select.options].map((o) => o.textContent)).toEqual(['Manual', 'Cloudflare'])
    fireEvent.change(select, { target: { value: '2' } })
    expect(onChangeDnsProvider).toHaveBeenCalledWith(orders[0], 2)
  })

  it.each([[{ is_proxy_order: true }], [{ opened_by_renewal: true }], [{ challenge_type: 'http-01' }]])('offers no choice on %j', (fields) => {
    renderTab({ selectedClientOrder: { ...orders[0], ...fields }, onChangeDnsProvider: vi.fn() })
    expect(screen.queryByLabelText('acme.changeDnsProvider')).not.toBeInTheDocument()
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
