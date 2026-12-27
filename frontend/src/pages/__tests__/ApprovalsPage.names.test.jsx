/**
 * ApprovalsPage: the approver reads every name of a request, as plain text, before approving it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'

const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (opts && typeof opts.total === 'number' ? `${key}:${opts.total}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: { showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {} },
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useWindowManager: () => ({ openWindow: vi.fn(), closeWindow: vi.fn(), windows: [], prefs: {}, updatePrefs: vi.fn() }),
}))
vi.mock('../../hooks', () => ({
  usePermission: () => ({ canWrite: () => true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
}))
const list = vi.fn()
vi.mock('../../services', () => ({
  approvalsService: { list: (...args) => list(...args), getStats: async () => ({ data: {} }), approve: vi.fn(), reject: vi.fn() },
}))

import ApprovalsPage from '../ApprovalsPage'

const MARKUP = 'URI:https://a.test/<img src=x onerror=alert(1)>'
const SUMMARY = {
  cn: 'bob.sandbox.test', names: ['CN:bob.sandbox.test', MARKUP, 'IP:192.0.2.9', 'DNS:vpn.prod.test'],
  trigger_names: ['DNS:vpn.prod.test'], unreadable: false,
}
const show = async (summary) => {
  list.mockResolvedValue({ data: [{ id: 1, request_type: 'certificate', status: 'pending', requester_username: 'alice',
    created_at: '2026-01-01T00:00:00Z', request_summary: summary }] })
  render(<MemoryRouter><ApprovalsPage /></MemoryRouter>)
  return screen.findByText(/^bob\.sandbox\.test/)
}
const names = (root) => within(within(root).getByRole('list', { name: 'approvals.names:4' })).getAllByRole('listitem').map((li) => li.textContent)
const EXPECTED = ['DNS:vpn.prod.testapprovals.nameCovered', 'CN:bob.sandbox.test', MARKUP, 'IP:192.0.2.9']

describe('ApprovalsPage: the names of a request', () => {
  beforeEach(() => list.mockReset())

  it('lists every name in the detail, first the one that brought the policy', async () => {
    const row = await show(SUMMARY)
    expect(row).toHaveTextContent('bob.sandbox.test +3')
    fireEvent.click(row)
    expect(names(document.body)).toEqual(EXPECTED)
    expect(document.querySelector('img')).toBeNull()
  })

  it('lists them again where the decision is confirmed', async () => {
    await show(SUMMARY)
    fireEvent.click(await screen.findByTitle('approvals.approve'))
    expect(names(await screen.findByRole('dialog'))).toEqual(EXPECTED)
  })

  it('says that a request cannot be read', async () => {
    fireEvent.click(await show({ cn: 'bob.sandbox.test', names: ['CN:bob.sandbox.test'], trigger_names: [], unreadable: true }))
    expect(screen.getAllByRole('alert')[0]).toHaveTextContent('approvals.unreadable')
  })
})
