/**
 * The RA certificate in the dock of a SCEP profile (#481): its state (subject, serial, SHA-256
 * thumbprint, end of validity, the previous one), a link to the certificate, and Renew, which
 * writers alone see; a profile without RA says so and offers nothing to renew.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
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
const perms = vi.hoisted(() => ({ write: true, readCertificates: true }))
vi.mock('../../contexts', () => ({ useNotification: () => notify, useMobile: () => ({ isMobile: false }) }))
vi.mock('../../hooks', async () => {
  const persisted = await vi.importActual('../../hooks/usePersistedState')
  return {
    usePersistedState: persisted.usePersistedState,
    usePermission: () => ({
      hasPermission: (p) => (p === 'read:certificates' ? perms.readCertificates : perms.write), canWrite: () => perms.write,
    }),
    useClipboard: () => ({ copy: vi.fn().mockResolvedValue(true) }),
  }
})
vi.mock('../../stores/timezoneStore', () => ({ getAppTimezone: () => 'UTC' }))

const scep = vi.hoisted(() => ({
  getConfig: vi.fn(), getStats: vi.fn(), getProfiles: vi.fn(), getRequests: vi.fn(), getIntuneApps: vi.fn(),
  getChallengeStates: vi.fn(), rotateProfileRa: vi.fn(), updateProfile: vi.fn(),
}))
vi.mock('../../services', () => ({
  scepService: scep,
  casService: { getAll: vi.fn().mockResolvedValue({ data: [{ id: 3, refid: 'ca-3', descr: 'Issuing CA', has_private_key: true }] }) },
  templatesService: { getAll: vi.fn().mockResolvedValue({ data: [] }) },
}))
const setup = vi.hoisted(() => ({ state: { visible: false } }))
vi.mock('../../components/shell/useSetup', async (actual) => ({ ...(await actual()), useSetup: () => setup.state }))

import SCEPPage from '../SCEPPage'
import './protocolViews'

const RA = {
  id: 41, serial_number: '123456789', subject: 'CN=SCEP RA Windows,O=Lab', status: 'valid',
  thumbprint_sha256: 'AB:CD:EF', thumbprint_sha1: '01:02', valid_from: '2026-12-01T00:00:00Z', valid_to: '2027-12-01T00:00:00Z',
}
const PREVIOUS = { ...RA, id: 40, serial_number: '987654321', valid_to: '2026-12-20T00:00:00Z' }
const PROFILES = [
  { id: 1, name: 'Windows', url_slug: 'windows', ca_refid: 'ca-3', ca_name: 'Issuing CA', enabled: true, auto_approve: true, intune_enabled: false,
    ra_enabled: true, ra_certificate: RA, previous_ra_certificate: PREVIOUS },
  { id: 2, name: 'Routers', url_slug: 'routers', ca_refid: 'ca-3', ca_name: 'Issuing CA', enabled: true, auto_approve: false, intune_enabled: false,
    ra_enabled: false, ra_certificate: null, previous_ra_certificate: null },
]

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  perms.write = true
  perms.readCertificates = true
  scep.getConfig.mockResolvedValue({ data: { enabled: true } })
  scep.getStats.mockResolvedValue({ data: {} })
  scep.getProfiles.mockResolvedValue({ data: PROFILES })
  scep.getRequests.mockResolvedValue({ data: [], meta: { total: 0 } })
  scep.getIntuneApps.mockResolvedValue({ data: [] })
  scep.getChallengeStates.mockResolvedValue({ data: [] })
  scep.rotateProfileRa.mockResolvedValue({ data: PROFILES[0] })
})

const open = async (name) => {
  render(<MemoryRouter initialEntries={['/scep-config']}><SCEPPage /></MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name }))
  return screen.findByRole('complementary', { name: /atelier.detailOf/ })
}

describe('the RA certificate of a SCEP profile', () => {
  it('shows its state and the previous one, with a link to the certificate', async () => {
    const d = await open('Windows')
    const section = within(d).getByRole('heading', { name: 'scep.sections.ra' }).closest('section')
    expect(section).toHaveTextContent('CN=SCEP RA Windows,O=Lab')
    // The API sends the serial in decimal: shown as the hexadecimal octets of the certificate
    expect(section).toHaveTextContent('07:5B:CD:15')
    expect(section).toHaveTextContent('AB:CD:EF')
    expect(section).toHaveTextContent('3A:DE:68:B1')
    expect(section).not.toHaveTextContent('123456789')
    expect(within(section).getByRole('link', { name: 'common.viewCertificate' })).toHaveAttribute('href', '/certificates?item=41')
  })

  it('renews it on demand and reloads the profile', async () => {
    const d = await open('Windows')
    fireEvent.click(within(d).getByRole('button', { name: 'scep.raRenew' }))
    await waitFor(() => expect(scep.rotateProfileRa).toHaveBeenCalledWith(1))
    expect(notify.showSuccess).toHaveBeenCalledWith('scep.raRenewed')
    await waitFor(() => expect(scep.getProfiles).toHaveBeenCalledTimes(2))
  })

  it('a reader sees the state but nothing to renew', async () => {
    perms.write = false
    const d = await open('Windows')
    expect(within(d).getByRole('heading', { name: 'scep.sections.ra' })).toBeInTheDocument()
    expect(within(d).queryByRole('button', { name: 'scep.raRenew' })).toBeNull()
  })

  it('no link to the certificate without read:certificates', async () => {
    perms.readCertificates = false
    const d = await open('Windows')
    const section = within(d).getByRole('heading', { name: 'scep.sections.ra' }).closest('section')
    expect(within(section).queryByRole('link', { name: 'common.viewCertificate' })).toBeNull()
  })

  it('a profile without RA has no RA section and nothing to renew', async () => {
    const d = await open('Routers')
    expect(within(d).queryByRole('heading', { name: 'scep.sections.ra' })).toBeNull()
    expect(within(d).queryByRole('button', { name: 'scep.raRenew' })).toBeNull()
  })
})
