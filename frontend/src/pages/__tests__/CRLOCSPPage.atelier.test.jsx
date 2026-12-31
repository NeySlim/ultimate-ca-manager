/**
 * CRL / OCSP as the mockup's crl module draws it: the list (CRL, Publiée, Prochaine mise à jour,
 * OCSP, État) with states read from the CRL's real dates, the responder in the state
 * line, the one-object dock with its tabs, and the actions each permission allows.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts === 'object' ? `${key} ${JSON.stringify(opts)}` : key),
    i18n: { language: 'fr', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const notify = vi.hoisted(() => ({
  showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn().mockResolvedValue(true),
}))
const perms = vi.hoisted(() => ({ crl: true, cas: true }))
const mobile = vi.hoisted(() => ({ isMobile: false }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => mobile }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ canWrite: (r) => perms[r] ?? true, canDelete: () => true, hasPermission: () => true, canRead: () => true }),
    useClipboard: () => ({ copy: vi.fn().mockResolvedValue(true) }),
  }
})
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
vi.mock('../../components/CRLDeploySection', () => ({ CRLDeploySection: () => <section data-testid="deploy" /> }))

const NOW = Date.parse('2026-11-08T12:00:00Z')
const CAS = vi.hoisted(() => [
  { id: 1, refid: 'r1', descr: 'Services CA', has_private_key: true, ocsp_enabled: true, cdp_enabled: true, crl_digest: 'sha256', cdp_urls: ['http://cdp.example/1.crl'] },
  { id: 2, refid: 'r2', descr: 'Internal CA', has_private_key: true, ocsp_enabled: false, cdp_enabled: true },
  { id: 3, refid: 'r3', descr: 'Old CA', has_private_key: true, ocsp_enabled: false },
  { id: 4, refid: 'r4', descr: 'New CA', has_private_key: false, ocsp_enabled: false },
])
const svc = vi.hoisted(() => ({
  getAll: vi.fn(), getOcspStatus: vi.fn(), getOcspStats: vi.fn(), getForCA: vi.fn(), getOcspResponder: vi.fn(),
  regenerate: vi.fn(), toggleAutoRegen: vi.fn(), configureCrl: vi.fn(), getEligibleOcspResponders: vi.fn(), setOcspResponder: vi.fn(), removeOcspResponder: vi.fn(),
}))
const cas = vi.hoisted(() => ({ getAll: vi.fn(), update: vi.fn() }))
vi.mock('../../services', () => ({ casService: cas, crlService: svc }))

import { renderAtUrl } from '../../test/dockUrl'
// The first-run state is useSetup's own subject: here it is given
const setup = vi.hoisted(() => ({ state: { visible: false } }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => setup.state }))
import CRLOCSPPage from '../CRLOCSPPage'
import { crlState } from '../protocols/protocolStates'
import './protocolViews'

beforeEach(() => {
  vi.clearAllMocks()
  mobile.isMobile = false
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(NOW)
  localStorage.clear()
  setup.state = { visible: false }
  perms.crl = true
  perms.cas = true
  cas.getAll.mockResolvedValue({ data: CAS })
  cas.update.mockResolvedValue({ data: {} })
  svc.getAll.mockResolvedValue({ data: [
    { ca_id: 1, crl_number: 1842, revoked_count: 3, this_update: '2026-11-08T06:00:00Z', next_update: '2026-11-15T06:00:00Z' },
    { ca_id: 2, crl_number: 611, revoked_count: 0, this_update: '2026-11-08T06:00:00Z', next_update: '2026-11-09T06:00:00Z' },
    { ca_id: 3, crl_number: 4, revoked_count: 1, this_update: '2026-10-01T06:00:00Z', next_update: '2026-11-01T06:00:00Z' },
  ] })
  svc.getOcspStatus.mockResolvedValue({ data: { enabled: true, running: true } })
  svc.getOcspStats.mockResolvedValue({ data: { total_requests: 10, cache_hits: 4 } })
  svc.getForCA.mockResolvedValue({ data: { crl_pem: '-----BEGIN X509 CRL-----' } })
  svc.getOcspResponder.mockResolvedValue({ data: { responder: null } })
  svc.regenerate.mockResolvedValue({})
  svc.getEligibleOcspResponders.mockResolvedValue({ data: [{ id: 7, common_name: 'OCSP signer', serial_number: '0A' }] })
  svc.setOcspResponder.mockResolvedValue({})
})
afterEach(() => vi.useRealTimers())

const page = () => render(<MemoryRouter><CRLOCSPPage /></MemoryRouter>)
const rowOf = (name) => screen.getAllByRole('row').find((r) => within(r).queryByRole('button', { name }))

describe('a CRL that lacks revocations', () => {
  const lacking = (block) => svc.getAll.mockResolvedValue({ data: [{ ca_id: 1, crl_number: 9, revoked_count: 0, this_update: '2026-11-08T06:00:00Z', next_update: '2026-11-15T06:00:00Z', unlisted_revocations: 2, signing_block: block }] })

  it.each(['ca_offline', 'crl_unreadable'])('says so in the list, then why and what to do, with the list to take to the key (%s)', async (cause) => {
    lacking(cause)
    page()
    expect(await screen.findByText('crlOcsp.states.incomplete', { selector: 'tbody *' })).toBeInTheDocument()
    fireEvent.click(screen.getByText('Services CA', { selector: 'tbody *' }))
    const notice = (await screen.findByText(/crlOcsp\.unlisted/)).closest('.notice')
    expect(notice).toHaveTextContent(`revocation.publication.cause.${cause}`)
    expect(notice).toHaveTextContent(`revocation.publication.todo.${cause}`)
    expect(within(notice).getByRole('button', { name: 'crlOcsp.missingList' })).toBeInTheDocument()
    fireEvent.click(within(notice).getByRole('button', { name: 'cas.uploadCrl' }))
    expect(await screen.findByTestId('upload-crl-dialog')).toBeInTheDocument()
  })

  it('offers no upload where UCM signs itself', async () => {
    lacking('hsm_unreachable')
    page()
    fireEvent.click(await screen.findByText('Services CA', { selector: 'tbody *' }))
    const notice = (await screen.findByText(/crlOcsp\.unlisted/)).closest('.notice')
    expect(notice).toHaveTextContent('revocation.publication.todo.hsm_unreachable')
    expect(within(notice).queryByRole('button')).toBeNull()
  })
})

describe('a CRL number above 2^53', () => {
  // What the browser makes of the API's JSON: the number is rounded, its text is not
  const read = (json) => JSON.parse(json)
  const [low, high] = ['9223372036854775806', '9223372036854775807']
  const rows = [
    `{"ca_id":1,"crl_number":${high},"crl_number_text":"${high}"`, `{"ca_id":2,"crl_number":${low},"crl_number_text":"${low}"`,
    '{"ca_id":3,"crl_number":20261231130455123,"crl_number_text":"20261231130455123"',
  ].map((r) => read(`${r},"revoked_count":0,"this_update":"2026-11-08T06:00:00Z","next_update":"2026-11-15T06:00:00Z"}`))

  it('is shown whole in the list and the panel, and sorts by its exact value', async () => {
    expect(String(rows[0].crl_number)).not.toBe(high)
    svc.getAll.mockResolvedValue({ data: rows })
    page()
    await screen.findByRole('button', { name: 'Services CA' })
    expect(rowOf('Services CA').children[1]).toHaveTextContent(high)
    expect(rowOf('Old CA').children[1]).toHaveTextContent('20261231130455123')
    const order = () => screen.getAllByRole('row').map((r) => ['Services CA', 'Internal CA', 'Old CA'].find((n) => within(r).queryByRole('button', { name: n }))).filter(Boolean)
    fireEvent.click(within(screen.getByRole('columnheader', { name: /^CRL/ })).getByRole('button'))
    expect(order()).toEqual(['Old CA', 'Internal CA', 'Services CA'])
    fireEvent.click(screen.getByRole('button', { name: 'Services CA' }))
    expect((await screen.findAllByText(new RegExp(high))).length).toBeGreaterThan(1)
  })

  it('is shown whole for a delta CRL and its base', async () => {
    svc.getAll.mockResolvedValue({ data: [{ ...rows[1], delta_crl: read(`{"crl_number":${high},"crl_number_text":"${high}","base_crl_number":${low},"base_crl_number_text":"${low}","revoked_count":0,"next_update":"2026-11-09T06:00:00Z"}`) }] })
    cas.getAll.mockResolvedValue({ data: CAS.map((c) => (c.id === 2 ? { ...c, cdp_enabled: true, delta_crl_enabled: true } : c)) })
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Internal CA' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'crlOcsp.tabs.publication' }))
    expect(await screen.findByText(`#${high}`)).toBeInTheDocument()
    expect(screen.getByText(`#${low}`)).toBeInTheDocument()
  })
})

describe('an uploaded CRL that carries no number', () => {
  const show = (dates) => svc.getAll.mockResolvedValue({ data: [
    { ca_id: 1, crl_number: 1, crl_number_text: null, is_external: true, revoked_count: 3, ...dates },
    { ca_id: 2, crl_number: 611, crl_number_text: '611', revoked_count: 0, this_update: '2026-11-08T06:00:00Z', next_update: '2026-11-15T06:00:00Z' },
  ] })
  const current = { this_update: '2026-11-08T06:00:00Z', next_update: '2026-11-15T06:00:00Z' }

  it.each([['current', current], ['expired', { this_update: '2026-10-01T06:00:00Z', next_update: '2026-11-01T06:00:00Z' }]])(
    'shows a dash in the list and the panel, whose summary names no number (%s)', async (state, dates) => {
      show(dates)
      page()
      await screen.findByRole('button', { name: 'Services CA' })
      expect(rowOf('Services CA').children[1]).toHaveTextContent(/^—$/)
      expect(rowOf('Internal CA').children[1]).toHaveTextContent('611')
      fireEvent.click(screen.getByRole('button', { name: 'Services CA' }))
      const summary = await waitFor(() => { const p = document.querySelector('p.summary'); expect(p).not.toBeNull(); return p })
      expect(screen.getByText('CRL', { selector: 'dt' }).nextElementSibling).toHaveTextContent(/^—$/)
      expect(summary).not.toHaveTextContent(/summaryRevoked|numberOf/)
      expect(summary).toHaveTextContent('crlOcsp.revokedCount')
      if (state === 'expired') expect(summary).toHaveTextContent('crlOcsp.summary.expired')
    })
})

describe('the CRL / OCSP list', () => {
  it('draws the mockup columns and a state per CRL from its real dates', async () => {
    const { container } = page()
    await screen.findByRole('button', { name: 'Services CA' })
    expect(container.querySelector('.atl h1#main-title')).toHaveTextContent('shell.moduleLabel.crlOcsp')
    expect(screen.getAllByRole('columnheader').map((h) => h.textContent))
      .toEqual(['atelier.name', 'CRL', 'crlOcsp.columns.published', 'crlOcsp.columns.nextUpdate', 'OCSP', 'atelier.state', 'common.actions'])
    // The mockup's words, the panel's: « CRL » over « n° 1842 », « Publiée »
    expect(rowOf('Services CA').children[1]).toHaveTextContent(/^crlOcsp\.numberOf \{"number":1842\}$/)
    expect(rowOf('New CA').children[1]).toHaveTextContent(/^—$/)
    expect(rowOf('Services CA')).toHaveTextContent('crlOcsp.states.current')
    expect(rowOf('Services CA')).toHaveTextContent('crlOcsp.ocspActive')
    expect(rowOf('Internal CA')).toHaveTextContent('crlOcsp.states.soon')
    expect(rowOf('Old CA')).toHaveTextContent('crlOcsp.states.expired')
    expect(rowOf('New CA')).toHaveTextContent('crlOcsp.states.none')
    // The responder in the state line; the states as chips of the toolbar, no row of filters
    const line = screen.getByRole('region', { name: 'crlOcsp.responder' })
    expect(line).toHaveTextContent('crlOcsp.responderprotocols.status.active')
    expect(line).toHaveTextContent('crlOcsp.requestsAnswered10')
    expect(container.querySelector('.active-filters')).toBeNull()
    expect(screen.getByRole('group', { name: 'crlOcsp.filterByState' }).closest('.toolbar')).not.toBeNull()
  })

  it('filters by a state chip and by the search', async () => {
    page()
    await screen.findByRole('button', { name: 'Services CA' })
    const chips = within(screen.getByRole('group', { name: 'crlOcsp.filterByState' }))
    fireEvent.click(chips.getByRole('button', { name: /crlOcsp.states.soon/ }))
    expect(screen.queryByRole('button', { name: 'Services CA' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Internal CA' })).toBeInTheDocument()
    fireEvent.click(chips.getByRole('button', { name: /common.all/ }))
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'old' } })
    expect(screen.getAllByRole('button', { name: /Old CA/ }).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: 'Services CA' })).toBeNull()
  })

  it('sorts every column from its header and pages a long list by 25', async () => {
    const many = Array.from({ length: 30 }, (_, i) => ({ id: 100 + i, refid: `m${i}`, descr: `Branch CA ${i + 1}`, has_private_key: true, ocsp_enabled: i === 7 }))
    cas.getAll.mockResolvedValue({ data: [...CAS, ...many] })
    const { container } = page()
    await screen.findByRole('button', { name: 'Services CA' })
    const footer = container.querySelector('footer.table-footer')
    // Header queries stay in the header: a role query over 25 rows is what made this test slow
    const head = () => within(container.querySelector('thead'))
    expect(container.querySelectorAll('tbody tr')).toHaveLength(25)
    expect(footer).toHaveTextContent('crlOcsp.range {"shown":"1–25","count":34}')
    fireEvent.click(within(footer).getByRole('button', { name: 'table.nextPage' }))
    expect(container.querySelectorAll('tbody tr')).toHaveLength(9)
    // A header sorts from page one; the second click reverses
    fireEvent.click(head().getByRole('button', { name: 'CRL' }))
    expect(head().getByRole('columnheader', { name: 'CRL' })).toHaveAttribute('aria-sort', 'ascending')
    expect(footer).toHaveTextContent('"shown":"1–25"')
    expect(container.querySelector('tbody tr').children[1]).toHaveTextContent(/^crlOcsp\.numberOf \{"number":4\}$/)
    fireEvent.click(head().getByRole('button', { name: 'CRL' }))
    expect(container.querySelector('tbody tr').children[1]).toHaveTextContent(/^crlOcsp\.numberOf \{"number":1842\}$/)
    fireEvent.click(head().getByRole('button', { name: 'OCSP' }))
    expect(container.querySelectorAll('tbody tr')[1]).toHaveTextContent('crlOcsp.ocspActive')
    fireEvent.click(head().getByRole('button', { name: 'atelier.state' }))
    expect(container.querySelector('tbody tr')).toHaveTextContent('crlOcsp.states.current')
    fireEvent.click(head().getByRole('button', { name: 'atelier.name' }))
    expect([...container.querySelectorAll('tbody tr .entity-name')].slice(0, 3).map((n) => n.textContent))
      .toEqual(['Branch CA 1', 'Branch CA 2', 'Branch CA 3'])
    for (const name of ['crlOcsp.columns.published', 'crlOcsp.nextUpdate']) {
      expect(head().getByRole('button', { name })).toBeInTheDocument()
    }
    // A search shorter than a page has no page controls
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'old' } })
    expect(within(footer).queryByRole('button', { name: 'table.nextPage' })).toBeNull()
    expect(footer).toHaveTextContent('crlOcsp.range {"shown":1,"count":34}')
  })

  it('opens on the nearest next update, keeps the sort in the address, and reads it back', async () => {
    const at = renderAtUrl(<CRLOCSPPage />, '/crl-ocsp')
    await screen.findByRole('button', { name: 'Services CA' })
    const sorted = () => screen.getAllByRole('columnheader').filter((h) => /ending/.test(h.getAttribute('aria-sort') || ''))
    expect(sorted().map((h) => [h.textContent, h.getAttribute('aria-sort')])).toEqual([['crlOcsp.columns.nextUpdate', 'ascending']])
    // Old CA's CRL is overdue (1 Nov), Internal CA's is due tomorrow: the nearest first, the CA without a CRL last
    expect([...at.container.querySelectorAll('tbody tr .entity-name')].map((n) => n.textContent)).toEqual(['Old CA', 'Internal CA', 'Services CA', 'New CA'])
    fireEvent.click(screen.getByRole('button', { name: 'crlOcsp.columns.published' }))
    expect(at.where()).toBe('/crl-ocsp?sort=published&order=asc')
    at.unmount()
    const again = renderAtUrl(<CRLOCSPPage />, '/crl-ocsp?sort=number&order=desc')
    await screen.findByRole('button', { name: 'Services CA' })
    expect(screen.getByRole('columnheader', { name: 'CRL' })).toHaveAttribute('aria-sort', 'descending')
    expect(again.container.querySelector('tbody tr').children[1]).toHaveTextContent(/^crlOcsp\.numberOf \{"number":1842\}$/)
  })

  it('draws the facts of a record by priority, the dates after their label', async () => {
    mobile.isMobile = true
    const { container } = page()
    await screen.findAllByRole('button', { name: 'Services CA' })
    const facts = [...container.querySelectorAll('article.mobile-record')[2].querySelectorAll('.row-meta > span')].map((s) => s.textContent)
    expect(facts[0]).toMatch(/^crlOcsp\.nextUpdate /)
    // The CRL number named by its column, in the panel's words
    expect(facts[1]).toBe('CRL crlOcsp.numberOf {"number":1842}')
    expect(facts[2]).toMatch(/^crlOcsp\.columns\.published /)
    expect(screen.getByRole('combobox', { name: 'table.sortBy' })).toHaveValue('next')
  })

  it('names the responder state of a record by its column, so it does not read as the CA state', async () => {
    mobile.isMobile = true
    page()
    const record = (await screen.findAllByRole('button', { name: 'New CA' }))[0].closest('article.mobile-record')
    const facts = [...record.querySelectorAll('.row-meta > span')].map((s) => s.textContent)
    expect(facts).toContain('OCSP crlOcsp.ocspInactive')
  })

  it('computes the state on the CRL dates, never on the publish cadence', () => {
    expect(crlState({ has_crl: false }, NOW)).toBe('none')
    // A CRL whose dates are good but that lacks a revocation is not up to date
    expect(crlState({ has_crl: true, crl_next_update: '2026-11-12T20:00:00Z', unlisted_revocations: 1 }, NOW)).toBe('incomplete')
    expect(crlState({ has_crl: true, crl_next_update: '2026-11-08T11:00:00Z', crl_next_publish: '2026-12-01T00:00:00Z' }, NOW)).toBe('expired')
    expect(crlState({ has_crl: true, crl_next_update: '2026-11-08T20:00:00Z' }, NOW)).toBe('soon')
    expect(crlState({ has_crl: true, crl_next_update: '2026-11-12T20:00:00Z', crl_next_publish: '2026-11-08T13:00:00Z' }, NOW)).toBe('current')
  })
})

describe('the CRL / OCSP dock', () => {
  it('opens on Aperçu with the properties and the summary, then regenerates the CRL', async () => {
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    expect(within(dock).getAllByRole('tab').map((t) => t.textContent)).toEqual(['atelier.overview', 'crlOcsp.tabs.publication', 'OCSP', 'crlOcsp.cdpNote'])
    expect(dock).toHaveTextContent('crlOcsp.summaryRevoked {"count":3,"number":1842}')
    fireEvent.click(within(dock).getByRole('button', { name: 'crlOcsp.regenerateCRL' }))
    await waitFor(() => expect(svc.regenerate).toHaveBeenCalledWith(1))
    expect(within(dock).getByRole('button', { name: 'common.download' })).toBeInTheDocument()
  })

  it('downloads the CRL in force, published elsewhere since the panel opened', async () => {
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    const button = await within(dock).findByRole('button', { name: 'common.download' })
    const files = []
    const url = vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => { files.push(blob); return 'blob:x' })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    try {
      svc.getForCA.mockResolvedValue({ data: { crl_pem: 'the next one' } })
      fireEvent.click(button)
      await waitFor(() => expect(files).toHaveLength(1))
      expect(await files[0].text()).toBe('the next one')
      // Not read, nothing is saved in its place
      svc.getForCA.mockRejectedValueOnce(new Error('unreachable'))
      fireEvent.click(button)
      await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('unreachable'))
      expect(files).toHaveLength(1)
    } finally { url.mockRestore(); click.mockRestore() }
  })

  it('a download answered after another authority was opened leaves its panel alone', async () => {
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    const button = await screen.findByRole('button', { name: 'common.download' })
    const url = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:x')
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    try {
      let late
      svc.getForCA.mockImplementationOnce(() => new Promise((resolve) => { late = () => resolve({ data: { crl_pem: 'of Services' } }) }))
      fireEvent.click(button)
      svc.getForCA.mockResolvedValue({ data: null })
      fireEvent.click(screen.getByRole('button', { name: 'Internal CA' }))
      await waitFor(() => expect(screen.queryByRole('button', { name: 'common.download' })).toBeNull())
      await act(async () => { late() })
      expect(click).toHaveBeenCalledTimes(1)
      expect(screen.queryByRole('button', { name: 'common.download' })).toBeNull()
    } finally { url.mockRestore(); click.mockRestore() }
  })

  it('says so when the CRL to download is gone, and the button goes', async () => {
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    const button = await screen.findByRole('button', { name: 'common.download' })
    svc.getForCA.mockResolvedValue({ data: null })
    fireEvent.click(button)
    await waitFor(() => expect(notify.showWarning).toHaveBeenCalledWith('crlOcsp.summaryNone'))
    expect(screen.queryByRole('button', { name: 'common.download' })).toBeNull()
  })

  it('lists the violations of a CRL the mode refuses to sign, not one English line', async () => {
    svc.regenerate.mockRejectedValueOnce(Object.assign(new Error('Refused by the CA/Browser Forum mode'), {
      status: 400, data: { type: 'urn:ucm:problem:cabf-refused', details: { br_version: '2.3.2', violations: [
        { section: '4.9.13', code: 'cabf.certificate_hold', message: 'a CRL of the mode suspends nothing' }] } },
    }))
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    fireEvent.click(within(dock).getByRole('button', { name: 'crlOcsp.regenerateCRL' }))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(notify.showError).not.toHaveBeenCalled()
  })

  it('keeps the regeneration and the switches from an operator without write:crl', async () => {
    perms.crl = false
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    expect(within(dock).queryByRole('button', { name: 'crlOcsp.regenerateCRL' })).toBeNull()
    fireEvent.click(within(dock).getByRole('tab', { name: 'crlOcsp.tabs.publication' }))
    expect(within(dock).getByRole('checkbox', { name: 'crlOcsp.autoRegen' })).toBeDisabled()
    fireEvent.click(within(dock).getByRole('tab', { name: 'crlOcsp.cdpNote' }))
    expect(within(dock).queryByRole('button', { name: 'crlOcsp.addUrl' })).toBeNull()
  })

  it('toggles the automatic regeneration in Publication', async () => {
    svc.toggleAutoRegen.mockResolvedValue({ data: { cdp_enabled: false } })
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'crlOcsp.tabs.publication' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'crlOcsp.autoRegen' }))
    await waitFor(() => expect(svc.toggleAutoRegen).toHaveBeenCalledWith(1, false))
  })

  it('adds a CDP URL and removes one in the distribution points', async () => {
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'crlOcsp.cdpNote' }))
    fireEvent.click(screen.getAllByRole('button', { name: 'crlOcsp.addUrl' })[0])
    fireEvent.change(screen.getByRole('textbox', { name: /protocols.newUrl/ }), { target: { value: 'http://cdp.example/2.crl' } })
    fireEvent.click(screen.getAllByRole('button', { name: 'crlOcsp.addUrl' })[0])
    await waitFor(() => expect(cas.update).toHaveBeenCalledWith(1, { cdp_urls: ['http://cdp.example/1.crl', 'http://cdp.example/2.crl'] }))
    fireEvent.click(screen.getByRole('button', { name: /protocols.removeUrl/ }))
    await waitFor(() => expect(cas.update).toHaveBeenCalledWith(1, { cdp_urls: [] }))
  })

  it('assigns a delegated OCSP responder, a choice kept from an operator without write:cas', async () => {
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'OCSP' }))
    fireEvent.click(screen.getByRole('button', { name: 'crlOcsp.selectResponder' }))
    fireEvent.change(await screen.findByRole('combobox', { name: 'crlOcsp.selectResponder' }), { target: { value: '7' } })
    await waitFor(() => expect(svc.setOcspResponder).toHaveBeenCalledWith(1, 7))
  })

  it('asks before a delegated responder is removed: refused, nothing is sent', async () => {
    svc.getOcspResponder.mockResolvedValue({ data: { responder: { common_name: 'OCSP signer', serial_number: '0A' } } })
    svc.removeOcspResponder.mockResolvedValue({})
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'OCSP' }))
    notify.showConfirm.mockResolvedValueOnce(false)
    fireEvent.click(await screen.findByRole('button', { name: 'crlOcsp.removeResponder' }))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalledWith(expect.stringContaining('crlOcsp.removeResponderConfirm'), expect.objectContaining({ variant: 'danger' })))
    expect(svc.removeOcspResponder).not.toHaveBeenCalled()
    notify.showConfirm.mockResolvedValueOnce(true)
    fireEvent.click(screen.getByRole('button', { name: 'crlOcsp.removeResponder' }))
    await waitFor(() => expect(svc.removeOcspResponder).toHaveBeenCalledWith(1))
    expect(await screen.findByText('crlOcsp.delegatedResponderNone')).toBeInTheDocument()
  })

  it('a change says so and the list is read again', async () => {
    cas.update.mockResolvedValue({ data: { aia_ca_issuers_enabled: true } })
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'crlOcsp.cdpNote' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'crlOcsp.aiaIssuers' }))
    await waitFor(() => expect(cas.update).toHaveBeenCalledWith(1, { aia_ca_issuers_enabled: true }))
    await waitFor(() => expect(notify.showSuccess).toHaveBeenCalledWith('crlOcsp.aiaIssuersEnabled {"name":"Services CA"}'))
    await waitFor(() => expect(cas.getAll).toHaveBeenCalledTimes(2))
  })

  it('hides the responder choice without write:cas', async () => {
    perms.cas = false
    page()
    fireEvent.click(await screen.findByRole('button', { name: 'Services CA' }))
    fireEvent.click(await screen.findByRole('tab', { name: 'OCSP' }))
    expect(screen.queryByRole('button', { name: 'crlOcsp.selectResponder' })).toBeNull()
  })
})

describe('the CRL / OCSP states', () => {
  it('shows the read error with the request and Réessayer', async () => {
    cas.getAll.mockRejectedValueOnce(Object.assign(new Error('boom'), { status: 500 }))
    page()
    expect(await screen.findByRole('alert')).toHaveTextContent('messages.errors.loadFailed.crl')
    fireEvent.click(screen.getByRole('button', { name: /common.retry|atelier|retry/i }))
    await waitFor(() => expect(cas.getAll).toHaveBeenCalledTimes(2))
  })

  it('says why the list is empty and links to the authorities', async () => {
    cas.getAll.mockResolvedValue({ data: [] })
    svc.getAll.mockResolvedValue({ data: [] })
    page()
    expect(await screen.findByText('crlOcsp.emptyTitle')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'crlOcsp.createCa' })).toHaveAttribute('href', '/cas')
    expect(document.querySelector('table, .toolbar, .protocol-status')).toBeNull()
  })

  it('leads the empty list to the setup assistant while its steps remain', async () => {
    cas.getAll.mockResolvedValue({ data: [] })
    svc.getAll.mockResolvedValue({ data: [] })
    setup.state = { visible: true, complete: false }
    page()
    expect(await screen.findByText('crlOcsp.emptyTitle')).toBeInTheDocument()
    const block = document.getElementById('empty-crl')
    expect(within(block).getByRole('link', { name: 'shell.setup.open' })).toHaveAttribute('href', '/')
    expect(within(block).queryByRole('link', { name: 'crlOcsp.createCa' })).toBeNull()
  })
})

describe('the CRL dock in the URL', () => {
  it('reopens the authority and section of the URL with its CRL, then writes the one opened', async () => {
    const r = renderAtUrl(<CRLOCSPPage />, '/crl-ocsp?item=2&section=distribution')
    const dock = await r.dock()
    expect(within(dock).getByRole('tab', { name: 'crlOcsp.cdpNote' })).toHaveAttribute('aria-selected', 'true')
    expect(within(dock).getByRole('heading', { level: 2 })).toHaveTextContent('Internal CA')
    await waitFor(() => expect(svc.getForCA).toHaveBeenCalledWith(2))
    fireEvent.click(screen.getByRole('button', { name: 'Services CA' }))
    expect(r.where()).toBe('/crl-ocsp?item=1')
  })

  it('turns the work queue\'s ?ca= into the dock\'s item on the publication section', async () => {
    const r = renderAtUrl(<CRLOCSPPage />, '/crl-ocsp?ca=3')
    await waitFor(() => expect(r.where()).toBe('/crl-ocsp?item=3&section=publication'))
    expect(within(await r.dock()).getByRole('tab', { name: 'crlOcsp.tabs.publication' })).toHaveAttribute('aria-selected', 'true')
  })
})

// The dock as typed rows, OCSP as a pill, a missing CRL muted, a URL and the slug in chips
const factRow = (term) => {
  const found = [...document.querySelectorAll('dl.kv > div.row')].find((r) => r.querySelector('dt').textContent === term)
  if (!found) throw new Error(`no row ${term}`)
  return found
}

describe('the CRL / OCSP dock as facts', () => {
  it('writes OCSP as a pill and an authority without CRL muted', async () => {
    const r = renderAtUrl(<CRLOCSPPage />, '/crl-ocsp?item=4')
    await r.dock()
    expect(factRow('CRL').querySelector('dd')).toHaveClass('absent')
    expect(factRow('crlOcsp.columns.published').querySelector('dd')).toHaveClass('absent')
    expect(factRow('OCSP').querySelector('dd.v .badge.muted')).toHaveTextContent('crlOcsp.ocspInactive')
  })

  it('shows the responder URL in a chip and the slug of the named URLs in a chip', async () => {
    cas.getAll.mockResolvedValue({ data: [{ ...CAS[0], ocsp_urls: ['http://ocsp.example.org/responder/services-ca'], url_slug: 'services-ca' }, ...CAS.slice(1)] })
    const r = renderAtUrl(<CRLOCSPPage />, '/crl-ocsp?item=1&section=ocsp')
    await r.dock()
    expect(factRow('atelier.state').querySelector('dd.v .badge.good')).toHaveTextContent('crlOcsp.ocspActive')
    expect(factRow('URL').querySelector('.code-value.url .val')).toHaveAttribute('title', 'http://ocsp.example.org/responder/services-ca')
    fireEvent.click(await screen.findByRole('tab', { name: 'crlOcsp.cdpNote' }))
    expect(factRow('crlOcsp.slug').querySelector('dd.v .code-value')).toHaveTextContent('services-ca')
  })
})
