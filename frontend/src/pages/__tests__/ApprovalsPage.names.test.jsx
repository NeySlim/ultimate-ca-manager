/**
 * ApprovalsPage: the approver reads every name of a request, as plain text, before approving it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { cleanup, render, screen, fireEvent, waitFor, within } from '@testing-library/react'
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
const getById = vi.fn()
const approve = vi.fn()
vi.mock('../../services', () => ({
  approvalsService: { list: (...args) => list(...args), getStats: async () => ({ data: {} }), approve: (...args) => approve(...args),
    reject: vi.fn(), getById: (...args) => getById(...args) },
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
  beforeEach(() => { [list, getById, approve].forEach((f) => f.mockReset()); getById.mockImplementation(async () => (await list()).data[0] && { data: (await list()).data[0] }) })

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

  const ASKED = {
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

  it('tells what was asked for where what will be issued cannot be told, and why', async () => {
    fireEvent.click(await show({ ...SUMMARY, ...ASKED, terms: null, terms_error: 'The template has an extension that does not read' }))
    expect(told(document.body)).toEqual(LABELS)
    expect(await screen.findByTestId('terms-error')).toHaveTextContent('The template has an extension that does not read')
    expect(document.querySelector('img')).toBeNull()
  })

  it('shows only the lines a request has', async () => {
    fireEvent.click(await show({ ...SUMMARY, template_id: 4, template_name: null, organization: [], organizational_unit: [],
      subject_attributes: [], custom_extensions: [], ocsp_must_staple: false, key_type: null }))
    expect(told(document.body)).toEqual({ 'certificates.template': '#4' })
  })
})

const LEAF = {
  digest: 'd1', kind: 'leaf', cert_type: 'server_cert', issuer: 'CN=Services CA', subject: 'CN=bob.sandbox.test', key_type: 'EC-P256', path_length: null,
  name_constraints: null, key_usage: ['digitalSignature'], key_usage_as_usual: true, ocsp_nocheck: false, tls_features: [], policies: [],
  crl_distribution_points: [], authority_info_access: [], extensions: [], critical: [], validity_seconds: 90 * 86400, ends_with_ca: false,
  extended_key_usage: [{ oid: '1.3.6.1.5.5.7.3.1', name: 'serverAuth', sensitive: false }],
}
const CA = {
  ...LEAF, digest: 'd2', kind: 'ca', cert_type: 'intermediate_ca', path_length: 1, name_constraints: { permitted: ['DNS:corp.test'], excluded: ['DNS:x.test'] },
  key_usage_as_usual: false, key_usage: ['keyCertSign', 'nonRepudiation'], ocsp_nocheck: true, tls_features: ['status_request'],
  policies: [{ oid: '1.2.3.4', name: null, cps: ['https://their.test/cps'] }], crl_distribution_points: ['http://their.test/x.crl'],
  authority_info_access: ['OCSP:http://their.test/ocsp'], extensions: [{ oid: '1.3.6.1.4.1.9.9', name: null, critical: true, value: '0500' }],
  critical: ['extendedKeyUsage'],
  extended_key_usage: [...LEAF.extended_key_usage, { oid: '1.3.6.1.5.5.7.3.9', name: 'OCSPSigning', sensitive: true }],
}
const withTerms = (terms, more = {}) => ({ ...SUMMARY, terms, terms_error: null, terms_changed: [], ...more })
const rows = (root) => Object.fromEntries([...within(root).getByTestId('issued-terms').querySelectorAll('dt')]
  .map((dt) => [dt.textContent, dt.nextSibling.textContent]))

describe('ApprovalsPage: what will be issued', () => {
  beforeEach(() => { [list, getById, approve].forEach((f) => f.mockReset()) })
  const decide = async () => {
    fireEvent.click(await screen.findByTitle('approvals.approve'))
    const dialog = await screen.findByRole('dialog')
    return { dialog, button: within(dialog).getByRole('button', { name: 'approvals.approve' }) }
  }

  it('stays sober for an ordinary certificate', async () => {
    getById.mockResolvedValue({ data: { request_summary: withTerms(LEAF) } })
    fireEvent.click(await show(withTerms(LEAF)))
    await screen.findByTestId('issued-terms')
    expect(Object.keys(rows(document.body))).toEqual(['approvals.terms.kind', 'common.issuingCA', 'approvals.terms.validity', 'common.keyType', 'approvals.terms.usages'])
    expect(screen.queryByTestId('terms-ca')).toBeNull()
  })

  it('says a CA first, with everything the request brought, in the decision window as in the detail', async () => {
    getById.mockResolvedValue({ data: { request_summary: withTerms(CA) } })
    fireEvent.click(await show(withTerms(CA)))
    await screen.findByTestId('terms-ca')
    const detail = rows(document.body)
    expect(Object.keys(detail)).toEqual(['kind', 'pathLength', 'permitted', 'excluded', null, 'validity', null, 'usages', 'keyUsage', 'nocheck', 'tlsFeatures',
      'policies', 'crl', 'aia', 'extensions', 'critical'].map((k, i) => (k ? `approvals.terms.${k}` : i === 4 ? 'common.issuingCA' : 'common.keyType')))
    const { dialog } = await decide()
    const terms = await within(dialog).findByTestId('decision-terms')
    await waitFor(() => expect(rows(terms)).toEqual(detail))
    expect(terms.firstElementChild).toBe(within(terms).getByTestId('terms-ca'))
    expect(within(terms).getByText('approvals.terms.usage.OCSPSigning').className).toMatch(/warning/)
    expect(within(terms).getByText('approvals.terms.usage.serverAuth').className).not.toMatch(/warning/)
  })

  it('approves nothing before the terms are read, then sends the ones read', async () => {
    let answer
    getById.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    approve.mockResolvedValue({ data: {} })
    await show(withTerms(LEAF))
    const { button } = await decide()
    expect(button).toBeDisabled()
    answer({ data: { request_summary: withTerms(CA) } })
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    await waitFor(() => expect(approve).toHaveBeenCalledWith(1, undefined, 'd2'))
  })

  it('cannot be approved when the terms cannot be read, and reads them again', async () => {
    getById.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ data: { request_summary: withTerms(LEAF) } })
    await show(withTerms(LEAF))
    const { dialog, button } = await decide()
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('offline')
    expect(button).toBeDisabled()
    fireEvent.click(within(dialog).getByRole('button', { name: 'approvals.terms.retry' }))
    await waitFor(() => expect(button).toBeEnabled())
  })

  it('reads again, in the same window, terms that changed meanwhile', async () => {
    getById.mockResolvedValueOnce({ data: { request_summary: withTerms(LEAF) } })
      .mockResolvedValue({ data: { request_summary: withTerms(CA, { terms_changed: ['kind'] }) } })
    approve.mockRejectedValueOnce(Object.assign(new Error('changed'), { status: 409, data: { type: 'urn:ucm:problem:approval-terms-changed' } }))
      .mockResolvedValue({ data: {} })
    await show(withTerms(LEAF))
    const { dialog, button } = await decide()
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    expect(await within(dialog).findByTestId('terms-changed')).toHaveTextContent('approvals.terms.changed')
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    await waitFor(() => expect(approve).toHaveBeenLastCalledWith(1, undefined, 'd2'))
  })

  it('reads alone a request decided before the terms were kept, never the others', async () => {
    const decided = async (summary) => {
      cleanup()
      getById.mockClear()
      list.mockResolvedValue({ data: [{ id: 1, request_type: 'certificate', status: 'approved', requester_username: 'alice',
        created_at: '2026-01-01T00:00:00Z', request_summary: summary }] })
      render(<MemoryRouter><ApprovalsPage /></MemoryRouter>)
      fireEvent.click(await screen.findByText(/^bob\.sandbox\.test/))
    }
    getById.mockResolvedValue({ data: { request_summary: withTerms(CA) } })
    await decided(withTerms(null))
    expect(await screen.findByTestId('terms-ca')).toBeInTheDocument()
    await decided(withTerms(LEAF))
    expect(await screen.findByTestId('issued-terms')).toBeInTheDocument()
    expect(getById).not.toHaveBeenCalled()
  })
})
