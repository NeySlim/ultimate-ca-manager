/**
 * The selection bar of the certificates list (#486): Renew, Revoke and Delete beside Compare and Export,
 * each shown on the right its route asks (write:certificates, delete:certificates, held on any CA: the
 * routes are ca_scoped), off while « every result » is selected, the same confirmation and report as
 * Operations, then the list read again and the selection gone.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => (opts && typeof opts.count === 'number' ? `${key}:${opts.count}` : key),
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
}))
const m = vi.hoisted(() => ({
  auth: {}, certs: [], total: 0, getAll: vi.fn(), bulkDelete: vi.fn(), bulkRevoke: vi.fn(), bulkRenew: vi.fn(), getById: vi.fn(),
  showSuccess: vi.fn(), showError: vi.fn(), showWarning: vi.fn(), showInfo: vi.fn(), openEntity: vi.fn(),
}))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ children }) => children,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => ({
    showSuccess: m.showSuccess, showError: m.showError, showInfo: m.showInfo, showWarning: m.showWarning,
    showConfirm: () => Promise.resolve(false), showPrompt: () => Promise.resolve(null),
  }),
  useMobile: () => ({ isMobile: false, isTablet: false, sidebarOpen: true, setSidebarOpen: vi.fn() }),
  useInspector: () => ({ openEntity: m.openEntity, closeWindow: vi.fn(), windows: [], opened: [], prefs: { sameWindow: true, closeOnNav: true }, updatePrefs: vi.fn() }),
}))
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => m.auth }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => ({ visible: false }) }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  const permission = await vi.importActual('../../hooks/usePermission')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: permission.usePermission,
    useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
    useFavorites: () => ({ favorites: [], toggleFavorite: vi.fn(), isFavorite: () => false }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})
vi.mock('../../services', () => ({
  certificatesService: {
    getAll: (...a) => m.getAll(...a),
    peekAll: () => undefined, peekStats: () => undefined,
    getStats: () => Promise.resolve({ data: { valid: m.certs.length, expiring: 0, expired: 0, revoked: 0, total: m.total || m.certs.length } }),
    bulkDelete: (...a) => m.bulkDelete(...a), bulkRevoke: (...a) => m.bulkRevoke(...a), bulkRenew: (...a) => m.bulkRenew(...a),
    getById: (...a) => m.getById(...a),
  },
  casService: { getAll: () => Promise.resolve({ data: [{ id: 3, refid: 'r3', descr: 'CA 3' }] }), peekAll: () => undefined },
  truststoreService: {},
}))
vi.mock('../certificates/inspector/CertificateInspector', () => ({ CertificateInspector: () => null }))
vi.mock('../../components/SmartImport', () => ({ SmartImportModal: () => null }))

import CertificatesPage from '../CertificatesPage'

const CERT = (id) => ({ id, common_name: `c${id}.example.com`, cn: `c${id}.example.com`, caref: 'r3', status: 'valid', valid_to: '2030-01-01T00:00:00Z' })
const ADMIN = { permissions: ['*'], caScopes: {} }
const OPERATOR = { permissions: ['read:certificates', 'write:certificates', 'read:cas', 'write:cas'], caScopes: {} }
const AUDITOR = { permissions: ['read:certificates', 'read:cas'], caScopes: {} }

const page = async () => {
  render(<MemoryRouter initialEntries={['/certificates']}><CertificatesPage /></MemoryRouter>)
  await screen.findByText('c1.example.com')
}
const tick = (...ids) => ids.forEach((id) => fireEvent.click(document.querySelector(`input[data-select="${id}"]`)))
const bar = () => screen.getByRole('group', { name: 'table.selection' })
const barButton = (name) => within(bar()).queryByRole('button', { name })
const dialogOf = async (text) => (await screen.findByText(text)).closest('dialog')

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  m.certs = [CERT(1), CERT(2)]
  m.total = 0
  m.getAll.mockImplementation(() => Promise.resolve({ data: m.certs, meta: { total: m.total || m.certs.length } }))
})

describe('the actions of the selection bar by right', () => {
  it('admin: Renew, Revoke and Delete', async () => {
    m.auth = ADMIN
    await page()
    tick(1)
    expect(barButton('common.renew')).not.toBeNull()
    expect(barButton('common.revoke')).not.toBeNull()
    expect(barButton('common.delete')).not.toBeNull()
  })

  it('operator: Renew and Revoke, which the API grants it, not Delete', async () => {
    m.auth = OPERATOR
    await page()
    tick(1)
    expect(barButton('common.renew')).not.toBeNull()
    expect(barButton('common.revoke')).not.toBeNull()
    expect(barButton('common.delete')).toBeNull()
  })

  it('read only: Compare and Export, no change', async () => {
    m.auth = AUDITOR
    await page()
    tick(1)
    expect(barButton('certificates.exportSelection')).not.toBeNull()
    expect(barButton('common.renew')).toBeNull()
    expect(barButton('common.revoke')).toBeNull()
    expect(barButton('common.delete')).toBeNull()
  })

  it('a right held on some CAs only shows the action too (#464)', async () => {
    m.auth = { permissions: ['read:certificates'], caScopes: { 'delete:certificates': [3], 'write:certificates': [3] } }
    await page()
    tick(1)
    expect(barButton('common.delete')).not.toBeNull()
    expect(barButton('common.revoke')).not.toBeNull()
  })
})

describe('every result of the query selected', () => {
  it('turns off Renew, Revoke and Delete with the reason, the export staying', async () => {
    m.auth = ADMIN
    m.certs = Array.from({ length: 12 }, (_, i) => CERT(i + 1))
    m.total = 30
    await page()
    fireEvent.click(document.getElementById('select-all'))
    fireEvent.click(await screen.findByRole('button', { name: 'certificates.selectAllResults:30' }))
    for (const name of ['common.renew', 'common.revoke', 'common.delete']) {
      expect(barButton(name)).toBeDisabled()
      expect(barButton(name)).toHaveAttribute('title', 'certificates.bulkTickedOnly')
    }
    expect(barButton('certificates.exportSelection')).not.toBeDisabled()
    // Back to the page's rows: the actions come back
    fireEvent.click(screen.getByRole('button', { name: 'certificates.keepPageOnly' }))
    expect(barButton('common.delete')).not.toBeDisabled()
  })
})

describe('the bulk routes and the report', () => {
  beforeEach(() => { m.auth = ADMIN })

  it('deletes the ticked rows, reports each refusal with its reason, reloads and empties the selection', async () => {
    m.bulkDelete.mockResolvedValue({ data: { success: [1], failed: [{ id: 2, error: 'Cannot delete a valid certificate: revoke it first' }] } })
    m.certs = [{ ...CERT(1), status: 'revoked', revoked: true }, CERT(2), CERT(3)]
    await page()
    tick(1, 2)
    fireEvent.click(barButton('common.delete'))
    const confirm = await dialogOf('bulk.ask.delete.certificates:2')
    expect(within(confirm).getByTestId('bulk-confirm-items')).toHaveTextContent('c1.example.com')
    expect(within(confirm).getByTestId('bulk-confirm-items')).toHaveTextContent('c2.example.com')
    const reads = m.getAll.mock.calls.length
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.delete' }))
    await waitFor(() => expect(m.bulkDelete).toHaveBeenCalledWith([1, 2]))
    const report = await dialogOf('bulk.reportTitle')
    const refused = report.querySelector('[data-refused="2"]')
    expect(refused).toHaveTextContent('c2.example.com')
    expect(refused).toHaveTextContent('Cannot delete a valid certificate: revoke it first')
    // The database id means nothing to the reader: not shown
    expect(refused).not.toHaveTextContent('#2')
    expect(report.querySelector('[data-refused="1"]')).toBeNull()
    await waitFor(() => expect(m.getAll.mock.calls.length).toBeGreaterThan(reads))
    expect(screen.queryByRole('group', { name: 'table.selection' })).toBeNull()
  })

  it('says how many are still valid and offers to revoke those first', async () => {
    m.certs = [CERT(1), { ...CERT(2), status: 'expired' }, CERT(3)]
    await page()
    tick(1, 2, 3)
    fireEvent.click(barButton('common.delete'))
    const confirm = await dialogOf('bulk.ask.delete.certificates:3')
    expect(confirm).toHaveTextContent('bulk.stillValid:2')
    fireEvent.click(within(confirm).getByRole('button', { name: 'bulk.revokeFirst' }))
    const revoke = await dialogOf('bulk.ask.revoke.certificates:2')
    expect(within(revoke).getByTestId('bulk-confirm-items')).not.toHaveTextContent('c2.example.com')
    expect(m.bulkDelete).not.toHaveBeenCalled()
  })

  it('offers no deletion the server would refuse in full, and all of it when one could go', async () => {
    const remove = (dialog) => within(dialog).getByRole('button', { name: 'common.delete' })
    m.certs = [CERT(1), CERT(2), { ...CERT(3), revocation_published: false }]
    await page()
    tick(1, 2)
    fireEvent.click(barButton('common.delete'))
    const all = await dialogOf('bulk.ask.delete.certificates:2')
    expect(remove(all)).toBeDisabled()
    expect(within(all).getByRole('button', { name: 'bulk.revokeFirst' })).toBeEnabled()
    fireEvent.click(within(all).getByRole('button', { name: 'common.cancel' }))
    // No CRL would list the third: it is deleted as it is, and not counted among the refused
    tick(3)
    fireEvent.click(barButton('common.delete'))
    const some = await dialogOf('bulk.ask.delete.certificates:3')
    expect(some).toHaveTextContent('bulk.stillValid:2')
    expect(remove(some)).toBeEnabled()
  })

  it('tells apart two refusals of the same name by a link that opens each', async () => {
    const same = { common_name: 'same.example.com', cn: 'same.example.com' }
    m.certs = [{ ...CERT(1), ...same, status: 'expired' }, { ...CERT(2), ...same }, CERT(3)]
    m.bulkDelete.mockResolvedValue({ data: { success: [], failed: [{ id: 1, error: 'no' }, { id: 2, error: 'no' }, { id: 3, error: 'no' }] } })
    render(<MemoryRouter initialEntries={['/certificates']}><CertificatesPage /></MemoryRouter>)
    await screen.findByText('c3.example.com')
    tick(1, 2, 3)
    fireEvent.click(barButton('common.delete'))
    const confirm = await dialogOf('bulk.ask.delete.certificates:3')
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.delete' }))
    const report = await dialogOf('bulk.reportTitle')
    expect(report).not.toHaveTextContent('#')
    const links = within(report).getAllByRole('button', { name: 'same.example.com' })
    expect(links).toHaveLength(2)
    expect(within(report.querySelector('[data-refused="3"]')).queryByRole('button')).toBeNull()
    fireEvent.click(links[1])
    expect(m.openEntity).toHaveBeenCalledWith('certificate', 2)
  })

  it('tells the dock which certificates it changed', async () => {
    const seen = []
    const listen = (e) => seen.push(e.detail)
    window.addEventListener('ucm:data-changed', listen)
    m.bulkRevoke.mockResolvedValue({ data: { success: [2], failed: [{ id: 1, error: 'Already revoked' }] } })
    await page()
    tick(1, 2)
    fireEvent.click(barButton('common.revoke'))
    const dialog = await screen.findByTestId('revoke-dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'revocation.confirm' }))
    await waitFor(() => expect(seen).toContainEqual({ type: 'certificate', action: 'revoke', ids: [2] }))
    window.removeEventListener('ucm:data-changed', listen)
  })

  it('revokes with the RFC 5280 reason chosen', async () => {
    m.bulkRevoke.mockResolvedValue({ data: { success: [1, 2], failed: [] } })
    await page()
    tick(1, 2)
    fireEvent.click(barButton('common.revoke'))
    const dialog = await screen.findByTestId('revoke-dialog')
    // The irreversible action names what it revokes, as Renew and Delete do
    expect(within(dialog).getByTestId('bulk-confirm-items')).toHaveTextContent('c1.example.com')
    expect(within(dialog).getByTestId('bulk-confirm-items')).toHaveTextContent('c2.example.com')
    fireEvent.change(within(dialog).getByRole('combobox'), { target: { value: 'keyCompromise' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'revocation.confirm' }))
    await waitFor(() => expect(m.bulkRevoke).toHaveBeenCalledWith([1, 2], 'keyCompromise', expect.objectContaining({ relatedOf: expect.any(Function) })))
    expect(m.bulkRevoke.mock.calls[0][2]).not.toHaveProperty('revokeRelated')
    await waitFor(() => expect(m.showSuccess).toHaveBeenCalledWith('operations.bulkSuccess:2'))
    expect(screen.queryByText('bulk.reportTitle')).toBeNull()
  })

  it('names eight certificates to revoke, then counts the rest', async () => {
    m.certs = Array.from({ length: 10 }, (_, i) => CERT(i + 1))
    await page()
    m.certs.forEach((c) => tick(c.id))
    fireEvent.click(barButton('common.revoke'))
    const items = within(await screen.findByTestId('revoke-dialog')).getByTestId('bulk-confirm-items')
    expect(items.querySelectorAll('li')).toHaveLength(9)
    expect(items).toHaveTextContent('c8.example.com')
    expect(items).not.toHaveTextContent('c9.example.com')
    expect(items).toHaveTextContent('bulk.andMore:2')
  })

  it('asks about the other member of a hybrid pair, as Operations', async () => {
    m.certs = [{ ...CERT(1), related_certificate_id: 2 }, { ...CERT(2), related_certificate_id: 1 }]
    m.bulkRevoke.mockResolvedValue({ data: { success: [1], failed: [] } })
    await page()
    tick(1)
    fireEvent.click(barButton('common.revoke'))
    const dialog = await screen.findByTestId('revoke-dialog')
    const box = within(dialog).getByLabelText('revocation.revokeRelatedBulk')
    expect(box).toBeChecked()
    fireEvent.click(box)
    fireEvent.click(within(dialog).getByRole('button', { name: 'revocation.confirm' }))
    await waitFor(() => expect(m.bulkRevoke).toHaveBeenCalled())
    const [ids, , options] = m.bulkRevoke.mock.calls[0]
    expect(ids).toEqual([1])
    expect(options.revokeRelated).toBe(false)
    expect(options.relatedOf(1)).toBe(2)
  })

  it('renews the ticked rows and reports a refusal', async () => {
    m.bulkRenew.mockResolvedValue({ data: { success: [2], failed: [{ id: 1, error: 'Renewal failed' }] } })
    await page()
    tick(1, 2)
    fireEvent.click(barButton('common.renew'))
    const confirm = await dialogOf('bulk.ask.renew.certificates:2')
    fireEvent.click(within(confirm).getByRole('button', { name: 'common.renew' }))
    await waitFor(() => expect(m.bulkRenew).toHaveBeenCalledWith([1, 2], expect.anything()))
    const report = await dialogOf('bulk.reportTitle')
    expect(report.querySelector('[data-refused="1"]')).toHaveTextContent('Renewal failed')
  })
})
