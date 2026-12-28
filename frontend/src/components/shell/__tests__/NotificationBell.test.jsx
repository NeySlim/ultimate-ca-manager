/** Bell: items from the queue and the journal only, counter = unread items, rights, read marks, refresh. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { cleanup, render, screen, within, act, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { ROLES, canFor, tStub } from './shellTestUtils'

const m = vi.hoisted(() => ({
  getQueue: vi.fn(), getLogs: vi.fn(), persistPreference: vi.fn(), regenerate: vi.fn(), retryDelivery: vi.fn(),
  prefs: {}, listeners: new Set(), lastEvent: null, extraLogs: [],
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k, o) => (k === 'table.filterChip' ? `${o.label}: ${o.value}` : o && o.state && o.count == null ? `${k}|${o.state}` : o && o.count != null ? `${k}|${o.count}${o.state ? `|${o.state}` : ''}` : tStub(k, o)), i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../services/overview.service', () => ({ overviewService: { getQueue: m.getQueue } }))
vi.mock('../../../services/audit.service', () => ({ default: { getLogs: m.getLogs } }))
vi.mock('../../../services/crl.service', () => ({ crlService: { regenerate: m.regenerate } }))
vi.mock('../../../services/deploy.service', () => ({ deployService: { retryDelivery: m.retryDelivery } }))
vi.mock('../../../hooks/useWebSocket', () => ({ useWebSocket: () => ({ lastEvent: m.lastEvent }) }))
vi.mock('../../../stores/userPreferencesStore', () => ({
  getPreferences: () => m.prefs,
  subscribePreferences: (cb) => { m.listeners.add(cb); return () => m.listeners.delete(cb) },
  persistPreference: (key, value) => {
    m.persistPreference(key, value)
    m.prefs = { ...m.prefs, [key]: value }
    m.listeners.forEach(cb => cb(m.prefs))
  },
}))

import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { NotificationBell } from '../NotificationBell'
import { apiContract } from '../../../test/apiContract.js'
import { REQUEST_REFUSED } from '../notifications'

// GET /dashboard/queue as the server answers it: a failed ACME order, a pending approval, an overdue client renewal
const SERVED = apiContract('dashboard_queue')
const [FAILED, PENDING, OVERDUE] = SERVED.items
const QUEUE = { data: { ...SERVED, items: [
  { ...FAILED, id: 7, label: 'web.example', due_at: '2026-11-09T10:00:00Z', href_hint: '/acme?tab=localorders&order=7' },
  { ...PENDING, id: 3, due_at: '2026-11-08T10:00:00Z', href_hint: '/approvals?request=3',
    request: { ...PENDING.request, id: 3, created_at: '2026-11-01T10:00:00Z' } },
  { ...OVERDUE, id: 9, label: 'noise', due_at: '2026-11-11T10:00:00Z', href_hint: '/certificates/9' },
] } }
const LOGS = { data: [
  { id: 41, action: 'system_backup', success: false, username: 'root', resource_name: null, timestamp: '2026-11-09T09:00:00Z' },
  { id: 42, action: 'system_backup', success: true, username: 'root', resource_name: null, timestamp: '2026-11-09T08:00:00Z' },
  { id: 43, action: 'session_revoke', success: true, username: 'alice', resource_name: null, timestamp: '2026-11-09T07:00:00Z' },
] }

function setup(permissions = ROLES.admin) {
  const user = userEvent.setup()
  render(<MemoryRouter><NotificationBell can={canFor(permissions)} /></MemoryRouter>)
  return user
}
const bell = () => screen.getByRole('button', { name: /^shell\.bell\.label\|/ })

beforeEach(() => {
  m.getQueue.mockReset().mockResolvedValue(QUEUE)
  // The server filters: sessions in one request, failed backups/restores in the other
  // Newest first, filtered by the server, then cut to the page like the API does
  m.getLogs.mockReset().mockImplementation(async params => ({
    data: [...LOGS.data, ...(m.extraLogs || [])]
      .filter(e => params.action.includes(e.action) && (params.success === undefined || e.success === params.success))
      .sort((a, b) => b.timestamp.localeCompare(a.timestamp))
      .slice(((params.page ?? 1) - 1) * (params.per_page ?? 50), (params.page ?? 1) * (params.per_page ?? 50)),
  }))
  m.persistPreference.mockReset()
  m.prefs = {}
  m.extraLogs = []
  m.listeners.clear()
  m.lastEvent = null
})
afterEach(() => { vi.useRealTimers() })

describe('NotificationBell', () => {
  it('lists critical queue items, approvals and notable journal events, nothing else', async () => {
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/shell\.bell\.unread\|4/))
    await user.click(bell())
    const panel = screen.getByRole('complementary', { name: 'shell.bell.title' })
    const rows = within(panel).getAllByRole('listitem').map(li => li.getAttribute('data-notif'))
    // Newest first, the oldest approval last
    expect(rows).toEqual(['acme_order_failed:7', 'audit:41', 'audit:43', 'approval_pending:3'])
    // The whole queue, read once with the page: the overview and the side menu join the same request
    expect(m.getQueue.mock.calls[0]).toEqual([undefined, { reuse: true }])
  })

  // The summary counts the unread items: the panel opens on the first of them, wherever it sits in the list
  it('brings the first unread item into view at the opening', async () => {
    const seen = []
    const own = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
    Element.prototype.scrollIntoView = function () { seen.push(this) }
    try {
      const user = setup()
      await waitFor(() => expect(bell()).toHaveAccessibleName(/shell\.bell\.unread\|4/))
      await user.click(bell())
      const first = document.querySelector('.notif-item.unread')
      expect(first).not.toBeNull()
      expect(seen).toContain(first)
    } finally {
      if (own) Object.defineProperty(Element.prototype, 'scrollIntoView', own)
      else delete Element.prototype.scrollIntoView
    }
  })

  it('asks for the bindings a renewal left behind and links each to its binding', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [
      { kind: 'deploy_binding_left_behind', tier: 'critical', id: 5, label: 'web01', due_at: null,
        href_hint: '/certificates/12?binding=5' },
      { kind: 'https_binding_left_behind', tier: 'critical', id: 2, label: 'ucm.example', due_at: null,
        href_hint: '/settings?tab=https' },
    ] } })
    const user = setup()
    await waitFor(() => expect(m.getQueue).toHaveBeenCalled())
    await user.click(bell())
    const panel = screen.getByRole('complementary', { name: 'shell.bell.title' })
    const links = within(panel).getAllByRole('link').map(a => a.getAttribute('href'))
    expect(links).toEqual(expect.arrayContaining(['/certificates/12?binding=5', '/settings?tab=https']))
  })

  it('tells alerts that reach nobody whatever their tier, and a second failure of a deployment as a new line', async () => {
    const failure = { kind: 'deploy_failed', tier: 'critical', id: 5, label: 'www.example.com', due_at: '2026-11-09T08:00:00Z',
      href_hint: '/certificates/5', cause: 'Connection refused', targets: ['web01'], deliveries: [21] }
    m.prefs = { notifications_read: ['deploy_failed:5:2026-11-08T08:00:00Z'] }
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [failure,
      { kind: 'alert_email_failing', tier: 'warning', id: 1, label: '', reason: 'no_recipient', cause: null,
        due_at: '2026-11-09T10:00:00Z', href_hint: '/settings?tab=email' }] } })
    const user = setup()
    await waitFor(() => expect(m.getQueue).toHaveBeenCalled())
    await user.click(bell())
    const lines = [...document.querySelectorAll('.notif-item')].filter((li) => /deploy_failed|alert_email/.test(li.dataset.notif))
    expect(lines.map((li) => [li.dataset.notif, li.classList.contains('unread')])).toEqual([
      ['deploy_failed:5:2026-11-09T08:00:00Z', true], ['alert_email_failing:no_recipient:', true]])
    expect(lines[0].querySelector('.notif-detail').textContent).toBe('web01: Connection refused')
    await user.click(within(lines[0]).getByRole('button', { name: /^shell\.bell\.retryDeployLabel/ }))
    expect(m.retryDelivery).toHaveBeenCalledWith(21)
  })

  it('says why a revocation is not published in words, not by the code the server gives', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [{ kind: 'revocation_unpublished', tier: 'critical', id: 6,
      label: 'Issuing CA', due_at: '2026-11-09T08:00:00Z', href_hint: '/crl-ocsp?ca=6', cause: 'hsm_unreachable', count: 2 }] } })
    const user = setup()
    await waitFor(() => expect(m.getQueue).toHaveBeenCalled())
    await user.click(bell())
    const detail = document.querySelector('[data-notif="revocation_unpublished:6"] .notif-detail').textContent
    expect(detail).toContain('overview.cause.revocation_unpublished')
    expect(detail).not.toBe('hsm_unreachable')
  })

  it('names an approval by what is asked for and by whom, dated when it was asked', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [
      { ...PENDING, id: 3, due_at: '2099-01-01T00:00:00Z', href_hint: '/approvals?request=3', request: { ...PENDING.request, id: 3 } }] } })
    const user = setup()
    await waitFor(() => expect(m.getQueue).toHaveBeenCalled())
    await user.click(bell())
    const line = document.querySelector('[data-notif="approval_pending:3"]')
    expect(line.querySelector('.notif-title').textContent).toContain('queue-calm.test')
    expect(line.querySelector('.notif-title').textContent).toContain('approvals.work.what.renewal')
    expect(line.querySelector('.notif-detail').textContent).toContain('approvals.work.requestedBy')
    expect(line.querySelector('time')).toHaveAttribute('datetime', '2026-12-01T19:58:30.076Z')
  })

  it('counts an expired trust anchor, names it and links to it; one expiring later stays out', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [
      { kind: 'truststore_expiring', tier: 'critical', id: 4, label: 'Old Root', due_at: '2024-01-01T00:00:00Z', href_hint: '/truststore/4' },
      { kind: 'truststore_expiring', tier: 'warning', id: 5, label: 'Next Root', due_at: '2027-01-01T00:00:00Z', href_hint: '/truststore/5' },
    ] } })
    m.getLogs.mockResolvedValue({ data: [] })
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/shell\.bell\.unread\|1/))
    await user.click(bell())
    const panel = screen.getByRole('complementary', { name: 'shell.bell.title' })
    expect(within(panel).getByText('Old Root')).toBeTruthy()
    expect(within(panel).queryByText('Next Root')).toBeNull()
    expect(within(panel).getByRole('link', { name: /Old Root/ }).getAttribute('href')).toBe('/truststore/4')
  })

  it('shows a count equal to the unread items of the panel', async () => {
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|4/))
    await user.click(bell())
    const unread = document.querySelectorAll('.notif-item.unread').length
    expect(bell()).toHaveAccessibleName(`shell.bell.label|shell.bell.unread|${unread}`)
    await user.click(screen.getByRole('button', { name: /shell\.bell\.markRead: web\.example/ }))
    expect(document.querySelectorAll('.notif-item.unread').length).toBe(unread - 1)
    expect(bell()).toHaveAccessibleName(`shell.bell.label|shell.bell.unread|${unread - 1}`)
    expect(m.persistPreference).toHaveBeenLastCalledWith('notifications_read', ['acme_order_failed:7'])
  })

  it('marks everything read in one write, and says so', async () => {
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|4/))
    await user.click(bell())
    await user.click(screen.getByRole('button', { name: 'shell.bell.markAllRead' }))
    expect(m.persistPreference).toHaveBeenCalledTimes(1)
    expect(m.persistPreference.mock.calls[0][1]).toHaveLength(4)
    expect(bell()).toHaveAccessibleName('shell.bell.label|shell.bell.noneUnread')
    expect(document.querySelector('.notif-head [role="status"]')).toHaveTextContent('shell.bell.summary|4|shell.bell.allRead')
  })

  it('reads the marks from the user preferences and drops marks of items that left', async () => {
    m.prefs = { notifications_read: ['approval_pending:3', 'gone:1'] }
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|3/))
    await user.click(bell())
    await user.click(screen.getByRole('button', { name: /shell\.bell\.markRead: web\.example/ }))
    expect(m.persistPreference).toHaveBeenLastCalledWith('notifications_read', ['approval_pending:3', 'acme_order_failed:7'])
  })

  it('opens the page of the item through its href_hint and marks it read', async () => {
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|4/))
    await user.click(bell())
    const link = screen.getByRole('link', { name: /shell\.bell\.open: web\.example/ })
    expect(link).toHaveAttribute('href', '/acme?tab=localorders&order=7')
    await user.click(link)
    expect(m.persistPreference).toHaveBeenLastCalledWith('notifications_read', ['acme_order_failed:7'])
  })

  it('asks only the sources the user may read, and shows no error for the others', async () => {
    setup(ROLES.operator)   // no read:dashboard, no read:audit
    await act(async () => {})
    expect(m.getQueue).not.toHaveBeenCalled()
    expect(m.getLogs).not.toHaveBeenCalled()
    expect(bell()).toHaveAccessibleName('shell.bell.label|shell.bell.noneUnread')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('an auditor sees the journal events but never the queue', async () => {
    setup(['read:audit'])
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|2/))
    expect(m.getQueue).not.toHaveBeenCalled()
  })

  it('calls no one to what they cannot settle: a reader is not told of a CRL only others publish', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [
      { kind: 'crl_missing', tier: 'critical', id: 1, label: 'Services CA', due_at: null, href_hint: '/crl-ocsp?ca=1' },
      { kind: 'acme_order_failed', tier: 'critical', id: 7, label: 'web.example', due_at: null, href_hint: '/acme' }] } })
    setup(['read:dashboard', 'write:acme'])
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|1/))
    cleanup()
    setup(['read:dashboard', 'read:crl'])
    await act(async () => {})
    expect(bell()).toHaveAccessibleName('shell.bell.label|shell.bell.noneUnread')
  })

  it('a refused source (403) empties it without an error', async () => {
    m.getQueue.mockRejectedValue(Object.assign(new Error('Forbidden'), { status: 403 }))
    setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|2/))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('refreshes when the panel opens and after a real-time event, without polling', async () => {
    const user = setup()
    await waitFor(() => expect(m.getQueue).toHaveBeenCalledTimes(1))
    await user.click(bell())
    await waitFor(() => expect(m.getQueue).toHaveBeenCalledTimes(2))
    // Past the opening it asks again rather than taking the answer of another reader
    expect(m.getQueue.mock.calls[1]).toEqual([undefined, { reuse: false }])
    vi.useFakeTimers()
    await act(async () => { vi.advanceTimersByTime(5 * 60 * 1000) })
    expect(m.getQueue).toHaveBeenCalledTimes(2)
  })

  it('refreshes after a WebSocket event', async () => {
    const { rerender } = render(<MemoryRouter><NotificationBell can={canFor(ROLES.admin)} /></MemoryRouter>)
    await waitFor(() => expect(m.getQueue).toHaveBeenCalledTimes(1))
    m.lastEvent = { type: 'approval.created' }
    rerender(<MemoryRouter><NotificationBell can={canFor(ROLES.admin)} /></MemoryRouter>)
    await waitFor(() => expect(m.getQueue).toHaveBeenCalledTimes(2), { timeout: 3000 })
  })

  it('moves the focus to the panel title on open and back to the bell on Escape', async () => {
    const user = setup()
    await user.click(bell())
    expect(screen.getByRole('heading', { name: 'shell.bell.title' })).toHaveFocus()
    await user.keyboard('{Escape}')
    expect(bell()).toHaveFocus()
  })

  it('after Mark read, puts the focus on the first action left on the line; after Mark all read, on the title', async () => {
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|4/))
    await user.click(bell())
    await user.click(screen.getByRole('button', { name: /shell\.bell\.markRead: web\.example/ }))
    const line = document.querySelector('[data-notif="acme_order_failed:7"]')
    expect(line.querySelector('.notif-actions a, .notif-actions button')).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'shell.bell.markAllRead' }))
    expect(screen.getByRole('heading', { name: 'shell.bell.title' })).toHaveFocus()
  })

  it('closes on a click outside, and on Escape wherever the focus is', async () => {
    const user = setup()
    await user.click(bell())
    await user.click(document.body)
    expect(bell()).toHaveAttribute('aria-expanded', 'false')
    await user.click(bell())
    expect(screen.getByRole('complementary', { name: 'shell.bell.title' })).toBeVisible()
    document.activeElement.blur()
    expect(document.activeElement).toBe(document.body)
    await user.keyboard('{Escape}')
    expect(bell()).toHaveAttribute('aria-expanded', 'false')
    expect(bell()).toHaveFocus()
  })

  it('shows the exact unread count, never "9+"', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: Array.from({ length: 12 }, (_, i) => (
      { kind: 'acme_order_failed', tier: 'critical', id: 100 + i, label: `h${i}.example`, due_at: null, href_hint: '/acme' })) } })
    m.getLogs.mockResolvedValue({ data: [] })
    setup()
    await waitFor(() => expect(document.querySelector('.notif-count')).toHaveTextContent('12'))
  })

  it('names a CRL line after its authority', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [
      { kind: 'crl_due', tier: 'critical', id: 5, label: 'Services CA', due_at: null, href_hint: '/crl-ocsp' }] } })
    m.getLogs.mockResolvedValue({ data: [] })
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|1/))
    await user.click(bell())
    expect(document.querySelector('.notif-title')).toHaveTextContent('shell.bell.crlTitle|Services CA')
  })

  it('says each violation of a CRL the mode refuses to publish, not the one English line', async () => {
    m.getQueue.mockResolvedValue({ data: { counts: {}, items: [
      { kind: 'crl_due', tier: 'critical', id: 5, label: 'Services CA', due_at: null, href_hint: '/crl-ocsp' }] } })
    m.getLogs.mockResolvedValue({ data: [] })
    m.regenerate.mockRejectedValue(Object.assign(new Error('Refused by the CA/Browser Forum mode'), {
      status: 400, data: { type: 'urn:ucm:problem:cabf-refused', details: { br_version: '2.3.2', violations: [
        { section: '4.9.13', code: 'cabf.certificate_hold', message: 'a CRL of the mode suspends nothing' }] } },
    }))
    const user = setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|1/))
    await user.click(bell())
    await user.click(screen.getByRole('button', { name: 'shell.bell.publishLabel|Services CA' }))
    const said = () => document.querySelector('p.sr-only[role="status"]')
    await waitFor(() => expect(said()).toHaveTextContent('a CRL of the mode suspends nothing'))
    expect(said()).not.toHaveTextContent('Refused by')
  })

  it('makes the rest of the shell inert behind the full-screen panel of a phone, and only there', async () => {
    const shell = document.createElement('div')
    shell.className = 'shell-app'
    shell.innerHTML = '<button id="menu-button"></button><div class="shell-main"></div>'
    document.body.appendChild(shell)
    const matchMedia = vi.fn().mockReturnValue({ matches: true })
    vi.stubGlobal('matchMedia', matchMedia)
    try {
      const user = setup()
      await user.click(bell())
      expect(shell.querySelector('.shell-main')).toHaveAttribute('inert')
      expect(shell.querySelector('#menu-button')).toHaveAttribute('inert')
      await user.keyboard('{Escape}')
      expect(shell.querySelector('.shell-main')).not.toHaveAttribute('inert')
      matchMedia.mockReturnValue({ matches: false })
      await user.click(bell())
      expect(shell.querySelector('.shell-main')).not.toHaveAttribute('inert')
    } finally {
      vi.unstubAllGlobals()
      shell.remove()
    }
  })

  it('asks for failed backups and restores in their own request, and for nothing else', async () => {
    setup()
    await waitFor(() => expect(m.getLogs).toHaveBeenCalledWith(
      expect.objectContaining({ action: ['system_backup', 'system_restore'], success: false })))
  })

  it('brings a failed restore back to the bell', async () => {
    m.extraLogs = [
      { id: 60, action: 'system_restore', success: false, username: 'root', resource_name: 'b.ucmbkp', timestamp: '2026-11-09T11:00:00Z' },
      { id: 61, action: 'system_restore', success: true, username: 'root', resource_name: 'b.ucmbkp', timestamp: '2026-11-09T12:00:00Z' },
    ]
    setup()
    const user = userEvent.setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|5/))
    await user.click(bell())
    const rows = within(screen.getByRole('complementary', { name: 'shell.bell.title' })).getAllByRole('listitem').map(li => li.getAttribute('data-notif'))
    expect(rows).toContain('audit:60')
    expect(rows).not.toContain('audit:61')
  })

  it('ignores a restore the form refused before it started', async () => {
    const refused = ['Restore request refused: no file provided', 'Restore request refused: mode not allowed here',
      'Restore request refused: a future refusal', 'Restore refused: password missing', 'Restore refused: mode not allowed here',
      'Restore refused: not allowed in FIPS mode']
    m.extraLogs = [
      ...refused.map((details, i) => ({ id: 70 + i, action: 'system_restore', success: false, username: 'root',
        resource_name: 'upload', details, timestamp: '2026-11-09T11:00:00Z' })),
      { id: 80, action: 'system_restore', success: false, username: 'root', resource_name: 'b.ucmbkp',
        details: 'Restore failed: unexpected error', timestamp: '2026-11-09T11:30:00Z' },
    ]
    setup()
    const user = userEvent.setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|5/))
    await user.click(bell())
    const rows = within(screen.getByRole('complementary', { name: 'shell.bell.title' })).getAllByRole('listitem').map(li => li.getAttribute('data-notif'))
    expect(rows).toContain('audit:80')
    for (let i = 0; i < refused.length; i++) expect(rows).not.toContain(`audit:${70 + i}`)
  })

  it('keeps a failed backup in the bell when 25 newer backups succeeded', async () => {
    m.extraLogs = Array.from({ length: 25 }, (_, i) => ({
      id: 100 + i, action: 'system_backup', success: true, username: 'root', resource_name: null,
      timestamp: `2026-11-10T${String(i).padStart(2, '0')}:00:00Z`,
    }))
    setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|4/))
    const user = userEvent.setup()
    await user.click(bell())
    const rows = within(screen.getByRole('complementary', { name: 'shell.bell.title' })).getAllByRole('listitem').map(li => li.getAttribute('data-notif'))
    expect(rows).toContain('audit:41')
    expect(rows).not.toContain('audit:100')
  })

  it('keys on the marker the backend writes for a refused restore request', () => {
    const here = dirname(fileURLToPath(import.meta.url))
    const source = readFileSync(join(here, '..', '..', '..', '..', '..', 'backend', 'services', 'backup', 'restore_completion.py'), 'utf8')
    expect(source).toMatch(/^REQUEST_REFUSED = '([^']+)'$/m)
    expect(source.match(/^REQUEST_REFUSED = '([^']+)'$/m)[1]).toBe(REQUEST_REFUSED)
  })

  it('reads past a page of refused restore requests to reach a real failure', async () => {
    m.extraLogs = [
      { id: 300, action: 'system_restore', success: false, username: 'root', resource_name: 'b.ucmbkp',
        details: 'Restore failed: unexpected error', timestamp: '2026-11-09T12:00:00Z' },
      ...Array.from({ length: 60 }, (_, i) => ({
        id: 200 + i, action: 'system_restore', success: false, username: 'root', resource_name: 'upload',
        details: 'Restore request refused: password missing', timestamp: `2026-11-10T${String(i % 24).padStart(2, '0')}:${String(i).padStart(2, '0')}:00Z`,
      })),
    ]
    setup()
    const user = userEvent.setup()
    await waitFor(() => expect(bell()).toHaveAccessibleName(/\|5/))
    await user.click(bell())
    const rows = within(screen.getByRole('complementary', { name: 'shell.bell.title' })).getAllByRole('listitem').map(li => li.getAttribute('data-notif'))
    expect(rows).toContain('audit:300')
    expect(rows.some(r => r.startsWith('audit:2'))).toBe(false)
  })
})
