/**
 * The list of certificates and the CA/Browser Forum validation type (#477): a text mark after the
 * name (never a row colour), and a filter of the toolbar sent to the server as validation_type.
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
const OV = { ...BASE, id: 7, cn: 'ov.example.com', common_name: 'ov.example.com', descr: '', validation_type: 'ov' }
const PLAIN = { ...BASE, id: 8, cn: 'plain.example.com', common_name: 'plain.example.com', descr: '', validation_type: null }

const Where = () => <output data-testid="where">{useLocation().search}</output>
const mount = async (url = '/certificates', rows = [OV, PLAIN]) => {
  svc.getAll.mockResolvedValue({ data: rows, meta: { total: rows.length } })
  render(<MemoryRouter initialEntries={[url]}><CertificatesPage /><Where /></MemoryRouter>)
  await screen.findAllByText(rows[0].cn)
}
const lastParams = () => svc.getAll.mock.calls[svc.getAll.mock.calls.length - 1][0]
const where = () => screen.getByTestId('where').textContent
const row = (cn) => screen.getByRole('row', { name: new RegExp(cn.replace(/\./g, '\\.')) })
const filter = () => screen.getByRole('combobox', { name: 'certificates.filterByValidation' })

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(NOW)
  window.localStorage.clear()
  Object.assign(state, { mobile: false, write: true, opened: [], activeKey: null, openEntity: vi.fn(), setup: { visible: false } })
  svc.getAll.mockReset()
  svc.getStats.mockReset()
  svc.getStats.mockResolvedValue({ data: { valid: 2, expiring: 0, expired: 0, revoked: 0, total: 2, sources: ['acme'] } })
  svc.cas.mockReset()
  svc.cas.mockResolvedValue({ data: [{ id: 1, refid: 'ca-1', descr: 'Root CA' }] })
})
afterEach(() => { vi.useRealTimers() })

describe('CertificatesPage: the validation type (#477)', () => {
  it('marks the type after the name, as text with its name and OID in the tooltip', async () => {
    await mount()
    const mark = within(row('ov.example.com')).getByTestId('validation-type-badge')
    expect(mark.firstChild.textContent).toBe('templates.validation.short.ov')
    expect(mark.getAttribute('title')).toBe('certificates.validationTypeHint:templates.validation.types.ov')
    expect(within(row('plain.example.com')).queryByTestId('validation-type-badge')).toBeNull()
    // The state keeps the row's colour: no class or attribute of the type on the row itself
    expect(row('ov.example.com').className).not.toMatch(/\b(dv|ov|iv|ev)\b/)
  })

  it('offers every type and none, and asks the server for the one chosen', async () => {
    await mount()
    expect([...filter().querySelectorAll('option')].map((o) => o.value)).toEqual(['', 'dv', 'ov', 'iv', 'ev', 'none'])
    fireEvent.change(filter(), { target: { value: 'dv' } })
    await waitFor(() => expect(lastParams().validation_type).toEqual(['dv']))
    expect(where()).toBe('?validation=dv')
    fireEvent.change(filter(), { target: { value: 'none' } })
    await waitFor(() => expect(lastParams().validation_type).toEqual(['none']))
    fireEvent.change(filter(), { target: { value: '' } })
    await waitFor(() => expect(lastParams().validation_type).toBeUndefined())
  })

  it('reads the filter a link carries, drops an unknown value, and clears with the others', async () => {
    await mount('/certificates?validation=ev')
    expect(lastParams().validation_type).toEqual(['ev'])
    expect(filter()).toHaveValue('ev')
    fireEvent.click(screen.getByRole('button', { name: /certificates\.clearSearchAndFilters/ }))
    await waitFor(() => expect(lastParams().validation_type).toBeUndefined())
    cleanup()
    await mount('/certificates?validation=qv')
    expect(lastParams().validation_type).toBeUndefined()
  })

  it('is saved in a preset and applied with it', async () => {
    await mount('/certificates?validation=iv')
    fireEvent.click(screen.getByRole('button', { name: 'certificates.filters.title' }))
    const dialog = await screen.findByTestId('filters-dialog')
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'table.presetName' }), { target: { value: 'IV only' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'table.saveFilters' }))
    expect(JSON.parse(window.localStorage.getItem('ucm-certs-presets'))[0].filters.validation).toEqual(['iv'])
    fireEvent.change(filter(), { target: { value: '' } })
    await waitFor(() => expect(lastParams().validation_type).toBeUndefined())
    fireEvent.click(within(dialog).getByRole('button', { name: 'IV only' }))
    await waitFor(() => expect(lastParams().validation_type).toEqual(['iv']))
  })
})
