/**
 * CASide, the mockup's caSide() on the API's data: sections, links that select, revocation summary
 * (no fictive OCSP check), issue reasons on the real states (a root that holds its key issues),
 * the chain download, « Autres actions » with the permissions of each action, the field switches.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { ca } from './caFixtures'
import { buildForest } from '../caTree'

const t = (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : opts?.name ? `${key} ${opts.name}` : opts?.level ? `${key} ${opts.level}` : key)
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t, i18n: { language: 'en' } }),
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: () => {} },
}))

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn(), showPrompt: vi.fn() }))
vi.mock('../../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../../contexts/NotificationContext', () => ({ useNotification: () => notify }))
let granted = new Set()
let scopes = {}
vi.mock('../../../contexts/AuthContext', () => ({ useAuth: () => ({ permissions: [...granted], caScopes: scopes, user: { id: 1 } }) }))

const api = vi.hoisted(() => ({
  getById: vi.fn(), update: vi.fn(), exportCA: vi.fn(), getForCA: vi.fn(), certs: vi.fn(),
}))
vi.mock('../../../services', () => ({
  casService: {
    getById: (...a) => api.getById(...a), update: (...a) => api.update(...a), export: (...a) => api.exportCA(...a),
    getCrossCertificates: () => Promise.resolve({ data: [] }), getKeyCertificates: () => Promise.resolve({ data: [] }), getChainUsage: () => Promise.resolve({ data: null }),
  },
  crlService: { getForCA: (...a) => api.getForCA(...a) },
  certificatesService: { getAll: (...a) => api.certs(...a) },
  systemService: { getComplianceProfiles: () => Promise.resolve({ data: [] }) },
  userCertificatesService: {},
  templatesService: { getForCA: () => Promise.resolve({ data: [] }) },
  hsmService: { getProviders: () => Promise.resolve({ data: [] }), getSigningKeys: () => Promise.resolve({ data: [] }) },
}))
const downloadExport = vi.fn().mockResolvedValue(null)
vi.mock('../../../lib/exportDownload', () => ({ downloadExport: (...a) => downloadExport(...a), sanitizeFilename: (n) => n }))

import { CASide } from '../CASide'

const SOON = new Date(Date.now() + 3 * 3600 * 1000).toISOString()
const LATER = new Date(Date.now() + 5 * 86400 * 1000).toISOString()
const family = () => [
  ca(1, { name: 'Root', has_private_key: true, ocsp_enabled: true, key_type: 'RSA 4096', path_length: 1 }),
  ca(2, { name: 'Issuing', type: 'intermediate', parent_id: 1, has_private_key: true, certs: 12, key_type: 'EC secp384r1' }),
  ca(3, { name: 'Leaf CA', type: 'intermediate', parent_id: 2, has_private_key: true }),
]
const Where = () => <output data-testid="where">{useLocation().pathname}{useLocation().search}</output>

function renderSide(id = 2, { cas = family(), ocsp = { enabled: true }, crossLinks = [], ...props } = {}) {
  const forest = buildForest(cas)
  const onPick = vi.fn()
  const onIssue = vi.fn()
  const utils = render(
    <MemoryRouter initialEntries={['/cas']}>
      <CASide ca={forest.byId.get(id)} cas={cas} forest={forest} crossLinks={crossLinks} ocsp={ocsp} onPick={onPick} onIssue={onIssue} {...props} />
      <Where />
    </MemoryRouter>,
  )
  return { onPick, onIssue, ...utils }
}
// A fact's row (its value, its action, its help), or the value of a plain dl.props pair
const row = (label) => { const dt = screen.getByText(label, { selector: 'dt' }); return dt.closest('.row') || dt.nextElementSibling }

// The actions of the bar under the name, « ⋯ » apart
const bar = () => [...screen.getByRole('group', { name: 'cas.side.actionsTitle' }).querySelectorAll('[data-action]')].map((b) => b.dataset.action)
const openMenu = () => {
  fireEvent.click(screen.getByRole('button', { name: 'cas.side.moreActions' }))
  return screen.getByTestId('action-menu')
}
// The panel of authority 2 in a given state
const renderState = (over, props) => {
  const cas = family().map((c) => (c.id === 2 ? { ...c, ...over } : c))
  api.getById.mockImplementation((id) => Promise.resolve({ data: cas.find((c) => c.id === id) }))
  return renderSide(2, { cas, ...props })
}

beforeEach(() => {
  granted = new Set(['*'])
  scopes = {}
  for (const fn of Object.values(api)) fn.mockReset()
  for (const fn of Object.values(notify)) fn.mockReset()
  api.getById.mockImplementation((id) => Promise.resolve({ data: family().find((c) => c.id === id) }))
  api.getForCA.mockResolvedValue({ data: { crl_number: 1842, this_update: '2026-11-08T06:00:00Z', next_update: LATER, revoked_count: 2 } })
  api.certs.mockResolvedValue({ data: [], meta: { total: 3 } })
  downloadExport.mockClear()
})

describe('CASide: the mockup caSide()', () => {
  it('draws the head and the four sections of the mockup', async () => {
    const { container } = renderSide(2)
    const aside = container.querySelector('aside.panel.ca-side')
    expect(aside).toHaveAttribute('aria-labelledby', 'ca-side-title')
    expect(aside.querySelector('header.ca-side-head h2#ca-side-title')).toHaveTextContent('Issuing')
    expect([...aside.querySelectorAll(':scope > .kvg > .kvg-col > section.ca-side-section > h3.section-title')].map((h) => h.textContent).slice(0, 4))
      .toEqual(['cas.side.identity', 'cas.side.key', 'cas.side.issuance', 'cas.side.revocation'])
    expect(row('cas.side.typeLevel')).toHaveTextContent('cas.side.intermediate · cas.tree.level 2')
    expect(row('pathLen')).toHaveTextContent('cas.side.pathLenNone')
    expect(row('cas.side.issued')).toHaveTextContent('12')
    await waitFor(() => expect(row('cas.side.revokedOf')).toHaveTextContent('3'))
    expect(api.certs).toHaveBeenCalledWith({ ca_id: 2, status: 'revoked', per_page: 1 })
  })

  it('shows a dash for a CRL that carries no number', async () => {
    api.getForCA.mockResolvedValue({ data: { crl_number: 1, crl_number_text: null, is_external: true, this_update: '2026-11-08T06:00:00Z', next_update: LATER, revoked_count: 2 } })
    renderSide(2)
    await waitFor(() => expect(row('cas.side.crlNumber')).toHaveTextContent('—'))
    expect(row('cas.side.crlNumber')).not.toHaveTextContent('1')
  })

  it('shows whole a CRL number the browser rounds (above 2^53)', async () => {
    const crl = JSON.parse('{"crl_number":20261231130455123,"crl_number_text":"20261231130455123","revoked_count":2}')
    expect(String(crl.crl_number)).not.toBe(crl.crl_number_text)
    api.getForCA.mockResolvedValue({ data: { ...crl, this_update: '2026-11-08T06:00:00Z', next_update: LATER } })
    renderSide(2)
    await waitFor(() => expect(row('cas.side.crlNumber')).toHaveTextContent('20261231130455123'))
  })

  it('takes a CRL for a CA that holds its key only when the one uploaded cannot be read', async () => {
    const { unmount } = renderSide(2)
    await waitFor(() => expect(row('cas.side.crlNumber')).toHaveTextContent('1842'))
    expect(screen.queryByRole('button', { name: 'cas.uploadCrl' })).toBeNull()
    unmount()
    api.getForCA.mockResolvedValue({ data: { crl_number: 7, this_update: '2026-11-08T06:00:00Z', next_update: LATER, is_external: true, signing_block: 'crl_unreadable' } })
    renderSide(2)
    expect(await screen.findByRole('button', { name: 'cas.uploadCrl' })).toBeInTheDocument()
  })

  it('names the authority in Identité, its description below, and renames it in the head (#459)', async () => {
    const renamed = { ...family()[1], name: 'Gateway Issuing', descr: 'Gateway Issuing', description: 'VPN only' }
    // The announced change reloads the detail: the server then answers with the renamed authority
    api.update.mockImplementation(async () => { api.getById.mockResolvedValue({ data: renamed }); return { data: renamed } })
    renderSide(2)
    const identity = screen.getByText('cas.side.identity').closest('section')
    expect(within(identity).getByText('cas.label.displayName', { selector: 'dt' }).nextElementSibling).toHaveTextContent('Issuing')
    expect(within(identity).getByText('cas.label.description', { selector: 'dt' })).toBeInTheDocument()
    fireEvent.click(within(row('cas.label.displayName')).getByRole('button', { name: 'cas.label.edit' }))
    const dialog = screen.getByRole('dialog')
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'cas.label.displayName' }), { target: { value: 'Gateway Issuing' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Gateway Issuing'))
    expect(api.update).toHaveBeenCalledWith(2, { name: 'Gateway Issuing', description: '', tag: '' })
    expect(row('cas.label.description')).toHaveTextContent('VPN only')
  })

  it('selects the issuer and the sub-authorities from their links', () => {
    const { onPick } = renderSide(2)
    fireEvent.click(within(row('cas.side.issuer')).getByRole('button', { name: 'Root' }))
    expect(onPick).toHaveBeenCalledWith(1)
    fireEvent.click(within(row('cas.side.subAuthorities')).getByRole('button', { name: 'Leaf CA' }))
    expect(onPick).toHaveBeenCalledWith(3)
  })

  it('says a root is self-signed, and names who cross-certified it', () => {
    renderSide(1, { crossLinks: [{ from: 2, to: 1 }] })
    expect(row('cas.side.issuer')).toHaveTextContent('cas.side.selfSigned')
    expect(row('cas.side.issuer')).toHaveTextContent('cas.side.crossIssuedBy Issuing')
  })

  it('links a root, and only a root, to the guide on having it trusted', () => {
    renderSide(1)
    expect(within(row('cas.side.issuer')).getByTestId('trust-root-link')).toHaveAttribute('href', '/guide/cas#cas-have-the-root-trusted')
    document.body.innerHTML = ''
    renderSide(2)
    expect(screen.queryByTestId('trust-root-link')).toBeNull()
  })

  it('names the cross-certificates an authority issued', () => {
    const { onPick } = renderSide(2, { crossLinks: [{ from: 2, to: 1 }] })
    fireEvent.click(within(row('cas.side.crossIssued')).getByRole('button', { name: 'Root' }))
    expect(onPick).toHaveBeenCalledWith(1)
  })
})

describe('CASide: revocation', () => {
  it('reads the CRL of the authority and the configured responder, with no fictive last check', async () => {
    renderSide(1)
    await waitFor(() => expect(row('cas.side.crlNumber')).toHaveTextContent('1842'))
    expect(row('cas.side.ocsp').querySelector('.badge.good')).toHaveTextContent('cas.side.ocspActive')
    expect(screen.queryByText(/contrôle|lastCheck/i)).toBeNull()
    expect(screen.queryByText('cas.side.crlDue')).toBeNull()
  })

  it('calls the responder inactive when the authority or the service has it off', async () => {
    renderSide(2)
    expect(row('cas.side.ocsp').querySelector('.badge.muted')).toHaveTextContent('cas.side.ocspInactive')
    document.body.innerHTML = ''
    renderSide(1, { ocsp: { enabled: false } })
    expect(row('cas.side.ocsp').querySelector('.badge.muted')).toBeInTheDocument()
  })

  it('warns a day ahead of the next update, not only once the CRL is stale', async () => {
    api.getForCA.mockResolvedValue({ data: { crl_number: 7, this_update: '2026-11-08T06:00:00Z', next_update: SOON } })
    const { container } = renderSide(1)
    await waitFor(() => expect(container.querySelector('.notice.warn.crl-due')).toHaveTextContent('cas.side.crlDue'))
  })

  it('keeps the CRL published by a revoked authority without the warning', async () => {
    api.getForCA.mockResolvedValue({ data: { crl_number: 7, this_update: '2026-11-08T06:00:00Z', next_update: SOON } })
    const cas = family().map((c) => (c.id === 2 ? { ...c, status: 'Revoked', revoked: true } : c))
    api.getById.mockImplementation((id) => Promise.resolve({ data: cas.find((c) => c.id === id) }))
    const { container } = renderSide(2, { cas })
    await waitFor(() => expect(row('cas.side.crlNumber')).toHaveTextContent('7'))
    expect(container.querySelector('.crl-due')).toBeNull()
  })

  it('hides the section and the counts the reader may not read', () => {
    granted = new Set(['read:cas'])
    renderSide(2)
    expect(screen.queryByText('cas.side.revocation')).toBeNull()
    expect(api.getForCA).not.toHaveBeenCalled()
    expect(screen.queryByText('cas.side.revokedOf')).toBeNull()
    expect(bar()).toEqual(['chain'])
    expect(document.querySelector('[data-action="issue"], [data-action="certificates"]')).toBeNull()
  })
})

describe('CASide: actions', () => {
  it('puts the bar right under the name, in the part that stays when the panel scrolls, the notices after it', () => {
    const { container } = renderState({ offline: true })
    const top = container.querySelector('aside.ca-side').firstElementChild
    expect(top).toHaveClass('ca-side-top')
    expect([...top.children].map((el) => el.classList[0])).toEqual(['ca-side-head', 'ca-side-bar'])
    expect(top.nextElementSibling).toHaveTextContent('cas.side.offlineNote')
    expect(container.querySelector('.ca-actions')).toBeNull()
  })

  it('opens the certificates of the authority', () => {
    renderSide(2)
    fireEvent.click(screen.getByRole('button', { name: 'common.certificates' }))
    expect(screen.getByTestId('where').textContent).toBe('/certificates?ca_id=2')
  })

  it('lets a root that holds its key issue: roots are not always offline', () => {
    const { onIssue } = renderSide(1)
    const issue = screen.getByRole('button', { name: 'certificates.issue' })
    expect(issue).toBeEnabled()
    expect(issue).toHaveClass('btn', 'primary')
    expect(issue).toHaveAttribute('data-write')
    fireEvent.click(issue)
    expect(onIssue).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }))
  })

  // Every action by state and right: the bar (its first is the primary button), then « ⋯ » in its order
  const CSR = { imported_from: 'external_csr', has_csr: true }
  const PENDING = { ...CSR, status: 'Pending', pending: true, has_private_key: true }
  const REVOKED = { status: 'Revoked', revoked: true }
  const NO_KEY = { has_private_key: false, certificate_only: true }
  const READER = ['read:cas', 'read:certificates']
  const WRITER = [...READER, 'write:cas', 'write:templates']
  it.each([
    ['in service', {}, ['*'], ['issue', 'certificates'], ['chain', 'export', 'pins', 'duplicate', 'offline', 'revoke', 'delete']],
    ['in service', {}, READER, ['certificates'], ['chain', 'export']],
    ['in service', {}, ['read:cas', 'write:certificates'], ['issue'], ['chain', 'export']],
    ['in service', {}, ['read:cas'], ['chain'], ['export']],
    ['in service', {}, WRITER, ['certificates'], ['chain', 'export', 'pins', 'duplicate', 'offline', 'revoke']],
    ['signed by an external CA', CSR, ['*'], ['issue', 'certificates'],
      ['chain', 'export', 'downloadCsr', 'uploadCertificate', 'renewCsr', 'pins', 'duplicate', 'offline', 'revoke', 'delete']],
    ['offline', { offline: true }, ['*'], ['restore', 'certificates'], ['chain', 'export', 'pins', 'duplicate', 'revoke', 'delete']],
    ['offline', { offline: true }, READER, ['certificates'], ['chain', 'export']],
    ['offline', { offline: true }, ['read:cas', 'write:cas'], ['restore'], ['chain', 'export', 'duplicate', 'revoke']],
    ['offline', { offline: true }, ['read:cas', 'write:certificates'], ['chain'], ['export']],
    ['offline and revoked', { ...REVOKED, offline: true }, ['*'], ['restore', 'certificates'], ['chain', 'export', 'pins', 'duplicate', 'delete']],
    ['awaiting its certificate', PENDING, ['*'], ['uploadCertificate'], ['certificates', 'downloadCsr', 'duplicate', 'delete']],
    ['awaiting its certificate', PENDING, READER, ['certificates'], ['downloadCsr']],
    ['awaiting its certificate', PENDING, ['read:cas'], [], ['downloadCsr']],
    ['revoked', REVOKED, ['*'], ['certificates'], ['chain', 'export', 'pins', 'duplicate', 'delete']],
    ['under a revoked authority', { revoked_in_chain: true }, ['*'], ['certificates'], ['chain', 'export', 'pins', 'duplicate', 'offline', 'delete']],
    ['expired', { status: 'Expired', valid_to: '2020-01-01T00:00:00Z' }, ['*'], ['certificates'], ['chain', 'export', 'pins', 'duplicate', 'offline', 'revoke', 'delete']],
    ['without its key', NO_KEY, ['*'], ['certificates'], ['chain', 'export', 'pins', 'duplicate', 'revoke', 'delete']],
  ])('an authority %s (%j) with %j: %j in the bar, %j under « ⋯ »', (_state, over, rights, inBar, inMenu) => {
    granted = new Set(rights)
    renderState(over)
    expect(bar()).toEqual(inBar)
    const primary = [...document.querySelectorAll('.ca-side-bar .btn.primary')].map((b) => b.dataset.action)
    expect(primary).toEqual(inBar.slice(0, 1))
    expect([...openMenu().querySelectorAll('[data-action]')].map((b) => b.dataset.action)).toEqual(inMenu)
  })

  it('draws no empty bar where nothing is offered', () => {
    granted = new Set(['read:cas'])
    const { container } = renderState({ status: 'Pending', pending: true })
    expect(container.querySelector('.ca-side-head')).not.toBeNull()
    expect(container.querySelector('.ca-side-bar')).toBeNull()
  })

  it('marks what writes in the bar, not what reads', () => {
    renderState({ offline: true })
    const button = (id) => document.querySelector(`.ca-side-bar [data-action="${id}"]`)
    expect(button('restore')).toHaveAttribute('data-write', '')
    expect(button('certificates')).not.toHaveAttribute('data-write', '')
  })

  it('restores an offline authority from the bar', async () => {
    renderState({ offline: true })
    fireEvent.click(screen.getByRole('button', { name: 'cas.restore' }))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('says under a revoked authority that no client learns of it yet, and nothing once published', () => {
    const revoked = { status: 'Revoked', revoked: true }
    const { unmount } = renderState({ ...revoked, revocation_publication: { status: 'pending', cause: 'ca_offline' } })
    expect(screen.getByTestId('publication-notice')).toHaveAttribute('data-cause', 'ca_offline')
    unmount()
    renderState({ ...revoked, revocation_publication: { status: 'published', cause: null } })
    expect(screen.queryByTestId('publication-notice')).toBeNull()
  })

  it.each([
    ['offline', { offline: true }, 'cas.side.offlineNote'],
    ['without its key', { has_private_key: false, certificate_only: true }, 'cas.certificateOnlyBanner'],
    ['revoked', { status: 'Revoked', revoked: true }, 'cas.revokedBanner'],
    ['expired', { status: 'Expired', valid_to: '2020-01-01T00:00:00Z' }, 'cas.side.blocked.expired'],
    ['awaiting its certificate', { status: 'Pending', pending: true }, 'cas.awaitingBannerText'],
  ])('says once why an authority %s cannot issue, with no greyed button', (_name, over, reason) => {
    const { container } = renderState(over)
    expect(screen.queryByRole('button', { name: 'certificates.issue' })).toBeNull()
    const notices = [...container.querySelectorAll('.ca-side .notice')].map((p) => p.textContent)
    expect(notices).toHaveLength(1)
    expect(notices[0]).toContain(reason)
  })

  it('downloads the chain of the authority', async () => {
    api.exportCA.mockReturnValue('blob')
    renderSide(2)
    const first = openMenu().querySelector('[data-action]')
    expect(first).toHaveTextContent('cas.side.downloadChain')
    fireEvent.click(first)
    await waitFor(() => expect(api.exportCA).toHaveBeenCalled())
    expect(api.exportCA).toHaveBeenCalledWith(2, 'pem', { includeChain: true })
    await waitFor(() => expect(downloadExport).toHaveBeenCalledWith('blob', { format: 'pem', name: 'Issuing-chain' }))
    expect(notify.showWarning).not.toHaveBeenCalled()
  })

  it('says after the download that the chain stops below a CA UCM does not have', async () => {
    downloadExport.mockResolvedValueOnce({ chainGap: { position: 'upper', missing_issuer: 'CN=Example Root' } })
    renderSide(2)
    fireEvent.click(openMenu().querySelector('[data-action]'))
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('export.chainGap.upper Example Root'))
  })

  const menu = openMenu

  it('gathers the other actions in the authority menu, revocation and deletion as dangers', () => {
    renderSide(2)
    const dialog = menu()
    const ids = within(dialog).getAllByRole('menuitem').map((b) => b.dataset.action)
    expect(ids).toEqual(expect.arrayContaining(['export', 'pins', 'revoke', 'offline', 'delete']))
    expect(dialog.querySelector('[data-action="delete"]')).toHaveClass('danger')
    expect(dialog.querySelector('[data-action="export"]')).not.toHaveAttribute('data-write')
    expect(dialog.querySelector('[data-action="offline"]')).toHaveAttribute('data-write')
  })

  it('offers no revocation of a root (its parent revokes an authority)', () => {
    renderSide(1)
    expect(menu().querySelector('[data-action="revoke"]')).toBeNull()
  })

  it.each([
    [['read:cas', 'write:cas'], false],
    [['read:cas', 'write:templates'], false],
    [['read:cas', 'write:cas', 'write:templates'], true],
  ])('offers template pins with %j: %s', (scopes, shown) => {
    granted = new Set(scopes)
    renderSide(2)
    expect(!!menu().querySelector('[data-action="pins"]')).toBe(shown)
  })

  it('offers Duplicate with write:cas, the right to create a CA: the creation form opens prefilled, CN empty (#474)', async () => {
    renderSide(2)
    const action = menu().querySelector('[data-action="duplicate"]')
    expect(action).toHaveAttribute('data-write')
    fireEvent.click(action)
    const form = await screen.findByTestId('create-ca-dialog')
    expect(within(form).getByTestId('duplicate-ca-note')).toBeInTheDocument()
    expect(within(form).getByLabelText('common.type')).toHaveValue('intermediate')
    // The parent (Root) can sign: it is kept
    expect(within(form).getByLabelText('cas.parentCA')).toHaveValue('1')
    expect(within(form).getByLabelText('common.commonName (CN)')).toHaveValue('')
  })

  it('offers no Duplicate without write:cas', () => {
    granted = new Set(['read:cas', 'delete:cas', 'write:certificates'])
    renderSide(2)
    expect(menu().querySelector('[data-action="duplicate"]')).toBeNull()
  })

  it('offers the deletion only with delete:cas', () => {
    granted = new Set(['read:cas', 'write:cas'])
    renderSide(2)
    expect(menu().querySelector('[data-action="delete"]')).toBeNull()
  })
})

describe('CASide: facts of the panel', () => {
  it('names the signature by its hash, as a certificate\'s, and the sections share one term column', async () => {
    api.getById.mockImplementation((id) => Promise.resolve({ data: { ...family().find((c) => c.id === id), signature_algorithm: 'sha256WithRSAEncryption' } }))
    const { container } = renderSide(2)
    await waitFor(() => expect(row('cas.side.signature').querySelector('dd.v')).toHaveTextContent(/^SHA-256$/))
    expect(container.querySelectorAll('.ca-side > .kvg > .kvg-col > section.ca-side-section > dl.kv')).toHaveLength(4)
  })

  it('puts each switch apart from its value, folds the help, writes an absence and a state apart from a value', () => {
    renderSide(2)
    const pickers = row('cas.issuancePickers')
    expect(pickers.querySelector('dd.v')).toHaveTextContent(/^cas.issuanceListedState$/)
    expect(within(pickers.querySelector('dd.act')).getByRole('button', { name: 'cas.hideFromIssuance' })).toHaveAttribute('data-write', '')
    const unique = row('cas.uniqueSubject')
    expect(unique.querySelector('dd.v .badge.muted')).toHaveTextContent('cas.uniqueSubjectNotEnforced')
    expect(unique.querySelector('dd.help')).not.toBeVisible()
    expect(row('cas.complianceProfile').querySelector('dd.absent')).toHaveTextContent('cas.complianceProfileNone')
    expect(row('cas.side.ocsp').querySelector('dd.v .badge.muted')).toHaveTextContent('cas.side.ocspInactive')
  })

  it('copies the distribution point whole from its chip', async () => {
    const url = 'http://pki.example.org/cdp/7c1e2a40-55b3-4d9e-a1f6-0b8d3e9f2c11.crl'
    api.getById.mockImplementation((id) => Promise.resolve({ data: { ...family().find((c) => c.id === id), cdp_enabled: true, cdp_url: url } }))
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
    renderSide(2)
    const cdp = await waitFor(() => row('cas.side.cdp'))
    expect(cdp).toHaveClass('long', 'wide')
    fireEvent.click(within(cdp).getByRole('button', { name: 'protocols.copyValue cas.side.cdp' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(url))
  })
})

describe('CASide: switches of the product, as rows of the mockup', () => {
  it('switches an RSA authority to PSS after the confirmation', async () => {
    notify.showConfirm.mockResolvedValue(true)
    const pss = { ...family()[0], signature_scheme: 'pss' }
    api.update.mockImplementation(() => {
      api.getById.mockResolvedValue({ data: pss })
      return Promise.resolve({ data: pss })
    })
    renderSide(1)
    const scheme = row('cas.signatureScheme')
    expect(scheme).toHaveTextContent('cas.signatureSchemePkcs1v15')
    fireEvent.click(within(scheme).getByRole('button', { name: 'cas.signatureSchemeUsePss' }))
    await waitFor(() => expect(api.update).toHaveBeenCalledWith(1, { signatureScheme: 'pss' }))
    await waitFor(() => expect(row('cas.signatureScheme')).toHaveTextContent('cas.signatureSchemePss'))
  })

  it('changes nothing when the confirmation is declined', async () => {
    notify.showConfirm.mockResolvedValue(false)
    renderSide(1)
    fireEvent.click(within(row('cas.signatureScheme')).getByRole('button', { name: 'cas.signatureSchemeUsePss' }))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(api.update).not.toHaveBeenCalled()
  })

  it('offers no switch without write:cas, nor PSS on a key that cannot sign it', () => {
    granted = new Set(['read:cas'])
    renderSide(1)
    expect(within(row('cas.signatureScheme')).queryByRole('button')).toBeNull()
    document.body.innerHTML = ''
    granted = new Set(['*'])
    const cas = family().map((c) => (c.id === 1 ? { ...c, uses_hsm: true, hsm_provider_type: 'azure' } : c))
    api.getById.mockImplementation((id) => Promise.resolve({ data: cas.find((c) => c.id === id) }))
    renderSide(1, { cas })
    expect(within(row('cas.signatureScheme')).queryByRole('button')).toBeNull()
  })

  it('hides the authority from the issuance pickers', async () => {
    api.update.mockResolvedValue({ data: { ...family()[1], issuance_hidden: true } })
    renderSide(2)
    fireEvent.click(within(row('cas.issuancePickers')).getByRole('button', { name: 'cas.hideFromIssuance' }))
    await waitFor(() => expect(api.update).toHaveBeenCalledWith(2, { issuanceHidden: true }))
  })

  it('imports the missing key from the notice that says it is missing', () => {
    const cas = family().map((c) => (c.id === 2 ? { ...c, has_private_key: false, certificate_only: true } : c))
    api.getById.mockImplementation((id) => Promise.resolve({ data: cas.find((c) => c.id === id) }))
    const { container } = renderSide(2, { cas })
    const notice = [...container.querySelectorAll('.ca-side > p.notice')].find((p) => p.textContent.includes('cas.certificateOnlyBanner'))
    expect(within(notice).getByRole('button', { name: 'cas.importPrivateKey' })).toHaveAttribute('data-write')
  })

  it('offers the key an HSM holds beside the import, to whom may read the HSM', () => {
    const cas = family().map((c) => (c.id === 2 ? { ...c, has_private_key: false, certificate_only: true } : c))
    api.getById.mockImplementation((id) => Promise.resolve({ data: cas.find((c) => c.id === id) }))
    const notice = (container) => [...container.querySelectorAll('.ca-side > p.notice')]
      .find((p) => p.textContent.includes('cas.certificateOnlyBanner'))
    granted = new Set(['read:cas', 'write:cas', 'read:hsm'])
    let { container } = renderSide(2, { cas })
    expect(within(notice(container)).getByRole('button', { name: 'cas.useHsmKey' })).toHaveAttribute('data-write')
    document.body.innerHTML = ''
    granted = new Set(['read:cas', 'write:cas'])
    ;({ container } = renderSide(2, { cas }))
    expect(within(notice(container)).getByRole('button', { name: 'cas.importPrivateKey' })).toBeInTheDocument()
    expect(within(notice(container)).queryByRole('button', { name: 'cas.useHsmKey' })).toBeNull()
  })

  it('sets the actions of the key notice apart from its sentence and from each other', () => {
    const cas = family().map((c) => (c.id === 2 ? { ...c, has_private_key: false, certificate_only: true } : c))
    api.getById.mockImplementation((id) => Promise.resolve({ data: cas.find((c) => c.id === id) }))
    granted = new Set(['read:cas', 'write:cas', 'read:hsm'])
    const { container } = renderSide(2, { cas })
    const notice = [...container.querySelectorAll('.ca-side > p.notice')].find((p) => p.textContent.includes('cas.certificateOnlyBanner'))
    const actions = notice.querySelector('.notice-actions')
    expect([...actions.children].map((b) => b.textContent)).toEqual(['cas.importPrivateKey', 'cas.useHsmKey'])
    expect(actions.parentElement.firstChild.textContent).toBe('cas.certificateOnlyBanner')
  })
})

describe('CASide of an account limited to some CAs (#464)', () => {
  it('issues and lists certificates on the CAs of its scope only', async () => {
    granted = new Set(['read:cas'])
    scopes = { 'read:certificates': [2], 'write:certificates': [2] }
    const mine = renderSide(2)
    expect(await screen.findByText('certificates.issue')).toBeInTheDocument()
    expect(screen.getByText('common.certificates')).toBeInTheDocument()
    await waitFor(() => expect(api.certs).toHaveBeenCalledWith(expect.objectContaining({ ca_id: 2 })))
    mine.unmount()
    renderSide(3)
    await waitFor(() => expect(api.getById).toHaveBeenCalledWith(3))
    expect(screen.queryByText('certificates.issue')).toBeNull()
    expect(screen.queryByText('common.certificates')).toBeNull()
  })
})

// A CA above only on hold in its issuer's CRL (#494): the banner says the hold, not a revocation
describe('CASide chain banner', () => {
  it.each([
    [true, 'cas.side.blocked.chainOnHold'],
    [false, 'cas.chainRevokedBanner'],
  ])('on_hold_in_chain %s', async (held, key) => {
    const cas = family().map((c) => (c.id === 3 ? { ...c, revoked_in_chain: true, on_hold_in_chain: held } : c))
    api.getById.mockImplementation((id) => Promise.resolve({ data: cas.find((c) => c.id === id) }))
    const { container } = renderSide(3, { cas })
    await screen.findAllByText(key)
    const banners = [...container.querySelectorAll('p.notice.bad')].map((p) => p.textContent)
    expect(banners).toContain(key)
  })
})
