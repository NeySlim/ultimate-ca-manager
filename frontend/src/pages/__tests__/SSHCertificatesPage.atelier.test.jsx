/**
 * Certificats SSH as the mockup's ssh module draws it: the state chips carry the server's counts
 * and ask the server for that state, the type filter and the sortable headers reach the server,
 * the dock opens on its overview with the grants and the certificate in further tabs, and the
 * revocation dialog is the mockup's narrow dialog with its danger action.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { pickAction, panelActions } from '../../test/moreActions'
import { MemoryRouter } from 'react-router'

const stable = vi.hoisted(() => ({
  i18n: { t: (k) => k, i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} } },
  notify: { showSuccess: () => {}, showError: () => {}, showInfo: () => {}, showWarning: () => {}, showConfirm: () => Promise.resolve(false) },
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const m = vi.hoisted(() => ({ write: true, mobile: false }))
vi.mock('../../contexts', () => ({ useNotification: () => stable.notify, useMobile: () => ({ isMobile: m.mobile }) }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: m.mobile }) }))
vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks')
  return {
    ...actual,
    usePermission: () => ({ canWrite: () => m.write, canDelete: () => m.write, hasPermission: () => true, canRead: () => true }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})
const getAll = vi.fn()
const getById = vi.fn()
vi.mock('../../services', () => ({
  sshCertificatesService: {
    getAll: (...a) => getAll(...a), getById: (...a) => getById(...a),
    getStats: () => Promise.resolve({ data: { certificates: { valid: 3, expired: 1, revoked: 2, total: 6 } } }),
    generate: vi.fn(), sign: vi.fn(), importCertificate: vi.fn(), revoke: vi.fn(),
  },
  sshCasService: { getAll: () => Promise.resolve({ data: [{ id: 4, name: 'Users CA', descr: 'Users CA', ca_type: 'user' }] }) },
}))

import { apiContract } from '../../test/apiContract'
import { renderAtUrl } from '../../test/dockUrl'
import SSHCertificatesPage from '../SSHCertificatesPage'

// The server's answers (contracts/api/ssh_certificates_*.json): extensions are a {name: value} map
const alice = (answer) => ({ ...answer, id: 1, key_id: 'alice', principals: ['ops', 'dba', 'web'], ca_name: 'Users CA', serial: 7,
  valid_to: '2099-01-01T00:00:00Z', critical_options: { 'force-command': '/bin/true' }, certificate: 'ssh-ed25519-cert-v01 AAAA' })
const ALICE = alice(apiContract('ssh_certificates_list')[0])
const ALICE_DETAIL = alice(apiContract('ssh_certificates_detail'))
const lastParams = () => getAll.mock.calls.at(-1)[0]
const page = () => render(<MemoryRouter><SSHCertificatesPage /></MemoryRouter>)

beforeEach(() => {
  vi.clearAllMocks()
  window.localStorage.clear()
  m.write = true
  m.mobile = false
  getAll.mockResolvedValue({ data: [ALICE], meta: { total: 1 } })
  getById.mockResolvedValue({ data: ALICE_DETAIL })
})

describe('the SSH certificate list', () => {
  it('counts each state from the server and asks the server for the chosen one', async () => {
    page()
    await screen.findByRole('button', { name: 'alice' })
    const chips = await screen.findByRole('group', { name: 'sshCertificates.filterByState' })
    await waitFor(() => expect([...chips.querySelectorAll('.chip-count')].map((c) => c.textContent)).toEqual(['6', '3', '1', '2']))
    fireEvent.click(within(chips).getByRole('button', { name: /sshCertificates\.statusRevoked/ }))
    await waitFor(() => expect(lastParams()).toMatchObject({ status: ['revoked'], page: 1 }))
  })

  it('sends the type and the CA filters, and sorts by the name and the expiry on the server', async () => {
    page()
    await screen.findByRole('button', { name: 'alice' })
    fireEvent.change(screen.getByRole('combobox', { name: 'sshCertificates.certType' }), { target: { value: 'host' } })
    await waitFor(() => expect(lastParams()).toMatchObject({ type: ['host'] }))
    fireEvent.change(await screen.findByRole('combobox', { name: 'sshCertificates.caName' }), { target: { value: '4' } })
    await waitFor(() => expect(lastParams()).toMatchObject({ ca_id: ['4'] }))
    // The nearest expiry first by default: a click reverses it
    expect(lastParams()).toMatchObject({ sort_by: 'valid_to', sort_order: 'asc' })
    fireEvent.click(screen.getByRole('button', { name: 'certificates.expiry' }))
    await waitFor(() => expect(lastParams()).toMatchObject({ sort_by: 'valid_to', sort_order: 'desc' }))
    fireEvent.click(screen.getByRole('button', { name: 'certificates.expiry' }))
    await waitFor(() => expect(lastParams()).toMatchObject({ sort_by: 'valid_to', sort_order: 'asc' }))
  })

  it('reads an expired certificate in red with a warning sign, its chip unmarked, as the X.509 ones', async () => {
    getAll.mockResolvedValue({ data: [{ ...ALICE, valid_to: '2001-01-01T00:00:00Z' }], meta: { total: 1 } })
    page()
    const row = (await screen.findByRole('button', { name: 'alice' })).closest('tr')
    expect(row.querySelector('.badge.bad')).toHaveTextContent('sshCertificates.statusExpired')
    expect(row.querySelector('.badge.warn')).toBeNull()
    const chips = await screen.findByRole('group', { name: 'sshCertificates.filterByState' })
    expect(within(chips).getByRole('button', { name: /sshCertificates\.statusExpired/ }).querySelector('.dot')).toBeNull()
  })

  it('keeps Importer on a phone, in the page actions menu', async () => {
    m.mobile = true
    page()
    await screen.findAllByRole('button', { name: 'alice' })
    fireEvent.click(screen.getByRole('button', { name: 'atelier.pageActions' }))
    const menu = screen.getByTestId('action-menu')
    expect(within(menu).getAllByRole('menuitem').map((b) => b.textContent)).toEqual(['common.import'])
  })

  it('keeps a long principal list whole in its cell and its title, the ellipsis shortening it', async () => {
    page()
    const row = (await screen.findByRole('button', { name: 'alice' })).closest('tr')
    const cell = within(row).getByText('ops, dba, web').closest('td')
    expect(cell).toHaveAttribute('title', 'ops, dba, web')
  })
})

describe('the SSH certificate dock', () => {
  it('opens on the overview, then the grants and the certificate', async () => {
    const { container } = page()
    fireEvent.click(await screen.findByRole('button', { name: 'alice' }))
    await waitFor(() => expect(getById).toHaveBeenCalledWith(1))
    const dock = container.querySelector('aside#inspector')
    expect(within(dock).getAllByRole('tab').map((tab) => tab.textContent))
      .toEqual(['atelier.overview', 'sshCertificates.grants', 'sshCertificates.certificate'])
    fireEvent.click(within(dock).getByRole('tab', { name: 'sshCertificates.grants' }))
    expect(within(dock).getByText('ops, dba, web')).toBeInTheDocument()
    expect(within(dock).getByText('/bin/true')).toBeInTheDocument()
    fireEvent.click(within(dock).getByRole('tab', { name: 'sshCertificates.certificate' }))
    expect(within(dock).getByText('ssh-ed25519-cert-v01 AAAA')).toBeInTheDocument()
  })

  it('revokes from a narrow dialog with a danger action, and offers neither to a reader', async () => {
    const { container, unmount } = page()
    fireEvent.click(await screen.findByRole('button', { name: 'alice' }))
    const dock = await waitFor(() => { const d = container.querySelector('aside#inspector'); expect(d).toBeTruthy(); return d })
    pickAction(dock.querySelector('[data-ssh-cert-menu]'), 'sshCertificates.revokeCertificate')
    const dialog = document.querySelector('dialog')
    expect(dialog).toHaveClass('narrow')
    expect(dialog.querySelector('.modal-actions .btn.danger')).toHaveTextContent('sshCertificates.revokeCertificate')
    unmount()

    m.write = false
    const again = page()
    fireEvent.click(await screen.findByRole('button', { name: 'alice' }))
    await waitFor(() => expect(again.container.querySelector('aside#inspector')).toBeTruthy())
    expect(panelActions(again.container.querySelector('aside#inspector'))).toEqual([])
    expect(screen.queryByRole('button', { name: 'sshCertificates.issueCertificate' })).toBeNull()
  })
})

describe('the SSH certificate dock, deletion', () => {
  it('deletes from the panel\'s « ⋯ » menu, never from a red button beside the revocation', async () => {
    const { container } = page()
    fireEvent.click(await screen.findByRole('button', { name: 'alice' }))
    const dock = await waitFor(() => { const d = container.querySelector('aside#inspector'); expect(d).toBeTruthy(); return d })
    expect(dock.querySelector('#ssh-cert-delete')).toBeNull()
    fireEvent.click(dock.querySelector('[data-ssh-cert-menu]'))
    const menu = await screen.findByTestId('action-menu')
    expect([...menu.querySelectorAll('[data-group="danger"] [role=menuitem]')].map((b) => b.dataset.action)).toEqual(['revoke', 'delete'])
  })
})

describe('the SSH certificate dock in the URL', () => {
  it('reopens the certificate and section of the URL off the list\'s page, and writes the section', async () => {
    getAll.mockResolvedValue({ data: [], meta: { total: 40 } })
    const r = renderAtUrl(<SSHCertificatesPage />, '/ssh/certificates?item=1&section=grants')
    const dock = await r.dock()
    await waitFor(() => expect(within(dock).getByRole('heading', { level: 2 })).toHaveTextContent('alice'))
    expect(within(dock).getByRole('tab', { name: 'sshCertificates.grants' })).toHaveAttribute('aria-selected', 'true')
    expect(getById).toHaveBeenCalledWith(1)
    // The server's map of extensions, named in the grants
    await waitFor(() => expect(within(dock).getByText('sshCertificates.extensions', { selector: 'dt' }).closest('div.row')).toHaveTextContent('permit-pty'))
    fireEvent.click(within(dock).getByRole('tab', { name: 'sshCertificates.certificate' }))
    expect(r.where()).toBe('/ssh/certificates?item=1&section=certificate')
  })
})

describe('the SSH certificate dock in typed rows', () => {
  const FP = 'SHA256:9fT1bW0x3hJp2Lq7Vz8Kc5Nd4Rm6Ys1Ae0Gu2Io3Pk'
  const bob = (answer) => ({ ...answer, id: 2, key_id: 'bob', principals: [], extensions: {}, fingerprint: FP, ca_fingerprint: 'SHA256:caFP', key_type: '' })
  const BOB = bob(ALICE)
  const rowIn = (dock, label) => within(dock).getByText(label, { selector: 'dt' }).closest('div.row')
  let writeText
  beforeEach(() => {
    writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true })
    getAll.mockResolvedValue({ data: [BOB], meta: { total: 1 } })
    getById.mockResolvedValue({ data: bob(ALICE_DETAIL) })
  })
  const openBob = async () => {
    const { container } = page()
    fireEvent.click(await screen.findByRole('button', { name: 'bob' }))
    return waitFor(() => { const d = container.querySelector('aside#inspector'); expect(within(d).getByText('sshCertificates.fingerprint')).toBeTruthy(); return d })
  }

  it('copies the fingerprint whole from its chip, no button left in a value', async () => {
    const dock = await openBob()
    expect(dock.querySelector('dl.props')).toBeNull()
    const fp = rowIn(dock, 'sshCertificates.fingerprint')
    expect(fp.querySelector('dd.v .code-value')).toHaveTextContent(FP)
    // base64, not colon-separated bytes: a wrapping chip, never the one-line digest layout that ran under the copy button
    expect(fp.querySelector('.code-value.hex')).toBeNull()
    fireEvent.click(within(fp).getByRole('button', { name: 'protocols.copyValue' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(FP))
    expect(rowIn(dock, 'sshCertificates.serial').querySelector('dd.v .code-value')).toHaveTextContent('7')
    expect(rowIn(dock, 'sshCertificates.caFingerprint').querySelector('dd.v .code-value')).toHaveTextContent('SHA256:caFP')
    expect(rowIn(dock, 'common.keyType').querySelector('dd.absent')).toHaveTextContent('—')
    expect(dock.querySelectorAll('dd.v button:not(.cp)')).toHaveLength(0)
  })

  it('greys an empty grant and puts a critical option in a chip', async () => {
    const dock = await openBob()
    fireEvent.click(within(dock).getByRole('tab', { name: 'sshCertificates.grants' }))
    expect(rowIn(dock, 'sshCertificates.principals').querySelector('dd.absent')).toHaveTextContent('—')
    expect(rowIn(dock, 'sshCertificates.extensions').querySelector('dd.absent')).toHaveTextContent('—')
    expect(rowIn(dock, 'sshCertificates.extensions')).toHaveClass('long')
    expect(rowIn(dock, 'force-command').querySelector('dd.v .code-value')).toHaveTextContent('/bin/true')
  })
})

describe('deleting an SSH certificate', () => {
  const clickDelete = async () => {
    page()
    const row = (await screen.findByRole('button', { name: 'alice' })).closest('tr')
    pickAction(within(row).getByRole('button', { name: 'inspector.moreActions' }), 'common.delete')
  }

  it('offers to revoke a valid one first, which the server would refuse to delete', async () => {
    const ask = vi.spyOn(stable.notify, 'showConfirm').mockResolvedValue(true)
    await clickDelete()
    expect(await screen.findByRole('heading', { name: 'sshCertificates.revokeCertificate' })).toBeInTheDocument()
    expect(ask).toHaveBeenCalledTimes(1)
    expect(ask).toHaveBeenCalledWith('sshCertificates.deleteNeedsRevoke', expect.anything())
  })

  it('asks the plain question for an expired one', async () => {
    getAll.mockResolvedValue({ data: [{ ...ALICE, status: 'expired' }], meta: { total: 1 } })
    const ask = vi.spyOn(stable.notify, 'showConfirm').mockResolvedValue(false)
    await clickDelete()
    await waitFor(() => expect(ask).toHaveBeenCalledWith('confirmDelete.effect.sshCertificate', expect.anything()))
  })
})

describe('the name of a certificate', () => {
  const host = (over) => ({ ...ALICE, id: 9, cert_type: 'host', key_id: 'web01.example.com@Hosts CA', principals: ['web01.example.com'], ca_name: 'Hosts CA', ...over })
  it.each([
    ['its host alone when the CA set its key ID', {}, 'web01.example.com'],
    ['each of its hosts', { key_id: 'web01.example.com,10.0.0.1@Hosts CA', principals: ['web01.example.com', '10.0.0.1'] }, 'web01.example.com, 10.0.0.1'],
    ['the key ID chosen after the host, whatever follows it', { key_id: 'web01.example.com@blue' }, 'web01.example.com@blue'],
    ['the key ID when the CA is gone', { ca_name: null }, 'web01.example.com@Hosts CA'],
    ['the key ID someone chose', { key_id: 'rack-4' }, 'rack-4'],
    ['the key ID of a user, whatever it holds', { cert_type: 'user', key_id: 'ops@Users CA', principals: ['ops'] }, 'ops@Users CA'],
  ])('is %s', async (_what, over, name) => {
    getAll.mockResolvedValue({ data: [host(over)], meta: { total: 1 } })
    page()
    expect(await screen.findByRole('button', { name })).toBeInTheDocument()
  })
})
