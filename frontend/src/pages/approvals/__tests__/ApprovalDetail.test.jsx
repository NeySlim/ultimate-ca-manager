/**
 * An approval request in the module dock: what it asks for (protocol, identity,
 * CSR), its state in the user's language, its log, and the decision buttons that
 * ask the page for a decision.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const stable = vi.hoisted(() => ({ i18n: null, canWrite: true, scoped: false, approvesSomewhere: true }))
vi.mock('react-i18next', () => ({ useTranslation: () => stable.i18n, Trans: ({ children }) => children, initReactI18next: { type: '3rdParty', init: () => {} } }))
import { frI18n } from '../../../components/work/__tests__/frI18n'
stable.i18n = frI18n

const notify = { showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn() }
const openEntity = vi.fn()
vi.mock('../../../contexts', () => ({ useNotification: () => notify, useInspector: () => ({ openEntity }) }))
vi.mock('../../../hooks', () => ({
  usePermission: () => ({
    canWrite: () => stable.canWrite, canRead: () => true, hasPermission: () => stable.canWrite,
    // The real hook's shape for an approver limited to CA 1 (#464)
    ...(stable.scoped ? { canAny: (perm) => perm !== 'write:approvals' || stable.approvesSomewhere, canOnCa: (_perm, caId) => caId === 1 } : {}),
  }),
}))
const api = vi.hoisted(() => ({ approve: vi.fn(), reject: vi.fn(), getById: vi.fn() }))
const cas = vi.hoisted(() => ({ getAll: vi.fn(async () => ({ data: [{ id: 1, common_name: 'Root CA' }, { id: 4, common_name: 'Services CA G2', parent_id: 1 }] })) }))
vi.mock('../../../services', () => ({ approvalsService: api, casService: cas }))

import { apiContract } from '../../../test/apiContract'
import { ApprovalDock } from '../ApprovalDetail'

// The server's answer (contracts/api/approvals_detail.json): a vote's time is UTC, ending in Z
const ASKED = apiContract('approvals_detail')
const vote = (fields) => ({ ...ASKED.approvals[0], ...fields })

const PROTOCOL = {
  id: 51, request_type: 'est_enroll', status: 'pending', requester_username: 'est:basic:device', policy_name: 'Équipements',
  created_at: new Date(Date.now() - 20 * 3600000).toISOString(), expires_at: new Date(Date.now() + 28 * 3600000).toISOString(), approvals: [], required_approvals: 1,
  request_summary: {
    cn: 'device.example', protocol: 'est', operation: 'enroll', identity: 'basic:device',
    csr: '-----BEGIN CERTIFICATE REQUEST-----\nMIIB\n-----END CERTIFICATE REQUEST-----',
  },
}
const show = (req, section = 'request', props = {}) => render(
  <MemoryRouter>
    <div className="atl"><ApprovalDock req={req} section={section} onSection={() => {}} onClose={() => {}} onDecide={() => {}} {...props} /></div>
  </MemoryRouter>,
)

beforeEach(() => { vi.clearAllMocks(); stable.canWrite = true; stable.scoped = false; stable.approvesSomewhere = true })

// A decided request shows its terms as listed
const LEAF = {
  digest: 'd', kind: 'leaf', cert_type: 'server_cert', path_length: null, name_constraints: null, subject: 'CN=www.test', key_type: 'EC-P256',
  key_usage: ['digitalSignature'], key_usage_as_usual: true, ocsp_nocheck: false, tls_features: [], policies: [], crl_distribution_points: [],
  authority_info_access: [], extensions: [], critical: [], validity_seconds: 90 * 86400, no_expiry: false, ends_with_ca: false, fixed_end: false,
  extended_key_usage: [{ oid: '1.3.6.1.5.5.7.3.1', name: 'serverAuth', sensitive: false }],
}
const withTerms = (terms, over = {}, more = {}) => ({ ...PROTOCOL, status: 'approved', ...over, request_summary: { cn: 'www.test', terms, terms_error: null, terms_changed: [], ...more } })

describe('what will be issued', () => {
  it('stays sober for an ordinary certificate', () => {
    show(withTerms(LEAF))
    const rows = [...screen.getByTestId('issued-terms').querySelectorAll('.row')].map((r) => r.querySelector('dt').textContent)
    expect(rows).toEqual(['Nature', 'Validité', 'Type de clé', 'Usages étendus de la clé'])
    expect(screen.getByRole('heading', { name: 'Ce qui a été émis' })).toBeInTheDocument()
    expect(screen.queryByTestId('terms-ca')).toBeNull()
  })

  it('tells the approver of a renewal what becomes of the old certificate', () => {
    const { unmount } = show(withTerms({ ...LEAF, renewal_changes: [], old_certificate: { policy: 'now', days: null } }))
    expect(screen.getByTestId('issued-terms')).toHaveTextContent('La révoquer maintenant')
    unmount()
    show(withTerms({ ...LEAF, renewal_changes: [], old_certificate: { policy: 'after_days', days: 14 } }))
    expect(screen.getByTestId('issued-terms')).toHaveTextContent(/14 jours/)
  })

  it('names the signature algorithm, a start asked for by date and the request agent usage', () => {
    show(withTerms({ ...LEAF, signature_algorithm: 'sha384_rsassa_pss', fixed_start: true, not_before: '2027-03-01T08:00:00Z',
      extended_key_usage: [{ oid: '1.3.6.1.4.1.311.20.2.1', name: 'msCertificateRequestAgent', sensitive: true }] }))
    const row = (label) => [...screen.getByTestId('issued-terms').querySelectorAll('.row')].find((r) => r.querySelector('dt').textContent === label)
    expect(row('Algorithme de signature')).toHaveTextContent('SHA384 RSASSA PSS')
    expect(row('Valide à partir du')).toHaveTextContent(/2027/)
    expect(screen.getByText('Agent de demande de certificat')).toHaveClass('badge', 'warn')
  })

  it('says a CA first, with its limits, and everything the request brought', () => {
    show(withTerms({
      ...LEAF, kind: 'ca', cert_type: 'intermediate_ca', path_length: 0, name_constraints: { permitted: ['DNS:corp.test'], excluded: ['DNS:x.test'] },
      ocsp_nocheck: true, key_usage: ['keyCertSign', 'nonRepudiation'], key_usage_as_usual: false, tls_features: ['status_request'],
      policies: [{ oid: '1.2.3', name: null, cps: ['https://their.test/cps'] }], crl_distribution_points: ['http://their.test/x.crl'],
      authority_info_access: ['OCSP:http://their.test/ocsp'], critical: ['TLSFeature'], ends_with_ca: true, not_after: '2027-06-01T00:00:00Z',
      extensions: [{ oid: '1.2.3.4', name: null, critical: true, value: '0c01' }],
      extended_key_usage: [{ oid: '2.5.29.37.0', name: 'anyExtendedKeyUsage', sensitive: true }],
    }))
    const text = document.querySelector('.module-detail').textContent
    expect(document.querySelector('.module-detail section .notice')).toBe(screen.getByTestId('terms-ca'))
    for (const said of ['Aucun : certificats finaux seulement', 'corp.test', 'x.test', 'ocsp-nocheck', 'keyCertSign, nonRepudiation', '1.2.3', 'https://their.test/cps',
      'http://their.test/x.crl', 'http://their.test/ocsp', 'TLSFeature', '1.2.3.4', '0c01', 'Aussi longtemps que son autorité']) expect(text).toContain(said)
    expect(screen.getByText('Tout usage')).toHaveClass('badge', 'warn')
  })

  it('says what changed, what a renewal changes and why terms cannot be told, read by the request itself', async () => {
    const pending = withTerms(null, { status: 'pending' })
    api.getById.mockResolvedValueOnce({ data: withTerms({ ...LEAF, renewal_changes: [] }, { status: 'pending' }, { terms_changed: ['validity', 'extended_key_usage'] }) })
    const { unmount } = show(pending)
    expect(await screen.findByTestId('terms-changed')).toHaveTextContent('validité, usages étendus')
    expect(screen.getByTestId('terms-renewal')).toHaveTextContent('Identique au certificat renouvelé')
    unmount()
    api.getById.mockResolvedValueOnce({ data: withTerms(null, { status: 'pending' }, { terms_error: 'The template holds invalid extensions' }) })
    show(pending)
    expect(await screen.findByTestId('terms-error')).toHaveTextContent('The template holds invalid extensions')
  })

  it('lists the names issued, read now, over those of the request made', async () => {
    const asked = withTerms(null, { status: 'pending' }, { names: ['CN:old.test'] })
    api.getById.mockResolvedValueOnce({ data: withTerms({ ...LEAF, names: ['CN:www.test', 'DNS:new.test'], related: { ...LEAF, names: ['CN:www.test', 'DNS:pair.test'] } },
      { status: 'pending' }, { names: ['CN:old.test'] }) })
    show(asked)
    const list = await screen.findByRole('list', { name: 'Noms (3)' })
    for (const name of ['DNS : new.test', 'DNS : pair.test']) expect(within(list).getByText(name)).toBeInTheDocument()
    expect(screen.queryByText('CN : old.test')).toBeNull()
  })

  it('keeps apart the names of a second certificate of another authority', () => {
    show(withTerms({ ...LEAF, names: ['CN:www.test'], related: { ...LEAF, names: ['CN:pair.test'] } }, {},
      { names: ['CN:www.test'], related_certificate: { names: ['CN:pair.test'], trigger_names: [] } }))
    expect(screen.getByRole('list', { name: 'Noms (1)' })).toHaveTextContent('www.test')
  })

  it('reads alone a request decided before its terms were kept, no other', async () => {
    api.getById.mockClear()
    const told = show(withTerms(LEAF))
    expect(screen.getByTestId('issued-terms')).toBeInTheDocument()
    expect(api.getById).not.toHaveBeenCalled()
    told.unmount()
    api.getById.mockResolvedValueOnce({ data: withTerms(LEAF) })
    show(withTerms(null))
    expect(await screen.findByTestId('issued-terms')).toBeInTheDocument()
  })

  it('writes an approval of earlier terms as one that no longer counts', () => {
    show({ ...PROTOCOL, required_approvals: 2, approvals: [vote({ action: 'approve', outdated: true })] }, 'log')
    expect(screen.getByText('Approuvé sur des termes antérieurs : ne compte plus')).toBeInTheDocument()
  })
})

describe('ApprovalDetail', () => {
  it('says a request that only gives a reason to a revoked CA is that, not a revocation', () => {
    show({ ...PROTOCOL, id: 52, request_type: 'ca_revocation', requester_username: 'alice',
      request_summary: { cn: 'Sub CA', ca_id: 1, reason: 'cessationOfOperation', reason_only: true } })
    expect(screen.getByRole('heading', { level: 2, name: 'Raison d’une AC révoquée : Sub CA' })).toBeInTheDocument()
    expect(screen.getByText(/^Déjà révoqué\s: approuver ne pose que cette raison/)).toBeInTheDocument()
  })

  it('lists every name asked for, first the one that brought the policy, marked', () => {
    show({ ...PROTOCOL, request_summary: { cn: 'bob.sandbox.test', label: 'bob.sandbox.test, db.prod.test +4', trigger_names: ['DNS:db.prod.test'],
      names: ['CN:bob.sandbox.test', 'IP:2001:db8::1', 'Email:a@b.test', 'URI:https://b.test/', 'UPN:bob@corp.test', 'DirName:CN=x', 'DNS:db.prod.test'] } })
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('bob.sandbox.test, db.prod.test +4')
    const list = screen.getByRole('list', { name: 'Noms (7)' })
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'DNS : db.prod.testCouvert par la politique', ...['CN : bob.sandbox.test', 'IP : 2001:db8::1', 'E-mail : a@b.test',
        'URI : https://b.test/', 'UPN : bob@corp.test', 'DirName : CN=x'].map((n) => `${n}Non couvert par la politique`)])
    expect(screen.getByTestId('approval-names-note')).toHaveTextContent('Équipements')
  })

  const pair = (related) => show({ ...PROTOCOL, request_type: 'revocation', request_summary: { cn: 'a.test', names: ['CN:a.test'], related_certificate: related } })

  it('names the second certificate of a pair to who may read it', () => {
    pair({ names: ['CN:b.prod.test', 'DNS:c.test'], trigger_names: ['CN:b.prod.test'] })
    const list = screen.getByRole('list', { name: 'Noms du second certificat (2)' })
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['CN : b.prod.testCouvert par la politique', 'DNS : c.testNon couvert par la politique'])
    expect(within(screen.getByRole('list', { name: 'Noms (1)' })).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['CN : a.test'])
    expect(screen.queryByTestId('approval-related-hidden')).toBeNull()
  })

  it('says a second certificate is concerned to who may not read it', () => {
    pair({ names: null, trigger_names: [] })
    expect(screen.getByTestId('approval-related-hidden')).toHaveTextContent('Porte aussi sur un second certificat')
    expect(screen.queryByRole('list', { name: /second certificat/ })).toBeNull()
  })

  it('shows what else the certificate would be, and only what was asked', () => {
    const terms = ['Modèle', 'Type de clé', 'Organisation', 'Unité d’organisation', 'Extensions personnalisées', 'OCSP Must-Staple', 'Sujet unique']
    const term = (name) => screen.queryByText(name, { selector: 'dt' })
    const { unmount } = show({ ...PROTOCOL, request_summary: { cn: 'a.test', template_id: 4, template_name: 'Web', key_type: 'EC-P384',
      organization: ['Example'], organizational_unit: ['Ops', 'Web'], ocsp_must_staple: true, override_unique_subject: true,
      custom_extensions: [{ oid: '1.2.3.4', critical: true, value: '0500' }, { oid: '1.2.3.5', critical: false, value: '0101ff' }] } })
    expect(terms.map((name) => term(name)?.nextElementSibling.textContent)).toEqual(['Web', 'EC-P384', 'Example', 'Ops, Web',
      '1.2.3.4 (critique) : 05001.2.3.5 : 0101ff', 'Oui', expect.stringContaining('Exemption demandée')])
    unmount()
    show({ ...PROTOCOL, request_summary: { cn: 'a.test', template_id: null, template_name: null, key_type: null, organization: [],
      organizational_unit: [], custom_extensions: [], ocsp_must_staple: false, override_unique_subject: false, related_certificate: null } })
    expect(terms.filter(term)).toEqual([])
    expect(screen.queryByTestId('approval-related-hidden')).toBeNull()
  })

  it('draws a thousand names by steps, the one that brought the policy always first', () => {
    const names = Array.from({ length: 1000 }, (_, i) => `DNS:n${i}.test`)
    show({ ...PROTOCOL, request_summary: { cn: 'n0.test', names, trigger_names: ['DNS:n900.test'] } })
    const list = screen.getByRole('list', { name: 'Noms (1000)' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(100)
    expect(within(list).getAllByRole('listitem')[0]).toHaveTextContent('n900.test')
    fireEvent.click(document.querySelector('[data-action="records-more"]'))
    expect(within(list).getAllByRole('listitem')).toHaveLength(200)
  })

  it('shows the protocol, its identity and the CSR of a held enrolment', () => {
    show(PROTOCOL)
    expect(screen.getByRole('heading', { level: 2, name: 'Enrôlement EST : device.example' })).toBeInTheDocument()
    expect(screen.getAllByText('En attente').length).toBeGreaterThan(0)
    expect(screen.getByText('EST (enroll)')).toBeInTheDocument()
    expect(screen.getByText('basic:device')).toBeInTheDocument()
    expect(screen.getByText(/BEGIN CERTIFICATE REQUEST/)).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Demande' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tab', { name: 'Journal' })).toBeInTheDocument()
  })

  it('shows the names UCM sets for an attested device, and that the CSR gives its key alone', () => {
    show({ ...PROTOCOL, id: 53, request_type: 'acme_order', request_summary: { ...PROTOCOL.request_summary, protocol: 'acme', cn: 'alice iphone',
      names: ['CN:alice iphone', 'DNS:alice.example.test', 'permanent-identifier'], posed_names: ['CN=alice iphone', 'DNS:alice.example.test', 'permanent-identifier'] } })
    const list = screen.getByRole('list', { name: 'Noms (3)' })
    for (const name of ['CN : alice iphone', 'DNS : alice.example.test', 'permanent-identifier']) expect(within(list).getByText(name)).toBeInTheDocument()
    expect(screen.getByTestId('approval-posed-names')).toHaveTextContent('Seule la clé publique de la CSR ci-dessous est reprise')
  })

  it('says nothing of names UCM sets for another request', () => {
    show({ ...PROTOCOL, request_summary: { ...PROTOCOL.request_summary, posed_names: [] } })
    expect(screen.queryByTestId('approval-posed-names')).toBeNull()
  })

  it('says which names of an ACME request no challenge proved, the first ones only', () => {
    const names = [1, 2, 3, 4, 5, 6, 7].map((n) => `DNS:n${n}.example.test`)
    show({ ...PROTOCOL, request_type: 'acme_order', request_summary: { ...PROTOCOL.request_summary, protocol: 'acme', names, unproven_names: names } })
    const notice = screen.getByTestId('approval-unproven-names')
    expect(notice).toHaveTextContent('n’a pas prouvé qu’il contrôle n1.example.test, n2.example.test')
    expect(notice).toHaveTextContent(/n5\.example\.test .*2/)
    expect(notice).not.toHaveTextContent('n6.example.test')
  })

  it.each([[[]], [undefined]])('says nothing of the control of the names when none is unproven (%s)', (unproven) => {
    show({ ...PROTOCOL, request_type: 'acme_order', request_summary: { ...PROTOCOL.request_summary, protocol: 'acme', names: ['DNS:a.example.test'], unproven_names: unproven } })
    expect(screen.queryByTestId('approval-unproven-names')).toBeNull()
  })

  it('shows a decided request in French, with its decision', () => {
    show({ ...PROTOCOL, status: 'rejected', resolved_at: '2026-11-08T10:00:00Z',
      approvals: [vote({ username: 'bob', action: 'reject', comment: 'Mauvais profil', timestamp: '2026-11-08T10:00:00Z' })] })
    expect(screen.getAllByText('Refusée').length).toBeGreaterThan(0)
    expect(screen.getByText('Mauvais profil')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Approuver/ })).toBeNull()
  })

  it('reads a CSR as the mockup: subject with CN=, authority by name and level, one alternative name a line', async () => {
    show({ ...PROTOCOL, request_type: 'csr', requester_comment: 'Nouveau service de paiement',
      request_summary: { cn: 'payments.example.com', ca_id: 4, validity_days: 90, extra_san: ['payments.example.com', '192.0.2.7'] } })
    const value = (term) => screen.getByText(term, { selector: 'dt' }).nextElementSibling
    expect(value('Type')).toHaveTextContent('CSR à signer')
    expect(value('État')).toHaveTextContent('En attente')
    expect(value('Motif')).toHaveTextContent('Nouveau service de paiement')
    expect(value('Sujet')).toHaveTextContent('CN=payments.example.com')
    expect(value('Validité')).toHaveTextContent('90 jours')
    expect(value('Noms alternatifs ajoutés').innerHTML).toContain('<br>')
    expect(value('Noms alternatifs ajoutés')).toHaveTextContent('DNS : payments.example.comIP : 192.0.2.7')
    await waitFor(() => expect(value('Autorité')).toHaveTextContent('Services CA G2 · niveau 2'))
  })

  it('reads a request of four hours in hours, not one day (#477)', () => {
    show({ ...PROTOCOL, request_type: 'csr', request_summary: { cn: 'short.example.com', ca_id: 4, validity_days: 1, validity_seconds: 14400 } })
    const value = (term) => screen.getByText(term, { selector: 'dt' }).nextElementSibling
    expect(value('Validité')).toHaveTextContent('4 heures')
  })

  it('reads a request without expiry as such, never as its stored duration (#497)', () => {
    show({ ...PROTOCOL, request_type: 'csr', request_summary: { cn: 'forever.example.com', ca_id: 4, no_expiry: true, validity_days: 2914000 } })
    const value = (term) => screen.getByText(term, { selector: 'dt' }).nextElementSibling
    expect(value('Validité')).toHaveTextContent('Sans expiration')
    expect(screen.queryByText(/2914000|2 914 000/)).toBeNull()
  })

  it('shows the key usage the approval will grant', () => {
    show({ ...PROTOCOL, request_type: 'certificate', request_summary: { cn: 'sig.example', key_usage: ['digitalSignature', 'nonRepudiation'] } })
    const value = (term) => screen.getByText(term, { selector: 'dt' }).nextElementSibling
    expect(value('Utilisation de la clé')).toHaveTextContent('digitalSignature, nonRepudiation')
  })

  it('has no key usage row when the request names none', () => {
    show({ ...PROTOCOL, request_type: 'certificate', request_summary: { cn: 'sig.example', key_usage: [] } })
    expect(screen.queryByText('Utilisation de la clé', { selector: 'dt' })).toBeNull()
  })

  it('types its facts: states in pills, the serial a copyable digest, what is missing in grey, sentences long', async () => {
    const writeText = vi.fn().mockResolvedValue()
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
    const { container } = show({ ...PROTOCOL, status: 'approved', resolved_at: '2026-11-08T10:00:00Z', requester_comment: 'Renouvellement du serveur de paiement',
      approvals: [vote({ username: 'bob', action: 'approve', comment: null, timestamp: '2026-11-08T10:00:00Z' })],
      request_summary: { ...PROTOCOL.request_summary, identity: '', serial_number: '1234', certificate_id: 9 } })
    expect(container.querySelector('dl.props')).toBeNull()
    const rows = (term) => screen.getAllByText(term, { selector: 'dt' }).map((dt) => dt.closest('.row'))
    const [state] = rows('État')
    expect(state.querySelector('dd.v .badge.good')).toHaveTextContent('Approuvée')
    expect(rows('Décision')[0].querySelector('dd.v .badge.good')).toHaveTextContent('Approuvée')
    // The request's reason a sentence on its own row, the decision without one in grey
    const [asked, decided] = rows('Motif')
    expect(asked).toHaveClass('long')
    expect(decided.querySelector('dd.absent')).toHaveTextContent('Aucun')
    expect(rows('Identité du protocole')[0].querySelector('dd.absent')).toHaveTextContent('—')
    expect(rows('Sujet')[0]).not.toHaveClass('long')
    // The serial as the certificate shows it, copied whole
    const [serial] = rows('Numéro de série')
    expect(serial.querySelector('.code-value.hex')).toHaveTextContent('04:D2')
    fireEvent.click(within(serial).getByRole('button', { name: /Numéro de série/ }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('04:D2'))
  })

  it('lists the log, newest first', () => {
    // The server's own times: the vote a few milliseconds after the request
    show({ ...PROTOCOL, created_at: ASKED.created_at, approvals: [vote({ username: 'alice', comment: 'ok' })] }, 'log')
    const items = screen.getAllByRole('listitem').map((li) => li.querySelector('strong').textContent)
    expect(items).toEqual(['Demande approuvée', 'Demande déposée'])
    // The detail under the label, who and when on the right, as the mockup's journal
    const [approved, submitted] = screen.getAllByRole('listitem')
    expect(approved).toHaveTextContent('ok')
    expect(approved.querySelector(':scope > .rl-meta')).toHaveTextContent(/^alice · /)
    expect(submitted).toHaveTextContent('Enrôlement EST : device.example.')
  })

  it('offers no decision without write:approvals', () => {
    stable.canWrite = false
    show(PROTOCOL)
    expect(screen.queryByRole('button', { name: /Approuver/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Refuser/ })).toBeNull()
  })

  it('offers only the decisions the server would take from this user, and says why', () => {
    const { unmount } = show({ ...PROTOCOL, decision_rights: { approve: 'own_request', reject: null } })
    expect(screen.queryByRole('button', { name: /^Approuver/ })).toBeNull()
    expect(screen.getByRole('button', { name: /^Refuser/ })).toBeInTheDocument()
    expect(screen.getByText(/ne pouvez pas approuver votre propre demande/)).toBeInTheDocument()
    unmount()
    for (const code of ['unreadable', 'not_in_group', 'already_voted', 'no_permission', 'not_in_scope']) {
      // every refusal the server may give has its sentence, never the bare key
      expect(frI18n.t(`approvals.work.cannot.${code}`), code).not.toBe(`approvals.work.cannot.${code}`)
      const view = show({ ...PROTOCOL, decision_rights: { approve: code, reject: code } })
      expect(screen.queryByRole('button', { name: /^Approuver/ })).toBeNull()
      expect(screen.queryByRole('button', { name: /^Refuser/ })).toBeNull()
      expect(screen.getByText(frI18n.t(`approvals.work.cannot.${code}`))).toBeInTheDocument()
      view.unmount()
    }
    show({ ...PROTOCOL, decision_rights: { approve: null, reject: null } })
    expect(screen.getByRole('button', { name: /^Approuver/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Refuser/ })).toBeInTheDocument()
  })

  it('asks the page for a decision from its heading, and offers none once the deadline passed', () => {
    const onDecide = vi.fn()
    const { unmount } = show(PROTOCOL, 'request', { onDecide })
    fireEvent.click(screen.getByRole('button', { name: 'Approuver Enrôlement EST : device.example' }))
    fireEvent.click(screen.getByRole('button', { name: 'Refuser Enrôlement EST : device.example' }))
    expect(onDecide.mock.calls).toEqual([['approve'], ['reject']])
    unmount()
    show({ ...PROTOCOL, expires_at: new Date(Date.now() - 60000).toISOString() })
    expect(screen.getAllByText('Expirée').length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: /^Approuver/ })).toBeNull()
    expect(screen.queryByText('À traiter avant', { selector: 'dt' })).toBeNull()
  })

  it('tells an approver limited to other CAs why, without the buttons', () => {
    stable.canWrite = false
    stable.scoped = true
    show({ ...PROTOCOL, request_summary: { ...PROTOCOL.request_summary, ca_id: 4 }, decision_rights: { approve: 'not_in_scope', reject: 'not_in_scope' } })
    expect(document.querySelector('[data-refusal="not_in_scope"]')).toBeInTheDocument()
    expect(document.querySelector('[data-decision]')).toBeNull()
  })

  it('adds no reason for an account without write:approvals anywhere', () => {
    stable.canWrite = false
    stable.scoped = true
    stable.approvesSomewhere = false
    show({ ...PROTOCOL, decision_rights: { approve: 'no_permission', reject: 'no_permission' } })
    expect(document.querySelector('[data-refusal]')).toBeNull()
  })
})

describe('the revocation of a renewed certificate', () => {
  it('names the previous versions that fall with it, those of the second certificate too', () => {
    const version = (serial) => ({ serial_number: serial, valid_to: '2030-01-01T00:00:00Z' })
    show({ ...PROTOCOL, request_type: 'revocation', request_summary: { cn: 'a.test', previous_certificates: [version('26')],
      related_certificate: { names: ['CN:b.test'], trigger_names: [], previous_certificates: [version('27')] } } })
    const told = screen.getByTestId('approval-previous-versions')
    expect(told).toHaveTextContent('1A')
    expect(told).toHaveTextContent('1B')
  })

  it('says nothing when there is none', () => {
    show({ ...PROTOCOL, request_type: 'revocation', request_summary: { cn: 'a.test', previous_certificates: [] } })
    expect(screen.queryByTestId('approval-previous-versions')).toBeNull()
  })
})

describe('the revocation of a CA', () => {
  const certificate = { kind: 'cross', serial_number: '17', issuer: 'CN=Root B', valid_to: '2030-01-01T00:00:00Z', action: 'revoke' }

  it('names the other certificates of its key revoked with it, and those left valid', () => {
    show({ ...PROTOCOL, request_type: 'ca_revocation', request_summary: {
      cn: 'Sub', target_ca_id: 4, reason: 'keyCompromise', others_only: true,
      other_certificates: [{ ...certificate, fingerprint_sha256: 'a' }],
      certificates_left: [{ ...certificate, fingerprint_sha256: 'b', issuer: 'CN=Outside', action: 'at_issuer' }],
    } })
    expect(screen.getByTestId('otherCertificates')).toHaveTextContent('Root B')
    expect(screen.getByTestId('certificatesLeft')).toHaveTextContent('Outside')
    expect(screen.getByTestId('approval-others-only')).toBeInTheDocument()
  })
})

describe('a CA certificate signed by a CA of the instance', () => {
  const CA_TERMS = { ...LEAF, kind: 'ca', cert_type: 'intermediate_ca', path_length: 0, extended_key_usage: [], key_usage: ['keyCertSign', 'cRLSign'] }

  it('says where the key of a CA to create is', () => {
    show(withTerms(CA_TERMS, { request_type: 'ca_creation' }, { key_origin: 'hsm', hsm: { provider: 'Vault', key: 'plant' }, description: 'Plant' }))
    expect(screen.getByTestId('issued-terms')).toHaveTextContent('Vault')
    expect(screen.getByTestId('issued-terms')).toHaveTextContent('plant')
    expect(screen.getByText('Plant')).toBeInTheDocument()
  })

  it('shows the fingerprint of the key a cross-certificate certifies, and says when it is not in UCM', () => {
    const cross = (key_origin) => withTerms({ ...CA_TERMS, public_key: 'ab12' }, { request_type: 'cross_signing' }, { key_origin, target_ca_id: 4, ca_id: 1 })
    const { unmount } = show(cross('outside'))
    expect(screen.getByTestId('issued-terms')).toHaveTextContent('ab12')
    expect(screen.getByTestId('terms-ca')).toHaveTextContent('n’est pas détenue dans UCM')
    unmount()
    show(cross('here'))
    expect(screen.getByTestId('terms-ca')).not.toHaveTextContent('n’est pas détenue dans UCM')
    expect(screen.getByRole('button', { name: '#4' })).toBeInTheDocument()
  })
})

describe('the votes and the ends of a request', () => {
  it('does not count an approval whose author may no longer vote, and says why', () => {
    const held = { ...PROTOCOL, required_approvals: 2, approvals: [vote({ action: 'approve', void: 'account_disabled' })] }
    api.getById.mockResolvedValue({ data: held })
    const { unmount } = show(held)
    expect(screen.getByText(/^0 /)).toBeInTheDocument()
    unmount()
    show(held, 'log')
    expect(screen.getByText('Approbation qui ne compte plus')).toBeInTheDocument()
    expect(screen.getByText('Le compte a été désactivé après cette approbation.')).toBeInTheDocument()
  })

  it('tells once, with its reason, a request cancelled with its account', () => {
    show({ ...PROTOCOL, status: 'cancelled', resolved_at: '2026-12-01T00:00:00Z',
      approvals: [vote({ action: 'cancel', username: 'admin', comment: 'The account that made this request was deleted' })] }, 'log')
    expect(document.querySelectorAll('.record-row, .rl-row, li')).toHaveLength(2)
    expect(screen.getByText('The account that made this request was deleted')).toBeInTheDocument()
  })

  it('names a certificate deleted since, without a link', () => {
    show({ ...PROTOCOL, status: 'approved', certificate_id: null, deleted_certificate: { serial_number: '255', name: 'www' } })
    expect(screen.getByText(/Supprimé depuis \(numéro de série FF\)/i)).toBeInTheDocument()
  })
})
