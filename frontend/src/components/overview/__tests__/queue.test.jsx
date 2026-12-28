/**
 * Work queue card, the mockup's queueRow(): chips that filter, rows on two levels with their delay,
 * the operations the API offers as buttons (the way to the object otherwise), what only needs
 * watching folded apart, and a failed relaunch that offers to start again.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  Trans: ({ i18nKey }) => i18nKey,
  useTranslation: () => ({ t: (k, o) => {
    if (o && 'defaultValue' in o) return o.defaultValue
    return o && Object.keys(o).length > 0 ? `${k}:${Object.values(o).join(',')}` : k
  } }),
}))
const api = vi.hoisted(() => ({
  getQueue: vi.fn(), getQueueOf: vi.fn(), getById: vi.fn(), renew: vi.fn(), renewOrder: vi.fn(), regenerate: vi.fn(), can: vi.fn(), retryDelivery: vi.fn(),
}))
vi.mock('../../../services', () => ({
  overviewService: { getQueue: api.getQueue, getQueueOf: api.getQueueOf },
  certificatesService: { getById: api.getById, renew: api.renew },
  acmeService: { renewOrder: api.renewOrder },
  crlService: { regenerate: api.regenerate },
  deployService: { retryDelivery: api.retryDelivery },
}))
vi.mock('../../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ connectionState: 'connected' }),
  ConnectionState: { CONNECTED: 'connected', DISCONNECTED: 'disconnected', CONNECTING: 'connecting', ERROR: 'error' },
}))
vi.mock('../../../hooks/usePermission', () => ({ usePermission: () => ({ hasPermission: api.can }) }))
const nav = vi.hoisted(() => vi.fn())
vi.mock('react-router', async (orig) => ({ ...(await orig()), useNavigate: () => nav }))

vi.mock('../../../pages/certificates/IssueCertificateDialog', () => ({
  IssueCertificateDialog: ({ mode, certificate, onIssued, onOpenChange }) => (
    <div data-testid="renewal-stub">{mode}:{certificate.common_name}
      <button type="button" onClick={() => onIssued(certificate)}>renewed</button><button type="button" onClick={() => onOpenChange(false)}>close</button>
    </div>
  ),
}))

import { QueueCard } from '..'
import { OverviewContext } from '../shared'
import { REFRESH_EVENT } from '../../../lib/overviewRefresh'

const NOW = Date.parse('2026-11-19T12:00:00Z')
const DAY = 86400000
const at = (days) => new Date(NOW + days * DAY).toISOString()
const row = (kind, id, over = {}) => ({ kind, tier: 'warning', id, label: `${kind}-${id}`, due_at: at(12), href_hint: `/x/${kind}/${id}`, ...over })
const answer = (items, counts) => ({ data: {
  items, total: Object.values(counts).reduce((a, b) => a + b, 0), counts,
  filter_hints: { manual_renewal_due: { renewal: 'manual_renewal_due' } },
} })
const notify = { showSuccess: vi.fn(), showError: vi.fn(), showPrompt: vi.fn(), showConfirm: vi.fn() }
const show = (page = { notify }) => render(
  <MemoryRouter><OverviewContext.Provider value={page}><QueueCard /></OverviewContext.Provider></MemoryRouter>)
// The rows on screen: neither folded nor in the closed group to watch
const rows = () => [...document.querySelectorAll('#card-queue li.queue-row')].filter((r) => !r.hidden && !r.closest('ol').hidden)
const names = () => rows().map((r) => r.querySelector('.queue-subject, .queue-head > strong').textContent)

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] })
  api.can.mockReturnValue(true)
})
afterEach(() => { vi.useRealTimers() })

describe('an approval', () => {
  it('is named by what is asked for, on what and by whom, as on its page', async () => {
    api.getQueue.mockResolvedValue(answer([row('approval_pending', 3, { label: 'certificate', request: {
      id: 3, request_type: 'certificate', requester_username: 'olivia', created_at: at(-1),
      request_summary: { cn: 'payments.example.com', reason_only: false, trigger: null } } })], { approval_pending: 1 }))
    show()
    expect(await screen.findByText('approvals.work.what.certificatework.seppayments.example.com')).toBeInTheDocument()
    expect(rows()[0].querySelector('.queue-detail').textContent).toContain('approvals.work.requestedBy:olivia,')
    expect(screen.getByRole('button', { name: 'overview.queue.review approvals.work.what.certificatework.seppayments.example.com' })).toBeInTheDocument()
  })
})

describe('a failure UCM gave up on', () => {
  const failed = (over = {}) => row('deploy_failed', 7, { tier: 'critical', label: 'www.example.com', due_at: at(-1),
    cause: 'Connection refused', targets: ['web01', 'web02'], deliveries: [21, 22], ...over })
  const detail = () => rows()[0].querySelector('.queue-detail').textContent

  it('says where and why, and retries each deployment', async () => {
    api.getQueue.mockResolvedValue(answer([failed()], { deploy_failed: 1 }))
    api.retryDelivery.mockResolvedValue({})
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'overview.queue.retry www.example.com' }))
    expect(detail()).toBe('table.filterChip:web01, web02,Connection refused')
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('overview.queue.redeployed:www.example.com'))
    expect(api.retryDelivery.mock.calls).toEqual([[21], [22]])
  })

  it('offers no retry to who the server names no deployment to', async () => {
    api.getQueue.mockResolvedValue(answer([failed({ cause: undefined, targets: undefined, deliveries: undefined })], { deploy_failed: 1 }))
    show()
    expect(await screen.findByRole('button', { name: 'overview.queue.open www.example.com' })).toBeInTheDocument()
  })

  it('renews a certificate auto-renewal could not renew', async () => {
    api.getQueue.mockResolvedValue(answer([row('auto_renewal_failed', 4, { tier: 'critical', cause: 'The CA is offline' })], { auto_renewal_failed: 1 }))
    api.getById.mockResolvedValue({ data: { id: 4, common_name: 'late.example.com', source: 'manual' } })
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'common.renew auto_renewal_failed-4' }))
    expect(detail()).toBe('The CA is offline')
    expect(await screen.findByTestId('renewal-stub')).toHaveTextContent('renew:late.example.com')
  })
})

describe('chips', () => {
  const mixed = () => answer([
    row('manual_renewal_due', 1), row('acme_order_failed', 2, { tier: 'critical' }), row('approval_pending', 3),
    row('crl_due', 4), row('manual_renewal_due', 5),
  ], { manual_renewal_due: 2, acme_order_failed: 1, approval_pending: 1, crl_due: 1, ca_expiring: 0 })

  it('show one chip per type that has items, with its total, and All first', async () => {
    api.getQueue.mockResolvedValue(mixed())
    show()
    await screen.findByText('manual_renewal_due-1')
    const chips = within(screen.getByRole('group', { name: 'overview.queue.filterLabel' })).getAllByRole('button')
    expect(chips.map((c) => c.textContent)).toEqual([
      'overview.queue.group.all5', 'overview.queue.group.renew2', 'overview.queue.group.acme1',
      'overview.queue.group.request1', 'overview.queue.group.crl1',
    ])
    expect(chips[0].getAttribute('aria-pressed')).toBe('true')
  })

  it('a chip keeps the rows of its type, and All brings the others back', async () => {
    api.getQueue.mockResolvedValue(mixed())
    show()
    await screen.findByText('manual_renewal_due-1')
    fireEvent.click(screen.getByText('overview.queue.group.renew'))
    expect(names()).toEqual(['manual_renewal_due-1', 'manual_renewal_due-5'])
    expect(screen.getByText('overview.queue.group.renew').closest('button').getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByText('overview.queue.group.all'))
    expect(rows()).toHaveLength(5)
  })

  it('another card asks for one type through the page event', async () => {
    api.getQueue.mockResolvedValue(mixed())
    show()
    await screen.findByText('manual_renewal_due-1')
    act(() => { window.dispatchEvent(new CustomEvent('ucm:overview-queue', { detail: { group: 'acme' } })) })
    expect(names()).toEqual(['acme_order_failed-2'])
  })

  it('a type asked for without a row keeps its chip pressed at 0 and says so, instead of the whole queue', async () => {
    api.getQueue.mockResolvedValue(answer([row('manual_renewal_due', 1)], { manual_renewal_due: 1 }))
    show()
    await screen.findByText('manual_renewal_due-1')
    act(() => { window.dispatchEvent(new CustomEvent('ucm:overview-queue', { detail: { group: 'acme' } })) })
    const chip = document.getElementById('queue-chip-acme')
    expect(chip.getAttribute('aria-pressed')).toBe('true')
    expect(chip.textContent).toBe('overview.queue.group.acme0')
    expect(rows()).toHaveLength(0)
    const empty = document.getElementById('queue-empty')
    expect(empty.textContent).toContain('overview.queue.emptyType:overview.queue.group.acme')
    // Rows filtered away are not "nothing to handle": no such title, no check mark
    expect(empty.textContent).not.toContain('overview.queue.none')
    expect(empty.querySelector('h3, svg')).toBeNull()
    fireEvent.click(within(document.getElementById('queue-empty')).getByText('overview.queue.seeAll'))
    expect(names()).toEqual(['manual_renewal_due-1'])
    expect(document.getElementById('queue-chip-acme')).toBeNull()
  })

  it('a type whose rows are past the limit of the queue asks for them, never said empty', async () => {
    const crls = Array.from({ length: 100 }, (_, i) => row('crl_missing', i + 1, { tier: 'critical' }))
    api.getQueue.mockResolvedValue(answer(crls, { crl_missing: 251, manual_renewal_due: 2 }))
    let give
    api.getQueueOf.mockReturnValue(new Promise((r) => { give = r }))
    show()
    await screen.findByText('crl_missing-1')
    expect(api.getQueueOf).not.toHaveBeenCalled()
    fireEvent.click(document.getElementById('queue-chip-renew'))
    expect(api.getQueueOf).toHaveBeenCalledTimes(1)
    expect(api.getQueueOf).toHaveBeenCalledWith(['manual_renewal_due', 'client_renewal_overdue', 'auto_renewal_blocked', 'auto_renewal_failed', 'renewal_declined'], 100)
    // On its way: neither « nothing » nor « 0 of 2 »
    expect(document.getElementById('queue-empty')).toBeNull()
    expect(document.querySelector('[data-partial]')).toBeNull()
    await act(async () => give(answer([row('manual_renewal_due', 7), row('manual_renewal_due', 8)], { crl_missing: 251, manual_renewal_due: 2 })))
    expect(names()).toEqual(['manual_renewal_due-7', 'manual_renewal_due-8'])
    expect(document.querySelector('[data-partial]')).toBeNull()
  })

  it('the rows of the type chosen are read again with the queue: one settled goes', async () => {
    const crls = Array.from({ length: 100 }, (_, i) => row('crl_missing', i + 1, { tier: 'critical' }))
    api.getQueue.mockImplementation(async () => answer(crls, { crl_missing: 251, manual_renewal_due: 2 }))
    api.getQueueOf.mockResolvedValueOnce(answer([row('manual_renewal_due', 7), row('manual_renewal_due', 8)], {}))
    api.getQueueOf.mockResolvedValueOnce(answer([row('manual_renewal_due', 8)], {}))
    show()
    await screen.findByText('crl_missing-1')
    await act(async () => { fireEvent.click(document.getElementById('queue-chip-renew')) })
    expect(names()).toEqual(['manual_renewal_due-7', 'manual_renewal_due-8'])
    await act(async () => { window.dispatchEvent(new Event(REFRESH_EVENT)) })
    await waitFor(() => expect(names()).toEqual(['manual_renewal_due-8']))
  })

  it('a type whose rows could not be read says how many are missing', async () => {
    const crls = Array.from({ length: 100 }, (_, i) => row('crl_missing', i + 1, { tier: 'critical' }))
    api.getQueue.mockResolvedValue(answer(crls, { crl_missing: 100, manual_renewal_due: 2 }))
    api.getQueueOf.mockRejectedValue(new Error('down'))
    show()
    await screen.findByText('crl_missing-1')
    await act(async () => { fireEvent.click(document.getElementById('queue-chip-renew')) })
    expect(rows()).toHaveLength(0)
    expect(document.querySelector('[data-partial]').textContent).toBe('overview.queue.partial:0,2')
    expect(document.getElementById('queue-empty')).toBeNull()
  })

  it('an empty queue asked for one type says it is empty, with no chip', async () => {
    api.getQueue.mockResolvedValue(answer([], {}))
    show()
    await screen.findByText('overview.queue.none')
    act(() => { window.dispatchEvent(new CustomEvent('ucm:overview-queue', { detail: { group: 'acme' } })) })
    // One line: a check mark and a sentence, no block with a title
    expect(document.getElementById('queue-empty').tagName).toBe('P')
    expect(document.querySelector('#card-queue h3')).toBeNull()
    expect(document.querySelector('.queue-filters')).toBeNull()
  })
})

describe('rows', () => {
  it('give the name, the type as a pill and the cause, on two levels; the name opens the object', async () => {
    api.getQueue.mockResolvedValue(answer([row('manual_renewal_due', 1)], { manual_renewal_due: 1 }))
    show()
    const name = await screen.findByText('manual_renewal_due-1')
    expect(name.className).toBe('text-link queue-subject')
    fireEvent.click(name)
    expect(nav).toHaveBeenCalledWith('/x/manual_renewal_due/1')
    const line = rows()[0]
    expect(line.querySelector('.queue-head .queue-kind').textContent).toBe('manual_renewal_due')
    expect(line.getAttribute('data-kind')).toBe('manual_renewal_due')
    expect(line.getAttribute('data-type')).toBe('renew')
  })

  it('a critical row says so in words and by its icon, not only in colour', async () => {
    api.getQueue.mockResolvedValue(answer([
      row('crl_missing', 1, { tier: 'critical' }), row('approval_pending', 2),
    ], { crl_missing: 1, approval_pending: 1 }))
    show()
    await screen.findByText('crl_missing-1')
    expect(rows()[0].getAttribute('data-tier')).toBe('critical')
    expect(rows()[0].querySelector('.sr-only').textContent).toBe('overview.queue.critical')
    expect(rows()[1].textContent).not.toContain('overview.queue.critical')
    expect(rows()[1].getAttribute('data-type')).toBe('approval')
  })

  it('a deadline reads as a short delay, late in red, with the exact date under it', async () => {
    api.getQueue.mockResolvedValue(answer([
      row('manual_renewal_due', 1, { due_at: at(-190) }), row('manual_renewal_due', 2, { due_at: at(3) }),
      row('manual_renewal_due', 3, { due_at: at(40) }), row('manual_renewal_due', 4, { due_at: null }),
    ], { manual_renewal_due: 4 }))
    show()
    await screen.findByText('manual_renewal_due-1')
    const due = rows().map((r) => r.querySelector('.queue-due'))
    expect(due.map((d) => d.className)).toEqual(['queue-due bad', 'queue-due warn', 'queue-due', 'queue-due'])
    expect(due[0].querySelector('strong').textContent).toMatch(/^time\.compact\./)
    expect(due[0].querySelector('small').textContent).toMatch(/2026/)
    expect(due[1].querySelector('strong').textContent).not.toBe(due[2].querySelector('strong').textContent)
    expect(due[3].querySelector('strong').textContent).toBe('–')
    expect(rows()[3].getAttribute('data-due')).toBeNull()
  })

  it('a date that tells when it happened is never called late', async () => {
    api.getQueue.mockResolvedValue(answer([row('acme_order_failed', 1, { due_at: at(-2) })], { acme_order_failed: 1 }))
    show()
    await screen.findByText('acme_order_failed-1')
    const due = rows()[0].querySelector('.queue-due')
    expect(due.className).toBe('queue-due')
    expect(due.querySelector('strong').textContent).toMatch(/^time\.compact\..*[Aa]go/)
  })
})

describe('a missing CRL', () => {
  it('has no deadline: the date the server gives is the time of the request', async () => {
    api.getQueue.mockResolvedValue(answer([
      row('crl_missing', 1, { tier: 'critical', due_at: at(0) }), row('crl_due', 2, { due_at: at(-3) }),
    ], { crl_missing: 1, crl_due: 1 }))
    show()
    await screen.findByText('crl_missing-1')
    const due = rows().map((r) => r.querySelector('.queue-due'))
    expect(due[0].textContent).toBe('–')
    expect(due[0].className).toBe('queue-due')
    expect(due[1].className).toBe('queue-due bad')
  })
})

describe('row operations', () => {
  const three = () => answer([
    row('manual_renewal_due', 7), row('acme_client_renewal_failed', 8), row('crl_due', 9), row('approval_pending', 10),
    row('ca_expiring', 11, { tier: 'critical' }), row('acme_order_failed', 12),
  ], { manual_renewal_due: 1, acme_client_renewal_failed: 1, crl_due: 1, approval_pending: 1, ca_expiring: 1, acme_order_failed: 1 })
  const control = (i) => rows()[i].querySelector('.queue-action').firstElementChild

  it('offers a button where the API has the operation, and the way to the object elsewhere', async () => {
    api.getQueue.mockResolvedValue(three())
    show()
    await screen.findByText('manual_renewal_due-7')
    expect([0, 1, 2, 3, 4, 5].map((i) => `${control(i).tagName} ${control(i).textContent}`)).toEqual([
      'BUTTON common.renew', 'BUTTON overview.queue.retry', 'BUTTON overview.queue.publish',
      'BUTTON overview.queue.review', 'A overview.queue.viewCa', 'BUTTON overview.queue.open',
    ])
    expect([0, 1, 2].map((i) => control(i).hasAttribute('data-write'))).toEqual([true, true, true])
    expect(control(3).hasAttribute('data-write')).toBe(false)
    fireEvent.click(control(3))
    expect(nav).toHaveBeenCalledWith('/x/approval_pending/10')
    expect(control(4).getAttribute('href')).toBe('/x/ca_expiring/11')
    expect(control(0).getAttribute('aria-label')).toBe('common.renew manual_renewal_due-7')
  })

  it('does not offer to publish the CRL of a CA that cannot: offline, or without its key', async () => {
    api.getQueue.mockResolvedValue(answer([row('crl_missing', 1, { can_publish: false }), row('crl_due', 2, { can_publish: true })], { crl_missing: 1, crl_due: 1 }))
    show()
    await screen.findByText('crl_missing-1')
    expect([0, 1].map((i) => control(i).textContent)).toEqual(['overview.queue.open', 'overview.queue.publish'])
  })

  it('offers to publish a revocation that waits, unless its CA cannot sign, and says the cause', async () => {
    api.getQueue.mockResolvedValue(answer([
      row('revocation_unpublished', 1, { can_publish: false, cause: 'ca_offline', count: 2 }),
      row('revocation_unpublished', 2, { can_publish: true, cause: 'signing_error', count: 1 })], { revocation_unpublished: 2 }))
    show()
    await screen.findByText('revocation_unpublished-1')
    expect([0, 1].map((i) => control(i).textContent)).toEqual(['overview.queue.open', 'overview.queue.publish'])
    expect(rows()[0].textContent).toContain('overview.cause.revocation_unpublished:2,revocation.publication.cause.ca_offline')
  })

  it('without the write permission no row has an operation', async () => {
    api.can.mockReturnValue(false)
    api.getQueue.mockResolvedValue(three())
    show()
    await screen.findByText('manual_renewal_due-7')
    expect([0, 1, 2].map((i) => control(i).textContent)).toEqual(['overview.queue.open', 'overview.queue.open', 'overview.queue.open'])
    expect(api.can).toHaveBeenCalledWith('write:certificates')
    expect(api.can).toHaveBeenCalledWith('write:acme')
    expect(api.can).toHaveBeenCalledWith('write:crl')
  })

  it('a card rendered outside the page has no operation', async () => {
    api.getQueue.mockResolvedValue(three())
    show(null)
    await screen.findByText('manual_renewal_due-7')
    expect(control(0).textContent).toBe('overview.queue.open')
  })

  it('Renew opens the renewal of that certificate; once done the queue reads again', async () => {
    api.getQueue.mockResolvedValue(three())
    api.getById.mockResolvedValue({ data: { id: 7, common_name: 'web.example.com' } })
    const changed = vi.fn()
    window.addEventListener('ucm:data-changed', changed)
    show()
    await screen.findByText('manual_renewal_due-7')
    fireEvent.click(control(0))
    const form = await screen.findByTestId('renewal-stub')
    expect(api.getById).toHaveBeenCalledWith(7)
    expect(form).toHaveTextContent('renew:web.example.com')
    expect(api.renew).not.toHaveBeenCalled()
    expect(api.getQueue).toHaveBeenCalledTimes(1)
    fireEvent.click(within(form).getByText('renewed'))
    window.removeEventListener('ucm:data-changed', changed)
    expect(changed.mock.calls[0][0].detail).toEqual({ type: 'certificate' })
    await waitFor(() => expect(api.getQueue).toHaveBeenCalledTimes(2))
    fireEvent.click(within(form).getByText('close'))
    expect(screen.queryByTestId('renewal-stub')).toBeNull()
  })

  it('a certificate of a Microsoft CA is only confirmed, refused nothing is sent', async () => {
    api.getQueue.mockResolvedValue(three())
    api.getById.mockResolvedValue({ data: { id: 7, common_name: 'web.example.com', source: 'msca' } })
    notify.showConfirm.mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    api.renew.mockResolvedValue({})
    show()
    await screen.findByText('manual_renewal_due-7')
    fireEvent.click(control(0))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalledWith(expect.stringMatching(/^certificates\.confirmRenewMsca previousVersions\.mscaKept/), expect.anything()))
    await waitFor(() => expect(control(0).disabled).toBe(false))
    expect(api.renew).not.toHaveBeenCalled()
    fireEvent.click(control(0))
    await waitFor(() => expect(api.renew).toHaveBeenCalledWith(7, {}))
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('certificates.renewed'))
  })

  it('Retry and Publish call their route with the row id; a refusal is shown with a way to start again', async () => {
    api.getQueue.mockResolvedValue(three())
    api.renewOrder.mockResolvedValue({})
    api.regenerate.mockRejectedValueOnce(new Error('CA cannot sign')).mockResolvedValueOnce({})
    show()
    await screen.findByText('manual_renewal_due-7')
    fireEvent.click(control(1))
    await waitFor(() => expect(api.renewOrder).toHaveBeenCalledWith(8))
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('overview.queue.retried'))
    fireEvent.click(control(2))
    await waitFor(() => expect(api.regenerate).toHaveBeenCalledWith(9))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('CA cannot sign', expect.objectContaining({ action: expect.any(Object) })))
    const { action } = notify.showError.mock.calls[0][1]
    expect(action.label).toBe('overview.queue.again')
    await act(async () => { action.onClick() })
    await waitFor(() => expect(api.regenerate).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('notifications.crlRegenerated:crl_due-9'))
  })

  it('a certificate that cannot be read offers no start again', async () => {
    api.getQueue.mockResolvedValue(three())
    api.getById.mockRejectedValue(new Error('gone'))
    show()
    await screen.findByText('manual_renewal_due-7')
    fireEvent.click(control(0))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('gone', undefined))
  })

  it('a second click while an operation runs starts nothing', async () => {
    api.getQueue.mockResolvedValue(three())
    api.renewOrder.mockReturnValue(new Promise(() => {}))
    show()
    await screen.findByText('manual_renewal_due-7')
    fireEvent.click(control(1))
    await waitFor(() => expect(control(1).disabled).toBe(true))
    expect(control(2).disabled).toBe(true)
    fireEvent.click(control(1))
    expect(api.renewOrder).toHaveBeenCalledTimes(1)
  })
})

describe('to watch', () => {
  const withWatch = () => answer([
    row('ca_expiring', 1, { tier: 'critical' }), row('manual_renewal_due', 2),
    row('client_renewal_overdue', 3), row('ca_expiring', 4), row('truststore_expiring', 5),
  ], { ca_expiring: 2, manual_renewal_due: 1, client_renewal_overdue: 1, truststore_expiring: 1 })

  it('folds apart what needs no action today, never a critical row', async () => {
    api.getQueue.mockResolvedValue(withWatch())
    show()
    await screen.findByText('manual_renewal_due-2')
    expect(names()).toEqual(['ca_expiring-1', 'manual_renewal_due-2'])
    expect(screen.getByText('overview.queue.watch:3')).toBeTruthy()
    const toggle = screen.getByRole('button', { name: 'overview.queue.watchShow:3' })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(toggle)
    expect(names()).toEqual(['ca_expiring-1', 'manual_renewal_due-2', 'client_renewal_overdue-3', 'ca_expiring-4', 'truststore_expiring-5'])
    fireEvent.click(screen.getByRole('button', { name: 'overview.queue.watchHide:3' }))
    expect(rows()).toHaveLength(2)
  })

  it('a type asked for that has only rows to watch shows them unfolded', async () => {
    api.getQueue.mockResolvedValue(answer([row('manual_renewal_due', 2), row('truststore_expiring', 5), row('ca_expiring', 4)],
      { manual_renewal_due: 1, truststore_expiring: 1, ca_expiring: 1 }))
    show()
    await screen.findByText('manual_renewal_due-2')
    // Nothing to act on in that type: no chip, another card's request still shows its rows
    expect(document.getElementById('queue-chip-ca')).toBeNull()
    act(() => { window.dispatchEvent(new CustomEvent('ucm:overview-queue', { detail: { group: 'ca' } })) })
    expect(names()).toEqual(['truststore_expiring-5', 'ca_expiring-4'])
    expect(screen.queryByRole('button', { name: /overview\.queue\.watch(Show|Hide)/ })).toBeNull()
  })

  it('says so when nothing but rows to watch is left', async () => {
    api.getQueue.mockResolvedValue(answer([row('ca_expiring', 4)], { ca_expiring: 1 }))
    show()
    expect(await screen.findByText('overview.queue.none')).toBeTruthy()
    expect(document.querySelectorAll('#queue-list')).toHaveLength(0)
  })
})

describe('what the account may do', () => {
  const served = () => answer([row('crl_missing', 1, { tier: 'critical' }), row('manual_renewal_due', 2), row('ca_expiring', 3)],
    { crl_missing: 1, manual_renewal_due: 1, ca_expiring: 1 })
  const title = () => document.getElementById('card-queue-title').textContent

  it('the title counts the rows to act on, what is only to watch is said apart', async () => {
    api.getQueue.mockResolvedValue(served())
    show()
    await screen.findByText('manual_renewal_due-2')
    expect(title()).toBe('overview.cards.queue2')
    expect(document.getElementById('queue-chip-all').textContent).toBe('overview.queue.group.all2')
    expect(screen.getByText('overview.queue.watch:1')).toBeInTheDocument()
    expect(screen.getByText('overview.queue.watchNote')).toBeInTheDocument()
  })

  it('a row the account cannot settle is no task of its own, critical or not', async () => {
    api.can.mockImplementation((p) => p === 'write:certificates')
    api.getQueue.mockResolvedValue(served())
    show()
    await screen.findByText('manual_renewal_due-2')
    expect(title()).toBe('overview.cards.queue1')
    expect(names()).toEqual(['manual_renewal_due-2'])
    expect(screen.getByText('overview.queue.watch:2')).toBeInTheDocument()
    expect(screen.getByText('overview.queue.watchNoteOthers')).toBeInTheDocument()
  })

  it('an account that can act on nothing reads a list to watch, not tasks', async () => {
    api.can.mockReturnValue(false)
    api.getQueue.mockResolvedValue(served())
    show()
    await screen.findByText('manual_renewal_due-2')
    expect(title()).toBe('overview.queue.watcherTitle3')
    expect(names()).toEqual(['crl_missing-1', 'manual_renewal_due-2', 'ca_expiring-3'])
    expect(document.getElementById('queue-watch-group')).toBeNull()
    expect(screen.queryByText(/overview\.queue\.toRenew/)).toBeNull()
  })
})

describe('fold', () => {
  it('tells how many rows it hides and reports the choice to the page', async () => {
    const items = Array.from({ length: 9 }, (_, i) => row('manual_renewal_due', i + 1))
    api.getQueue.mockResolvedValue(answer(items, { manual_renewal_due: 9 }))
    const onToggle = vi.fn()
    render(<MemoryRouter><QueueCard onToggle={onToggle} /></MemoryRouter>)
    await screen.findByText('manual_renewal_due-1')
    const more = screen.getByText('overview.queue.unfold:3')
    expect(more.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(more)
    expect(onToggle).toHaveBeenCalledWith(true)
    expect(rows()).toHaveLength(9)
  })

  it('has no fold for six rows or fewer', async () => {
    api.getQueue.mockResolvedValue(answer(Array.from({ length: 6 }, (_, i) => row('manual_renewal_due', i + 1)), { manual_renewal_due: 6 }))
    show()
    await screen.findByText('manual_renewal_due-1')
    expect(screen.queryByText(/overview\.queue\.(unfold|less)/)).toBeNull()
  })
})

describe('countdown', () => {
  it('draws what is left of the last 30 days before a deadline to come, in the tone of the deadline, and nothing once past', async () => {
    api.getQueue.mockResolvedValue(answer([
      row('manual_renewal_due', 1, { due_at: at(12) }), row('manual_renewal_due', 2, { due_at: at(3) }),
      row('manual_renewal_due', 3, { due_at: at(45) }), row('manual_renewal_due', 4, { due_at: at(-2) }),
    ], { manual_renewal_due: 4 }))
    show()
    await waitFor(() => expect(rows()).toHaveLength(4))
    const bar = (id) => document.querySelector(`[data-row="manual_renewal_due-${id}"] .countdown`)
    expect(bar(1).querySelector('i').style.width).toBe('40%')
    expect(bar(1).dataset.tone).toBe('neutral')
    expect(bar(2).dataset.tone).toBe('warn')
    expect(bar(2).getAttribute('aria-label')).toMatch(/^overview\.queue\.countdown/)
    expect(bar(3).querySelector('i').style.width).toBe('100%')
    expect(bar(4)).toBeNull()
  })
})
