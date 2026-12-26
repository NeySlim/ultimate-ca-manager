/**
 * The SCEP setup opens from the head of the profiles (and its phone twin) for an operator who may
 * write SCEP, once the page's first read is done and no configuration draft would be lost to the
 * read its close makes; the empty list offers it, and each profile's dock opens its values.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key, opts) => (opts && typeof opts === 'object' && Object.keys(opts).length ? `${key} ${JSON.stringify(opts)}` : key),
    i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() },
  }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))

const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn().mockResolvedValue(true) }))
const perms = vi.hoisted(() => ({ write: true }))
const mobile = vi.hoisted(() => ({ isMobile: false }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => mobile }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({ hasPermission: () => perms.write, canWrite: () => perms.write }),
    useClipboard: () => ({ copy: vi.fn().mockResolvedValue(true) }),
  }
})
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

const scep = vi.hoisted(() => ({
  getConfig: vi.fn(), getStats: vi.fn(), getProfiles: vi.fn(), getRequests: vi.fn(), getRequest: vi.fn(), getIntuneApps: vi.fn(),
  updateProfile: vi.fn(), createProfile: vi.fn(), updateConfig: vi.fn(), regenerateProfileChallenge: vi.fn(), getChallengeStates: vi.fn(),
}))
const cas = vi.hoisted(() => ({ getAll: vi.fn(), getById: vi.fn(), export: vi.fn() }))
vi.mock('../../services', () => ({
  scepService: scep,
  casService: cas,
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
  settingsService: { getPublicEndpoints: vi.fn().mockResolvedValue({ data: { protocol: { effective_url: '' } } }) },
  policiesService: { getEffective: vi.fn().mockResolvedValue({ data: {} }) },
}))
const setup = vi.hoisted(() => ({ state: { visible: false } }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => setup.state }))

import SCEPPage from '../SCEPPage'
import './protocolViews'

const CAS = [{ id: 3, refid: 'ca-3', descr: 'IoT CA', has_private_key: true, is_root: true, key_type: 'RSA 2048' }]
const PROFILES = [
  { id: 1, name: 'Routers', url_slug: 'routers', ca_refid: 'ca-3', ca_name: 'IoT CA', challenge_set: true, auto_approve: true, enabled: true, intune_enabled: false },
]

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  perms.write = true
  mobile.isMobile = false
  setup.state = { visible: false }
  scep.getConfig.mockResolvedValue({ data: { enabled: true, challenge_validity: 24, challenge_validity_range: [1, 720] } })
  scep.getStats.mockResolvedValue({ data: { pending: 0, approved: 0, rejected: 0, total: 0 } })
  scep.getProfiles.mockResolvedValue({ data: PROFILES })
  scep.getRequests.mockResolvedValue({ data: [], meta: { total: 0 } })
  scep.getIntuneApps.mockResolvedValue({ data: [] })
  scep.getChallengeStates.mockResolvedValue({ data: [] })
  cas.getAll.mockResolvedValue({ data: CAS })
  cas.getById.mockResolvedValue({ data: { thumbprint_sha1: 'AA:01', thumbprint_sha256: 'BB:02' } })
})

const at = (path) => render(<MemoryRouter initialEntries={[path]}><SCEPPage /></MemoryRouter>)
const head = () => document.getElementById('scep-wizard-open')

describe('wizard button needs write:scep and a finished first load', () => {
  it('is in the head of the profiles, and in the menu a phone shows instead', async () => {
    at('/scep-config')
    await screen.findByRole('button', { name: 'Routers' })
    expect(head()).toHaveTextContent('scep.wizard.open')
    expect(head()).not.toHaveClass('primary')
    cleanup()
    mobile.isMobile = true
    at('/scep-config')
    await screen.findAllByText('Routers')
    expect(head()).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /^atelier\.pageActions/ }))
    expect(screen.getByRole('menuitem', { name: 'scep.wizard.open' })).toBeInTheDocument()
  })

  it('is absent without write:scep, and on the other views', async () => {
    perms.write = false
    const { unmount } = at('/scep-config')
    await screen.findByRole('button', { name: 'Routers' })
    expect(head()).toBeNull()
    expect(screen.queryByRole('button', { name: /^atelier\.pageActions/ })).toBeNull()
    unmount()
    perms.write = true
    at('/scep-config?tab=intune')
    await waitFor(() => expect(scep.getIntuneApps).toHaveBeenCalled())
    expect(head()).toBeNull()
  })

  it('leaves no empty actions box in the head when neither button is there', async () => {
    perms.write = false
    at('/scep-config')
    await screen.findByRole('button', { name: 'Routers' })
    expect(document.querySelector('.page-head .actions')).toBeNull()
  })

  it('waits for the first read, and stays out after it failed', async () => {
    let answer
    scep.getConfig.mockReturnValue(new Promise((resolve, reject) => { answer = { resolve, reject } }))
    at('/scep-config')
    await screen.findByRole('tab', { name: /^scep\.profiles/ })
    expect(head()).toBeNull()
    answer.reject(Object.assign(new Error('down'), { status: 500 }))
    await waitFor(() => expect(notify.showError).toHaveBeenCalled())
    expect(head()).toBeNull()
  })

  it('opens past settings changed and thrown away, which come back as stored', async () => {
    at('/scep-config?tab=config')
    fireEvent.click(await screen.findByRole('checkbox', { name: 'scep.enableScep' }))
    fireEvent.click(screen.getByRole('tab', { name: /^scep\.profiles/ }))
    fireEvent.click(within(await screen.findByTestId('leave-form')).getByRole('button', { name: 'settings.leave.discard' }))
    fireEvent.click(await waitFor(() => { if (!head()) throw new Error('none'); return head() }))
    fireEvent.click(within(await screen.findByTestId('scep-wizard')).getByRole('button', { name: 'atelier.wizard.close' }))
    await waitFor(() => expect(screen.queryByTestId('scep-wizard')).toBeNull())
    fireEvent.click(screen.getByRole('tab', { name: /^common\.settings/ }))
    expect(await screen.findByRole('checkbox', { name: 'scep.enableScep' })).toBeChecked()
  })

  it('is the action of the empty list', async () => {
    scep.getProfiles.mockResolvedValue({ data: [] })
    at('/scep-config')
    const block = await waitFor(() => { const b = document.getElementById('empty-scep'); expect(b).not.toBeNull(); return b })
    fireEvent.click(within(block).getByRole('button', { name: 'scep.wizard.open' }))
    expect(await screen.findByTestId('scep-wizard')).toBeInTheDocument()
    await waitFor(() => expect(document.getElementById('scep-wizard-step-title')).toHaveTextContent('scep.wizard.step_client'))
  })

  it('opens the setup, whose close reads the page again', async () => {
    at('/scep-config')
    await waitFor(() => expect(head()).not.toBeNull())
    const reads = scep.getStats.mock.calls.length
    fireEvent.click(head())
    const dialog = await screen.findByTestId('scep-wizard')
    fireEvent.click(within(dialog).getByRole('button', { name: 'atelier.wizard.close' }))
    await waitFor(() => expect(screen.queryByTestId('scep-wizard')).toBeNull())
    await waitFor(() => expect(scep.getStats.mock.calls.length).toBe(reads + 1))
  })
})

describe('profile dock opens the values of that profile', () => {
  it('on its last step only, for an operator who may write SCEP', async () => {
    at('/scep-config?item=1')
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    await waitFor(() => expect(within(dock).getByRole('button', { name: 'scep.wizard.valuesAction' })).not.toBeDisabled())
    fireEvent.click(within(dock).getByRole('button', { name: 'scep.wizard.valuesAction' }))
    const dialog = await screen.findByTestId('scep-wizard')
    await waitFor(() => expect(document.getElementById('scep-wizard-step-title')).toHaveTextContent('scep.wizard.step_values'))
    expect(await within(dialog).findByTestId('scep-wizard-url-device')).toHaveTextContent(`${window.location.origin}/scep/routers/pkiclient.exe`)
    expect(within(dialog).queryByRole('button', { name: 'atelier.wizard.previous' })).toBeNull()
  })

  it('warns above the values while the address is one of this machine, until a public one is typed', async () => {
    at('/scep-config?item=1')
    fireEvent.click(await screen.findByRole('button', { name: 'scep.wizard.valuesAction' }))
    const url = await screen.findByTestId('scep-wizard-url-device')
    const warning = document.getElementById('scep-wizard-local')
    expect(warning).toHaveTextContent('scep.wizard.localAddress')
    expect(warning.compareDocumentPosition(url) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    fireEvent.change(document.getElementById('scep-wizard-base'), { target: { value: 'https://pki.example.com' } })
    expect(document.getElementById('scep-wizard-local')).toBeNull()
    expect(screen.getByTestId('scep-wizard-url-device')).toHaveTextContent('https://pki.example.com/scep/routers/pkiclient.exe')
  })

  it('is not offered without write:scep', async () => {
    perms.write = false
    at('/scep-config?item=1')
    const dock = await screen.findByRole('complementary', { name: /atelier.detailOf/ })
    expect(within(dock).queryByRole('button', { name: 'scep.wizard.valuesAction' })).toBeNull()
  })
})
