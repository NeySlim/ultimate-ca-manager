/**
 * The list of certificates and the tag of their CA (#499): a filter beside the authority one, offered
 * only while a CA carries a tag, kept in the URL as `tag` and sent to the server as ca_tag.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, cleanup } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'

const stable = vi.hoisted(() => ({
  i18n: {
    t: (key, opts) => {
      if (!opts || typeof opts !== 'object') return key
      const vals = ['n', 'count', 'start', 'end', 'label', 'value', 'query', 'page', 'name', 'action', 'algo', 'bits', 'px'].filter((k) => opts[k] !== undefined).map((k) => opts[k])
      return vals.length ? `${key}:${vals.join('/')}` : key
    },
    i18n: { language: 'en', changeLanguage: () => {}, on: () => {}, off: () => {} },
  },
  notify: {
    showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(),
    showConfirm: () => Promise.resolve(false), showPrompt: () => Promise.resolve(null),
  },
}))
const state = vi.hoisted(() => ({ mobile: false, write: true, opened: [], activeKey: null, openEntity: null, setup: { visible: false } }))
const svc = vi.hoisted(() => ({ getAll: vi.fn(), getStats: vi.fn(), bulkExport: vi.fn(), cas: vi.fn(), getById: vi.fn() }))

vi.mock('react-i18next', () => ({
  useTranslation: () => stable.i18n,
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../contexts', () => ({
  useNotification: () => stable.notify,
  useMobile: () => ({ isMobile: state.mobile, isDesktop: !state.mobile }),
  useInspector: () => ({
    openEntity: state.openEntity, closeEntity: vi.fn(), closeAll: vi.fn(), setActiveKey: vi.fn(), setEntityData: vi.fn(),
    opened: state.opened, activeKey: state.activeKey, setGeometry: vi.fn(), setCollapsed: vi.fn(),
    height: 278, width: 460, position: 'bottom', collapsed: false,
  }),
}))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: state.mobile }) }))
vi.mock('../../hooks', async () => {
  const actual = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: actual.usePersistedState,
    usePermission: () => ({ canWrite: () => state.write, canDelete: () => state.write, hasPermission: () => state.write, canRead: () => true }),
    useRecentHistory: () => ({ addToHistory: vi.fn(), history: [] }),
    useFavorites: () => ({ favorites: [], toggleFavorite: vi.fn(), isFavorite: () => false }),
    useWebSocket: () => ({ muteToasts: vi.fn(), subscribe: vi.fn(() => vi.fn()), isConnected: false }),
  }
})
vi.mock('../../hooks/useOpenEntity', () => ({ useOpenEntity: () => (...a) => state.openEntity(...a) }))
vi.mock('../../services', () => ({
  certificatesService: {
    getAll: (...a) => svc.getAll(...a), getStats: (...a) => svc.getStats(...a), bulkExport: (...a) => svc.bulkExport(...a),
    export: vi.fn(), getById: (...a) => svc.getById(...a),
  },
  casService: { getAll: (...a) => svc.cas(...a) },
  truststoreService: { addFromCA: vi.fn() },
}))
// The import and issue dialogs are their own subjects: a stand-in says when they open
vi.mock('../../components/SmartImport', () => ({ SmartImportModal: ({ isOpen }) => (isOpen ? <div data-testid="import-open" /> : null) }))
vi.mock('../certificates/IssueCertificateDialog', () => ({ IssueCertificateDialog: ({ open }) => (open ? <div data-testid="issue-open" /> : null) }))
// The first-run state is useSetup's own subject: here it is given, drawn by the real assistant
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => state.setup }))
vi.mock('../certificates/dialogs/ExportDialog', () => ({ ExportDialog: ({ open, entityName }) => (open ? <div data-testid="export-open">{entityName}</div> : null) }))

import CertificatesPage from '../CertificatesPage'

const NOW = new Date('2026-11-08T12:00:00Z')
const at = (days) => new Date(NOW.getTime() + days * 86400000).toISOString()
const BASE = {
  status: 'valid', caref: 'ca-1', issuer: 'CN=Issuing CA 1', source: 'acme', has_private_key: false,
  key_algorithm: 'EC-P256', key_type: 'EC-P256', valid_to: at(200), compliance_grade: 'A', compliance_score: 93, created_at: at(-10),
}
const ROW = { ...BASE, id: 7, cn: 'a.example.com', common_name: 'a.example.com', descr: '' }
const TAGGED = [
  { id: 1, refid: 'ca-1', descr: 'Root CA', effective_tag: 'Prod' },
  { id: 2, refid: 'ca-2', descr: 'Lab CA', parent_id: 1, effective_tag: 'Bench, Paris' },
  { id: 3, refid: 'ca-3', descr: 'Bare CA', effective_tag: null },
]

const Where = () => <output data-testid="where">{useLocation().search}</output>
const mount = async (url = '/certificates', cas = TAGGED) => {
  svc.cas.mockResolvedValue({ data: cas })
  render(<MemoryRouter initialEntries={[url]}><CertificatesPage /><Where /></MemoryRouter>)
  await screen.findAllByText(ROW.cn)
}
const lastParams = () => svc.getAll.mock.calls[svc.getAll.mock.calls.length - 1][0]
const where = () => screen.getByTestId('where').textContent
const filter = () => screen.queryByRole('combobox', { name: 'certificates.filterByCaTag' })
const labels = () => [...filter().querySelectorAll('option')].map((o) => o.textContent)
const pick = (label) => fireEvent.change(filter(), { target: { value: [...filter().querySelectorAll('option')].find((o) => o.textContent === label).value } })
const chip = (value) => screen.queryByText(`table.filterChip:certificates.caTag/${value}`)

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(NOW)
  window.localStorage.clear()
  Object.assign(state, { mobile: false, write: true, opened: [], activeKey: null, openEntity: vi.fn(), setup: { visible: false } })
  for (const fn of Object.values(svc)) fn.mockReset()
  svc.getAll.mockResolvedValue({ data: [ROW], meta: { total: 40 } })
  svc.getStats.mockResolvedValue({ data: { valid: 1, expiring: 0, expired: 0, revoked: 0, total: 1, sources: ['acme'] } })
})
afterEach(() => { vi.useRealTimers() })

describe('CertificatesPage: the tag of the CA (#499)', () => {
  it('is not offered while no CA carries a tag', async () => {
    await mount('/certificates', TAGGED.slice(2))
    expect(filter()).toBeNull()
  })

  it('offers the tags of the CAs listed and none, and asks the server for the one chosen', async () => {
    await mount()
    expect(labels()).toEqual(['certificates.allCaTags', 'Bench, Paris', 'Prod', 'cas.tag.untagged'])
    pick('Bench, Paris')
    await waitFor(() => expect(lastParams().ca_tag).toEqual(['Bench, Paris']))
    expect(where()).toBe('?tag=Bench%2C+Paris')
    expect(chip('Bench, Paris')).toBeInTheDocument()
    pick('cas.tag.untagged')
    await waitFor(() => expect(lastParams().ca_tag).toEqual(['']))
    expect(where()).toBe('?tag=')
    expect(chip('cas.tag.untagged')).toBeInTheDocument()
    pick('certificates.allCaTags')
    await waitFor(() => expect(lastParams()).not.toHaveProperty('ca_tag'))
    expect(where()).toBe('')
  })

  it('goes back to page one, beside the other filters', async () => {
    await mount('/certificates?ca=1&page=2')
    pick('Prod')
    await waitFor(() => expect(lastParams()).toMatchObject({ ca_tag: ['Prod'], ca_id: ['1'], page: 1 }))
  })

  it('reads a link, its case aside, and clears by the chip, with every chip, and with the filters', async () => {
    await mount('/certificates?tag=prod')
    expect(filter().selectedOptions[0].textContent).toBe('Prod')
    fireEvent.click(within(chip('Prod').closest('.filter-chip')).getByRole('button'))
    await waitFor(() => expect(lastParams()).not.toHaveProperty('ca_tag'))
    pick('Prod')
    await waitFor(() => expect(lastParams().ca_tag).toEqual(['Prod']))
    fireEvent.click(screen.getByRole('button', { name: /certificates\.clearSearchAndFilters/ }))
    await waitFor(() => expect(lastParams()).not.toHaveProperty('ca_tag'))
    expect(where()).toBe('')
    cleanup()
    // Two chips: the one button that clears them all
    await mount('/certificates?tag=Prod&tag=&q=a')
    expect(lastParams().ca_tag).toEqual(['Prod', ''])
    fireEvent.click(screen.getByRole('button', { name: 'table.clearFilters' }))
    await waitFor(() => expect(lastParams()).not.toHaveProperty('ca_tag'))
    expect(where()).toBe('?q=a')
  })

  it('keeps the chip of a tag no CA carries any more, so it can be removed', async () => {
    await mount('/certificates?tag=Gone', TAGGED.slice(2))
    expect(filter()).toBeNull()
    expect(chip('Gone')).toBeInTheDocument()
    expect(lastParams().ca_tag).toEqual(['Gone'])
  })

  it('is saved in a preset and applied with it, the untagged ones too', async () => {
    for (const [tag, url] of [['Prod', '?tag=Prod'], ['', '?tag=']]) {
      window.localStorage.clear()
      await mount(`/certificates${url}`)
      fireEvent.click(screen.getByRole('button', { name: 'certificates.filters.title' }))
      const dialog = await screen.findByTestId('filters-dialog')
      fireEvent.change(within(dialog).getByRole('textbox', { name: 'table.presetName' }), { target: { value: 'Mine' } })
      fireEvent.click(within(dialog).getByRole('button', { name: 'table.saveFilters' }))
      pick('certificates.allCaTags')
      await waitFor(() => expect(lastParams()).not.toHaveProperty('ca_tag'))
      fireEvent.click(within(dialog).getByRole('button', { name: 'Mine' }))
      await waitFor(() => expect(lastParams().ca_tag).toEqual([tag]))
      cleanup()
    }
  })

  it('exports every result under the filter, and drops « every result » when it changes', async () => {
    await mount('/certificates?tag=Prod')
    fireEvent.click(screen.getByRole('checkbox', { name: /table\.selectPage|certificates\.selectPage|selectAll/i }))
    fireEvent.click(await screen.findByRole('button', { name: /certificates\.selectAllResults/ }))
    expect(screen.getByText(/certificates\.allResultsSelected/)).toBeInTheDocument()
    pick('Bench, Paris')
    await waitFor(() => expect(screen.queryByText(/certificates\.allResultsSelected/)).toBeNull())
    svc.bulkExport.mockResolvedValue(null)
    svc.getAll.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'certificates.exportList' }))
    fireEvent.click(document.querySelector('dialog .modal-actions .btn.primary'))
    await waitFor(() => expect(svc.getAll).toHaveBeenCalled())
    expect(svc.getAll.mock.calls[0][0]).toMatchObject({ ca_tag: ['Bench, Paris'], per_page: 100 })
  })
})
