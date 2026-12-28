/**
 * TSA and EST, each a single service: its state line and its sheet, no list; its configuration in the
 * settings form (draft, save of what changed, reset, rights); nothing configured, the way to it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts === 'object' ? `${key} ${JSON.stringify(opts)}` : key),
    i18n: { language: 'fr', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }))
const perms = vi.hoisted(() => ({ list: ['*'] }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ hasPermission: (p) => perms.list.includes('*') || perms.list.includes(p), canWrite: () => true }),
    useClipboard: () => ({ copy: vi.fn().mockResolvedValue(true) }),
  }
})
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
vi.mock('../../lib/policyAlgorithms', () => ({ useKeyPlatform: () => ({ fips: false, fipsKeys: null }), useFipsMode: () => false }))

const tsa = vi.hoisted(() => ({ getConfig: vi.fn(), updateConfig: vi.fn(), getStats: vi.fn(), getSignerCandidates: vi.fn(), issueSignerCertificate: vi.fn() }))
const est = vi.hoisted(() => ({ getConfig: vi.fn(), updateConfig: vi.fn(), getStats: vi.fn() }))
const cas = vi.hoisted(() => ({ getAll: vi.fn() }))
vi.mock('../../services', () => ({ tsaService: tsa, estService: est, casService: cas }))
// The first-run state is useSetup's own subject: here it is given
const setup = vi.hoisted(() => ({ state: { visible: false } }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => setup.state }))

import { renderAtUrl } from '../../test/dockUrl'
import TSAPage from '../TSAPage'
import ESTPage from '../ESTPage'
import { paletteViews } from '../../navigation/registry'
import './protocolViews'

const CAS = [
  { id: 1, refid: 'ca-1', name: 'Services CA', has_private_key: true },
  { id: 2, refid: 'ca-2', name: 'IoT CA', has_private_key: true },
]

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  perms.list = ['*']
  setup.state = { visible: false }
  cas.getAll.mockResolvedValue({ data: CAS })
  tsa.getConfig.mockResolvedValue({ data: { enabled: true, ca_refid: 'ca-1', ca_id: 1, ca_name: 'Services CA', policy_oid: '1.3.6.1.4.1.55555.1', require_dedicated_cert: true, signer_cert_refid: '', signer: { configured: false } } })
  tsa.updateConfig.mockResolvedValue({})
  tsa.getStats.mockResolvedValue({ data: { total: 5, successful: 4, failed: 1 } })
  tsa.getSignerCandidates.mockResolvedValue({ data: [] })
  est.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 1, ca_name: 'Services CA', validity_days: 90, username: 'estuser', password_set: true, labels: { iot: { ca_refid: 'ca-2', ca_name: 'IoT CA' } } } })
  est.updateConfig.mockResolvedValue({})
  est.getStats.mockResolvedValue({ data: { total: 2, successful: 2, failed: 0 } })
})

const at = (path, Page) => render(<MemoryRouter initialEntries={[path]}><Page /></MemoryRouter>)

const factRow = (term) => {
  const found = [...document.querySelectorAll('dl.kv > div.row')].find((r) => r.querySelector('dt').textContent === term)
  if (!found) throw new Error(`no row ${term}`)
  return found
}

describe('the TSA page', () => {
  it('is one sheet, neither a list nor a filter: its CA and address in the state line, what signs, the policy, the figures', async () => {
    at('/tsa-config', TSAPage)
    const line = await screen.findByRole('region', { name: 'shell.moduleLabel.tsa' })
    expect(within(line).getByRole('link', { name: 'Services CA' })).toHaveAttribute('href', '/cas?item=1')
    expect(line.querySelector('.code-value .val').textContent).toMatch(/\/tsa$/)
    expect(document.querySelector('table, .toolbar, .state-chips, .table-footer')).toBeNull()
    expect(factRow('tsa.columns.policy').querySelector('dd.v .code-value')).toHaveTextContent('1.3.6.1.4.1.55555.1')
    expect(factRow('tsa.columns.digest')).toHaveTextContent('SHA-256, SHA-384, SHA-512')
    expect([factRow('tsa.answered'), factRow('tsa.refused')].map((r) => r.querySelector('dd').textContent)).toEqual(['4', '1'])
    // Strict and no dedicated certificate: nothing signs, the state line says so and leads to the fix
    expect(line).toHaveTextContent('tsa.needsSigner')
    expect(line).not.toHaveTextContent('protocols.status.active')
    expect(within(line).getByRole('link', { name: 'tsa.signerGenerate' })).toHaveAttribute('href', '/tsa-config?tab=config')
    expect(factRow('tsa.signingCert')).toHaveTextContent('common.none')
    expect(document.querySelector('.service-sheet .notice')).toBeNull()
  })

  it('warns while the CA certificate signs, which strict verifiers refuse', async () => {
    tsa.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 1, ca_name: 'Services CA', ca_refid: 'r1', require_dedicated_cert: false, signer: { configured: false } } })
    at('/tsa-config', TSAPage)
    expect(await screen.findByRole('region', { name: 'shell.moduleLabel.tsa' })).toHaveTextContent('protocols.status.active')
    expect(screen.getByRole('alert')).toHaveTextContent('tsa.caSignerWarning')
    expect(factRow('tsa.signingCert')).toHaveTextContent('tsa.signingCertCa')
    expect(factRow('tsa.signingCert')).toHaveClass('long')
  })

  it('opens without what only its settings read', async () => {
    at('/tsa-config', TSAPage)
    await screen.findByRole('region', { name: 'shell.moduleLabel.tsa' })
    expect(tsa.getSignerCandidates).not.toHaveBeenCalled()
    expect(cas.getAll).not.toHaveBeenCalled()
  })

  it('on without a CA nor a certificate to sign: needs a CA, chosen in the settings; a dedicated certificate is enough', async () => {
    tsa.getConfig.mockResolvedValue({ data: { enabled: true, ca_refid: '', signer: { configured: false } } })
    const { unmount } = at('/tsa-config', TSAPage)
    const line = await screen.findByRole('region', { name: 'shell.moduleLabel.tsa' })
    expect(line).toHaveTextContent('protocols.status.needsCa')
    expect(within(line).getByRole('link', { name: 'protocols.status.chooseCa' })).toHaveAttribute('href', '/tsa-config?tab=config')
    unmount()
    tsa.getConfig.mockResolvedValue({ data: { enabled: true, ca_refid: '', signer: { configured: true, subject: 'CN=Signer' } } })
    at('/tsa-config', TSAPage)
    expect(await screen.findByRole('region', { name: 'shell.moduleLabel.tsa' })).toHaveTextContent('protocols.status.active')
  })

  it('keeps a change not saved while the sheet is looked at', async () => {
    at('/tsa-config?tab=config', TSAPage)
    fireEvent.change(await screen.findByRole('textbox', { name: 'tsa.policyOid' }), { target: { value: '1.3.6.1.4.1.55555.2' } })
    fireEvent.click(screen.getByRole('tab', { name: 'protocols.service' }))
    fireEvent.click(screen.getByRole('tab', { name: 'common.settings' }))
    expect(await screen.findByRole('textbox', { name: 'tsa.policyOid' })).toHaveValue('1.3.6.1.4.1.55555.2')
  })

  it('saves only through the form once a field changed, and puts the draft back on reset', async () => {
    at('/tsa-config?tab=config', TSAPage)
    const oid = await screen.findByRole('textbox', { name: 'tsa.policyOid' })
    expect(screen.queryByRole('button', { name: 'common.save' })).toBeNull()
    fireEvent.change(oid, { target: { value: '1.3.6.1.4.1.55555.2' } })
    // In the page head, clear of the fields (#525)
    expect(document.querySelector('.page-head')).toContainElement(document.getElementById('settings-state'))
    expect(document.getElementById('settings-state')).toHaveTextContent('tsa.policyOid')
    fireEvent.click(screen.getByRole('button', { name: 'sectioned.undo' }))
    expect(oid).toHaveValue('1.3.6.1.4.1.55555.1')
    expect(document.getElementById('settings-savebar')).toBeNull()
    fireEvent.change(oid, { target: { value: '1.3.6.1.4.1.55555.2' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(tsa.updateConfig).toHaveBeenCalledWith({ policy_oid: '1.3.6.1.4.1.55555.2' }))
  })

  it('leaves the form read only without write:settings', async () => {
    perms.list = ['read:settings']
    at('/tsa-config?tab=config', TSAPage)
    expect(await screen.findByRole('textbox', { name: 'tsa.policyOid' })).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: 'tsa.enableTsa' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'tsa.signerGenerate' })).toBeDisabled()
  })
})

describe('the EST page', () => {
  it('is one sheet: the authentication the server accepts, the validity, one address per CA label, every operation folded', async () => {
    at('/est-config', ESTPage)
    const line = await screen.findByRole('region', { name: 'common.est' })
    expect(line.querySelector('.code-value .val').textContent).toMatch(/\/\.well-known\/est$/)
    expect(document.querySelector('table, .toolbar, .state-chips, .table-footer')).toBeNull()
    // mTLS or Basic, never both at once (RFC 7030 §3.2.3)
    expect(factRow('est.columns.auth')).toHaveTextContent('est.auth.certOrPassword')
    expect(factRow('iot')).toHaveTextContent('IoT CA')
    expect(factRow('iot').querySelector('.code-value.url .val').getAttribute('title')).toMatch(/\/\.well-known\/est\/iot$/)
    const operations = document.querySelector('details.service-more')
    expect(operations.open).toBe(false)
    const urls = [...operations.querySelectorAll('.code-value.url .val')].map((v) => v.getAttribute('title').replace(/^.*\.well-known/, ''))
    expect(urls).toHaveLength(10)
    expect(urls).toEqual(expect.arrayContaining(['/est/simpleenroll', '/est/iot/simpleenroll', '/est/iot/serverkeygen']))
    expect(cas.getAll).not.toHaveBeenCalled()
  })

  it('says client certificate only when no Basic credentials are saved', async () => {
    est.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 1, labels: {} } })
    at('/est-config', ESTPage)
    await screen.findByRole('region', { name: 'common.est' })
    expect(factRow('est.columns.auth').querySelector('dd')).toHaveTextContent(/^est\.auth\.cert$/)
  })

  it('keeps the saved password unless one is typed, and the labels unless one is changed', async () => {
    at('/est-config?tab=config', ESTPage)
    const validity = await screen.findByRole('textbox', { name: 'est.validityDays' })
    fireEvent.change(validity, { target: { value: '120' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(est.updateConfig).toHaveBeenCalled())
    expect(est.updateConfig.mock.calls[0][0]).toEqual({ validity_days: 120, validity_seconds: null })
    fireEvent.change(screen.getByLabelText('est.password'), { target: { value: 's3cret' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(est.updateConfig).toHaveBeenCalledTimes(2))
    expect(est.updateConfig.mock.calls[1][0]).toEqual({ password: 's3cret' })
  })

  it('sends the labels flat, whole, once one is changed', async () => {
    at('/est-config?tab=config', ESTPage)
    fireEvent.change(await screen.findByDisplayValue('iot'), { target: { value: 'plant' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(est.updateConfig).toHaveBeenCalledWith({ labels: { plant: 'ca-2' } }))
  })

  it('says the names a certificate may request, its own unless "any" is saved, and warns before "any" is saved', async () => {
    const r = renderAtUrl(<ESTPage />, '/est-config')
    await screen.findByRole('region', { name: 'common.est' })
    expect(factRow('est.certificateNames').querySelector('dd')).toHaveTextContent(/^est\.namesOwn$/)
    r.unmount()
    at('/est-config?tab=config', ESTPage)
    const names = await screen.findByRole('combobox', { name: 'est.certificateNames' })
    expect(names).toHaveValue('own')
    expect(names).toHaveAccessibleDescription('est.certificateNamesHelp')
    expect(screen.queryByText('est.namesAnyWarning')).toBeNull()
    fireEvent.change(names, { target: { value: 'any' } })
    expect(screen.getByText('est.namesAnyWarning')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(est.updateConfig).toHaveBeenCalledWith({ certificate_names: 'any' }))
  })

  it('shows on its sheet that any name is accepted', async () => {
    est.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 1, certificate_names: 'any', labels: {} } })
    at('/est-config', ESTPage)
    await screen.findByRole('region', { name: 'common.est' })
    expect(factRow('est.certificateNames').querySelector('dd')).toHaveTextContent(/^est\.namesAny$/)
  })

  it('reads an enrollment in seconds in its unit, sends another unit as validity_seconds only, days with the seconds cleared (#477)', async () => {
    est.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 1, validity_days: 1, validity_seconds: 14400, labels: {} } })
    at('/est-config?tab=config', ESTPage)
    const validity = await screen.findByRole('textbox', { name: 'est.validityDays' })
    const unit = screen.getByRole('combobox', { name: 'common.duration.unit' })
    expect(validity).toHaveValue('4')
    expect(unit).toHaveValue('hours')
    fireEvent.change(validity, { target: { value: '6' } })
    est.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 1, validity_days: 1, validity_seconds: 21600, labels: {} } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(est.updateConfig).toHaveBeenCalled())
    expect(est.updateConfig.mock.calls[0][0]).toMatchObject({ validity_seconds: 21600 })
    expect(est.updateConfig.mock.calls[0][0]).not.toHaveProperty('validity_days')
    fireEvent.change(unit, { target: { value: 'days' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await waitFor(() => expect(est.updateConfig).toHaveBeenCalledTimes(2))
    // The PATCH reads validity_seconds; null clears the hours a same day ceiling would keep
    expect(est.updateConfig.mock.calls[1][0]).toMatchObject({ validity_days: 6, validity_seconds: null })
  })

  it('refuses under 60 seconds without saving', async () => {
    at('/est-config?tab=config', ESTPage)
    const validity = await screen.findByRole('textbox', { name: 'est.validityDays' })
    fireEvent.change(screen.getByRole('combobox', { name: 'common.duration.unit' }), { target: { value: 'seconds' } })
    fireEvent.change(validity, { target: { value: '30' } })
    expect(screen.getByText('common.duration.tooShort')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    await new Promise((r) => setTimeout(r, 20))
    expect(est.updateConfig).not.toHaveBeenCalled()
  })
})

describe('the EST and TSA views', () => {
  it.each([['TSA', TSAPage, '/tsa-config', 'tsa'], ['EST', ESTPage, '/est-config', 'est']])('%s: a tab opens the configuration, kept in the address', async (name, Page, path, id) => {
    const r = renderAtUrl(<Page />, path)
    const list = await screen.findByRole('tablist', { name: 'protocols.view' })
    const tabs = within(list).getAllByRole('tab')
    expect(tabs.map((b) => b.id)).toEqual([`${id}-view-tab-sheet`, `${id}-view-tab-config`])
    fireEvent.click(tabs[1])
    await waitFor(() => expect(r.where()).toBe(`${path}?tab=config`))
    expect(tabs[1]).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByRole('navigation', { name: /protocols\.sectionsOf/ })).toBeInTheDocument()
    expect(paletteViews().filter((v) => v.path.startsWith(`${path}?`)).map((v) => v.path)).toEqual([`${path}?tab=config`])
  })
})

it.each([['TSA', TSAPage, '/tsa-config?item=tsa', 'shell.moduleLabel.tsa'], ['EST', ESTPage, '/est-config?item=iot', 'common.est']])('%s: the former address of its detail shows the sheet', async (_name, Page, path, label) => {
  at(path, Page)
  expect(await screen.findByRole('region', { name: label })).toBeInTheDocument()
})

describe('nothing configured yet (the mockup\'s emptyBlock)', () => {
  const NONE_TSA = { data: { enabled: false, ca_refid: '', policy_oid: '', require_dedicated_cert: true, signer_cert_refid: '', signer: { configured: false } } }
  const NONE_EST = { data: { enabled: false, ca_id: null, validity_days: 365, username: '', password_set: false, labels: {} } }

  it('TSA: says what a service needs and leads to the assistant while its steps remain', async () => {
    tsa.getConfig.mockResolvedValue(NONE_TSA)
    setup.state = { visible: true, complete: false }
    at('/tsa-config', TSAPage)
    const block = await waitFor(() => { const b = document.getElementById('empty-tsa'); expect(b).not.toBeNull(); return b })
    expect(block).toHaveClass('empty', 'empty-hint')
    expect(within(block).getByRole('heading', { level: 3 })).toHaveTextContent('tsa.emptyTitle')
    expect(block.querySelector('p')).toHaveTextContent('tsa.emptyText')
    expect(within(block).getByRole('link', { name: 'shell.setup.open' })).toHaveAttribute('href', '/')
    expect(document.querySelector('.service-sheet, .protocol-status')).toBeNull()
  })

  it('TSA: the steps done, the empty block opens the configuration', async () => {
    tsa.getConfig.mockResolvedValue(NONE_TSA)
    const r = renderAtUrl(<TSAPage />, '/tsa-config')
    const block = await waitFor(() => { const b = document.getElementById('empty-tsa'); expect(b).not.toBeNull(); return b })
    fireEvent.click(within(block).getByRole('button', { name: 'common.configure' }))
    expect(r.where()).toBe('/tsa-config?tab=config')
  })

  it('TSA: a service with its CA set, even off, keeps its sheet and the way to turn it on', async () => {
    tsa.getConfig.mockResolvedValue({ data: { ...NONE_TSA.data, ca_refid: 'ca-1' } })
    at('/tsa-config', TSAPage)
    expect(await screen.findByRole('link', { name: 'protocols.status.turnOn' })).toHaveAttribute('href', '/tsa-config?tab=config')
    expect(document.getElementById('empty-tsa')).toBeNull()
  })

  it('EST: says what an endpoint needs and leads to the assistant while its steps remain', async () => {
    est.getConfig.mockResolvedValue(NONE_EST)
    setup.state = { visible: true, complete: false }
    at('/est-config', ESTPage)
    const block = await waitFor(() => { const b = document.getElementById('empty-est'); expect(b).not.toBeNull(); return b })
    expect(within(block).getByRole('heading', { level: 3 })).toHaveTextContent('est.emptyTitle')
    expect(block.querySelector('p')).toHaveTextContent('est.emptyText')
    expect(within(block).getByRole('link', { name: 'shell.setup.open' })).toBeTruthy()
    expect(document.querySelector('.service-sheet, .protocol-status')).toBeNull()
  })

  it('EST: the steps done, the empty block opens the configuration; a label alone keeps the sheet', async () => {
    est.getConfig.mockResolvedValue(NONE_EST)
    const r = renderAtUrl(<ESTPage />, '/est-config')
    const block = await waitFor(() => { const b = document.getElementById('empty-est'); expect(b).not.toBeNull(); return b })
    fireEvent.click(within(block).getByRole('button', { name: 'common.configure' }))
    expect(r.where()).toBe('/est-config?tab=config')
    r.unmount()
    est.getConfig.mockResolvedValue({ data: { ...NONE_EST.data, labels: { iot: { ca_refid: 'ca-2' } } } })
    at('/est-config', ESTPage)
    await screen.findByRole('region', { name: 'common.est' })
    expect(factRow('iot')).toBeInTheDocument()
    expect(document.getElementById('empty-est')).toBeNull()
  })
})
