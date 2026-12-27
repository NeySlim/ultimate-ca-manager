/**
 * SCEP as the mockup's scep module draws it: the profiles list (Autorité, Modèle, Intune, État)
 * with its chips, the dock with Activer / Désactiver and Régénérer le mot de passe…, the new
 * challenge shown once in a dialog, and what the product has more behind the page switch:
 * the requests (approve, reject with a reason), the Intune registrations, and the rights.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { panelActions, pickPanelAction } from '../../test/moreActions'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts === 'object' && Object.keys(opts).length ? `${key} ${JSON.stringify(opts)}` : key),
    i18n: { language: 'fr', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn().mockResolvedValue(true) }))
const perms = vi.hoisted(() => ({ write: true }))
const clip = vi.hoisted(() => ({ copy: vi.fn().mockResolvedValue(false) }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ hasPermission: () => perms.write, canWrite: () => perms.write }),
    useClipboard: () => clip,
  }
})
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

const scep = vi.hoisted(() => ({
  getConfig: vi.fn(), getStats: vi.fn(), getProfiles: vi.fn(), getRequests: vi.fn(), getRequest: vi.fn(), getIntuneApps: vi.fn(),
  updateProfile: vi.fn(), regenerateProfileChallenge: vi.fn(), approveRequest: vi.fn(), rejectRequest: vi.fn(), deleteIntuneApp: vi.fn(),
  getChallenge: vi.fn(), getChallengeStates: vi.fn().mockResolvedValue({ data: [] }), deleteProfile: vi.fn(),
}))
vi.mock('../../services', () => ({
  scepService: scep,
  casService: { getAll: vi.fn().mockResolvedValue({ data: [{ id: 3, refid: 'ca-3', descr: 'IoT CA', has_private_key: true }] }) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))

// The first-run state is useSetup's own subject: here it is given
const setup = vi.hoisted(() => ({ state: { visible: false } }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => setup.state }))

import { renderAtUrl } from '../../test/dockUrl'
import SCEPPage from '../SCEPPage'
import './protocolViews'
import { paletteViews } from '../../navigation/registry'

const PROFILES = [
  { id: 1, name: 'Équipements réseau', url_slug: 'reseau', ca_refid: 'ca-3', ca_name: 'IoT CA', template_name: 'Équipement réseau', challenge_set: true, auto_approve: false, enabled: true, intune_enabled: false },
  { id: 2, name: 'Postes nomades', url_slug: 'mdm', ca_refid: 'ca-3', ca_name: 'IoT CA', template_name: null, challenge_set: false, auto_approve: true, enabled: false, intune_enabled: true },
]
const REQUEST = { id: 9, subject: 'CN=device-9,O=Lab', transaction_id: 'tx-9', status: 'pending', created_at: '2026-11-08T10:00:00Z', ca_refid: 'ca-3', profile_id: 1 }

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  setup.state = { visible: false }
  perms.write = true
  clip.copy.mockResolvedValue(false)
  scep.getConfig.mockResolvedValue({ data: { enabled: true } })
  scep.getStats.mockResolvedValue({ data: { pending: 1, approved: 2, rejected: 0, total: 3 } })
  scep.getProfiles.mockResolvedValue({ data: PROFILES })
  scep.getRequests.mockResolvedValue({ data: [REQUEST], meta: { total: 1 } })
  scep.getIntuneApps.mockResolvedValue({ data: [
    { id: 7, name: 'Corp Intune', tenant_id: 'corp.onmicrosoft.com', client_id: 'client-7', profile_count: 2, profile_names: ['Windows', 'iOS'] },
    { id: 8, name: 'Lab Intune', tenant_id: 'lab.onmicrosoft.com', client_id: 'client-8', profile_count: 0, profile_names: [] },
  ] })
  scep.updateProfile.mockResolvedValue({})
  scep.regenerateProfileChallenge.mockResolvedValue({ data: { challenge: 'NEW-SECRET-01' } })
  scep.approveRequest.mockResolvedValue({})
  scep.rejectRequest.mockResolvedValue({})
})

const at = (path) => render(<MemoryRouter initialEntries={[path]}><SCEPPage /></MemoryRouter>)
const dock = () => screen.findByRole('complementary', { name: /atelier.detailOf/ })

describe('the SCEP profiles', () => {
  it('draws the mockup list: chips with counters and the columns the product has', async () => {
    at('/scep-config')
    await screen.findByRole('button', { name: 'Équipements réseau' })
    expect(screen.getAllByRole('columnheader').map((h) => h.textContent))
      .toEqual(['atelier.name', 'scep.columns.ca', 'scep.columns.template', 'Intune', 'atelier.state', 'common.actions'])
    const chips = within(screen.getByRole('group', { name: 'scep.filterByState' })).getAllByRole('button').map((b) => b.textContent)
    expect(chips).toEqual(['common.all2', 'scep.filters.active1', 'scep.filters.disabled1', 'Intune1'])
    // No OAEP column: a capability of the envelope, never a per-profile flag
    expect(screen.queryByText('OAEP')).toBeNull()
  })

  it('disables a profile from its dock and gives the focus back to the button', async () => {
    at('/scep-config')
    fireEvent.click(await screen.findByRole('button', { name: 'Équipements réseau' }))
    const d = await dock()
    pickPanelAction(d, 'scep.disable')
    expect(document.activeElement).toBe(d.querySelector('.dock-heading [aria-haspopup="menu"]'))
    await waitFor(() => expect(scep.updateProfile).toHaveBeenCalledWith(1, { enabled: false }))
    fireEvent.click(d.querySelector('.dock-heading [aria-haspopup="menu"]'))
    expect(await within(d).findByRole('menuitem', { name: 'scep.enable' })).toBeInTheDocument()
  })

  it('asks before regenerating, then shows the new challenge once even when the clipboard fails', async () => {
    at('/scep-config')
    fireEvent.click(await screen.findByRole('button', { name: 'Équipements réseau' }))
    pickPanelAction(await dock(), 'scep.rotate')
    const ask = await screen.findByRole('dialog', { name: 'scep.rotateTitle' })
    expect(ask).toHaveTextContent('scep.rotateWarning')
    expect(scep.regenerateProfileChallenge).not.toHaveBeenCalled()
    fireEvent.click(within(ask).getByRole('button', { name: 'scep.regenerate' }))
    const shown = await screen.findByRole('dialog', { name: 'scep.newChallengeTitle' })
    expect(within(shown).getByText('NEW-SECRET-01')).toBeInTheDocument()
    fireEvent.click(within(shown).getByRole('button', { name: 'common.copy' }))
    await waitFor(() => expect(clip.copy).toHaveBeenCalledWith('NEW-SECRET-01'))
    fireEvent.click(within(shown).getByRole('button', { name: 'common.close' }))
    expect(screen.queryByText('NEW-SECRET-01')).toBeNull()
  })

  it('says copied only when the clipboard took the value, and keeps a failed rotation out of the dialog', async () => {
    at('/scep-config')
    fireEvent.click(await screen.findByRole('button', { name: 'Équipements réseau' }))
    pickPanelAction(await dock(), 'scep.rotate')
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'scep.rotateTitle' })).getByRole('button', { name: 'scep.regenerate' }))
    const shown = await screen.findByRole('dialog', { name: 'scep.newChallengeTitle' })
    fireEvent.click(within(shown).getByRole('button', { name: 'common.copy' }))
    await waitFor(() => expect(clip.copy).toHaveBeenCalled())
    expect(notify.showSuccess).not.toHaveBeenCalledWith('common.copied')
    fireEvent.click(within(shown).getByRole('button', { name: 'common.close' }))
    // The server refuses: its reason, and no value to show
    scep.regenerateProfileChallenge.mockRejectedValue(new Error('CA offline'))
    pickPanelAction(await dock(), 'scep.rotate')
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'scep.rotateTitle' })).getByRole('button', { name: 'scep.regenerate' }))
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('CA offline'))
    expect(screen.queryByRole('dialog', { name: 'scep.newChallengeTitle' })).toBeNull()
  })

  it('rotates nothing when the dialog is cancelled, and deletes through the shared confirmation', async () => {
    const browserConfirm = vi.fn(() => true)
    vi.stubGlobal('confirm', browserConfirm)
    at('/scep-config')
    fireEvent.click(await screen.findByRole('button', { name: 'Équipements réseau' }))
    pickPanelAction(await dock(), 'scep.rotate')
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'scep.rotateTitle' })).getByRole('button', { name: 'common.cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'scep.rotateTitle' })).toBeNull())
    expect(scep.regenerateProfileChallenge).not.toHaveBeenCalled()
    notify.showConfirm.mockResolvedValueOnce(false)
    pickPanelAction(await dock(), 'common.delete')
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalled())
    expect(scep.deleteProfile).not.toHaveBeenCalled()
    pickPanelAction(await dock(), 'common.delete')
    await waitFor(() => expect(scep.deleteProfile).toHaveBeenCalledWith(1))
    expect(browserConfirm).not.toHaveBeenCalled()
    vi.unstubAllGlobals()
  })

  it('offers no rotation for an Intune profile and no action without write:scep', async () => {
    at('/scep-config')
    fireEvent.click(await screen.findByRole('button', { name: 'Postes nomades' }))
    expect(panelActions(await dock())).toEqual(['toggle', 'delete'])
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' })
    perms.write = false
    fireEvent.click(screen.getByRole('button', { name: 'Équipements réseau' }))
    const d = await dock()
    expect(panelActions(d)).toEqual([])
    expect(screen.queryByRole('button', { name: 'scep.newProfile' })).toBeNull()
  })
})

describe('no SCEP profile yet', () => {
  it('offers the SCEP setup, or the first-run assistant while its steps remain', async () => {
    scep.getProfiles.mockResolvedValue({ data: [] })
    const { unmount } = at('/scep-config')
    const block = await waitFor(() => { const b = document.getElementById('empty-scep'); expect(b).not.toBeNull(); return b })
    expect(within(block).getByRole('heading', { level: 3 })).toHaveTextContent('scep.noProfiles')
    // The one thing to do: no table, no state line, no button in the head
    expect(within(block).getByRole('button', { name: 'scep.wizard.open' })).toHaveClass('primary')
    expect(document.querySelector('table, .toolbar, .protocol-status, .page-head .actions')).toBeNull()
    unmount()
    setup.state = { visible: true, complete: false }
    at('/scep-config')
    const pending = await waitFor(() => { const b = document.getElementById('empty-scep'); expect(b).not.toBeNull(); return b })
    expect(within(pending).getByRole('link', { name: 'shell.setup.open' })).toHaveAttribute('href', '/')
    expect(within(pending).queryByRole('button', { name: 'scep.wizard.open' })).toBeNull()
  })
})

const TERMS = {
  digest: 'd1', kind: 'leaf', cert_type: 'code_signing', subject: 'CN=device-9', key_type: 'EC-P256', signature_algorithm: 'sha256_rsa',
  key_usage: [], key_usage_as_usual: true, extensions: [], critical: [], validity_seconds: 365 * 86400,
  extended_key_usage: [{ oid: '1.3.6.1.5.5.7.3.3', name: 'codeSigning', sensitive: true }],
}

describe('the SCEP requests', () => {
  it('filters by state on the server and approves a pending request', async () => {
    let answer
    scep.getRequest.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    at('/scep-config?tab=requests')
    fireEvent.click(await screen.findByRole('button', { name: 'device-9' }))
    fireEvent.click(within(screen.getByRole('group', { name: 'scep.filterByState' })).getByRole('button', { name: /common.pending/ }))
    await waitFor(() => expect(scep.getRequests.mock.calls.at(-1)[0]).toMatchObject({ status: ['pending'], page: 1 }))
    // What it issues is read first, then sent back
    const approve = within(await dock()).getByRole('button', { name: 'scep.approve' })
    expect(approve).toBeDisabled()
    await waitFor(() => expect(answer).toBeTypeOf('function'))
    answer({ data: { ...REQUEST, terms: TERMS, terms_error: null } })
    await waitFor(() => expect(approve).toBeEnabled())
    expect(within(await dock()).getByTestId('scep-terms')).toHaveTextContent('approvals.terms.usage.codeSigning')
    fireEvent.click(approve)
    await waitFor(() => expect(scep.approveRequest).toHaveBeenCalledWith(9, 'd1'))
  })

  it('says that a request is a renewal, and why it cannot be told', async () => {
    scep.getRequests.mockResolvedValue({ data: [{ ...REQUEST, renewal: true }], meta: { total: 1 } })
    scep.getRequest.mockResolvedValue({ data: { ...REQUEST, terms: null, terms_error: 'The CA is offline' } })
    at('/scep-config?tab=requests')
    fireEvent.click(await screen.findByRole('button', { name: 'device-9' }))
    expect(await within(await dock()).findByTestId('terms-error')).toHaveTextContent('The CA is offline')
    expect(await dock()).toHaveTextContent('approvals.requestType.renewal')
  })

  it('reads again a request whose terms changed meanwhile', async () => {
    scep.getRequest.mockResolvedValueOnce({ data: { ...REQUEST, terms: TERMS } }).mockResolvedValue({ data: { ...REQUEST, terms: { ...TERMS, digest: 'd2' } } })
    scep.approveRequest.mockRejectedValueOnce(Object.assign(new Error('changed'), { data: { type: 'urn:ucm:problem:approval-terms-changed' } }))
    at('/scep-config?tab=requests')
    fireEvent.click(await screen.findByRole('button', { name: 'device-9' }))
    const approve = within(await dock()).getByRole('button', { name: 'scep.approve' })
    await waitFor(() => expect(approve).toBeEnabled())
    fireEvent.click(approve)
    await waitFor(() => expect(scep.getRequest).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(approve).toBeEnabled())
    fireEvent.click(approve)
    await waitFor(() => expect(scep.approveRequest).toHaveBeenLastCalledWith(9, 'd2'))
  })

  it('rejects with the typed reason', async () => {
    at('/scep-config?tab=requests')
    fireEvent.click(await screen.findByRole('button', { name: 'device-9' }))
    fireEvent.click(within(await dock()).getByRole('button', { name: 'scep.reject' }))
    const d = await screen.findByRole('dialog', { name: 'scep.rejectRequest' })
    fireEvent.change(within(d).getByLabelText('scep.rejectionReason'), { target: { value: 'unknown device' } })
    fireEvent.click(within(d).getByRole('button', { name: 'scep.rejectRequest' }))
    await waitFor(() => expect(scep.rejectRequest).toHaveBeenCalledWith(9, 'unknown device'))
  })

  it('opens a linked request even past the page (?request=N)', async () => {
    scep.getRequest.mockResolvedValue({ data: { ...REQUEST, id: 77, subject: 'CN=far-away', transaction_id: 'tx-77' } })
    at('/scep-config?tab=requests&request=77')
    expect(await within(await dock()).findByText('tx-77')).toBeInTheDocument()
  })
})

describe('the Intune registrations', () => {
  it('lists the registrations with the profiles that use them', async () => {
    at('/scep-config?tab=intune')
    fireEvent.click(await screen.findByRole('button', { name: 'Corp Intune' }))
    expect(screen.getAllByRole('row')[1]).toHaveTextContent('scep.intuneAppUsedBy {"count":2}')
    expect(screen.getAllByRole('row')[2]).toHaveTextContent('scep.intuneAppNotUsed')
    expect(await dock()).toHaveTextContent('Windows, iOS')
  })

  it('shows the server reason when a registration in use cannot be deleted', async () => {
    scep.deleteIntuneApp.mockRejectedValue(new Error('Cannot delete: used by 2 SCEP profile(s): Windows, iOS'))
    at('/scep-config?tab=intune')
    fireEvent.click(await screen.findByRole('button', { name: 'Corp Intune' }))
    pickPanelAction(await dock(), 'common.delete')
    await waitFor(() => expect(scep.deleteIntuneApp).toHaveBeenCalledWith(7))
    expect(notify.showError).toHaveBeenCalledWith('Cannot delete: used by 2 SCEP profile(s): Windows, iOS')
    expect(notify.showConfirm).toHaveBeenCalledWith('scep.intuneAppDeleteConfirm {"name":"Corp Intune"}', expect.anything())
  })
})

describe('the SCEP views', () => {
  it('shows its views as tabs, the profiles and requests counted, the former tab names kept', async () => {
    at('/scep-config')
    const list = await screen.findByRole('tablist', { name: 'protocols.view' })
    const tabs = within(list).getAllByRole('tab')
    expect(tabs.map((b) => b.id)).toEqual(['scep-view-tab-profiles', 'scep-view-tab-requests', 'scep-view-tab-intune', 'scep-view-tab-config'])
    await waitFor(() => expect(tabs[0]).toHaveTextContent('scep.profiles2'))
    expect(tabs[1]).toHaveTextContent('scep.requests3')
    // The palette offers each view past the first, at its address
    expect(paletteViews().filter((v) => v.path.startsWith('/scep-config?')).map((v) => v.path))
      .toEqual(tabs.slice(1).map((b) => `/scep-config?tab=${b.id.replace('scep-view-tab-', '')}`))
  })

  it('a tab opens its view and keeps it in the address', async () => {
    const r = renderAtUrl(<SCEPPage />, '/scep-config')
    fireEvent.click(await screen.findByRole('tab', { name: /^common\.settings/ }))
    await waitFor(() => expect(r.where()).toBe('/scep-config?tab=config'))
    expect(await screen.findByRole('navigation', { name: /protocols\.sectionsOf/ })).toBeInTheDocument()
  })
})

describe('the SCEP docks in the URL', () => {
  it('writes the profile opened and reopens it on reload', async () => {
    const r = renderAtUrl(<SCEPPage />, '/scep-config')
    fireEvent.click(await screen.findByRole('button', { name: 'Équipements réseau' }))
    expect(r.where()).toBe('/scep-config?item=1')
    r.unmount()
    const again = renderAtUrl(<SCEPPage />, '/scep-config?item=2')
    expect(within(await again.dock()).getByRole('heading', { level: 2 })).toHaveTextContent('Postes nomades')
  })

  it('reopens a request on reload, read by id when the page does not hold it', async () => {
    scep.getRequests.mockResolvedValue({ data: [], meta: { total: 40 } })
    scep.getRequest.mockResolvedValue({ data: REQUEST })
    const r = renderAtUrl(<SCEPPage />, '/scep-config?tab=requests&item=9')
    expect(within(await r.dock()).getByRole('heading', { level: 2 })).toHaveTextContent('device-9')
    expect(scep.getRequest).toHaveBeenCalledWith(9)
  })
})

// The docks as typed rows, a URL or an identifier in a chip, a rule as a pill, a missing value muted
const row = (term) => {
  const found = [...document.querySelectorAll('dl.kv > div.row')].find((r) => r.querySelector('dt').textContent === term)
  if (!found) throw new Error(`no row ${term}`)
  return found
}

describe('the SCEP docks as facts', () => {
  it('shows a profile: its URL in a chip, its rules as pills, no template muted', async () => {
    at('/scep-config')
    fireEvent.click(await screen.findByRole('button', { name: 'Postes nomades' }))
    await dock()
    expect(row('scep.enrollmentUrl').querySelector('.code-value.url .val').getAttribute('title')).toMatch(/\/scep\/mdm\/pkiclient\.exe$/)
    expect(row('Intune').querySelector('dd.v .badge')).toHaveTextContent('common.yes')
    expect(row('scep.autoApprove').querySelector('dd.v .badge')).toHaveTextContent('common.yes')
    expect(row('scep.columns.template').querySelector('dd')).toHaveClass('absent')
    expect(document.querySelector('dl.kv .flag')).toBeNull()
  })

  it('shows a request: its subject as a long row, its transaction id in a chip', async () => {
    at('/scep-config?tab=requests')
    fireEvent.click(await screen.findByRole('button', { name: 'device-9' }))
    await dock()
    expect(row('common.subject')).toHaveClass('long')
    expect(row('common.subject').querySelector('dd.v')).toHaveTextContent('CN=device-9,O=Lab')
    expect(row('scep.transactionId').querySelector('dd.v .code-value')).toHaveTextContent('tx-9')
  })

  it('says a request\'s deleted profile and an approval no one gave in words, never « #3 » or « auto »', async () => {
    scep.getRequests.mockResolvedValue({ data: [{ ...REQUEST, profile_id: 3, status: 'approved', approved_at: '2026-11-08T10:01:00Z', approved_by: 'auto' }], meta: { total: 1 } })
    at('/scep-config?tab=requests')
    fireEvent.click(await screen.findByRole('button', { name: 'device-9' }))
    await dock()
    expect(row('scep.columns.profile').querySelector('dd.v')).toHaveTextContent('scep.deletedProfile {"id":3}')
    expect(row('scep.approvedAt')).toHaveTextContent('scep.approvedAuto')
    expect(row('scep.approvedAt')).not.toHaveTextContent(/\bauto\b/)
  })

  it('shows a registration never tested and unused muted, its tenant in a chip', async () => {
    at('/scep-config?tab=intune')
    fireEvent.click(await screen.findByRole('button', { name: 'Lab Intune' }))
    await dock()
    expect(row('scep.intuneAppLastTest').querySelector('dd')).toHaveClass('absent')
    expect(row('scep.profiles').querySelector('dd')).toHaveClass('absent')
    expect(row('scep.intuneTenantId').querySelector('dd.v .code-value')).toHaveTextContent('lab.onmicrosoft.com')
  })
})
