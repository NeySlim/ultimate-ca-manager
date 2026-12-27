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
  trigger_names: ['DNS:vpn.prod.test'], unreadable: false, label: 'bob.sandbox.test +3',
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
    fireEvent.click(await show({ cn: 'bob.sandbox.test', names: ['CN:bob.sandbox.test'], trigger_names: [], label: 'bob.sandbox.test', unreadable: true }))
    expect(screen.getAllByRole('alert')[0]).toHaveTextContent('approvals.unreadable')
  })

  it('names a request as the server does, with or without a CN', async () => {
    await show({ ...SUMMARY, cn: null, label: 'bob.sandbox.test' })
    expect(screen.getByText('bob.sandbox.test')).toBeInTheDocument()
    expect(screen.queryByText(/\+3/)).toBeNull()
  })

  const TERMS = {
    template_id: 4, template_name: 'Web', key_type: 'EC-P384', organization: ['Example'], organizational_unit: ['Ops', 'Net'],
    subject_attributes: ['C=FR', MARKUP], ocsp_must_staple: true,
    custom_extensions: [{ oid: '1.3.6.1.4.1.55555.1', critical: true, value: '0500' }, { oid: '1.3.6.1.4.1.55555.2', critical: false, value: '0101ff' }],
  }
  const LABELS = {
    'certificates.template': 'Web', 'common.keyType': 'EC-P384', 'common.organization': 'Example', 'common.orgUnit': 'Ops, Net',
    'approvals.summarySubjectAttributes': `C=FR, ${MARKUP}`, 'OCSP Must-Staple': 'common.yes',
    'customExtensions.title': '1.3.6.1.4.1.55555.1 (customExtensions.critical) 0500\n1.3.6.1.4.1.55555.2 0101ff',
  }
  const told = (root) => Object.fromEntries(Object.keys(LABELS).map((l) => [l, within(root).queryByText(l)?.nextSibling.textContent]))

  it('tells what else will be issued, in the detail', async () => {
    fireEvent.click(await show({ ...SUMMARY, ...TERMS }))
    expect(told(document.body)).toEqual(LABELS)
    expect(document.querySelector('img')).toBeNull()
  })

  it('tells it again where the decision is confirmed', async () => {
    await show({ ...SUMMARY, ...TERMS })
    fireEvent.click(await screen.findByTitle('approvals.approve'))
    expect(told(await screen.findByRole('dialog'))).toEqual(LABELS)
  })

  it('shows only the lines a request has', async () => {
    fireEvent.click(await show({ ...SUMMARY, template_id: 4, template_name: null, organization: [], organizational_unit: [],
      subject_attributes: [], custom_extensions: [], ocsp_must_staple: false, key_type: null }))
    expect(told(document.body)).toEqual({ 'certificates.template': '#4' })
  })
})
