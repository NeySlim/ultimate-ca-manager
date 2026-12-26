/** The XCEP URLs are long: their group keeps the whole card where the groups of fields go two abreast. */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render as rtlRender, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key) => key, i18n: { language: 'en' } }),
  initReactI18next: { type: '3rdParty', init: vi.fn() },
}))
vi.mock('../../../contexts', () => ({ useNotification: () => ({ showWarning: vi.fn(), showError: vi.fn(), showInfo: vi.fn() }) }))
vi.mock('../../../hooks/useSaveParts', async (original) => ({ ...await original(), useSavePart: () => {} }))
const state = vi.hoisted(() => ({ xcep: true, mtls: false }))
const getMtls = vi.hoisted(() => vi.fn())
vi.mock('../../../services', () => ({
  windowsProfilesService: { getSettings: () => Promise.resolve({ data: { xcep_enabled: state.xcep } }) },
  mtlsService: { getSettings: getMtls },
}))

import WindowsSettingsPanel from '../WindowsSettingsPanel'

const render = (ui) => rtlRender(ui, { wrapper: MemoryRouter })
const CERT_PATH = '/ADPolicyProvider_CEP_Certificate/service.svc'

beforeEach(() => {
  state.xcep = true
  state.mtls = false
  getMtls.mockReset()
  getMtls.mockImplementation(() => Promise.resolve({ data: { enabled: state.mtls } }))
})

describe('Windows settings layout', () => {
  it('lays the XCEP URLs on the whole card', async () => {
    render(<WindowsSettingsPanel hasPermission={() => true} />)
    const legend = await screen.findByText('xcepWstep.urlsTitle', { selector: 'legend' })
    expect(legend.closest('fieldset')).toHaveClass('settings-group', 'wide')
  })
})

describe('Certificate policy URL', () => {
  it('is listed with a copy button while XCEP is on, under a title that names the certificate routing', async () => {
    render(<WindowsSettingsPanel hasPermission={() => true} />)
    const row = (await screen.findByText('xcepWstep.urlCertificate')).closest('li')
    expect(row.textContent).toContain(`${window.location.origin}${CERT_PATH}`)
    expect(row.textContent).toContain('xcepWstep.urlCertificateDesc')
    expect(within(row).getByRole('button', { name: 'common.copy' })).toBeInTheDocument()
    expect(screen.getByText('xcepWstep.urlsRoutedByRealmOrCertificate')).toBeInTheDocument()
  })

  it('is absent while XCEP is off', async () => {
    state.xcep = false
    render(<WindowsSettingsPanel hasPermission={() => true} />)
    await screen.findByText('xcepWstep.sharedTitle', { selector: 'legend' })
    expect(screen.queryByText('xcepWstep.urlCertificate')).toBeNull()
    expect(document.body.textContent).not.toContain(CERT_PATH)
  })
})

describe('mTLS notice under the Certificate URL', () => {
  it('warns, with a link to the mTLS settings, while mTLS is off', async () => {
    render(<WindowsSettingsPanel hasPermission={() => true} />)
    const notice = (await screen.findByText('xcepWstep.urlCertificateMtlsOff')).closest('.notice')
    expect(notice).not.toBeNull()
    const link = screen.getByRole('link', { name: 'xcepWstep.urlCertificateMtlsLink' })
    expect(notice).toContainElement(link)
    expect(link).toHaveAttribute('href', '/settings?tab=security#set-mtls_enabled')
  })

  it('is absent while mTLS is on', async () => {
    state.mtls = true
    render(<WindowsSettingsPanel hasPermission={() => true} />)
    await screen.findByText('xcepWstep.urlCertificate')
    await waitFor(() => expect(getMtls).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByText('xcepWstep.urlCertificateMtlsOff')).toBeNull()
  })

  it('is absent when the account cannot read the mTLS settings, which are then not asked for', async () => {
    render(<WindowsSettingsPanel hasPermission={(p) => p !== 'read:settings'} />)
    await screen.findByText('xcepWstep.urlCertificate')
    await new Promise((r) => setTimeout(r, 0))
    expect(getMtls).not.toHaveBeenCalled()
    expect(screen.queryByText('xcepWstep.urlCertificateMtlsOff')).toBeNull()
  })
})
