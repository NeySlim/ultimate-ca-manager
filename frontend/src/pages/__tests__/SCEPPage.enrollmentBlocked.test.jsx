/**
 * Auto-approval without a challenge refuses every new enrollment: a profile saved so carries a
 * red pill in the list and a notice in its dock; the default endpoint's configuration says so too,
 * and refuses before sending to turn auto-approval on toward a CA that has no challenge.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, fireEvent, waitFor, within } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key, o) => (o?.name ? `${key}:${o.name}` : key), i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() } }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const mobile = vi.hoisted(() => ({ isMobile: false }))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => mobile }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => mobile }))
vi.mock('../../hooks', async () => ({
  usePersistedState: (await vi.importActual('../../hooks/usePersistedState')).usePersistedState,
  usePermission: () => ({ hasPermission: () => true, canWrite: () => true }),
  useClipboard: () => ({ copy: vi.fn() }),
}))
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
const scep = vi.hoisted(() => ({
  getConfig: vi.fn(), getStats: vi.fn(), getProfiles: vi.fn(), getRequests: vi.fn(), getRequest: vi.fn(), getIntuneApps: vi.fn(),
  getChallenge: vi.fn(), getChallengeStates: vi.fn(), updateConfig: vi.fn(),
}))
vi.mock('../../services', () => ({
  scepService: scep,
  casService: { getAll: vi.fn().mockResolvedValue({ data: [
    { id: 3, refid: 'ca-3', descr: 'IoT CA', name: 'IoT CA', subject: 'CN=IoT CA', has_private_key: true },
    { id: 4, refid: 'ca-4', descr: 'Branch CA', name: 'Branch CA', subject: 'CN=Branch CA', has_private_key: true },
  ] }) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))
const setup = vi.hoisted(() => ({ state: { visible: false } }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => setup.state }))

import { renderAtUrl } from '../../test/dockUrl'
import SCEPPage from '../SCEPPage'
import './protocolViews'

const PROFILES = [
  { id: 1, name: 'Kiosks', url_slug: 'kiosks', ca_refid: 'ca-3', ca_name: 'IoT CA', enabled: true, intune_enabled: false, auto_approve: true, challenge_set: false, enrollment_blocked: 'no_challenge' },
  { id: 2, name: 'Routers', url_slug: 'routers', ca_refid: 'ca-3', ca_name: 'IoT CA', enabled: true, intune_enabled: false, auto_approve: true, challenge_set: true, enrollment_blocked: null },
]
const CONFIG = { enabled: true, ca_id: 3, auto_approve: false, auto_approve_blocked: false, no_challenge_allowed: false, challenge_validity: 24, challenge_validity_range: [1, 720], time_skew_minutes: 10 }
const save = () => fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

beforeEach(() => {
  vi.clearAllMocks()
  scep.getConfig.mockResolvedValue({ data: CONFIG })
  scep.getStats.mockResolvedValue({ data: {} })
  scep.getProfiles.mockResolvedValue({ data: PROFILES })
  scep.getRequests.mockResolvedValue({ data: [], meta: { total: 0 } })
  scep.getIntuneApps.mockResolvedValue({ data: [] })
  scep.getChallengeStates.mockResolvedValue({ data: [{ ca_id: 3, configured: false }, { ca_id: 4, configured: true }] })
  scep.updateConfig.mockResolvedValue({ data: {} })
})

describe('a profile whose enrollments are all refused', () => {
  it('carries a red pill in the list, the others keep theirs', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config')
    const row = (await screen.findByRole('button', { name: 'Kiosks' })).closest('tr')
    expect(within(row).getByText('scep.enrollmentRefused')).toBeInTheDocument()
    const other = screen.getByRole('button', { name: 'Routers' }).closest('tr')
    expect(within(other).queryByText('scep.enrollmentRefused')).toBeNull()
    expect(within(other).getByText('common.active')).toBeInTheDocument()
  })

  it('says why in its dock', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config?item=1')
    expect(await screen.findByText('scep.enrollmentRefusedNotice')).toBeInTheDocument()
  })

  it('says nothing in the dock of a profile that enrolls', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config?item=2')
    await screen.findByRole('heading', { name: 'Routers' })
    expect(screen.queryByText('scep.enrollmentRefusedNotice')).toBeNull()
  })
})

describe('the default endpoint\'s auto-approval', () => {
  it('is refused before sending toward a CA without a challenge, named', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config?tab=config')
    fireEvent.click(await screen.findByLabelText('scep.autoApprove'))
    save()
    expect(await screen.findByText('scep.autoApproveNeedsCaChallenge:IoT CA')).toBeInTheDocument()
    expect(scep.updateConfig).not.toHaveBeenCalled()
  })

  it('is sent toward a CA that has its challenge', async () => {
    scep.getConfig.mockResolvedValue({ data: { ...CONFIG, ca_id: 4 } })
    renderAtUrl(<SCEPPage />, '/scep-config?tab=config')
    fireEvent.click(await screen.findByLabelText('scep.autoApprove'))
    save()
    await waitFor(() => expect(scep.updateConfig).toHaveBeenCalledWith(expect.objectContaining({ auto_approve: true, ca_id: 4 })))
  })

  it('saved so before: said, and the other settings still saved', async () => {
    scep.getConfig.mockResolvedValue({ data: { ...CONFIG, auto_approve: true, auto_approve_blocked: true } })
    renderAtUrl(<SCEPPage />, '/scep-config?tab=config')
    expect(await screen.findByText('scep.enrollmentRefusedNotice')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('scep.getCaCertChain'))
    const reads = scep.getChallengeStates.mock.calls.length
    save()
    await waitFor(() => expect(scep.updateConfig).toHaveBeenCalledTimes(1))
    // No check of the challenge again
    expect(scep.getChallengeStates).toHaveBeenCalledTimes(reads)
  })

  it('translates the server refusal by its reason', async () => {
    scep.getChallengeStates.mockRejectedValue(new Error('down'))
    scep.updateConfig.mockRejectedValue(Object.assign(new Error('Auto-approval needs a challenge for the CA IoT CA'), {
      status: 400, data: { details: { reason: 'scep_challenge_required', field: 'auto_approve', ca_id: 3 } },
    }))
    renderAtUrl(<SCEPPage />, '/scep-config?tab=config')
    fireEvent.click(await screen.findByLabelText('scep.autoApprove'))
    save()
    await waitFor(() => expect(notify.showError).toHaveBeenCalledWith('scep.autoApproveNeedsCaChallenge:IoT CA'))
    expect(screen.getByText('scep.autoApproveNeedsCaChallenge:IoT CA')).toBeInTheDocument()
  })
})
