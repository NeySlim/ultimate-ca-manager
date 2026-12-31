/**
 * ApprovalsPage as a work queue: groups from the real deadline, decisions with
 * the reason the server requires, bulk decisions ending on a line-by-line
 * outcome, nothing to act on without write:approvals, the decided ones in the history.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, configure } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

configure({ asyncUtilTimeout: 5000 })

const stable = vi.hoisted(() => ({
  i18n: null,
  notify: { showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {}, showConfirm: async () => true },
  canWrite: true,
}))
vi.mock('react-i18next', () => ({ useTranslation: () => stable.i18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }))
import { frI18n } from '../../components/work/__tests__/frI18n'
stable.i18n = frI18n

const openEntity = vi.fn()
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: false, isTablet: false, screenWidth: 1600, sidebarOpen: true, setSidebarOpen: () => {} }),
  useInspector: () => ({ openEntity, activeKey: null }),
}))
vi.mock('../../hooks', () => ({
  usePermission: () => ({
    canWrite: () => stable.canWrite, canRead: () => true, canDelete: () => false,
    hasPermission: () => stable.canWrite,
  }),
}))
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => openEntity }))
const api = vi.hoisted(() => ({ list: vi.fn(), approve: vi.fn(), reject: vi.fn(), getById: vi.fn(), getStats: vi.fn() }))
vi.mock('../../services', () => ({ approvalsService: api, casService: { getAll: async () => ({ data: [{ id: 4, common_name: 'Services CA G2' }] }) } }))

import { apiContract } from '../../test/apiContract'
import ApprovalsPage from '../ApprovalsPage'

const HOUR = 3600000
const at = (h) => new Date(Date.now() + h * HOUR).toISOString()
const req = (id, cn, extra = {}) => ({
  id, request_type: 'csr', status: 'pending', requester_username: 'equipe-paiement', policy_name: 'Serveur TLS',
  created_at: at(-20), expires_at: at(28), approvals: [], required_approvals: 1,
  request_summary: { cn, ca_id: 4 }, ...extra,
})
let rows
const renderPage = () => render(<MemoryRouter><ApprovalsPage /></MemoryRouter>)
const group = (label) => screen.getByRole('heading', { level: 2, name: new RegExp(`^${label}`) }).closest('section')

beforeEach(() => {
  vi.clearAllMocks()
  stable.canWrite = true
  rows = [
    req(118, 'payments.example.com'),
    req(119, 'later.example.com', { expires_at: at(24 * 4 + 2) }),
    // No expires_at: the server's seven days from creation, here 12 h from now
    req(120, 'nodeadline.example.com', { expires_at: null, created_at: at(12 - 7 * 24) }),
    req(90, 'refused.example.com', { status: 'rejected', resolved_at: at(-30),
      approvals: [{ ...apiContract('approvals_detail').approvals[0], username: 'bob', action: 'reject', comment: 'Mauvais modèle', timestamp: at(-30) }] }),
  ]
  api.list.mockImplementation(async () => ({ data: rows }))
  api.getById.mockImplementation(async (id) => ({ data: rows.find((r) => r.id === id) }))
})

describe('ApprovalsPage queue', () => {
  it('heads the page with its title alone: the groups count the requests', async () => {
    renderPage()
    await screen.findByText('CSR à signer : payments.example.com')
    expect(screen.getByRole('heading', { level: 1, name: 'Approbations' })).toBeInTheDocument()
    expect(document.querySelector('.page-head .total, .page-head p')).toBeNull()
  })

  it('groups the open requests by their real deadline, soonest first', async () => {
    renderPage()
    await screen.findByText('CSR à signer : payments.example.com')
    const soon = group('À traiter sous 48 h')
    expect([...soon.querySelectorAll('.work-subject')].map((b) => b.textContent))
      .toEqual(['CSR à signer : nodeadline.example.com', 'CSR à signer : payments.example.com'])
    expect(within(group('Plus tard')).getByText('CSR à signer : later.example.com')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /^En retard/ })).toBeNull()
  })

  it('draws a row as the mockup: type pill, requester, policy and authority, due date', async () => {
    renderPage()
    const li = (await screen.findByText('CSR à signer : payments.example.com')).closest('li')
    expect(within(li).getByText('Approbation · CSR')).toBeInTheDocument()
    await waitFor(() => expect(within(li).getByText('Demandée par equipe-paiement il y a 20 h · Serveur TLS · Services CA G2')).toBeInTheDocument())
    expect(within(li).getByText('dans 28 h')).toBeInTheDocument()
  })

  it('draws the mockup\'s simple check on Approve…, in the row and in the dialog', async () => {
    renderPage()
    const button = await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' })
    expect(button.querySelector('svg path')).toHaveAttribute('d', 'm5 12 4 4L19 6')
    fireEvent.click(button)
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByTestId('decision-confirm').querySelector('svg path')).toHaveAttribute('d', 'm5 12 4 4L19 6')
  })

  it('refuses a rejection without a reason, as the server would', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Refuser CSR à signer : payments.example.com' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Refuser la demande')).toBeInTheDocument()
    // The mockup's field: 200 characters at most
    expect(within(dialog).getByLabelText('Motif')).toHaveAttribute('maxlength', '200')
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    expect(await within(dialog).findByText('Indiquez le motif du refus, 5 caractères au moins.')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Motif')).toHaveAttribute('aria-invalid', 'true')
    expect(api.reject).not.toHaveBeenCalled()
    // Four characters are not a reason yet, as the mockup counts
    fireEvent.change(within(dialog).getByLabelText('Motif'), { target: { value: 'Non.' } })
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    expect(within(dialog).getByLabelText('Motif')).toHaveAttribute('aria-invalid', 'true')
    expect(api.reject).not.toHaveBeenCalled()
    fireEvent.change(within(dialog).getByLabelText('Motif'), { target: { value: 'Mauvais modèle' } })
    api.reject.mockResolvedValue({ data: {} })
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    await waitFor(() => expect(api.reject).toHaveBeenCalledWith(118, 'Mauvais modèle'))
  })

  it('approves several requests in turn and says which went through and why the others did not', async () => {
    api.approve.mockImplementation(async (id) => {
      if (id === 120) throw new Error('You have already voted on this request')
      if (id === 118) return { data: { certificate_issued: false, issue_error: 'CA offline' } }
      return { data: { certificate_issued: true, certificate: { id: 7 } } }
    })
    renderPage()
    await screen.findByText('CSR à signer : payments.example.com')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tout sélectionner : À traiter sous 48 h' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Sélectionner CSR à signer : later.example.com' }))
    const bar = screen.getByRole('group', { name: 'Actions groupées' })
    expect(within(bar).getByText('3 éléments sélectionnés')).toBeInTheDocument()
    fireEvent.click(within(bar).getByRole('button', { name: /Approuver…/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Approuver les demandes')).toBeInTheDocument()
    expect(within(dialog).getAllByRole('listitem')).toHaveLength(3)
    await waitFor(() => expect(within(dialog).getByTestId('decision-confirm')).toBeEnabled())
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    const outcome = await within(dialog).findByTestId('bulk-outcome')
    expect(api.approve.mock.calls.map((c) => c[0])).toEqual([120, 118, 119])
    expect(within(outcome).getByRole('status')).toHaveTextContent('1 réussie, 2 échouées')
    expect(within(outcome).getByText(/nodeadline/).closest('li')).toHaveTextContent('You have already voted on this request')
    expect(within(outcome).getByText(/payments/).closest('li')).toHaveTextContent('CA offline')
    expect(within(outcome).getByText(/later/).closest('li')).toHaveTextContent('réussie')
  })

  it('gives the focus back to the row button when a decision is left with Escape', async () => {
    renderPage()
    const button = await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' })
    button.focus()
    fireEvent.click(button)
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Demande #118')).toBeInTheDocument()
    fireEvent.keyDown(dialog, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(button).toHaveFocus())
  })

  it('ends a bulk decision that went through on one message, without an outcome screen', async () => {
    const success = vi.spyOn(stable.notify, 'showSuccess')
    api.reject.mockResolvedValue({ data: {} })
    renderPage()
    await screen.findByText('CSR à signer : payments.example.com')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tout sélectionner : À traiter sous 48 h' }))
    fireEvent.click(within(screen.getByRole('group', { name: 'Actions groupées' })).getByRole('button', { name: /Refuser…/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('2 demandes')).toBeInTheDocument()
    // The notice is the one sentence of the decision, as the mockup's
    expect(dialog.querySelector('.notice')).toHaveTextContent(/^Les demandes quittent la file et la carte À traiter\.$/)
    fireEvent.change(within(dialog).getByLabelText('Motif'), { target: { value: 'Mauvais modèle' } })
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    await waitFor(() => expect(success).toHaveBeenCalledWith('2 demandes refusées'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.queryByTestId('bulk-outcome')).toBeNull()
    success.mockRestore()
  })

  it('lists the violations of the CA/Browser Forum mode when an approval issued nothing (#483)', async () => {
    const confirm = vi.spyOn(stable.notify, 'showConfirm')
    const error = vi.spyOn(stable.notify, 'showError')
    const violation = { section: '7.1.2.7.12', code: 'cabf.internal_name', message: 'printer.local is an Internal Name' }
    api.approve.mockResolvedValue({ data: { certificate_issued: false, issue_error: 'Refused by the CA/Browser Forum mode',
      issue_refusal: { type: 'urn:ucm:problem:cabf-refused', details: { br_version: '2.3.2', violations: [violation] } } } })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' }))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getByTestId('decision-confirm')).toBeEnabled())
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    await waitFor(() => expect(confirm).toHaveBeenCalled())
    expect(confirm.mock.calls[0][0].props.refusal.violations).toEqual([violation])
    expect(error).not.toHaveBeenCalled()
    confirm.mockRestore()
    error.mockRestore()
  })

  const TERMS = {
    digest: 'd1', kind: 'ca', cert_type: 'intermediate_ca', path_length: 0, name_constraints: null, subject: 'CN=payments.example.com',
    key_type: 'EC-P256', key_usage: ['keyCertSign', 'cRLSign'], key_usage_as_usual: true, ocsp_nocheck: false, validity_seconds: 30 * 86400,
    extended_key_usage: [{ oid: '1.3.6.1.5.5.7.3.9', name: 'OCSPSigning', sensitive: true }], extensions: [],
  }
  const withTerms = (terms, more = {}) => ({ data: { ...rows[0], request_summary: { ...rows[0].request_summary, terms, terms_error: null, terms_changed: [], ...more } } })

  it('approves nothing before the terms are read, then sends the ones read', async () => {
    let answer
    api.getById.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    api.approve.mockResolvedValue({ data: { certificate_issued: true, certificate: { ca_id: 9 } } })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByTestId('decision-confirm')).toBeDisabled()
    expect(within(dialog).getByText('Lecture de ce qui sera émis…')).toBeInTheDocument()
    answer(withTerms(TERMS))
    // The CA first, then its duration, its authority and the usage that stands out
    const terms = await within(dialog).findByTestId('decision-terms')
    await waitFor(() => expect(within(terms).getByTestId('terms-ca')).toHaveTextContent('certificat d’AC intermédiaire'))
    expect(terms.firstElementChild).toBe(within(terms).getByTestId('terms-ca'))
    expect(terms).toHaveTextContent('Services CA G2')
    expect(within(terms).getByText('Signature des réponses OCSP')).toHaveClass('badge', 'warn')
    expect(terms).toHaveTextContent(/Validité30 jours/)
    await waitFor(() => expect(within(dialog).getByTestId('decision-confirm')).toBeEnabled())
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    await waitFor(() => expect(api.approve).toHaveBeenCalledWith(118, undefined, 'd1'))
  })

  it('reads again, in the same dialog, terms that changed meanwhile', async () => {
    const error = vi.spyOn(stable.notify, 'showError')
    api.getById.mockResolvedValueOnce(withTerms(TERMS)).mockResolvedValue(withTerms({ ...TERMS, digest: 'd2', kind: 'leaf' }, { terms_changed: ['kind'] }))
    api.approve.mockRejectedValueOnce(Object.assign(new Error('changed'), { status: 409, data: { type: 'urn:ucm:problem:approval-terms-changed' } }))
      .mockResolvedValue({ data: { certificate_issued: true, certificate: { id: 7 } } })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' }))
    const dialog = await screen.findByRole('dialog')
    const confirm = within(dialog).getByTestId('decision-confirm')
    await waitFor(() => expect(confirm).toBeEnabled())
    fireEvent.click(confirm)
    expect(await within(dialog).findByTestId('terms-changed')).toHaveTextContent('nature')
    expect(error).toHaveBeenCalledWith('Ce que cette demande émettrait a changé : relisez, puis décidez.')
    await waitFor(() => expect(confirm).toBeEnabled())
    fireEvent.click(confirm)
    await waitFor(() => expect(api.approve).toHaveBeenLastCalledWith(118, undefined, 'd2'))
    error.mockRestore()
  })

  it('names what a decision bears on, the first ones at once, the others a click away', async () => {
    const names = ['CN:payments.example.com', ...[1, 2, 3, 4, 5, 6].map((n) => `DNS:n${n}.example.com`)]
    api.getById.mockResolvedValue(withTerms(TERMS, { names, trigger_names: ['DNS:n6.example.com'] }))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' }))
    const box = await within(await screen.findByRole('dialog')).findByTestId('decision-names')
    expect(box).toHaveTextContent('Noms (7)')
    // The one its policy covers first
    expect(box.querySelector('.mono').textContent).toMatch(/^DNS.*n6\.example\.com/)
    const folded = box.querySelector('details')
    expect(folded.open).toBe(false)
    expect(folded.querySelector('summary').textContent).toMatch(/2/)
    expect(folded).toHaveTextContent('n5.example.com')
    expect(box.querySelector('.mono')).not.toHaveTextContent('n5.example.com')
  })

  it('says before the decision which previous versions fall with it', async () => {
    api.getById.mockResolvedValue(withTerms(TERMS, { previous_certificates: [{ serial_number: '26', valid_to: '2030-01-01T00:00:00Z' }] }))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' }))
    expect(await within(await screen.findByRole('dialog')).findByTestId('approval-previous-versions')).toHaveTextContent('1A')
  })

  it('says before the decision which names no challenge proved', async () => {
    api.getById.mockResolvedValue(withTerms(TERMS, { unproven_names: ['DNS:payments.example.com'] }))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' }))
    expect(await within(await screen.findByRole('dialog')).findByTestId('approval-unproven-names')).toHaveTextContent('payments.example.com')
  })

  it('warns of each request of a grouped decision, with its names', async () => {
    api.getById.mockImplementation(async (id) => {
      const row = rows.find((r) => r.id === id)
      return { data: { ...row, request_summary: { ...row.request_summary, names: [`CN:${row.request_summary.cn}`], terms_error: null, terms_changed: [],
        terms: id === 118 ? TERMS : { ...TERMS, kind: 'leaf', names: ['CN:issued.example.com'], extended_key_usage: [{ oid: '2.5.29.37.0', name: 'anyExtendedKeyUsage', sensitive: true }] } } } }
    })
    renderPage()
    await screen.findByText('CSR à signer : payments.example.com')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tout sélectionner : À traiter sous 48 h' }))
    fireEvent.click(within(screen.getByRole('group', { name: 'Actions groupées' })).getByRole('button', { name: /Approuver…/ }))
    const dialog = await screen.findByRole('dialog')
    await waitFor(() => expect(within(dialog).getByTestId('decision-confirm')).toBeEnabled())
    const lines = within(dialog).getByTestId('decision-list').children
    const of = (id) => [...lines].find((li) => li.querySelector('strong').textContent === `#${id}`)
    expect(within(of(118)).getByTestId('terms-ca')).toBeInTheDocument()
    expect(within(of(120)).queryByTestId('terms-ca')).toBeNull()
    expect(of(120).querySelector('.badge.warn')).not.toBeNull()
    expect(within(of(120)).getByTestId('decision-names')).toHaveTextContent('issued.example.com')
  })

  it('says of each request of a group that could not be told that nothing was read', async () => {
    api.getById.mockImplementation(async (id) => {
      const row = rows.find((r) => r.id === id)
      return { data: { ...row, request_summary: { ...row.request_summary, terms: id === 118 ? TERMS : null, terms_error: id === 118 ? null : 'offline', terms_changed: [] } } }
    })
    api.approve.mockResolvedValue({ data: { certificate_issued: true, certificate: { id: 7 } } })
    renderPage()
    await screen.findByText('CSR à signer : payments.example.com')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tout sélectionner : À traiter sous 48 h' }))
    fireEvent.click(within(screen.getByRole('group', { name: 'Actions groupées' })).getByRole('button', { name: /Approuver…/ }))
    const confirm = within(await screen.findByRole('dialog')).getByTestId('decision-confirm')
    await waitFor(() => expect(confirm).toBeEnabled())
    fireEvent.click(confirm)
    await waitFor(() => expect(api.approve).toHaveBeenCalledTimes(2))
    expect(api.approve).toHaveBeenCalledWith(118, undefined, 'd1')
    expect(api.approve).toHaveBeenCalledWith(120, undefined, '')
  })

  it('takes the rights of the open request from its own reading, not from the list', async () => {
    const vote = { ...apiContract('approvals_detail').approvals[0], username: 'zoe', action: 'approve', timestamp: at(-1) }
    Object.assign(rows[0], { approvals: [vote], required_approvals: 2, decision_rights: { approve: 'already_voted', reject: 'already_voted' } })
    let answer
    api.getById.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    renderPage()
    fireEvent.click((await screen.findAllByText('CSR à signer : payments.example.com'))[0])
    const dock = () => document.querySelector('.module-detail').closest('aside, [role=region], section.dock, .dock')
    await waitFor(() => expect(dock()).not.toBeNull())
    expect(dock().querySelector('[data-decision="approve"]')).toBeNull()
    answer({ data: { ...withTerms(TERMS).data, approvals: [{ ...vote, outdated: true }], decision_rights: { approve: null, reject: null } } })
    await waitFor(() => expect(dock().querySelector('[data-decision="approve"]')).not.toBeNull())
    expect(dock()).toHaveTextContent('0 approbation sur 2')
  })

  it('does not approve what could not be read', async () => {
    api.getById.mockRejectedValue(new Error('Refusé'))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver CSR à signer : payments.example.com' }))
    const dialog = await screen.findByRole('dialog')
    expect(await within(dialog).findByText(/n’a pas pu être lu.*Refusé/)).toBeInTheDocument()
    expect(within(dialog).getByTestId('decision-confirm')).toBeDisabled()
  })

  it('says which request a single rejection was for', async () => {
    const success = vi.spyOn(stable.notify, 'showSuccess')
    api.reject.mockResolvedValue({ data: {} })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Refuser CSR à signer : payments.example.com' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('Motif'), { target: { value: 'Mauvais modèle' } })
    fireEvent.click(within(dialog).getByTestId('decision-confirm'))
    await waitFor(() => expect(success).toHaveBeenCalledWith('Demande #118 refusée'))
    success.mockRestore()
  })

  it('offers in a row only the decisions the server would take from this user', async () => {
    rows[0] = req(118, 'payments.example.com', { decision_rights: { approve: 'own_request', reject: null } })
    renderPage()
    expect(await screen.findByRole('button', { name: 'Refuser CSR à signer : payments.example.com' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Approuver CSR à signer : payments.example.com' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Approuver CSR à signer : later.example.com' })).toBeInTheDocument()
  })

  it('offers neither decisions nor selection without write:approvals', async () => {
    stable.canWrite = false
    renderPage()
    await screen.findByText('CSR à signer : payments.example.com')
    expect(screen.queryByRole('button', { name: /^Approuver/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /^Refuser/ })).toBeNull()
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0)
    expect(screen.getByText('Un sujet ouvre le détail.')).toBeInTheDocument()
  })

  it('keeps the decided requests in the folded history, with who, when and why', async () => {
    renderPage()
    const toggle = await screen.findByRole('button', { name: /^Traitées récemment/ })
    expect(toggle).toHaveTextContent('Traitées récemment1')
    fireEvent.click(toggle)
    const li = screen.getByText('#90 · refused.example.com').closest('li')
    expect(within(li).getByText('Refusée')).toBeInTheDocument()
    expect(li).toHaveTextContent(/bob · .* · Mauvais modèle/)
  })

  it('opens a request in the module dock from its subject, as the mockup\'s moduleInspector', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'CSR à signer : payments.example.com' }))
    const dock = await screen.findByRole('complementary', { name: 'Détail : Approbations' })
    expect(within(dock).getByRole('heading', { level: 2, name: 'CSR à signer : payments.example.com' })).toBeInTheDocument()
    expect(within(dock).getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['Demande', 'Journal'])
    expect(within(dock).getByRole('button', { name: 'Approuver CSR à signer : payments.example.com' })).toBeInTheDocument()
    expect(openEntity).not.toHaveBeenCalled()
    // The row of the open request is marked, as the mockup's
    expect(screen.getAllByText('CSR à signer : payments.example.com')[0].closest('li')).toHaveClass('opened')
  })

  it('treats a request past its deadline as expired: out of the queue, never decidable', async () => {
    rows = [req(130, 'lapsed.example.com', { expires_at: at(-1) })]
    renderPage()
    expect(await screen.findByText('Aucune demande en attente')).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: /^En retard/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /^Traitées récemment/ }))
    const li = screen.getByText('#130 · lapsed.example.com').closest('li')
    expect(within(li).getByText('Expirée')).toBeInTheDocument()
    fireEvent.click(within(li).getByRole('button', { name: '#130 · lapsed.example.com' }))
    const dock = await screen.findByRole('complementary', { name: 'Détail : Approbations' })
    expect(within(dock).queryByRole('button', { name: /^Approuver/ })).toBeNull()
  })

  it('says the queue is empty with the mockup sentence and points to the policies', async () => {
    rows = []
    renderPage()
    expect(await screen.findByText('Aucune demande en attente')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voir les politiques' })).toHaveAttribute('href', '/policies')
  })

  it('shows a load failure with Retry, which reads again', async () => {
    api.list.mockRejectedValueOnce(new Error('HTTP 503'))
    renderPage()
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('HTTP 503')
    fireEvent.click(within(alert).getByRole('button', { name: 'Réessayer' }))
    expect(await screen.findByText('CSR à signer : payments.example.com')).toBeInTheDocument()
  })
})
