/**
 * Orders of the ACME client as the mockup's module list: state chips, the renewal failures on the
 * row, the order's dock with the actions its state allows, the automatic renewal, a partial list.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, vars) => (vars?.total !== undefined ? `${key} ${JSON.stringify(vars)}` : key), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showSuccess: vi.fn() }), useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

import LetsEncryptOrdersTab from '../LetsEncryptOrdersTab'
import { WithDockSlot } from '../../protocols/__tests__/withDockSlot'

const orders = [
  { id: 1, primary_domain: 'a.example.com', status: 'valid', environment: 'production' },
  { id: 2, primary_domain: 'b.example.com', status: 'pending', environment: 'production' },
]
const noop = vi.fn()
const renderTab = (props = {}) => render(
  <WithDockSlot>
    <LetsEncryptOrdersTab clientOrders={orders} selectedClientOrder={null} onSelectOrder={noop} onRefresh={noop} {...props} />
  </WithDockSlot>,
)
const dock = () => screen.getByRole('complementary')

describe('LetsEncryptOrdersTab', () => {
  beforeEach(() => vi.clearAllMocks())

  it('lists the orders with chips by state and a range', () => {
    renderTab()
    expect(screen.getByRole('button', { name: 'a.example.com' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'b.example.com' })).toBeInTheDocument()
    expect(document.querySelector('footer.table-footer')).toHaveTextContent('acme.clientOrdersRange')
  })

  // Forty rows drawn some twenty times: about 1 s alone, five times that when the whole suite loads every core
  it('sorts every column and pages a long list by 25, back to page one on a chip', { timeout: 15000 }, () => {
    const many = Array.from({ length: 40 }, (_, i) => ({ id: 10 + i, primary_domain: `h${String(i).padStart(2, '0')}.example.com`, status: i % 4 ? 'valid' : 'invalid',
      environment: 'production', challenge_type: 'http-01', created_at: `2026-0${1 + (i % 9)}-01T00:00:00Z`, renewal_failures: i === 7 ? 3 : 0 }))
    const { container } = renderTab({ clientOrders: many })
    const footer = container.querySelector('footer.table-footer')
    const bodyRows = () => container.querySelectorAll('tbody tr')
    expect(bodyRows()).toHaveLength(25)
    expect(footer).toHaveTextContent('1 / 2')
    fireEvent.click(within(footer).getByRole('button', { name: 'table.nextPage' }))
    expect(bodyRows()).toHaveLength(15)
    fireEvent.click(container.querySelector('[data-status="valid"]'))
    expect(footer).toHaveTextContent('1 / 2')
    fireEvent.click(within(screen.getByRole('group', { name: 'acme.filterByState' })).getAllByRole('button')[0])
    fireEvent.click(screen.getByRole('button', { name: 'acme.renewalFailuresLabel' }))
    fireEvent.click(screen.getByRole('button', { name: 'acme.renewalFailuresLabel' }))
    expect(bodyRows()[0]).toHaveTextContent('h07.example.com')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.name' }))
    fireEvent.click(screen.getByRole('button', { name: 'atelier.name' }))
    expect(bodyRows()[0]).toHaveTextContent('h39.example.com')
    for (const name of ['acme.accountOrCa', 'acme.environment', 'acme.method', 'table.fullCreated', 'atelier.state']) {
      fireEvent.click(screen.getByRole('button', { name }))
      expect(screen.getByRole('columnheader', { name })).toHaveAttribute('aria-sort', 'ascending')
    }
  })

  it('filters, counts and sorts the orders in error', () => {
    renderTab({ clientOrders: [...orders, { id: 3, primary_domain: 'c.example.com', status: 'error', environment: 'production' },
      { id: 4, primary_domain: 'd.example.com', status: 'invalid', environment: 'production' }] })
    const chip = document.querySelector('[data-status="error"]')
    expect(chip).toHaveTextContent('common.error')
    expect(chip).toHaveTextContent('1')
    const names = () => [...document.querySelectorAll('tbody tr')].map((r) => /[a-d]\.example/.exec(r.textContent)[0][0]).join('')
    fireEvent.click(screen.getByRole('button', { name: 'atelier.state' }))
    expect(names()).toBe('badc')
    fireEvent.click(chip)
    expect(names()).toBe('c')
  })

  // #507: an order of a CA other than Let's Encrypt reads Custom CA, not Staging
  it('names each environment in its column', () => {
    renderTab({ clientOrders: [...orders, { id: 3, primary_domain: 'c.example.com', status: 'valid', environment: 'custom' },
      { id: 4, primary_domain: 'd.example.com', status: 'valid', environment: 'staging' }] })
    const cell = (name) => screen.getByRole('button', { name }).closest('tr')
    expect(cell('a.example.com')).toHaveTextContent('acme.production')
    expect(cell('c.example.com')).toHaveTextContent('acme.customCA')
    expect(cell('c.example.com')).not.toHaveTextContent('acme.staging')
    expect(cell('d.example.com')).toHaveTextContent('acme.staging')
  })

  it('closes its toolbar with Refresh on the right', () => {
    renderTab()
    const bar = document.querySelector('.toolbar')
    expect(bar.lastElementChild).toHaveAccessibleName('common.refresh')
    expect(bar.lastElementChild.previousElementSibling).toHaveClass('spacer')
  })

  it('filters orders by state', () => {
    renderTab()
    fireEvent.click(within(screen.getByRole('group', { name: 'acme.filterByState' })).getByRole('button', { name: /valid/i }))
    expect(screen.getByRole('button', { name: 'a.example.com' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'b.example.com' })).not.toBeInTheDocument()
  })

  it.each([
    [{ status: 'issued' }, 1],
    [{ status: 'valid', certificate_id: 7 }, 1],
    [{ status: 'valid', error_message: 'refused' }, 1],
    // Still being imported: a second order here would replace a certificate about to arrive
    [{ status: 'valid' }, 0],
    [{ status: 'valid', certificate_id: 7, is_proxy_order: true }, 0],
    [{ status: 'pending' }, 0],
  ])('offers Renew on %j: %i', (fields, count) => {
    const order = { id: 1, primary_domain: 'a.example.com', environment: 'production', ...fields }
    renderTab({ clientOrders: [order], selectedClientOrder: order, onRenewCertificate: noop, canWrite: true })
    expect(within(dock()).queryAllByRole('button', { name: 'acme.renewNow' })).toHaveLength(count)
  })

  it('shows failed renewals on the row with the last error in the tooltip', () => {
    const order = { id: 1, primary_domain: 'a.example.com', status: 'issued', environment: 'production', renewal_failures: 2, error_message: 'CA unreachable' }
    renderTab({ clientOrders: [order] })
    expect(screen.getByTitle('CA unreachable')).toHaveTextContent(/^2$/)
  })

  it('says when renewal is down to once a day', () => {
    const order = { id: 1, primary_domain: 'a.example.com', status: 'issued', environment: 'production', renewal_failures: 5, renewal_retry_daily: true }
    renderTab({ clientOrders: [order], selectedClientOrder: order })
    expect(within(dock()).getByText('acme.renewalRetryDaily')).toBeInTheDocument()
  })

  it('shows no failure on an order that has not failed', () => {
    renderTab()
    expect(screen.queryByText('acme.renewalFailures')).not.toBeInTheDocument()
  })

  it("turns an order's automatic renewal off", () => {
    const onToggleRenewal = vi.fn()
    const order = { id: 1, primary_domain: 'a.example.com', status: 'issued', environment: 'production', renewal_enabled: true }
    renderTab({ clientOrders: [order], selectedClientOrder: order, onToggleRenewal, canWrite: true })
    const toggle = within(dock()).getByRole('checkbox', { name: 'acme.orderAutoRenew' })
    expect(toggle).toBeChecked()
    fireEvent.click(toggle)
    expect(onToggleRenewal).toHaveBeenCalledWith(order, false)
  })

  it('keeps the switch read-only without write permission', () => {
    const order = { id: 1, primary_domain: 'a.example.com', status: 'issued', environment: 'production', renewal_enabled: false }
    renderTab({ clientOrders: [order], selectedClientOrder: order, onToggleRenewal: vi.fn() })
    expect(within(dock()).getByRole('checkbox')).toBeDisabled()
    expect(within(dock()).getByRole('checkbox')).not.toBeChecked()
  })

  it.each([[{ opened_by_renewal: true }], [{ is_proxy_order: true }]])('offers no switch on %j', (fields) => {
    const order = { id: 1, primary_domain: 'a.example.com', status: 'issued', environment: 'production', ...fields }
    renderTab({ clientOrders: [order], selectedClientOrder: order, onToggleRenewal: vi.fn(), canWrite: true })
    expect(within(dock()).queryByRole('checkbox')).not.toBeInTheDocument()
  })

  it('refreshes from the toolbar', () => {
    const onRefresh = vi.fn()
    renderTab({ onRefresh })
    fireEvent.click(screen.getByRole('button', { name: 'common.refresh' }))
    expect(onRefresh).toHaveBeenCalledOnce()
  })

  it('says when the list is partial', () => {
    renderTab({ partial: { loaded: 2, total: 300 } })
    expect(screen.getByRole('status')).toHaveTextContent('acme.ordersListPartial {"loaded":2,"total":300}')
  })

  it('shows no notice for a complete list', () => {
    renderTab()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })
})
