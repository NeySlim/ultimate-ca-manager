/**
 * The challenge of the default SCEP address: its state comes without the secret, which is read only when asked,
 * one read per Show or Copy, never when the list, the dock or the settings open.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { screen, fireEvent, waitFor } from '@testing-library/react'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en', changeLanguage: vi.fn(), on: vi.fn(), off: vi.fn() } }),
  Trans: ({ i18nKey }) => i18nKey,
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
const notify = vi.hoisted(() => ({ showSuccess: vi.fn(), showError: vi.fn(), showInfo: vi.fn(), showWarning: vi.fn(), showConfirm: vi.fn() }))
const clip = vi.hoisted(() => ({ copy: vi.fn() }))
const perm = vi.hoisted(() => ({ write: true }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../contexts/MobileContext', () => ({ useMobile: () => ({ isMobile: false }) }))
vi.mock('../../hooks', async () => ({
  usePersistedState: (await vi.importActual('../../hooks/usePersistedState')).usePersistedState,
  usePermission: () => ({ hasPermission: () => perm.write, canWrite: () => perm.write }),
  useClipboard: () => clip,
}))
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))
const scep = vi.hoisted(() => ({
  getConfig: vi.fn(), getStats: vi.fn(), getProfiles: vi.fn(), getRequests: vi.fn(), getRequest: vi.fn(), getIntuneApps: vi.fn(),
  getChallenge: vi.fn(), getChallengeStates: vi.fn(), regenerateChallenge: vi.fn(),
}))
vi.mock('../../services', () => ({
  scepService: scep,
  casService: { getAll: vi.fn().mockResolvedValue({ data: [
    { id: 3, refid: 'ca-3', name: 'IoT CA', subject: 'CN=IoT CA', has_private_key: true },
    { id: 4, refid: 'ca-4', name: 'Branch CA', subject: 'CN=Branch CA', has_private_key: true },
    { id: 5, refid: 'ca-5', name: 'Old CA', subject: 'CN=Old CA', has_private_key: true },
  ] }) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => ({ visible: false }) }))

import { renderAtUrl } from '../../test/dockUrl'
import SCEPPage from '../SCEPPage'
import './protocolViews'

const hoursAgo = (h) => new Date(Date.now() - h * 3600000).toISOString()

beforeEach(() => {
  vi.clearAllMocks()
  perm.write = true
  clip.copy.mockResolvedValue(true)
  scep.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 3, ca_name: 'IoT CA' } })
  scep.getStats.mockResolvedValue({ data: {} })
  scep.getProfiles.mockResolvedValue({ data: [] })
  scep.getRequests.mockResolvedValue({ data: [], meta: { total: 0 } })
  scep.getIntuneApps.mockResolvedValue({ data: [] })
  scep.getChallengeStates.mockResolvedValue({ data: [
    { ca_id: 3, configured: true, expired: false, generated_at: hoursAgo(2), expires_at: hoursAgo(-22) },
    { ca_id: 4, configured: false, expired: false, generated_at: null, expires_at: null },
    { ca_id: 5, configured: true, expired: true, generated_at: hoursAgo(30), expires_at: hoursAgo(6) },
  ] })
  scep.getChallenge.mockResolvedValue({ data: { challenge: 'S3CRET-VALUE' } })
})

const row = async () => (await screen.findByRole('button', { name: 'scep.defaultProfile' })).closest('tr')

describe('the default profile, the address without a name', () => {
  it('stands in the list with the CA the settings choose; nothing of its challenge is read until it opens', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config')
    expect(await row()).toHaveTextContent('IoT CA')
    expect(scep.getChallengeStates).not.toHaveBeenCalled()
    expect(scep.getChallenge).not.toHaveBeenCalled()
  })

  it('is left out while no CA is chosen', async () => {
    scep.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: null } })
    scep.getProfiles.mockResolvedValue({ data: [{ id: 1, name: 'Routers', url_slug: 'routers', enabled: true }] })
    renderAtUrl(<SCEPPage />, '/scep-config')
    await screen.findByRole('button', { name: 'Routers' })
    expect(screen.queryByRole('button', { name: 'scep.defaultProfile' })).toBeNull()
  })

  it.each(['challenges', 'challenge', 'challenges&item=5'])('opens at the former address of the challenges (?tab=%s)', async (tab) => {
    const at = renderAtUrl(<SCEPPage />, `/scep-config?tab=${tab}`)
    expect(await at.dock()).toHaveTextContent('/scep/pkiclient.exe')
    expect(at.where()).toBe('/scep-config?item=default')
  })

  it('shows its state masked; Show reads the secret once, Hide masks it again', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config?item=default')
    const show = await screen.findByRole('button', { name: 'scep.challengeShow' })
    expect(scep.getChallengeStates).toHaveBeenCalledTimes(1)
    expect(scep.getChallenge).not.toHaveBeenCalled()
    expect(document.body).not.toHaveTextContent('S3CRET-VALUE')
    fireEvent.click(show)
    expect(await screen.findByText('S3CRET-VALUE')).toBeInTheDocument()
    expect(scep.getChallenge).toHaveBeenCalledTimes(1)
    expect(scep.getChallenge).toHaveBeenCalledWith(3)
    fireEvent.click(screen.getByRole('button', { name: 'scep.challengeHide' }))
    expect(screen.queryByText('S3CRET-VALUE')).toBeNull()
    expect(scep.getChallenge).toHaveBeenCalledTimes(1)
  })

  it('Copy reads the secret once and copies it without showing it', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config?item=default')
    fireEvent.click(await screen.findByRole('button', { name: 'scep.challengeCopy' }))
    await waitFor(() => expect(clip.copy).toHaveBeenCalledWith('S3CRET-VALUE'))
    expect(scep.getChallenge).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('S3CRET-VALUE')).toBeNull()
  })

  it('a reader sees the state, with nothing to read nor to change', async () => {
    perm.write = false
    renderAtUrl(<SCEPPage />, '/scep-config?item=default')
    expect(await screen.findByText('scep.challengeSet')).toBeInTheDocument()
    for (const id of ['scep-ca-show', 'scep-ca-copy', 'scep-ca-regenerate']) expect(document.getElementById(id), id).toBeNull()
  })

  it('a password in use is asked about before it is replaced, a first one is not', async () => {
    notify.showConfirm.mockResolvedValue(false)
    scep.regenerateChallenge.mockResolvedValue({ data: { challenge: 'FRESH' } })
    const at = renderAtUrl(<SCEPPage />, '/scep-config?item=default')
    fireEvent.click(await screen.findByRole('button', { name: 'scep.rotate' }))
    await waitFor(() => expect(notify.showConfirm).toHaveBeenCalledWith('scep.confirmRegenerateChallenge', expect.objectContaining({ variant: 'danger' })))
    expect(scep.regenerateChallenge).not.toHaveBeenCalled()
    at.unmount()
    notify.showConfirm.mockClear()
    scep.getConfig.mockResolvedValue({ data: { enabled: true, ca_id: 4, ca_name: 'Branch CA' } })
    renderAtUrl(<SCEPPage />, '/scep-config?item=default')
    fireEvent.click(await screen.findByRole('button', { name: 'scep.generateChallenge' }))
    expect(await screen.findByText('scep.noChallengeSet')).toBeInTheDocument()
    await waitFor(() => expect(scep.regenerateChallenge).toHaveBeenCalledWith(4))
    expect(notify.showConfirm).not.toHaveBeenCalled()
  })
})

describe('the settings', () => {
  it('show the challenge of the CA being chosen, before it is saved', async () => {
    renderAtUrl(<SCEPPage />, '/scep-config?tab=config')
    expect(await screen.findByText('scep.challengeSet')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('combobox', { name: 'scep.defaultCa' }), { target: { value: '5' } })
    expect(await screen.findByText('scep.challengeExpired')).toBeInTheDocument()
    expect(scep.getChallenge).not.toHaveBeenCalled()
  })
})
