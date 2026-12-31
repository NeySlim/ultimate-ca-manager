/**
 * KeyRecoveryPage as a work queue: requests to approve, then keys to recover,
 * the closed ones in the history; ?request=N shows and opens that request even
 * past the 500 the list holds; the actions follow the separation of roles.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, configure } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

configure({ asyncUtilTimeout: 5000 })

const stable = vi.hoisted(() => ({
  i18n: null,
  notify: { showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: vi.fn() },
  perms: [], username: 'bob',
  // The server names the requester by account id
  ids: { alice: 11, bob: 12, carol: 13 },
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
    canWrite: () => true, canRead: () => true, canDelete: () => true,
    hasPermission: (p) => stable.perms.includes(p), username: stable.username, userId: stable.ids[stable.username],
  }),
}))
const api = vi.hoisted(() => ({ list: vi.fn(), get: vi.fn(), approve: vi.fn(), reject: vi.fn(), recover: vi.fn() }))
vi.mock('../../services', () => ({ keyRecoveryService: api }))

import { apiContract } from '../../test/apiContract'
import { formatDate } from '../../lib/utils'
import { renderAtUrl } from '../../test/dockUrl'
import KeyRecoveryPage from '../KeyRecoveryPage'

const HOUR = 3600000
const ADMIN = ['admin:key_recovery', 'write:key_recovery', 'read:key_recovery']
// The server's answer (contracts/api/key_recovery_*.json): UTC times ending in Z; an open request has no decision yet
const ANSWER = apiContract('key_recovery_detail')
const UNDECIDED = { decided_by: null, decided_by_id: null, decided_at: null, decision_note: null, recovered_by: null, recovered_at: null }
const req = (id, status, cn, by = 'alice') => ({ ...ANSWER, ...(status === 'pending' ? UNDECIDED : {}), ...(status === 'recovered' ? {} : { recovered_by: null, recovered_at: null }), id, status, cert_id: id, cert_cn: cn, reason: 'lost',
  requested_by: by, requested_by_id: stable.ids[by], requested_at: new Date(Date.now() - 3 * HOUR).toISOString(),
  expires_at: status === 'pending' ? null : new Date(Date.now() + (status === 'expired' ? -5 : 28) * HOUR - 60000).toISOString() })
const listed = (requests, dualControl) => ({ data: { ...apiContract('key_recovery_list'), requests, dual_control: dualControl } })
let rows
let dual
const renderPage = (path = '/key-recovery') => render(<MemoryRouter initialEntries={[path]}><KeyRecoveryPage /></MemoryRouter>)
const group = (name) => screen.getByRole('heading', { level: 2, name: new RegExp(`^${name}`) }).closest('section')
const rowOf = (cn) => screen.getByText(cn).closest('li')

beforeEach(() => {
  vi.clearAllMocks()
  stable.perms = ADMIN
  stable.username = 'bob'
  dual = true
  rows = [req(1, 'pending', 'cn-one'), req(2, 'approved', 'cn-two'), req(3, 'pending', 'cn-mine', 'bob'), req(4, 'recovered', 'cn-done'), req(900, 'pending', 'cn-linked')]
  // The list stops before the linked request, as past the 500 it holds
  api.list.mockImplementation(async () => listed(rows.filter((r) => r.id !== 900).map((r) => ({ ...r })), dual))
  api.get.mockImplementation(async (id) => ({ data: { ...rows.find((r) => String(r.id) === String(id)) } }))
})

describe('KeyRecoveryPage queue', () => {
  it('puts the requests to approve, then the keys to recover, the closed ones in the history', async () => {
    renderPage()
    await screen.findByText('cn-one')
    expect(within(group('À approuver par un autre administrateur')).getAllByText(/^cn-/).map((e) => e.textContent)).toEqual(['cn-one', 'cn-mine'])
    expect(within(group('À récupérer')).getByText('cn-two')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Traitées récemment/ })).toHaveTextContent('1')
    expect(document.querySelectorAll('.work-row')).toHaveLength(3)
  })

  it('keeps the place of Approve… on one\'s own request, so the due dates of a group line up', async () => {
    renderPage()
    await screen.findByText('cn-one')
    const slot = rowOf('cn-mine').querySelector('.work-action > :first-child')
    expect(slot).toHaveClass('slot')
    expect(slot).toHaveAttribute('aria-hidden', 'true')
    expect(within(rowOf('cn-mine')).queryByRole('button', { name: /Approuver/ })).toBeNull()
    expect(rowOf('cn-one').querySelector('.slot')).toBeNull()
    // A key to recover keeps the check column, empty: its text lines up with the group above
    expect(rowOf('cn-two')).not.toHaveClass('no-check')
    expect(within(rowOf('cn-two')).queryByRole('checkbox')).toBeNull()
  })

  it('says which request a decision was for, and ends a bulk one that went through on one message', async () => {
    const success = vi.spyOn(stable.notify, 'showSuccess')
    api.reject.mockResolvedValue({})
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Refuser la récupération de cn-one' }))
    let dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByTestId('recovery-confirm')).toHaveTextContent('Refuser')
    fireEvent.change(within(dialog).getByLabelText('Motif'), { target: { value: 'Clé encore utilisée' } })
    fireEvent.click(within(dialog).getByTestId('recovery-confirm'))
    await waitFor(() => expect(success).toHaveBeenCalledWith('Demande #1 refusée'))
    expect(api.reject).toHaveBeenCalledWith(1, 'Clé encore utilisée')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tout sélectionner : À approuver par un autre administrateur' }))
    fireEvent.click(within(screen.getByRole('group', { name: 'Actions groupées' })).getByRole('button', { name: /Refuser/ }))
    dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('Motif'), { target: { value: 'Clé encore utilisée' } })
    fireEvent.click(within(dialog).getByTestId('recovery-confirm'))
    await waitFor(() => expect(success).toHaveBeenCalledWith('2 demandes refusées'))
    expect(screen.queryByTestId('bulk-outcome')).toBeNull()
    success.mockRestore()
  })

  it('refuses a rejection without a reason of five characters, as every refusal of the queues', async () => {
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Refuser la récupération de cn-one' }))
    const dialog = await screen.findByRole('dialog')
    const reason = within(dialog).getByLabelText('Motif')
    expect(reason).toHaveAttribute('maxlength', '200')
    expect(within(dialog).getByText('Obligatoire pour un refus : ajouté au journal avec la décision.')).toBeInTheDocument()
    fireEvent.change(reason, { target: { value: 'non' } })
    fireEvent.click(within(dialog).getByTestId('recovery-confirm'))
    expect(await within(dialog).findByText('Indiquez le motif du refus, 5 caractères au moins.')).toBeInTheDocument()
    expect(reason).toHaveAttribute('aria-invalid', 'true')
    expect(reason).toHaveFocus()
    expect(api.reject).not.toHaveBeenCalled()
  })

  it('puts the password error between the field and its hint, as the mockup\'s fields', async () => {
    rows = [{ ...req(2, 'approved', 'cn-two'), decided_by: 'carol' }]
    renderPage()
    // The facts of the row name who decided, as the request reads
    expect(await screen.findByText(/· Décidée par carol$/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Récupérer la clé de cn-two' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('Mot de passe PKCS#12'), { target: { value: 'court' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Télécharger .p12' }))
    const error = await within(dialog).findByText('Le mot de passe doit faire au moins 8 caractères.')
    const field = error.closest('.field')
    expect([...field.children].map((el) => el.tagName)).toEqual(['LABEL', 'INPUT', 'P', 'SMALL'])
    expect(within(field).getByText('Au moins 8 caractères.')).toBeInTheDocument()
    expect(api.recover).not.toHaveBeenCalled()
  })

  it('names the approval note in the feminine, optional', async () => {
    dual = false
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver la récupération de cn-one' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('facultative').closest('label')).toHaveTextContent('Note facultative')
    expect(within(dialog).getByText('Conservée avec la décision.')).toBeInTheDocument()
  })

  it('gives the focus back to the row button when a decision is left with Escape', async () => {
    renderPage()
    const button = await screen.findByRole('button', { name: 'Refuser la récupération de cn-one' })
    button.focus()
    fireEvent.click(button)
    const dialog = await screen.findByRole('dialog')
    fireEvent.keyDown(dialog, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(button).toHaveFocus())
  })

  it('names the group plainly when dual control is off', async () => {
    dual = false
    renderPage()
    await screen.findByText('cn-one')
    expect(group('À approuver')).toBeTruthy()
    expect(screen.queryByRole('heading', { name: /autre administrateur/ })).toBeNull()
  })

  it('with dual control, offers no approval of one\'s own request, only its rejection', async () => {
    renderPage()
    await screen.findByText('cn-mine')
    expect(within(rowOf('cn-mine')).queryByRole('button', { name: /^Approuver/ })).toBeNull()
    expect(within(rowOf('cn-mine')).getByRole('button', { name: 'Refuser la récupération de cn-mine' })).toBeInTheDocument()
    expect(within(rowOf('cn-one')).getByRole('button', { name: 'Approuver la récupération de cn-one' })).toBeInTheDocument()
  })

  it('selects only the requests a bulk decision can reach: pending ones, not the keys to recover', async () => {
    renderPage()
    await screen.findByText('cn-two')
    expect(within(rowOf('cn-one')).getByRole('checkbox')).toBeInTheDocument()
    expect(within(rowOf('cn-two')).queryByRole('checkbox')).toBeNull()
  })

  it('gives no decision and no selection without admin:key_recovery; the requester still recovers', async () => {
    stable.perms = ['write:key_recovery', 'read:key_recovery']
    stable.username = 'alice'
    renderPage()
    await screen.findByText('cn-one')
    expect(screen.queryByRole('button', { name: /^Approuver|^Refuser/ })).toBeNull()
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0)
    expect(within(rowOf('cn-two')).getByRole('button', { name: 'Récupérer la clé de cn-two' })).toBeInTheDocument()
  })

  it('does not offer the recovery to someone else than the requester or an administrator', async () => {
    stable.perms = ['write:key_recovery', 'read:key_recovery']
    stable.username = 'carol'
    renderPage()
    await screen.findByText('cn-two')
    expect(within(rowOf('cn-two')).queryByRole('button', { name: /Récupérer/ })).toBeNull()
  })

  it('approves with a note', async () => {
    api.approve.mockResolvedValue({})
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Approuver la récupération de cn-one' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(/Note/), { target: { value: 'vu au téléphone' } })
    fireEvent.click(within(dialog).getByTestId('recovery-confirm'))
    await waitFor(() => expect(api.approve).toHaveBeenCalledWith(1, 'vu au téléphone'))
  })

  it('recovers with a password of eight characters at least', async () => {
    api.recover.mockResolvedValue(new Blob(['p12']))
    URL.createObjectURL = vi.fn(() => 'blob:x'); URL.revokeObjectURL = vi.fn()
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Récupérer la clé de cn-two' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(/Mot de passe/), { target: { value: 'short' } })
    fireEvent.click(within(dialog).getByRole('button', { name: /Télécharger/ }))
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
    expect(api.recover).not.toHaveBeenCalled()
    fireEvent.change(within(dialog).getByLabelText(/Mot de passe/), { target: { value: 'Recover-pass-123' } })
    fireEvent.click(within(dialog).getByRole('button', { name: /Télécharger/ }))
    await waitFor(() => expect(api.recover).toHaveBeenCalledWith(2, 'Recover-pass-123', false))
    expect(stable.notify.showWarning).not.toHaveBeenCalled()
  })

  it('says which CA the chain of the recovered file lacks', async () => {
    api.recover.mockResolvedValue(Object.assign(new Blob(['p12']), { chainGap: { position: 'upper', missing_issuer: 'CN=Racine Exemple' } }))
    URL.createObjectURL = vi.fn(() => 'blob:x'); URL.revokeObjectURL = vi.fn()
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Récupérer la clé de cn-two' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(/Mot de passe/), { target: { value: 'Recover-pass-123' } })
    fireEvent.click(within(dialog).getByRole('button', { name: /Télécharger/ }))
    await waitFor(() => expect(stable.notify.showWarning).toHaveBeenCalledWith(expect.stringMatching(/Racine Exemple.*Autorités/)))
  })

  it('rejects several requests in turn and says which failed and why', async () => {
    api.reject.mockImplementation(async (id) => { if (id === 3) throw new Error('Request is not pending (status: rejected)'); return {} })
    renderPage()
    await screen.findByText('cn-one')
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tout sélectionner : À approuver par un autre administrateur' }))
    fireEvent.click(within(screen.getByRole('group', { name: 'Actions groupées' })).getByRole('button', { name: /Refuser/ }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('Motif'), { target: { value: 'Clé encore utilisée' } })
    fireEvent.click(within(dialog).getByTestId('recovery-confirm'))
    const outcome = await within(dialog).findByTestId('bulk-outcome')
    expect(within(outcome).getByRole('status')).toHaveTextContent('1 réussie, 1 échouée')
    expect(within(outcome).getByText(/cn-mine/).closest('li')).toHaveTextContent('Request is not pending (status: rejected)')
  })
})

describe('the deadline of an approval (#520)', () => {
  it('is the due date of a key to recover, coloured as the approvals\' deadlines', async () => {
    renderPage()
    await screen.findByText('cn-two')
    const due = rowOf('cn-two').querySelector('.queue-due')
    expect(due).toHaveClass('warn')
    expect(due.querySelector('strong')).toHaveTextContent('Expire dans 28 h')
    expect(due.querySelector('small')).toHaveTextContent(formatDate(rows[1].expires_at, { time: true }))
    // A request to approve keeps the date it was opened
    expect(rowOf('cn-one').querySelector('.queue-due strong')).toHaveTextContent('il y a 3 h')
  })

  it('passed since the page was read: the row says expired, not overdue', async () => {
    rows = [{ ...req(2, 'approved', 'cn-two'), expires_at: new Date(Date.now() - 60000).toISOString() }]
    renderPage()
    await screen.findByText('cn-two')
    expect(rowOf('cn-two').querySelector('.queue-due.bad strong')).toHaveTextContent('Expirée')
  })

  it('past, the request is in the history with its state, no key to recover, out of the open count', async () => {
    rows = [req(1, 'pending', 'cn-one'), { ...req(5, 'expired', 'cn-late'), decided_by: 'carol' }]
    renderPage()
    await screen.findByText('cn-one')
    expect(document.querySelectorAll('.work-row')).toHaveLength(1)
    expect(screen.queryByRole('heading', { level: 2, name: /À récupérer/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /^Traitées récemment/ }))
    const late = screen.getByRole('button', { name: '#5 · cn-late' })
    const line = late.closest('li')
    expect(within(line).getByText('Expirée')).toBeInTheDocument()
    expect(line).toHaveTextContent(`carol · Approbation expirée le ${formatDate(rows[1].expires_at, { time: true })}`)
    fireEvent.click(late)
    const dock = await screen.findByRole('complementary')
    expect(within(dock).getByText('Approbation valable jusqu’au')).toBeInTheDocument()
    expect(within(dock).queryByRole('button', { name: /Récupérer/ })).toBeNull()
  })

  it('passed while the page was open: the refusal is shown, the dialog closes and the list is read again', async () => {
    const error = vi.spyOn(stable.notify, 'showError')
    api.recover.mockImplementation(async () => {
      rows = [req(1, 'pending', 'cn-one'), req(2, 'expired', 'cn-two')]
      throw Object.assign(new Error('Approval expired, open a new request'), { status: 409 })
    })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Récupérer la clé de cn-two' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(/Mot de passe/), { target: { value: 'Recover-pass-123' } })
    fireEvent.click(within(dialog).getByRole('button', { name: /Télécharger/ }))
    await waitFor(() => expect(error).toHaveBeenCalledWith('Approval expired, open a new request'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Récupérer la clé de cn-two' })).toBeNull())
    expect(document.querySelectorAll('.work-row')).toHaveLength(1)
    error.mockRestore()
  })

  it('passed on a request past the list: it is read again, and leaves the keys to recover', async () => {
    rows = [req(1, 'pending', 'cn-one'), req(900, 'approved', 'cn-linked')]
    api.recover.mockImplementation(async () => {
      rows = [req(1, 'pending', 'cn-one'), req(900, 'expired', 'cn-linked')]
      throw Object.assign(new Error('Approval expired, open a new request'), { status: 409 })
    })
    renderPage('/key-recovery?request=900')
    const row = within((await screen.findAllByText('cn-linked')).map((e) => e.closest('li')).find(Boolean))
    fireEvent.click(row.getByRole('button', { name: 'Récupérer la clé de cn-linked' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(/Mot de passe/), { target: { value: 'Recover-pass-123' } })
    fireEvent.click(within(dialog).getByRole('button', { name: /Télécharger/ }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Récupérer la clé de cn-linked' })).toBeNull())
    expect(document.querySelectorAll('.work-row')).toHaveLength(1)
  })

  it('in less than an hour, is counted in minutes', async () => {
    rows = [{ ...req(2, 'approved', 'cn-two'), expires_at: new Date(Date.now() + 5 * 60000 + 5000).toISOString() }]
    renderPage()
    await screen.findByText('cn-two')
    expect(rowOf('cn-two').querySelector('.queue-due strong')).toHaveTextContent('Expire dans 5 min')
  })

  it('any other failed download keeps its dialog', async () => {
    const error = vi.spyOn(stable.notify, 'showError')
    api.recover.mockRejectedValue(Object.assign(new Error('Failed to assemble the recovered key'), { status: 500 }))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Récupérer la clé de cn-two' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(/Mot de passe/), { target: { value: 'Recover-pass-123' } })
    fireEvent.click(within(dialog).getByRole('button', { name: /Télécharger/ }))
    await waitFor(() => expect(error).toHaveBeenCalledWith('Failed to assemble the recovered key'))
    await waitFor(() => expect(within(screen.getByRole('dialog')).getByRole('button', { name: /Télécharger/ })).toBeEnabled())
    error.mockRestore()
  })
})

describe('KeyRecoveryPage linked request', () => {
  it('shows a linked request outside the list and opens it in the module dock', async () => {
    renderPage('/key-recovery?request=900')
    const dock = await screen.findByRole('complementary', { name: 'Détail : Récupération de clés' })
    expect(within(dock).getByRole('heading', { level: 2, name: 'cn-linked' })).toBeInTheDocument()
    expect(within(dock).getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['Demande', 'Journal'])
    expect(screen.getAllByText('cn-linked')[0].closest('li')).toHaveClass('opened')
    expect(openEntity).not.toHaveBeenCalled()
  })

  it('the listed copy of the linked request wins over the copy read on opening', async () => {
    api.list.mockImplementation(async () => listed(rows.map((r) => (r.id === 900 ? { ...r, status: 'approved' } : { ...r })), true))
    renderPage('/key-recovery?request=900')
    const dock = await screen.findByRole('complementary', { name: 'Détail : Récupération de clés' })
    expect(within(group('À récupérer')).getByText('cn-linked')).toBeInTheDocument()
    // One row in the queue, and the dock's tab and heading
    expect(within(group('À récupérer')).getAllByText('cn-linked')).toHaveLength(1)
    expect(within(dock).getByRole('button', { name: 'Récupérer la clé de cn-linked' })).toBeInTheDocument()
  })
})

describe('the key recovery dock in the URL', () => {
  it('reopens the request and section of the URL, past the list, then writes the one opened', async () => {
    const r = renderAtUrl(<KeyRecoveryPage />, '/key-recovery?item=900&section=log')
    const dock = await screen.findByRole('complementary')
    await waitFor(() => expect(within(dock).getByRole('heading', { level: 2, name: 'cn-linked' })).toBeInTheDocument())
    expect(within(dock).getAllByRole('tab')[1]).toHaveAttribute('aria-selected', 'true')
    expect(api.get).toHaveBeenCalledWith(900)
    fireEvent.click(screen.getByRole('button', { name: 'cn-one' }))
    expect(r.where()).toBe('/key-recovery?item=1')
  })
})
